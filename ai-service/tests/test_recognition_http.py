"""DINO HTTP client behavior, including the no-stock-event demo marker."""

import importlib
import os
from pathlib import Path
import sys
import unittest
from unittest.mock import MagicMock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "yolo-service"))


class RecognitionClientTests(unittest.TestCase):
    def test_pipeline_uses_normal_recognition_request_without_hidden_headers(self):
        with patch.dict(os.environ, {
            "DINOV2_RECOGNIZE_URL": "http://127.0.0.1:18102/api/recognition/recognize",
        }):
            module = importlib.import_module("detection.recognition")

        response = MagicMock()
        response.json.return_value = {"status": "unknown", "matches": []}
        with patch.object(module.requests, "post", return_value=response) as post:
            module.recognize_crop(b"image", 4)
            self.assertNotIn("headers", post.call_args.kwargs)
            self.assertEqual(post.call_args.kwargs["timeout"], (2, 15))
        self.assertEqual(post.call_count, 1)


if __name__ == "__main__":
    unittest.main()
