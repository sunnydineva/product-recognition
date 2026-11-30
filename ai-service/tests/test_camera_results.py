"""Bounded worker-result transport tests; no model, DB or camera required."""

from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
import os
import sys
import tempfile
import unittest
from uuid import uuid4
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "yolo-service"))

from camera_control.results import MAX_RESULT_BYTES, ResultStore
from camera_control.repository import CameraRepository


class ResultStoreTests(unittest.TestCase):
    def test_sequenced_ring_is_bounded_and_reports_client_gaps(self):
        with tempfile.TemporaryDirectory() as directory:
            store = ResultStore(directory)
            with ThreadPoolExecutor(max_workers=6) as workers:
                list(workers.map(
                    lambda index: store.publish_event({
                        "track_id": index, "status": "sent", "time": "now",
                        "sku": "SKU", "source_url": "rtsp://secret",
                    }),
                    range(180),
                ))
            latest = store.read(after=0)
            self.assertEqual(latest["sequence"], 180)
            self.assertEqual(len(latest["recognition_events"]), 100)
            self.assertTrue(latest["gap"])
            self.assertEqual(latest["recognition_events"][0]["sequence"], 81)
            self.assertNotIn("source_url", repr(latest))
            self.assertLessEqual((Path(directory) / "results.json").stat().st_size,
                                 MAX_RESULT_BYTES)

    def test_frame_snapshot_and_event_writes_share_serialization(self):
        with tempfile.TemporaryDirectory() as directory:
            store = ResultStore(directory)
            store.publish_frame({
                "width": 640, "height": 480,
                "detections": [{
                    "track_id": 2, "class_name": "bottle", "confidence": .9,
                    "bbox": [1, 2, 30, 40],
                }],
                "recognition_events": [{
                    "track_id": 1, "status": "matched", "sku": "A",
                    "similarity": .9, "time": "now",
                }],
            })
            state = store.read(after=0)
            self.assertEqual((state["width"], state["height"]), (640, 480))
            self.assertEqual(state["detections"][0]["class_name"], "bottle")
            self.assertEqual(state["recognition_events"][0]["sku"], "A")
            self.assertEqual(state["recognition_events"][0]["sequence"], 1)

    def test_default_repository_update_is_one_atomic_singleton_write(self):
        identity = uuid4()
        repository = CameraRepository()
        with patch.object(
            repository, "_execute", return_value={"camera_id": identity},
        ) as execute:
            self.assertEqual(repository.set_default(identity), identity)
        sql, parameters = execute.call_args.args
        self.assertIn("UPDATE camera_default_profile SET camera_id", sql)
        self.assertIn("EXISTS", sql)
        self.assertEqual(parameters, (identity, identity, identity))

        migration = Path(__file__).resolve().parents[1] / (
            "database/migrations/V6__create_default_camera_profile.sql"
        )
        source = migration.read_text()
        self.assertIn("PRIMARY KEY DEFAULT TRUE CHECK (singleton)", source)
        self.assertIn("ON DELETE SET NULL", source)

    def test_results_api_is_no_store_and_returns_a_snapshot(self):
        from unittest.mock import patch
        from uuid import uuid4

        with patch.dict(os.environ, {
            "DINOV2_RECOGNIZE_URL": "http://localhost/api/recognition/recognize",
        }):
            from camera_control import management
            from camera_control.router import managed_camera_results

        result = {"width": 2, "height": 3, "detections": [],
                  "sequence": 4, "recognition_events": [], "gap": False}
        previous = management._runtime
        management._runtime = type(
            "RuntimeStub", (), {"results": lambda self, camera_id, after: result},
        )()
        try:
            response = managed_camera_results(str(uuid4()), after=3)
        finally:
            management._runtime = previous
            import sys
            sys.modules.pop("camera_control.router", None)
            import camera_control
            if getattr(camera_control, "router", None) is not None:
                delattr(camera_control, "router")
        self.assertEqual(json.loads(response.body), result)
        self.assertEqual(response.headers["cache-control"], "no-store")


if __name__ == "__main__":
    unittest.main()
