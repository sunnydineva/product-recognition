"""Atomic, bounded result snapshots shared between workers and API handlers."""

import json
import math
import os
from pathlib import Path
import threading

MAX_RESULT_BYTES = 256 * 1024
EVENT_LIMIT = 100
DETECTION_LIMIT = 100
_locks_guard = threading.Lock()
_locks: dict[str, threading.Lock] = {}


def _lock_for(path: Path) -> threading.Lock:
    key = str(path)
    with _locks_guard:
        return _locks.setdefault(key, threading.Lock())


def _clean_event(event: dict) -> dict:
    if not isinstance(event, dict):
        return {}

    def bounded_text(value, byte_limit):
        raw = value.encode("utf-8")[:byte_limit]
        return raw.decode("utf-8", errors="ignore")

    result = {}
    for key in ("track_id", "status", "time", "sku", "name", "note", "similarity"):
        value = event.get(key)
        if key == "track_id" and type(value) is int:
            result[key] = value
        elif key in ("status", "time", "sku", "name", "note") and isinstance(value, str):
            result[key] = bounded_text(value, {
                "status": 32, "time": 64, "sku": 256,
                "name": 255, "note": 1024,
            }[key])
        elif key == "similarity" and isinstance(value, (int, float)) and not isinstance(value, bool):
            if math.isfinite(value) and -1 <= value <= 1:
                result[key] = value
    return result


class ResultStore:
    """Serialize frame/event writers and atomically replace a fixed-size JSON file."""

    def __init__(self, directory):
        self.directory = Path(directory)
        self.path = self.directory / "results.json"
        self.lock = _lock_for(self.path)
        self.state = {"width": 0, "height": 0, "detections": [],
                      "sequence": 0, "recognition_events": []}
        try:
            existing = json.loads(self.path.read_text())
            if isinstance(existing, dict):
                self.state.update(existing)
        except (OSError, ValueError):
            pass

    @classmethod
    def read_directory(cls, directory, after=None) -> dict:
        """Read atomically published state without retaining one lock per request."""
        reader = cls.__new__(cls)
        reader.directory = Path(directory)
        reader.path = reader.directory / "results.json"
        return reader.read(after)

    def _write(self):
        def encode():
            return json.dumps(
                self.state, separators=(",", ":"), ensure_ascii=False,
            ).encode()

        encoded = encode()
        while len(encoded) > MAX_RESULT_BYTES and self.state["detections"]:
            self.state["detections"] = self.state["detections"][:len(
                self.state["detections"]) // 2]
            encoded = encode()
        events = self.state["recognition_events"]
        while len(encoded) > MAX_RESULT_BYTES and events:
            events.pop(0)
            encoded = encode()
        if len(encoded) > MAX_RESULT_BYTES:
            raise ValueError("Camera results exceed size limit")
        temporary = self.directory / "results.tmp"
        temporary.write_bytes(encoded)
        os.replace(temporary, self.path)

    def publish_frame(self, result: dict) -> None:
        detections = []
        for detection in result.get("detections", [])[:DETECTION_LIMIT]:
            if not isinstance(detection, dict):
                continue
            bbox = detection.get("bbox")
            confidence = detection.get("confidence")
            if (not isinstance(bbox, list) or len(bbox) != 4
                    or not all(isinstance(v, (int, float)) and math.isfinite(v) for v in bbox)
                    or not isinstance(confidence, (int, float)) or not math.isfinite(confidence)):
                continue
            detections.append({
                "track_id": detection.get("track_id") if type(detection.get("track_id")) is int else None,
                "class_name": str(detection.get("class_name", ""))[:256],
                "confidence": round(float(confidence), 3),
                "bbox": [float(value) for value in bbox],
            })
        with self.lock:
            self.state["width"] = max(0, int(result.get("width", 0)))
            self.state["height"] = max(0, int(result.get("height", 0)))
            self.state["detections"] = detections
            for event in result.get("recognition_events", []):
                self._append_event(event)
            self._write()

    def publish_event(self, event: dict) -> None:
        with self.lock:
            self._append_event(event)
            self._write()

    def _append_event(self, event: dict) -> None:
        self.state["sequence"] += 1
        item = _clean_event(event)
        item["sequence"] = self.state["sequence"]
        events = self.state["recognition_events"]
        events.append(item)
        del events[:-EVENT_LIMIT]

    def read(self, after: int | None = None) -> dict:
        try:
            if self.path.stat().st_size > MAX_RESULT_BYTES:
                return self._empty()
            state = json.loads(self.path.read_text())
            if not isinstance(state, dict):
                return self._empty()
        except (OSError, ValueError):
            return self._empty()
        events = state.get("recognition_events", [])
        if not isinstance(events, list):
            events = []
        oldest = events[0].get("sequence", 0) if events else state.get("sequence", 0) + 1
        newest = state.get("sequence", 0)
        filtered = events if after is None else [
            item for item in events
            if isinstance(item, dict) and item.get("sequence", 0) > after
        ]
        return {
            "width": state.get("width", 0),
            "height": state.get("height", 0),
            "detections": state.get("detections", []),
            "sequence": newest,
            "recognition_events": filtered,
            "gap": after is not None and after < oldest - 1,
        }

    @staticmethod
    def _empty():
        return {"width": 0, "height": 0, "detections": [],
                "sequence": 0, "recognition_events": [], "gap": False}
