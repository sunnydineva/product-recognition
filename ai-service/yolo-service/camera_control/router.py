import asyncio
from pathlib import Path
import threading
from uuid import uuid4

from fastapi import APIRouter, HTTPException, Query
from fastapi.responses import FileResponse, JSONResponse
from starlette.responses import StreamingResponse

from camera_control.capacity import CameraCapacityConflict
from camera_control.manager import camera_manager
from detection.preview import PREVIEW_PATH

from fastapi import WebSocket, WebSocketDisconnect
from fastapi.concurrency import run_in_threadpool

from camera_control.browser_camera import BrowserCameraSession
from camera_control import management
from camera_control.runtime import CameraRuntimeError

router = APIRouter()

STATIC_DIR = Path(__file__).resolve().parent / "static"


@router.get("/camera", include_in_schema=False)
async def camera_page():
    return FileResponse(STATIC_DIR / "camera.html")


@router.get("/camera.js", include_in_schema=False)
async def camera_javascript():
    return FileResponse(
        STATIC_DIR / "camera.js",
        media_type="application/javascript",
    )


@router.get("/camera/status", include_in_schema=False)
@router.get("/api/yolo/camera/status", tags=["Camera"],
            summary="Състояние на сървърния camera worker",
            description="Връща текущото състояние на управлявания camera процес. "
                        "Не стартира камера и не описва браузърните WebSocket сесии.")
async def camera_status():
    return camera_manager.status()


@router.post("/camera/start", include_in_schema=False)
@router.post("/api/yolo/camera/start", tags=["Camera"],
             summary="Стартиране на сървърната камера",
             description="Стартира camera worker процес чрез CameraManager. "
                         "Операцията използва реалната камера на сървъра и може да задейства "
                         "детекция и последващо разпознаване. Не стартира камерата на браузъра.")
def camera_start():
    """Start the camera worker."""
    try:
        return camera_manager.start()
    except CameraCapacityConflict:
        raise HTTPException(
            status_code=409,
            detail="Управлявана камера е активна. Спрете я преди стартиране на "
                   "сървърната камера.",
        ) from None


@router.post("/camera/stop", include_in_schema=False)
@router.post("/api/yolo/camera/stop", tags=["Camera"],
             summary="Спиране на сървърната камера",
             description="Спира camera worker процеса чрез CameraManager. "
                         "Не затваря отделните браузърни WebSocket сесии.")
def camera_stop():
    """Stop the camera worker."""
    return camera_manager.stop()


async def generate_camera_stream():
    """
    Continuously stream the latest camera preview as MJPEG.

    Reads frames produced by the separate camera worker
    without opening the physical camera a second time.
    """
    while True:
        if camera_manager.status()["status"] != "running":
            break

        try:
            image_bytes = PREVIEW_PATH.read_bytes()
        except OSError:
            await asyncio.sleep(0.1)
            continue

        yield (b"--frame\r\nContent-Type: image/jpeg\r\n\r\n" + image_bytes + b"\r\n")

        await asyncio.sleep(0.1)


@router.get("/camera/stream", include_in_schema=False)
@router.get("/api/yolo/camera/stream", tags=["Camera"],
            summary="MJPEG preview от сървърната камера",
            description="Връща multipart/x-mixed-replace поток от JPEG кадрите на работещия worker. "
                        "Не отваря камерата повторно и не я стартира автоматично; потокът приключва "
                        "при спрян worker. За браузърна камера използвай WebSocket "
                        "/api/yolo/camera/ws: изпраща двоични изображения до 2 MiB и връща JSON "
                        "резултати от tracking. WebSocket не е HTTP OpenAPI операция.",
            response_class=StreamingResponse)
async def camera_stream():
    """Expose the live camera preview as an MJPEG HTTP stream."""
    return StreamingResponse(
        generate_camera_stream(),
        media_type="multipart/x-mixed-replace; boundary=frame",
        headers={"Cache-Control": "no-store"},
    )


@router.websocket("/camera/ws")
@router.websocket("/api/yolo/camera/ws")
async def camera_websocket(websocket: WebSocket):
    """Receive browser frames, return tracking results and push recognitions."""
    await websocket.accept()

    loop = asyncio.get_running_loop()
    outbox: asyncio.Queue = asyncio.Queue(maxsize=128)
    session = None
    sender_task = None
    receiver_task = None
    lease_id = uuid4().hex
    runtime = None
    sequence_lock = threading.Lock()
    event_sequence = 0
    event_gap_pending = False

    def enqueue(item: dict) -> None:
        nonlocal event_gap_pending
        if outbox.full():
            try:
                dropped = outbox.get_nowait()
                if isinstance(dropped, dict) and dropped.get("recognition_events"):
                    event_gap_pending = True
            except asyncio.QueueEmpty:
                pass
        if item.get("recognition_events") and event_gap_pending:
            item["gap"] = True
            event_gap_pending = False
        if item.get("_close"):
            item["gap"] = bool(item.get("gap") or event_gap_pending)
            item["sequence"] = event_sequence
            event_gap_pending = False
        try:
            outbox.put_nowait(item)
        except asyncio.QueueFull:
            pass

    def emit(event: dict) -> None:
        """Called from the recognition worker thread."""
        nonlocal event_sequence
        with sequence_lock:
            event_sequence += 1
            sequenced = {**event, "sequence": event_sequence}
        try:
            loop.call_soon_threadsafe(
                enqueue,
                {"recognition_events": [sequenced]},
            )
        except RuntimeError:
            pass  # Event loop already closed; the client is gone.

    try:
        selected_id = websocket.query_params.get("camera_id")
        camera_id = "legacy-browser"
        if selected_id:
            identity = management._camera_id(selected_id)
            camera_id = str(identity)
        runtime = await run_in_threadpool(
            management.acquire_browser_lease, camera_id, lease_id,
        )
        session = await run_in_threadpool(BrowserCameraSession, emit)

        async def sender() -> None:
            while True:
                item = await outbox.get()
                if item.get("_close"):
                    if item.get("gap"):
                        await websocket.send_json({
                            "recognition_events": [],
                            "sequence": item["sequence"],
                            "gap": True,
                        })
                    await websocket.close(code=1000, reason="Camera finalized")
                    return
                await websocket.send_json(item)

        async def receiver() -> None:
            while True:
                message = await websocket.receive()
                if message["type"] == "websocket.disconnect":
                    raise WebSocketDisconnect(message.get("code", 1000))
                if message.get("text") == '{"type":"stop"}':
                    return
                image_bytes = message.get("bytes")
                if image_bytes is None:
                    continue

                if len(image_bytes) > 2 * 1024 * 1024:
                    await websocket.close(
                        code=1009,
                        reason="Frame too large",
                    )
                    return

                try:
                    result = await run_in_threadpool(
                        session.process_frame,
                        image_bytes,
                    )
                except ValueError as error:
                    enqueue({"error": str(error)})
                    continue

                enqueue(result)

        sender_task = asyncio.create_task(sender())
        receiver_task = asyncio.create_task(receiver())
        await asyncio.wait(
            {sender_task, receiver_task},
            return_when=asyncio.FIRST_COMPLETED,
        )

    except (WebSocketDisconnect, HTTPException, CameraCapacityConflict, CameraRuntimeError):
        try:
            await websocket.close(code=1013, reason="Camera unavailable")
        except Exception:
            pass
        pass

    finally:
        async def cleanup() -> None:
            if receiver_task is not None:
                receiver_task.cancel()
                await asyncio.gather(receiver_task, return_exceptions=True)
            try:
                if session is not None:
                    try:
                        await run_in_threadpool(session.close)
                    except Exception:
                        pass
            finally:
                await asyncio.sleep(0)
                if sender_task is not None and not sender_task.done():
                    enqueue({"_close": True})
                    try:
                        await asyncio.wait_for(asyncio.shield(sender_task), timeout=2)
                    except Exception:
                        sender_task.cancel()
                        await asyncio.gather(sender_task, return_exceptions=True)
                elif sender_task is not None:
                    await asyncio.gather(sender_task, return_exceptions=True)
                if runtime is not None:
                    runtime.release_browser(lease_id)

        cleanup_task = asyncio.create_task(cleanup())
        try:
            await asyncio.shield(cleanup_task)
        except asyncio.CancelledError:
            # The session owns recognition workers and capacity until close is
            # finished; complete cleanup even when the ASGI task is cancelled.
            await asyncio.shield(cleanup_task)
            raise


@router.get("/api/yolo/cameras/{camera_id}/results", include_in_schema=False)
def managed_camera_results(camera_id: str, after: int | None = Query(default=None, ge=0)):
    identity = management._camera_id(camera_id)
    runtime = management._runtime
    if runtime is None:
        raise HTTPException(status_code=404, detail="Няма налични резултати.")
    result = runtime.results(str(identity), after)
    if result is None:
        raise HTTPException(status_code=404, detail="Няма налични резултати.")
    return JSONResponse(result, headers={"Cache-Control": "no-store"})
