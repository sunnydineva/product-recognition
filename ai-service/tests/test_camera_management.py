"""Offline management-route contracts; no DB, runtime, capture, model or network."""

from datetime import datetime, timezone
import fcntl
import os
from pathlib import Path
import re
import sys
import tempfile
import threading
import unittest
from unittest.mock import MagicMock, patch
from uuid import UUID, uuid4

from cryptography.fernet import Fernet
from fastapi import FastAPI
from fastapi.testclient import TestClient
import yaml

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "yolo-service"))

from camera_control import management
from camera_control.capacity import CameraCapacityConflict
from camera_control.configuration import (
    CameraConfiguration,
    CameraConfigurationError,
    CameraPolicy,
    CameraSecrets,
)
from camera_control.manager import CameraManager
from camera_control.repository import CameraConflict, CameraStorageError
from camera_control.runtime import CameraRuntimeError


ROOT = Path(__file__).resolve().parents[1]
HOST = "stockvision.my-expenses.xyz"
LEGACY_HOST = "ai-product-recognition.my-expenses.xyz"


class FakeRepository:
    def __init__(self):
        self.rows = {}
        self.configs = {}
        self.default_camera_id = None
        self.failure = None

    def _maybe_fail(self):
        if self.failure is not None:
            raise self.failure

    def list(self):
        self._maybe_fail()
        return [
            {**row, "is_default": identity == self.default_camera_id}
            for identity, row in self.rows.items()
        ]

    def default_id(self):
        self._maybe_fail()
        return self.default_camera_id

    def set_default(self, camera_id):
        self._maybe_fail()
        if camera_id is not None and camera_id not in self.rows:
            raise CameraConflict("missing")
        self.default_camera_id = camera_id
        return camera_id

    def get(self, camera_id):
        self._maybe_fail()
        return dict(self.rows[camera_id]) if camera_id in self.rows else None

    def load_configuration(self, camera_id):
        self._maybe_fail()
        return self.configs.get(camera_id)

    def create(self, config):
        self._maybe_fail()
        identity = uuid4()
        now = datetime.now(timezone.utc)
        row = {
            "id": identity,
            "name": config.name,
            "kind": config.kind,
            "usb_index": config.usb_index,
            "rtsp_host": config.rtsp_host,
            "rtsp_port": config.rtsp_port,
            "revision": 1,
            "created_at": now,
            "updated_at": now,
        }
        self.rows[identity] = row
        self.configs[identity] = config
        return dict(row)

    def replace(self, camera_id, revision, config):
        self._maybe_fail()
        row = self.rows.get(camera_id)
        if row is None or row["revision"] != revision:
            raise CameraConflict("changed")
        row = {
            **row,
            "name": config.name,
            "kind": config.kind,
            "usb_index": config.usb_index,
            "rtsp_host": config.rtsp_host,
            "rtsp_port": config.rtsp_port,
            "revision": revision + 1,
            "updated_at": datetime.now(timezone.utc),
        }
        self.rows[camera_id] = row
        self.configs[camera_id] = config
        return dict(row)

    def delete(self, camera_id, revision):
        self._maybe_fail()
        row = self.rows.get(camera_id)
        if row is None or row["revision"] != revision:
            raise CameraConflict("changed")
        del self.rows[camera_id]
        self.configs.pop(camera_id, None)
        return {"id": camera_id}


class FakeRuntime:
    def __init__(self, policy, secrets):
        self.policy = policy
        self.secrets = secrets
        self.sessions = {}
        self.browser_leases = {}
        self.started = []
        self.stopped = []
        self.tested = []
        self.preview_data = None
        self.status_value = {"status": "stopped"}

    def start(self, camera_id, config):
        self.started.append((camera_id, config))
        return {"status": "starting", "session_id": "token"}

    def stop(self, camera_id, grace=20):
        self.stopped.append(camera_id)
        return {"status": "stopped"}

    def test(self, camera_id, config, timeout=5):
        self.tested.append((camera_id, config))
        return {"status": "ok"}

    def status(self, camera_id):
        return dict(self.status_value)

    def acquire_browser(self, camera_id, lease_id):
        self.browser_leases[lease_id] = camera_id

    def release_browser(self, lease_id):
        self.browser_leases.pop(lease_id, None)

    def preview(self, camera_id):
        return self.preview_data


class ManagementTests(unittest.TestCase):
    def setUp(self):
        self.runtime_directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.runtime_directory.cleanup)
        self.environment = patch.dict(os.environ, {
            "CAMERA_USB_INDICES": "0,1",
            "CAMERA_RTSP_ALLOWLIST": "192.168.1.25:554",
            "CAMERA_RTSP_ENABLED": "1",
            "CAMERA_CREDENTIAL_KEY": Fernet.generate_key().decode(),
            "CAMERA_RUNTIME_DIR": self.runtime_directory.name,
            "DINOV2_RECOGNIZE_URL": "http://localhost:8000/api/recognition/recognize",
        }, clear=False)
        self.environment.start()
        self.addCleanup(self.environment.stop)

        self.policy = CameraPolicy(
            frozenset({0, 1}), frozenset({("192.168.1.25", 554)}), 2,
            rtsp_enabled=True,
        )
        self.secrets = CameraSecrets()
        self.runtime = FakeRuntime(self.policy, self.secrets)
        self.repository = FakeRepository()

        for patcher in (
            patch.object(management, "_runtime", None),
            patch.object(management, "get_repository", return_value=self.repository),
            patch.object(management, "get_runtime", return_value=self.runtime),
        ):
            patcher.start()
            self.addCleanup(patcher.stop)

        self.app = FastAPI()
        self.app.include_router(management.router)
        self.client = TestClient(self.app)
        self.addCleanup(self.client.close)

    def add_camera(self, kind, **values):
        config = CameraConfiguration.prepare(
            {"name": values.pop("name", kind), "kind": kind, **values},
            self.policy,
            self.secrets,
        )
        return self.repository.create(config)

    def test_list_public_rows_and_live_status_without_secrets(self):
        browser = self.add_camera("BROWSER", name="Browser")
        self.add_camera("USB", name="USB", usb_index=0)
        self.add_camera(
            "RTSP", name="Remote",
            rtsp_url="rtsp://user:SECRET@192.168.1.25/live?token=SECRET2",
        )
        self.repository.rows[browser["id"]]["source_ciphertext"] = "CIPHERTEXT"
        management._runtime = self.runtime
        self.runtime.status_value = {"status": "running", "session_id": "token"}

        response = self.client.get("/api/yolo/cameras")

        self.assertEqual(response.status_code, 200, response.text)
        data = response.json()
        self.assertEqual(len(data), 3)
        self.assertEqual(data[0]["id"], str(browser["id"]))
        self.assertEqual(data[0]["status"], "running")
        self.assertTrue(all(item["status"] == "running" for item in data))
        for secret in ("SECRET", "SECRET2", "CIPHERTEXT", "rtsp://"):
            self.assertNotIn(secret, response.text)
        for item in data:
            self.assertNotIn("source_ciphertext", item)
            self.assertNotIn("rtsp_url", item)

    def test_global_default_round_trip_and_conflict_while_any_session_active(self):
        first = self.add_camera("BROWSER", name="Browser")
        second = self.add_camera("USB", name="Server", usb_index=0)
        response = self.client.get("/api/yolo/cameras/default")
        self.assertEqual(response.status_code, 200)
        self.assertIsNone(response.json()["camera_id"])
        response = self.client.post(
            "/api/yolo/cameras/default", json={"camera_id": str(first["id"])},
        )
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json()["camera_id"], str(first["id"]))
        self.assertTrue(next(item for item in self.client.get("/api/yolo/cameras").json()
                             if item["id"] == str(first["id"]))["is_default"])

        management._runtime = self.runtime
        self.runtime.browser_leases["lease"] = str(first["id"])
        response = self.client.post(
            "/api/yolo/cameras/default", json={"camera_id": str(second["id"])},
        )
        self.assertEqual(response.status_code, 409)
        self.assertEqual(self.repository.default_camera_id, first["id"])

        self.runtime.browser_leases.clear()
        response = self.client.post(
            "/api/yolo/cameras/default", json={"camera_id": None},
        )
        self.assertEqual(response.status_code, 200)
        self.assertIsNone(response.json()["camera_id"])

    def test_mutations_fail_closed_when_another_process_owns_runtime_lock(self):
        row = self.add_camera("USB", name="Server", usb_index=0)
        with tempfile.TemporaryDirectory() as directory, patch.dict(
            os.environ, {"CAMERA_RUNTIME_DIR": directory}
        ), patch.object(management, "_runtime", None):
            lock_path = Path(directory) / "owner.lock"
            lock_path.touch()
            with lock_path.open("r") as owner:
                fcntl.flock(owner, fcntl.LOCK_EX | fcntl.LOCK_NB)
                self.assertTrue(management.managed_active())
                response = self.client.post(
                    "/api/yolo/cameras/default", json={"camera_id": str(row["id"])},
                )
                self.assertEqual(response.status_code, 409)
                response = self.client.patch(
                    f"/api/yolo/cameras/{row['id']}",
                    json={"revision": 1, "name": "Changed",
                          "kind": "USB", "usb_index": 0},
                )
                self.assertEqual(response.status_code, 409)
                fcntl.flock(owner, fcntl.LOCK_UN)
            self.assertFalse(management.managed_active())

    def test_browser_profile_websocket_reserves_and_releases_shared_runtime_lease(self):
        from importlib import import_module

        camera_routes = import_module("camera_control.router")
        self.addCleanup(lambda: sys.modules.pop("camera_control.router", None))
        profile = self.add_camera("BROWSER", name="Local")
        app = FastAPI()
        app.include_router(camera_routes.router)
        app.include_router(management.router)
        instance = MagicMock()
        instance.process_frame.return_value = {"width": 10, "height": 10,
                                               "detections": [],
                                               "recognition_events": []}
        released = threading.Event()
        release_browser = self.runtime.release_browser
        self.runtime.release_browser = lambda lease: (
            release_browser(lease), released.set(),
        )
        with patch.object(camera_routes, "BrowserCameraSession",
                          return_value=instance), patch.object(
            management, "get_repository", return_value=self.repository,
        ), patch.object(management, "get_runtime", return_value=self.runtime), \
                patch.object(management, "_runtime", self.runtime), TestClient(app) as client:
            with client.websocket_connect(
                f"/api/yolo/camera/ws?camera_id={profile['id']}"
            ) as websocket:
                websocket.send_bytes(b"jpeg")
                self.assertEqual(websocket.receive_json(), {
                    "width": 10, "height": 10, "detections": [],
                    "recognition_events": [],
                })
                self.assertEqual(list(self.runtime.browser_leases.values()),
                                 [str(profile["id"])])
            self.assertTrue(released.wait(2), "disconnect should release browser lease")
            self.assertEqual(self.runtime.browser_leases, {})
        instance.close.assert_called_once()

    def test_browser_websocket_drains_final_recognition_events_before_close(self):
        from importlib import import_module

        camera_routes = import_module("camera_control.router")
        self.addCleanup(lambda: sys.modules.pop("camera_control.router", None))
        profile = self.add_camera("BROWSER", name="Local")
        app = FastAPI()
        app.include_router(camera_routes.router)
        app.include_router(management.router)

        class FinalizingSession:
            def __init__(self, event_sink=None):
                self.event_sink = event_sink

            def process_frame(self, _):
                return {"width": 2, "height": 3, "detections": [],
                        "recognition_events": []}

            def close(self):
                self.event_sink({
                    "track_id": 7, "status": "matched", "sku": "SKU-FINAL",
                    "time": "2026-11-29T12:00:00Z",
                })

        with patch.object(camera_routes, "BrowserCameraSession", FinalizingSession), \
                patch.object(management, "get_repository", return_value=self.repository), \
                patch.object(management, "get_runtime", return_value=self.runtime), \
                patch.object(management, "_runtime", self.runtime), \
                patch.object(management.camera_manager, "status",
                             return_value={"status": "stopped"}), TestClient(app) as client:
            with client.websocket_connect(
                f"/api/yolo/camera/ws?camera_id={profile['id']}"
            ) as websocket:
                websocket.send_bytes(b"jpeg")
                self.assertEqual(websocket.receive_json()["width"], 2)
                websocket.send_text('{"type":"stop"}')
                final_event = websocket.receive_json()
                self.assertEqual(final_event["recognition_events"][0]["sku"], "SKU-FINAL")
                self.assertEqual(final_event["recognition_events"][0]["sequence"], 1)

    def test_create_validates_and_persists_with_201(self):
        response = self.client.post(
            "/api/yolo/cameras", json={"name": "Browser", "kind": "BROWSER"},
        )
        self.assertEqual(response.status_code, 201, response.text)
        self.assertEqual(response.json()["kind"], "BROWSER")
        self.assertNotIn("source_ciphertext", response.text)

        response = self.client.post("/api/yolo/cameras", json={
            "name": "Remote", "kind": "RTSP",
            "rtsp_url": "rtsp://user:SECRET@192.168.1.25/live?token=SECRET2",
        })
        self.assertEqual(response.status_code, 201, response.text)
        self.assertNotIn("SECRET", response.text)
        self.assertNotIn("source_ciphertext", response.text)
        stored = list(self.repository.configs.values())[-1]
        self.assertIsNotNone(stored.source_ciphertext)
        self.assertNotIn("SECRET", stored.source_ciphertext)

    def test_rtsp_credentials_are_encrypted_and_not_returned(self):
        response = self.client.post("/api/yolo/cameras", json={
            "name": "Remote", "kind": "RTSP",
            "rtsp_url": "rtsp://192.168.1.25/live",
            "rtsp_username": "user",
            "rtsp_password": "SECRET",
        })
        self.assertEqual(response.status_code, 201, response.text)
        self.assertNotIn("SECRET", response.text)
        self.assertNotIn("rtsp_username", response.text)
        stored = list(self.repository.configs.values())[-1]
        source = stored.capture_source(self.policy, self.secrets)
        self.assertEqual(source, "rtsp://user:SECRET@192.168.1.25/live")
        self.assertNotIn("SECRET", stored.source_ciphertext)

    def test_patch_empty_password_preserves_existing_credentials(self):
        row = self.add_camera(
            "RTSP", name="Remote",
            rtsp_url="rtsp://user:SECRET@192.168.1.25/live",
        )
        response = self.client.patch(
            f"/api/yolo/cameras/{row['id']}",
            json={"revision": 1, "name": "Remote 2", "kind": "RTSP",
                  "rtsp_url": "rtsp://192.168.1.25/new", "rtsp_username": ""},
        )
        self.assertEqual(response.status_code, 200, response.text)
        stored = self.repository.configs[row["id"]]
        self.assertEqual(
            stored.capture_source(self.policy, self.secrets),
            "rtsp://user:SECRET@192.168.1.25/new",
        )

    def test_patch_clear_credentials_removes_them(self):
        row = self.add_camera(
            "RTSP", name="Remote",
            rtsp_url="rtsp://user:SECRET@192.168.1.25/live",
        )
        response = self.client.patch(
            f"/api/yolo/cameras/{row['id']}",
            json={"revision": 1, "name": "Remote 2", "kind": "RTSP",
                  "rtsp_url": "rtsp://192.168.1.25/new",
                  "rtsp_clear_credentials": True},
        )
        self.assertEqual(response.status_code, 200, response.text)
        stored = self.repository.configs[row["id"]]
        self.assertEqual(
            stored.capture_source(self.policy, self.secrets),
            "rtsp://192.168.1.25/new",
        )

    def test_invalid_bodies_and_sources_are_fixed_and_redacted(self):
        invalid = [
            {"name": "x", "kind": "FILE"},
            {"name": "x", "kind": "USB", "usb_index": 9},
            {"name": "x", "kind": "BROWSER", "unexpected": "SECRET"},
        ]
        for payload in invalid:
            with self.subTest(payload=payload):
                response = self.client.post("/api/yolo/cameras", json=payload)
                self.assertEqual(response.status_code, 422, response.text)
                self.assertEqual(response.json()["detail"],
                                 management.INVALID_CONFIGURATION)
                self.assertNotIn("SECRET", response.text)

        response = self.client.post("/api/yolo/cameras", json=["SECRET"])
        self.assertEqual(response.status_code, 422)
        self.assertNotIn("SECRET", response.text)

        response = self.client.post("/api/yolo/cameras")
        self.assertEqual(response.status_code, 422)
        self.assertEqual(response.json()["detail"],
                         management.INVALID_CONFIGURATION)

    def test_rtsp_validation_failures_have_fixed_specific_details(self):
        scenarios = [
            ({"CAMERA_RTSP_ENABLED": "0"},
             "rtsp://192.168.1.25/live", 409, management.RTSP_DISABLED),
            ({"CAMERA_CREDENTIAL_KEY": ""},
             "rtsp://192.168.1.25/live", 503, management.RTSP_KEY_MISSING),
            ({}, "rtsp://192.168.1.25:99999/live", 422, management.RTSP_URL_INVALID),
            ({}, "rtsp://192.168.1.25:1935/live", 422,
             management.RTSP_PORT_NOT_ALLOWLISTED),
            ({}, "rtsp://camera.example/live", 422, management.RTSP_URL_INVALID),
            ({}, "rtsp://192.168.1.26/live", 422, management.RTSP_IP_NOT_ALLOWLISTED),
            ({"CAMERA_RTSP_ALLOWLIST": "hostname.example:554"},
             "rtsp://192.168.1.25/live", 503, management.INVALID_CAMERA_POLICY),
        ]
        for environment, source, status, detail in scenarios:
            with self.subTest(environment=environment, source=source), patch.dict(
                os.environ, environment
            ):
                response = self.client.post("/api/yolo/cameras", json={
                    "name": "Remote", "kind": "RTSP",
                    "rtsp_url": source + "?token=SECRET",
                })
                self.assertEqual(response.status_code, status, response.text)
                self.assertEqual(response.json()["detail"], detail)
                self.assertNotIn("SECRET", response.text)

        with patch.dict(os.environ, {"CAMERA_RTSP_ENABLED": "0"}):
            response = self.client.post("/api/yolo/cameras", json={
                "name": "Remote", "kind": "RTSP", "rtsp_url": "not-a-url",
            })
        self.assertEqual(response.status_code, 409)
        self.assertEqual(response.json()["detail"], management.RTSP_DISABLED)

    def test_local_mediamtx_profile_is_accepted_with_literal_ip_allowlist(self):
        with patch.dict(os.environ, {
            "CAMERA_RTSP_ALLOWLIST": "172.30.253.2:8554",
        }):
            response = self.client.post("/api/yolo/cameras", json={
                "name": "Demo RTSP Camera", "kind": "RTSP",
                "rtsp_url": "rtsp://172.30.253.2:8554/demo",
            })
        self.assertEqual(response.status_code, 201, response.text)
        profile = self.repository.configs[UUID(response.json()["id"])]
        self.assertEqual(profile.rtsp_host, "172.30.253.2")
        self.assertEqual(profile.rtsp_port, 8554)

    def test_patch_revision_active_and_rtsp_resupply(self):
        row = self.add_camera("USB", name="USB", usb_index=0)
        identity = row["id"]

        response = self.client.patch(
            f"/api/yolo/cameras/{identity}",
            json={"revision": 1, "name": "Renamed", "kind": "USB", "usb_index": 0},
        )
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json()["revision"], 2)
        self.assertEqual(response.json()["name"], "Renamed")

        response = self.client.patch(
            f"/api/yolo/cameras/{identity}",
            json={"revision": 1, "name": "Stale", "kind": "USB", "usb_index": 0},
        )
        self.assertEqual(response.status_code, 409)
        self.assertEqual(response.json()["detail"], management.REVISION_CONFLICT)

        management._runtime = self.runtime
        self.runtime.sessions["active"] = object()
        self.runtime.status_value = {"status": "running"}
        response = self.client.patch(
            f"/api/yolo/cameras/{identity}",
            json={"revision": 2, "name": "Active", "kind": "USB", "usb_index": 0},
        )
        self.assertEqual(response.status_code, 409)
        self.assertEqual(response.json()["detail"], management.ACTIVE_CONFLICT)
        self.runtime.status_value = {"status": "stopped"}

        response = self.client.patch(
            "/api/yolo/cameras/not-a-uuid",
            json={"revision": 1, "name": "x", "kind": "BROWSER"},
        )
        self.assertEqual(response.status_code, 404)
        self.assertEqual(response.json()["detail"], management.NOT_FOUND)

        response = self.client.patch(
            f"/api/yolo/cameras/{identity}",
            json={"name": "x", "kind": "USB", "usb_index": 0},
        )
        self.assertEqual(response.status_code, 422)
        self.assertEqual(response.json()["detail"], management.INVALID_REVISION)

        remote = self.add_camera(
            "RTSP", name="Remote",
            rtsp_url="rtsp://user:SECRET@192.168.1.25/live?token=SECRET2",
        )
        response = self.client.patch(
            f"/api/yolo/cameras/{remote['id']}",
            json={"revision": 1, "name": "Remote 2", "kind": "RTSP"},
        )
        self.assertEqual(response.status_code, 422)
        self.assertNotIn("SECRET", response.text)

        response = self.client.patch(
            f"/api/yolo/cameras/{remote['id']}",
            json={"revision": 1, "name": "Remote 2", "kind": "RTSP",
                  "rtsp_url": "rtsp://192.168.1.25/new"},
        )
        self.assertEqual(response.status_code, 200, response.text)
        self.assertNotIn("SECRET", response.text)
        self.assertNotIn("rtsp://", response.text)

    def test_delete_conflict_active_and_revision_validation(self):
        row = self.add_camera("USB", name="USB", usb_index=0)
        identity = row["id"]

        response = self.client.delete(f"/api/yolo/cameras/{identity}?revision=1")
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json(), {"status": "deleted", "id": str(identity)})

        response = self.client.delete(f"/api/yolo/cameras/{identity}?revision=1")
        self.assertEqual(response.status_code, 409)
        self.assertEqual(response.json()["detail"], management.REVISION_CONFLICT)

        active = self.add_camera("USB", name="Active", usb_index=0)
        management._runtime = self.runtime
        self.runtime.sessions["active"] = object()
        self.runtime.status_value = {"status": "running"}
        response = self.client.delete(
            f"/api/yolo/cameras/{active['id']}?revision=1",
        )
        self.assertEqual(response.status_code, 409)
        self.assertEqual(response.json()["detail"], management.ACTIVE_CONFLICT)
        self.runtime.status_value = {"status": "stopped"}

        response = self.client.delete(f"/api/yolo/cameras/{active['id']}")
        self.assertEqual(response.status_code, 422)
        self.assertEqual(response.json()["detail"], management.INVALID_REVISION)

    def test_storage_unavailability_maps_to_fixed_503(self):
        row = self.add_camera("USB", name="USB", usb_index=0)
        self.repository.failure = CameraStorageError("SECRET")

        requests = [
            ("get", "/api/yolo/cameras"),
            ("post", "/api/yolo/cameras",
             {"name": "x", "kind": "BROWSER"}),
            ("patch", f"/api/yolo/cameras/{row['id']}",
             {"revision": 1, "name": "x", "kind": "USB", "usb_index": 0}),
            ("delete", f"/api/yolo/cameras/{row['id']}?revision=1"),
            ("post", f"/api/yolo/cameras/{row['id']}/start"),
            ("get", f"/api/yolo/cameras/{row['id']}/status"),
        ]
        for method, path, *body in requests:
            with self.subTest(method=method, path=path):
                if body:
                    response = getattr(self.client, method)(path, json=body[0])
                else:
                    response = getattr(self.client, method)(path)
                self.assertEqual(response.status_code, 503, response.text)
                self.assertEqual(response.json()["detail"],
                                 management.STORAGE_UNAVAILABLE)
                self.assertNotIn("SECRET", response.text)
                self.assertNotIn("psycopg", response.text.lower())

    def test_browser_start_awaits_client_without_runtime_reservation(self):
        row = self.add_camera("BROWSER", name="Browser")
        with patch.object(management, "get_runtime",
                          side_effect=AssertionError("runtime constructed")):
            response = self.client.post(
                f"/api/yolo/cameras/{row['id']}/start",
            )
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json(),
                         {"status": "awaiting_browser", "page": "/camera"})
        self.assertEqual(self.runtime.started, [])

    def test_usb_start_stop_status_and_test(self):
        row = self.add_camera("USB", name="USB", usb_index=0)
        identity = row["id"]
        management._runtime = self.runtime

        with patch.object(management.camera_manager, "status",
                          return_value={"status": "stopped"}):
            response = self.client.post(f"/api/yolo/cameras/{identity}/start")
            self.assertEqual(response.status_code, 200, response.text)
            self.assertEqual(response.json()["status"], "starting")
            self.assertEqual(len(self.runtime.started), 1)
            self.assertEqual(self.runtime.started[0][0], str(identity))

            self.runtime.status_value = {"status": "running"}
            response = self.client.get(f"/api/yolo/cameras/{identity}/status")
            self.assertEqual(response.json(), {"status": "running"})

            response = self.client.post(f"/api/yolo/cameras/{identity}/test")
            self.assertEqual(response.status_code, 200, response.text)
            self.assertEqual(response.json(), {"status": "ok"})
            self.assertEqual(len(self.runtime.tested), 1)

            response = self.client.post(f"/api/yolo/cameras/{identity}/stop")
            self.assertEqual(response.json(), {"status": "stopped"})
            self.assertEqual(self.runtime.stopped, [str(identity)])

    def test_start_while_active_returns_409(self):
        row = self.add_camera("USB", name="USB", usb_index=0)
        management._runtime = self.runtime
        self.runtime.sessions[str(row["id"])] = object()
        with patch.object(management.camera_manager, "status",
                          return_value={"status": "stopped"}), patch.object(
                self.runtime, "start",
                side_effect=CameraRuntimeError("busy")):
            response = self.client.post(
                f"/api/yolo/cameras/{row['id']}/start",
            )
        self.assertEqual(response.status_code, 409)
        self.assertEqual(response.json()["detail"],
                         management.START_UNAVAILABLE)

    def test_managed_start_and_test_refuse_legacy_worker(self):
        row = self.add_camera("USB", name="USB", usb_index=0)
        management._runtime = self.runtime
        with patch.object(management.camera_manager, "status",
                          return_value={"status": "running"}):
            for action in ("start", "test"):
                response = self.client.post(
                    f"/api/yolo/cameras/{row['id']}/{action}",
                )
                self.assertEqual(response.status_code, 409, response.text)
                self.assertEqual(response.json()["detail"],
                                 management.LEGACY_RUNNING)
        self.assertEqual(self.runtime.started, [])
        self.assertEqual(self.runtime.tested, [])

    def test_rtsp_start_and_test_use_shared_runtime(self):
        row = self.add_camera(
            "RTSP", name="Remote",
            rtsp_url="rtsp://user:SECRET@192.168.1.25/live?token=SECRET2",
        )
        management._runtime = self.runtime
        with patch.object(management.camera_manager, "status",
                          return_value={"status": "stopped"}):
            for action in ("start", "test"):
                response = self.client.post(
                    f"/api/yolo/cameras/{row['id']}/{action}",
                )
                self.assertEqual(response.status_code, 200, response.text)
                self.assertEqual(response.json()["status"],
                                 "starting" if action == "start" else "ok")
                self.assertNotIn("SECRET", response.text)
                self.assertNotIn("rtsp://", response.text)
        self.assertEqual(len(self.runtime.started), 1)
        self.assertEqual(len(self.runtime.tested), 1)

    def test_rtsp_is_off_by_default_and_routes_fail_closed(self):
        row = self.add_camera(
            "RTSP", name="Remote", rtsp_url="rtsp://192.168.1.25/live",
        )
        management._runtime = None
        with patch.dict(os.environ, {"CAMERA_RTSP_ENABLED": "0"}), patch.object(
            management, "get_runtime",
            side_effect=AssertionError("disabled RTSP constructed runtime"),
        ):
            for action in ("start", "test"):
                response = self.client.post(f"/api/yolo/cameras/{row['id']}/{action}")
                self.assertEqual(response.status_code, 409)
                self.assertEqual(response.json()["detail"], management.RTSP_BLOCKED)
                self.assertNotIn("rtsp://", response.text)

    def test_saved_rtsp_profile_reports_missing_key_on_test(self):
        row = self.add_camera(
            "RTSP", name="Remote", rtsp_url="rtsp://192.168.1.25/live",
        )
        management._runtime = self.runtime
        with patch.dict(os.environ, {"CAMERA_CREDENTIAL_KEY": ""}):
            with patch.object(
                self.runtime, "test",
                side_effect=lambda camera_id, config: config.capture_source(
                    self.policy, self.secrets,
                ),
            ):
                response = self.client.post(
                    f"/api/yolo/cameras/{row['id']}/test",
                )
        self.assertEqual(response.status_code, 503)
        self.assertEqual(response.json()["detail"], management.RTSP_KEY_MISSING)

    def test_preview_404_vs_jpeg_with_no_store(self):
        row = self.add_camera("USB", name="USB", usb_index=0)
        identity = row["id"]
        management._runtime = self.runtime

        response = self.client.get(f"/api/yolo/cameras/{identity}/preview")
        self.assertEqual(response.status_code, 404)
        self.assertEqual(response.json()["detail"], management.NO_PREVIEW)

        self.runtime.preview_data = b"\xff\xd8jpeg"
        response = self.client.get(f"/api/yolo/cameras/{identity}/preview")
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.content, b"\xff\xd8jpeg")
        self.assertEqual(response.headers["content-type"], "image/jpeg")
        self.assertEqual(response.headers["cache-control"], "no-store")

        browser = self.add_camera("BROWSER", name="Browser")
        response = self.client.get(f"/api/yolo/cameras/{browser['id']}/preview")
        self.assertEqual(response.status_code, 404)

        response = self.client.get(f"/api/yolo/cameras/{uuid4()}/preview")
        self.assertEqual(response.status_code, 404)

    def test_runtime_errors_are_sanitized(self):
        row = self.add_camera("USB", name="USB", usb_index=0)
        identity = row["id"]
        management._runtime = self.runtime

        with patch.object(management.camera_manager, "status",
                          return_value={"status": "stopped"}):
            with patch.object(self.runtime, "start",
                              side_effect=CameraRuntimeError("SECRET")):
                response = self.client.post(
                    f"/api/yolo/cameras/{identity}/start",
                )
                self.assertEqual(response.status_code, 409)
                self.assertEqual(response.json()["detail"],
                                 management.START_UNAVAILABLE)
                self.assertNotIn("SECRET", response.text)

            with patch.object(self.runtime, "start",
                              side_effect=CameraConfigurationError("SECRET")):
                response = self.client.post(
                    f"/api/yolo/cameras/{identity}/start",
                )
                self.assertEqual(response.status_code, 409)
                self.assertEqual(response.json()["detail"],
                                 management.SOURCE_NOT_ALLOWED)
                self.assertNotIn("SECRET", response.text)

        with patch.object(self.runtime, "status",
                          side_effect=CameraRuntimeError("SECRET")):
            response = self.client.get(f"/api/yolo/cameras/{identity}/status")
            self.assertEqual(response.status_code, 503)
            self.assertEqual(response.json()["detail"],
                             management.RUNTIME_UNAVAILABLE)
            self.assertNotIn("SECRET", response.text)

        with patch.object(management, "get_runtime",
                          side_effect=CameraRuntimeError("SECRET")):
            response = self.client.post(f"/api/yolo/cameras/{identity}/start")
            self.assertEqual(response.status_code, 503)
            self.assertEqual(response.json()["detail"],
                             management.RUNTIME_UNAVAILABLE)
            self.assertNotIn("SECRET", response.text)

    def test_legacy_manager_refuses_managed_session(self):
        manager = CameraManager()
        with patch("camera_control.manager._managed_runtime_active",
                   return_value=True), patch(
            "camera_control.manager.subprocess.Popen") as popen, patch.object(
            manager, "_find_process", return_value=None):
            with self.assertRaises(CameraCapacityConflict):
                manager.start()
            popen.assert_not_called()

        with patch("camera_control.manager._managed_runtime_active",
                   return_value=False), patch.object(
            manager, "_find_process", return_value=MagicMock(pid=123)):
            self.assertEqual(manager.start()["status"], "running")

    def test_legacy_route_maps_capacity_conflict_to_409(self):
        from types import ModuleType

        stub = ModuleType("camera_control.browser_camera")
        stub.BrowserCameraSession = MagicMock()
        with patch.dict(sys.modules, {"camera_control.browser_camera": stub}):
            from camera_control import router as camera_routes

            app = FastAPI()
            app.include_router(camera_routes.router)
            with patch.object(camera_routes.camera_manager, "start",
                              side_effect=CameraCapacityConflict("SECRET")), \
                 TestClient(app) as client:
                response = client.post("/api/yolo/camera/start")
        self.assertEqual(response.status_code, 409)
        self.assertEqual(response.json()["detail"],
                         "Управлявана камера е активна. Спрете я преди "
                         "стартиране на сървърната камера.")
        self.assertNotIn("SECRET", response.text)

    def test_management_routes_stay_out_of_existing_openapi_contract(self):
        self.assertEqual(self.app.openapi()["paths"], {})

    def test_management_page_and_javascript_are_served(self):
        response = self.client.get("/camera-management")
        self.assertEqual(response.status_code, 200, response.text)
        self.assertIn("Управление на камери", response.text)
        self.assertIn('<option value="BROWSER">Камера на устройството</option>',
                      response.text)
        self.assertIn('<option value="USB">USB камера</option>', response.text)
        self.assertIn('<option value="RTSP">IP камера (RTSP)</option>',
                      response.text)
        self.assertNotIn('id="browserDefault"', response.text)
        self.assertNotIn("SSRF риск", response.text)
        self.assertNotIn("изходящия мрежов трафик", response.text)

        response = self.client.get("/camera-management.js")
        self.assertEqual(response.status_code, 200, response.text)
        self.assertIn("application/javascript", response.headers["content-type"])
        self.assertIn("textContent", response.text)
        self.assertNotIn("innerHTML", response.text)
        self.assertIn("data.detail", response.text)
        self.assertIn("DEVICE_CAMERA", response.text)
        self.assertIn('JSON.stringify({camera_id: camera === DEVICE_CAMERA ? null : camera.id})', response.text)


class IngressTests(unittest.TestCase):
    def setUp(self):
        rules = yaml.safe_load(
            (ROOT / "cloudflared/config.yml").read_text(),
        )["ingress"]
        self.stock = next(
            rule for rule in rules
            if rule.get("hostname") == HOST and "api/yolo/" in rule.get("path", "")
        )
        self.legacy = next(
            rule for rule in rules
            if rule.get("hostname") == LEGACY_HOST and "api/yolo/" in rule.get("path", "")
        )

    def test_management_paths_are_added_only_to_stockvision(self):
        camera_id = str(uuid4())
        added = [
            "/camera-management",
            "/camera-management.js",
            "/api/yolo/cameras",
            f"/api/yolo/cameras/{camera_id}",
            f"/api/yolo/cameras/{camera_id}/start",
            f"/api/yolo/cameras/{camera_id}/stop",
            f"/api/yolo/cameras/{camera_id}/test",
            f"/api/yolo/cameras/{camera_id}/status",
            f"/api/yolo/cameras/{camera_id}/preview",
            f"/api/yolo/cameras/{camera_id}/results",
            "/api/yolo/cameras/default",
        ]
        for path in added:
            with self.subTest(path=path):
                self.assertIsNotNone(re.search(self.stock["path"], path))
                self.assertIsNone(re.search(self.legacy["path"], path))

        for path in (
            "/camera-management/extra",
            "/camera-management.js/extra",
            f"/api/yolo/cameras/{camera_id}/extra",
            f"/api/yolo/cameras/{camera_id}/start/extra",
        ):
            with self.subTest(path=path):
                self.assertIsNone(re.search(self.stock["path"], path))

        for path in (
            "/camera", "/camera.js", "/enroll", "/footer.css",
            "/api/yolo/camera/start", "/api/yolo/camera/status",
            "/api/yolo/health", "/yolo/docs", "/stockvision.svg",
        ):
            with self.subTest(path=path):
                self.assertIsNotNone(re.search(self.stock["path"], path))


if __name__ == "__main__":
    unittest.main()
