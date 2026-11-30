"""Compatibility adapter for the existing browser JPEG WebSocket contract."""

from concurrent.futures import ThreadPoolExecutor

import cv2
import numpy as np

from camera_control.recognition_pipeline import RecognitionPipeline
from detection.recognition import recognize_crop


class BrowserCameraSession(RecognitionPipeline):
    """Decode legacy JPEG frames, then delegate to the shared BGR pipeline."""

    def __init__(self, event_sink=None) -> None:
        super().__init__(
            event_sink, executor_factory=ThreadPoolExecutor, recognize_fn=recognize_crop,
        )

    def process_frame(self, image_bytes: bytes) -> dict:
        frame = cv2.imdecode(
            np.frombuffer(image_bytes, dtype=np.uint8),
            cv2.IMREAD_COLOR,
        )
        if frame is None:
            raise ValueError("Invalid JPEG frame")
        return super().process_frame(frame)
