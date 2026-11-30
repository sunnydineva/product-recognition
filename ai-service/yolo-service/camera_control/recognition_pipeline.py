"""Source-neutral tracking and recognition pipeline for BGR camera frames."""

import logging
import math
from collections import deque
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path
from threading import Lock

import cv2
import numpy as np
from ultralytics import YOLO

from detection.best_crop import BestCropSaver
from detection.recognition import recognize_crop

logger = logging.getLogger(__name__)


class RecognitionPipeline:
    """Own YOLO/tracker/crop/recognition state independently of frame source."""

    def __init__(
        self, event_sink=None, executor_factory=ThreadPoolExecutor, recognize_fn=None,
    ) -> None:
        self.model = YOLO("models/yolo11s.pt")
        self.crop_saver = BestCropSaver()
        self.recognition_worker = executor_factory(max_workers=1)
        self._recognition_events: deque[dict] = deque(maxlen=100)
        self._recognition_events_lock = Lock()
        self._event_sink = event_sink
        self._recognize_fn = recognize_fn or recognize_crop
        self.pending_crops: dict[int, bytes] = {}
        self.submitted_tracks: set[int] = set()
        self.active_tracks: set[int] = set()
        self.missing_frames: dict[int, int] = {}
        self.max_missing_frames = 30

    def process_frame(self, frame: np.ndarray) -> dict:
        """Process one decoded BGR frame and return detections and queued events."""
        if not isinstance(frame, np.ndarray) or frame.ndim != 3 or frame.shape[2] != 3:
            raise ValueError("Invalid camera frame")
        height, width = frame.shape[:2]
        results = self.model.track(
            frame, tracker="bytetrack.yaml", persist=True, verbose=False,
        )
        detections = []
        current_tracks: set[int] = set()
        for box in results[0].boxes:
            class_id = int(box.cls.item())
            class_name = self.model.names[class_id]
            if class_name in ("person", "tv"):
                continue
            track_id = int(box.id.item()) if box.id is not None else None
            bbox = box.xyxy[0].tolist()
            detections.append({
                "track_id": track_id,
                "class_name": class_name,
                "confidence": round(float(box.conf.item()), 3),
                "bbox": bbox,
            })
            if track_id is None:
                continue
            current_tracks.add(track_id)
            crop_path = self.crop_saver.save_if_better(frame, bbox, track_id)
            if crop_path is not None:
                try:
                    self.pending_crops[track_id] = Path(crop_path).read_bytes()
                except OSError as error:
                    logger.error("Cannot read crop for track %s: %s", track_id, error)

        for track_id in self.active_tracks - current_tracks:
            self.missing_frames[track_id] = self.missing_frames.get(track_id, 0) + 1
            if self.missing_frames[track_id] >= self.max_missing_frames:
                self._submit_recognition(track_id)
                self.missing_frames.pop(track_id, None)
        for track_id in current_tracks:
            self.missing_frames.pop(track_id, None)
        self.active_tracks = current_tracks | set(self.missing_frames)
        return {
            "width": width,
            "height": height,
            "detections": detections,
            "recognition_events": self._drain_recognition_events(),
        }

    def _record_recognition(self, track_id: int, status: str, **details) -> None:
        event = {
            "track_id": track_id,
            "status": status,
            "time": datetime.now(timezone.utc).isoformat(),
            **details,
        }
        if self._event_sink is not None:
            try:
                self._event_sink(event)
                return
            except Exception:
                logger.exception("Cannot deliver recognition event for track %s", track_id)
        with self._recognition_events_lock:
            self._recognition_events.append(event)

    def _drain_recognition_events(self) -> list[dict]:
        with self._recognition_events_lock:
            events = list(self._recognition_events)
            self._recognition_events.clear()
        return events

    def _recognize_track(self, image_bytes: bytes, track_id: int) -> None:
        try:
            result = self._recognize_fn(image_bytes, track_id)
            if not isinstance(result, dict):
                raise ValueError("Missing recognition result")
            status, matches = result.get("status"), result.get("matches")
            if not isinstance(matches, list):
                raise ValueError("Invalid recognition matches")
            if status == "unknown" and not matches:
                self._record_recognition(track_id, "unknown")
                return
            if status != "matched" or not matches or not isinstance(matches[0], dict):
                raise ValueError("Invalid recognition result")
            match = matches[0]
            sku, similarity = match.get("sku"), match.get("similarity")
            if (
                not isinstance(sku, str) or not sku.strip()
                or isinstance(similarity, bool)
                or not isinstance(similarity, (int, float))
                or not math.isfinite(similarity)
                or not -1 <= similarity <= 1
            ):
                raise ValueError("Invalid recognition SKU or similarity")
            details = {"sku": sku[:256], "similarity": similarity}
            name, note = match.get("name"), match.get("note")
            if isinstance(name, str) and name.strip():
                details["name"] = name[:255]
            if isinstance(note, str) and note.strip():
                details["note"] = note[:2000]
            self._record_recognition(track_id, "matched", **details)
        except Exception:
            logger.exception("Recognition failed for track %s", track_id)
            self._record_recognition(track_id, "error")

    def _submit_recognition(self, track_id: int) -> None:
        image_bytes = self.pending_crops.pop(track_id, None)
        if image_bytes is None or track_id in self.submitted_tracks:
            return
        self.submitted_tracks.add(track_id)
        self._record_recognition(track_id, "sent")
        try:
            self.recognition_worker.submit(self._recognize_track, image_bytes, track_id)
        except Exception:
            logger.exception("Cannot submit recognition for track %s", track_id)
            self._record_recognition(track_id, "error")

    def close(self) -> None:
        for track_id in list(self.pending_crops):
            self._submit_recognition(track_id)
        self.recognition_worker.shutdown(wait=True)
