"""Headless, process-isolated tracking worker; not wired to public routes."""

import json
import os
from pathlib import Path
import signal
import sys
import threading
from concurrent.futures import ThreadPoolExecutor

from camera_control.capture import RTSP_READ_ATTEMPTS, open_capture, read_frame
from camera_control.configuration import CameraPolicy
from camera_control.results import ResultStore
from camera_control.worker_boot import guard_parent


class BoundedExecutor:
    """Backpressure rather than unbounded pending recognition futures."""

    def __init__(self, capacity=8):
        if type(capacity) is not int or capacity < 1:
            raise ValueError("Invalid recognition queue capacity")
        self.slots = threading.BoundedSemaphore(capacity)
        self.executor = ThreadPoolExecutor(max_workers=1)

    def submit(self, function, *args):
        self.slots.acquire()
        try:
            future = self.executor.submit(function, *args)
        except BaseException:
            self.slots.release()
            raise
        future.add_done_callback(lambda _: self.slots.release())
        return future

    def shutdown(self, wait=True):
        self.executor.shutdown(wait=wait)


def run(source, directory, cv2, session_factory):
    stopped = threading.Event()
    signal.signal(signal.SIGTERM, lambda *_: stopped.set())
    signal.signal(signal.SIGINT, lambda *_: stopped.set())
    capture = None
    session = None
    results = ResultStore(directory)
    try:
        capture = open_capture(source, CameraPolicy.from_environment(), cv2)
        session = session_factory()
        session._event_sink = results.publish_event
        # Do not rely on wall-clock folder names across concurrent processes.
        session.crop_saver.output_dir = str(directory / "crops")
        session.recognition_worker.shutdown(wait=True)
        session.recognition_worker = BoundedExecutor()
        while not stopped.is_set():
            frame = read_frame(
                capture, RTSP_READ_ATTEMPTS if isinstance(source, str) else 1,
            )
            if stopped.is_set():
                break
            success, encoded = cv2.imencode(".jpg", frame)
            if not success:
                continue
            image = encoded.tobytes()
            if len(image) > 2 * 1024 * 1024:
                raise RuntimeError("Camera frame exceeds limit")
            result = session.process_frame(frame)
            results.publish_frame(result)
            temporary = directory / "preview.tmp"
            temporary.write_bytes(image)
            os.replace(temporary, directory / "preview.jpg")
    finally:
        # Capture ends before finalization, which may publish inventory DECREASE.
        release_failed = False
        if capture is not None:
            try:
                capture.release()
            except Exception:
                release_failed = True
        if session is not None:
            try:
                (directory / "finalizing").touch()
            finally:
                # Always drain pending crops even if capture release failed.
                session.close()
            if not release_failed:
                (directory / "finalized").touch()
        if release_failed:
            raise RuntimeError("Camera capture could not be released") from None


def main():
    payload = json.loads(sys.stdin.buffer.read(8193))
    guard_parent(payload["parent_pid"])
    os.environ["OPENCV_FFMPEG_CAPTURE_OPTIONS"] = "rtsp_transport;tcp"
    import cv2
    from camera_control.recognition_pipeline import RecognitionPipeline

    run(payload["source"], Path(payload["directory"]), cv2, RecognitionPipeline)


if __name__ == "__main__":
    try:
        main()
    except Exception:
        sys.exit(1)
