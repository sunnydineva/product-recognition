"""Temporary unauthenticated camera-management API and page.

Security is deliberately out of scope here: the approved exposure relies on the
operator restricting ingress (for example Cloudflare Access). The page text
states that the link is discoverability, not protection.

No database connection, runtime directory or owner lock is created at import
time. The runtime singleton is constructed lazily on the first start/test call.
"""

import os
from pathlib import Path
import threading
from uuid import UUID

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import FileResponse, Response

from camera_control.capacity import lock as capacity_lock
from camera_control.configuration import (
    CameraConfiguration,
    CameraConfigurationError,
    CameraPolicy,
    CameraSecrets,
)
from camera_control.manager import camera_manager
from camera_control.repository import (
    CameraConflict,
    CameraRepository,
    CameraStorageError,
)
from camera_control.runtime import CameraRuntime, CameraRuntimeError


SERVICE_DIR = Path(__file__).resolve().parent.parent
STATIC_DIR = Path(__file__).resolve().parent / "static"

NOT_FOUND = "Камерата не е намерена."
INVALID_CONFIGURATION = "Невалидна конфигурация на камерата."
INVALID_REVISION = "Невалидна ревизия."
STORAGE_UNAVAILABLE = "Хранилището за камери е недостъпно."
RUNTIME_UNAVAILABLE = "Средата за камери е недостъпна."
ACTIVE_CONFLICT = "Камерата е активна. Спрете я преди промяна или изтриване."
REVISION_CONFLICT = "Конфигурацията е променена. Презаредете и опитайте отново."
LEGACY_RUNNING = "Сървърната камера работи. Спрете я преди управлявана сесия."
START_UNAVAILABLE = "Камерата не може да бъде стартирана в момента."
SOURCE_NOT_ALLOWED = "Камерата не е разрешена от конфигурацията на сървъра."
RTSP_BLOCKED = (
    "RTSP камерата е изключена. Разрешете я само за локална разработка и "
    "тестове след проверка на мрежовата изолация."
)
BROWSER_TEST_UNAVAILABLE = "Браузър профил не може да бъде тестван от сървъра."
NO_PREVIEW = "Няма наличен кадър."

PUBLIC_FIELDS = (
    "id",
    "name",
    "kind",
    "usb_index",
    "rtsp_host",
    "rtsp_port",
    "revision",
    "created_at",
    "updated_at",
)

_runtime = None
_runtime_lock = threading.Lock()

router = APIRouter()


def get_repository() -> CameraRepository:
    return CameraRepository()


def get_runtime() -> CameraRuntime:
    """Construct the module-level runtime only when capture is requested."""
    global _runtime
    if _runtime is None:
        with _runtime_lock:
            if _runtime is None:
                root = os.getenv("CAMERA_RUNTIME_DIR") or str(
                    SERVICE_DIR / "camera-runtime"
                )
                _runtime = CameraRuntime(
                    root,
                    CameraPolicy.from_environment(),
                    CameraSecrets(),
                )
    return _runtime


def managed_active() -> bool:
    """Report whether this process has any managed reservation (start or test)."""
    runtime = _runtime
    if runtime is None:
        return False
    try:
        return bool(runtime.sessions)
    except Exception:
        # Fail closed: an unreadable runtime must not permit a second owner.
        return True


def _policy_and_secrets():
    runtime = _runtime
    if runtime is not None:
        return runtime.policy, runtime.secrets
    return CameraPolicy.from_environment(), CameraSecrets()


def _require_rtsp_enabled():
    try:
        policy, _ = _policy_and_secrets()
    except CameraConfigurationError:
        raise HTTPException(status_code=503, detail=RUNTIME_UNAVAILABLE) from None
    if not policy.rtsp_enabled:
        raise HTTPException(status_code=409, detail=RTSP_BLOCKED)


def _public(row: dict) -> dict:
    """Whitelist public columns; never pass ciphertext or driver fields through."""
    item = {key: row.get(key) for key in PUBLIC_FIELDS}
    item["id"] = str(item["id"])
    for key in ("created_at", "updated_at"):
        value = item[key]
        if hasattr(value, "isoformat"):
            item[key] = value.isoformat()
    return item


def _camera_id(value: str) -> UUID:
    try:
        return UUID(value)
    except (AttributeError, TypeError, ValueError):
        raise HTTPException(status_code=404, detail=NOT_FOUND) from None


async def _json_object(request: Request) -> dict:
    """Parse a JSON object without letting framework errors echo request values."""
    try:
        payload = await request.json()
    except Exception:
        raise HTTPException(status_code=422, detail=INVALID_CONFIGURATION) from None
    if not isinstance(payload, dict):
        raise HTTPException(status_code=422, detail=INVALID_CONFIGURATION) from None
    return payload


def _prepare(payload: dict) -> CameraConfiguration:
    try:
        policy, secrets = _policy_and_secrets()
    except CameraConfigurationError:
        raise HTTPException(status_code=503, detail=RUNTIME_UNAVAILABLE) from None
    try:
        return CameraConfiguration.prepare(payload, policy, secrets)
    except CameraConfigurationError:
        raise HTTPException(status_code=422, detail=INVALID_CONFIGURATION) from None


def _load(camera_id: UUID) -> CameraConfiguration:
    try:
        config = get_repository().load_configuration(camera_id)
    except CameraStorageError:
        raise HTTPException(status_code=503, detail=STORAGE_UNAVAILABLE) from None
    if config is None:
        raise HTTPException(status_code=404, detail=NOT_FOUND)
    return config


def _is_active(camera_id: str) -> bool:
    runtime = _runtime
    if runtime is None:
        return False
    try:
        return runtime.status(camera_id).get("status") != "stopped"
    except Exception:
        # If activity cannot be proven, do not mutate or delete the profile.
        return True


def _parse_revision(request: Request) -> int:
    value = request.query_params.get("revision")
    try:
        revision = int(value)
    except (TypeError, ValueError):
        raise HTTPException(status_code=422, detail=INVALID_REVISION) from None
    if revision < 1:
        raise HTTPException(status_code=422, detail=INVALID_REVISION)
    return revision


def _reject_legacy_running() -> None:
    try:
        status = camera_manager.status()
    except Exception:
        raise HTTPException(status_code=503, detail=RUNTIME_UNAVAILABLE) from None
    if not isinstance(status, dict):
        raise HTTPException(status_code=503, detail=RUNTIME_UNAVAILABLE)
    if status.get("status") == "running":
        raise HTTPException(status_code=409, detail=LEGACY_RUNNING)


def _runtime_or_unavailable() -> CameraRuntime:
    try:
        return get_runtime()
    except CameraConfigurationError:
        raise HTTPException(status_code=503, detail=RUNTIME_UNAVAILABLE) from None
    except CameraRuntimeError:
        raise HTTPException(status_code=503, detail=RUNTIME_UNAVAILABLE) from None
    except Exception:
        raise HTTPException(status_code=503, detail=RUNTIME_UNAVAILABLE) from None


@router.get("/camera-management", include_in_schema=False)
def management_page():
    return FileResponse(STATIC_DIR / "camera-management.html")


@router.get("/camera-management.js", include_in_schema=False)
def management_javascript():
    return FileResponse(
        STATIC_DIR / "camera-management.js",
        media_type="application/javascript",
    )


@router.get("/api/yolo/cameras", include_in_schema=False)
def list_cameras():
    try:
        rows = get_repository().list()
    except CameraStorageError:
        raise HTTPException(status_code=503, detail=STORAGE_UNAVAILABLE) from None

    runtime = _runtime
    result = []
    for row in rows:
        item = _public(row)
        state = "stopped"
        if runtime is not None:
            try:
                status = runtime.status(item["id"])
                if isinstance(status, dict) and isinstance(status.get("status"), str):
                    state = status["status"]
            except Exception:
                state = "unavailable"
        item["status"] = state
        result.append(item)
    return result


@router.post("/api/yolo/cameras", status_code=201, include_in_schema=False)
async def create_camera(request: Request):
    payload = await _json_object(request)
    config = _prepare(payload)
    try:
        row = get_repository().create(config)
    except CameraStorageError:
        raise HTTPException(status_code=503, detail=STORAGE_UNAVAILABLE) from None
    return _public(row)


@router.patch("/api/yolo/cameras/{camera_id}", include_in_schema=False)
async def replace_camera(camera_id: str, request: Request):
    identity = _camera_id(camera_id)
    payload = await _json_object(request)
    revision = payload.pop("revision", None)
    if type(revision) is not int or revision < 1:
        raise HTTPException(status_code=422, detail=INVALID_REVISION)

    config = _prepare(payload)
    with capacity_lock:
        if _is_active(str(identity)):
            raise HTTPException(status_code=409, detail=ACTIVE_CONFLICT)
        try:
            row = get_repository().replace(identity, revision, config)
        except CameraConflict:
            raise HTTPException(status_code=409, detail=REVISION_CONFLICT) from None
        except CameraStorageError:
            raise HTTPException(status_code=503, detail=STORAGE_UNAVAILABLE) from None
    return _public(row)


@router.delete("/api/yolo/cameras/{camera_id}", include_in_schema=False)
def delete_camera(camera_id: str, request: Request):
    identity = _camera_id(camera_id)
    revision = _parse_revision(request)
    with capacity_lock:
        if _is_active(str(identity)):
            raise HTTPException(status_code=409, detail=ACTIVE_CONFLICT)
        try:
            get_repository().delete(identity, revision)
        except CameraConflict:
            raise HTTPException(status_code=409, detail=REVISION_CONFLICT) from None
        except CameraStorageError:
            raise HTTPException(status_code=503, detail=STORAGE_UNAVAILABLE) from None
    return {"status": "deleted", "id": str(identity)}


@router.post("/api/yolo/cameras/{camera_id}/start", include_in_schema=False)
def start_camera(camera_id: str):
    identity = _camera_id(camera_id)
    with capacity_lock:
        config = _load(identity)
        if config.kind == "BROWSER":
            return {"status": "awaiting_browser", "page": "/camera"}
        if config.kind == "RTSP":
            _require_rtsp_enabled()

        _reject_legacy_running()
        runtime = _runtime_or_unavailable()
        try:
            return runtime.start(str(identity), config)
        except CameraConfigurationError:
            raise HTTPException(status_code=409, detail=SOURCE_NOT_ALLOWED) from None
        except CameraRuntimeError:
            raise HTTPException(status_code=409, detail=START_UNAVAILABLE) from None


@router.post("/api/yolo/cameras/{camera_id}/stop", include_in_schema=False)
def stop_camera(camera_id: str):
    identity = _camera_id(camera_id)
    config = _load(identity)
    if config.kind == "BROWSER" or _runtime is None:
        return {"status": "stopped"}
    try:
        return _runtime.stop(str(identity))
    except CameraRuntimeError:
        raise HTTPException(status_code=409, detail=START_UNAVAILABLE) from None


@router.post("/api/yolo/cameras/{camera_id}/test", include_in_schema=False)
def test_camera(camera_id: str):
    identity = _camera_id(camera_id)
    with capacity_lock:
        config = _load(identity)
        if config.kind == "BROWSER":
            raise HTTPException(status_code=409, detail=BROWSER_TEST_UNAVAILABLE)
        if config.kind == "RTSP":
            _require_rtsp_enabled()

        _reject_legacy_running()
        runtime = _runtime_or_unavailable()
        try:
            return runtime.test(str(identity), config)
        except CameraConfigurationError:
            raise HTTPException(status_code=409, detail=SOURCE_NOT_ALLOWED) from None
        except CameraRuntimeError:
            raise HTTPException(status_code=409, detail=START_UNAVAILABLE) from None


@router.get("/api/yolo/cameras/{camera_id}/status", include_in_schema=False)
def camera_status(camera_id: str):
    identity = _camera_id(camera_id)
    config = _load(identity)
    if config.kind == "BROWSER" or _runtime is None:
        return {"status": "stopped"}
    try:
        return _runtime.status(str(identity))
    except Exception:
        raise HTTPException(status_code=503, detail=RUNTIME_UNAVAILABLE) from None


@router.get("/api/yolo/cameras/{camera_id}/preview", include_in_schema=False)
def camera_preview(camera_id: str):
    identity = _camera_id(camera_id)
    config = _load(identity)
    if config.kind != "USB" or _runtime is None:
        raise HTTPException(status_code=404, detail=NO_PREVIEW)
    try:
        image = _runtime.preview(str(identity))
    except Exception:
        raise HTTPException(status_code=503, detail=RUNTIME_UNAVAILABLE) from None
    if not image:
        raise HTTPException(status_code=404, detail=NO_PREVIEW)
    return Response(
        content=image,
        media_type="image/jpeg",
        headers={"Cache-Control": "no-store"},
    )
