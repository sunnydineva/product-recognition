"""Offline development seed tests; no database or DNS."""

import os
from pathlib import Path
import sys
import unittest
from unittest.mock import patch
from uuid import uuid4

from cryptography.fernet import Fernet

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "yolo-service"))

from camera_control.dev_seed import (
    DEMO_CAMERA_ID, DEMO_NAME, DEFAULT_MEDIAMTX_IP, demo_url, seed_demo_camera,
)


class FakeRepository:
    def __init__(self):
        self.rows = []
        self.default = None
        self.created = 0

    def list(self):
        return list(self.rows)

    def get(self, identity):
        return next((row for row in self.rows if row["id"] == identity), None)

    def create(self, config, identity=None):
        self.created += 1
        row = {
            "id": identity or uuid4(), "name": config.name, "kind": config.kind,
            "rtsp_host": config.rtsp_host, "rtsp_port": config.rtsp_port,
            "revision": 1,
        }
        self.rows.append(row)
        return row

    def replace(self, identity, revision, config):
        row = self.get(identity)
        if not row or row["revision"] != revision:
            raise RuntimeError("stale")
        row.update(rtsp_host=config.rtsp_host, rtsp_port=config.rtsp_port,
                   revision=revision + 1)
        return row

    def default_id(self):
        return self.default

    def set_default(self, camera_id):
        self.default = camera_id
        return camera_id


class DevelopmentSeedTests(unittest.TestCase):
    def setUp(self):
        self.environment = patch.dict(os.environ, {
            "CAMERA_RTSP_ENABLED": "1",
            "CAMERA_RTSP_ALLOWLIST": "172.30.253.2:8554",
            "CAMERA_CREDENTIAL_KEY": Fernet.generate_key().decode(),
        }, clear=True)
        self.environment.start()
        self.addCleanup(self.environment.stop)

    def test_seed_is_idempotent_and_only_selects_default_when_unset(self):
        repository = FakeRepository()
        first = seed_demo_camera(repository)
        self.assertTrue(first["created"])
        self.assertTrue(first["selected_as_default"])
        self.assertEqual(repository.created, 1)
        saved_default = repository.default

        second = seed_demo_camera(repository)
        self.assertFalse(second["created"])
        self.assertFalse(second["selected_as_default"])
        self.assertEqual(repository.created, 1)
        self.assertEqual(repository.default, saved_default)
        self.assertEqual(repository.rows[0]["id"], DEMO_CAMERA_ID)
        self.assertEqual(repository.rows[0]["name"], DEMO_NAME)
        self.assertEqual(repository.rows[0]["rtsp_host"], DEFAULT_MEDIAMTX_IP)
        self.assertEqual(repository.rows[0]["rtsp_port"], 8554)
        self.assertEqual(demo_url(), f"rtsp://{DEFAULT_MEDIAMTX_IP}:8554/demo")

    def test_seed_selects_demo_default_and_refuses_fixed_id_collision(self):
        repository = FakeRepository()
        repository.default = uuid4()
        result = seed_demo_camera(repository)
        self.assertTrue(result["created"])
        self.assertTrue(result["selected_as_default"])
        self.assertEqual(str(repository.default), result["camera_id"])

        repository.rows[0]["name"] = "Not the demo"
        with self.assertRaisesRegex(ValueError, "fixed demo profile ID"):
            seed_demo_camera(repository)
        self.assertEqual(repository.created, 1)

    def test_seed_respects_rtsp_off_and_missing_key(self):
        repository = FakeRepository()
        for values in (
            {"CAMERA_RTSP_ENABLED": "0"},
            {"CAMERA_CREDENTIAL_KEY": ""},
        ):
            with self.subTest(values=values), patch.dict(os.environ, values):
                with self.assertRaises(ValueError):
                    seed_demo_camera(repository)
        self.assertEqual(repository.created, 0)


if __name__ == "__main__":
    unittest.main()
