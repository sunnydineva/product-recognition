"""Offline runtime tests: process, resolver, capture and model boundaries mocked."""

import ast
import json
import io
import os
from pathlib import Path
import signal
import subprocess
import sys
import tempfile
import threading
import unittest
from unittest.mock import MagicMock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "yolo-service"))

from camera_control.capture import open_capture, pinned_rtsp_source, probe
from camera_control.configuration import CameraConfiguration, CameraConfigurationError, CameraPolicy
from camera_control.runtime import CameraRuntime, CameraRuntimeError
from camera_control.results import ResultStore
from camera_control.session_worker import BoundedExecutor, run
from camera_control.worker_boot import guard_parent
from camera_control import probe_worker


class FakeProcess:
    def __init__(self):
        self.returncode = None
        self.terminated = False
        self.killed = False
        self.timeout = False
        self.wait_timeouts = []

    def poll(self):
        return self.returncode

    def terminate(self):
        self.terminated = True

    def kill(self):
        self.killed = True
        self.returncode = -9

    def wait(self, timeout):
        self.wait_timeouts.append(timeout)
        if self.timeout and not self.killed:
            raise subprocess.TimeoutExpired("sanitized", timeout)
        self.returncode = self.returncode or 0
        return self.returncode


class RuntimeTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.processes = []
        self.invocations = []
        self.policy = CameraPolicy(frozenset({0, 1}), frozenset(), 2)
        self.runtime = CameraRuntime(self.temp.name, self.policy, process_factory=self.spawn)
        self.addCleanup(self.runtime.close)
        self.config = CameraConfiguration("USB", "USB", usb_index=0)

    def spawn(self, argv, **kwargs):
        process = FakeProcess()
        self.processes.append(process)
        self.invocations.append((argv, kwargs, json.load(kwargs["stdin"])))
        return process

    def test_os_owner_lock_and_no_stale_pid_adoption(self):
        (Path(self.temp.name) / "camera.pid").write_text("1")
        with self.assertRaises(CameraRuntimeError):
            CameraRuntime(self.temp.name, self.policy)
        self.assertEqual(self.runtime.status("unknown"), {"status": "stopped"})
        self.assertEqual(self.processes, [])

    def test_private_preview_session_isolation_and_no_source_in_argv(self):
        first = self.runtime.start("a", self.config)
        self.runtime.start("b", CameraConfiguration("Second", "USB", usb_index=1))
        a, b = self.runtime.sessions["a"], self.runtime.sessions["b"]
        self.assertNotEqual(a.directory, b.directory)
        self.assertEqual(a.directory.stat().st_mode & 0o777, 0o700)
        (a.directory / "preview.jpg").write_bytes(b"one")
        (b.directory / "preview.jpg").write_bytes(b"two")
        self.assertEqual(self.runtime.preview("a"), b"one")
        self.assertEqual(self.runtime.preview("b"), b"two")
        argv, options, payload = self.invocations[0]
        self.assertEqual(argv[-1], "camera_control.session_worker")
        self.assertNotIn("source", repr(argv))
        self.assertEqual(options["stderr"], subprocess.DEVNULL)
        self.assertEqual(options["stdout"], subprocess.DEVNULL)
        self.assertEqual(payload["source"], 0)
        self.assertEqual(payload["parent_pid"], os.getpid())
        self.assertEqual(first["session_id"], a.token)

    def test_duplicate_start_test_and_capacity(self):
        self.runtime.start("a", self.config)
        for operation in (self.runtime.start, self.runtime.test):
            with self.assertRaises(CameraRuntimeError):
                operation("a", self.config)
            with self.assertRaises(CameraRuntimeError):
                operation("alias", self.config)
        self.runtime.policy = CameraPolicy(frozenset({0, 1}), frozenset(), 1)
        with self.assertRaisesRegex(CameraRuntimeError, "capacity"):
            self.runtime.start("b", CameraConfiguration("Second", "USB", usb_index=1))
        self.assertEqual(len(self.processes), 1)

    def test_browser_lease_uses_server_capacity_and_releases(self):
        self.runtime.policy = CameraPolicy(frozenset({0, 1}), frozenset(), 1)
        self.runtime.acquire_browser("browser-profile", "lease-a")
        self.assertEqual(
            self.runtime.status("browser-profile"),
            {"status": "running", "source": "browser"},
        )
        with self.assertRaisesRegex(CameraRuntimeError, "capacity"):
            self.runtime.start("server", self.config)
        with self.assertRaisesRegex(CameraRuntimeError, "busy"):
            self.runtime.acquire_browser("browser-profile", "lease-b")
        self.runtime.release_browser("lease-a")
        self.assertEqual(self.runtime.status("browser-profile"), {"status": "stopped"})
        self.runtime.start("server", self.config)

    def test_browser_lease_release_is_idempotent(self):
        self.runtime.acquire_browser("profile", "lease")
        self.runtime.release_browser("lease")
        self.runtime.release_browser("lease")
        self.assertEqual(self.runtime.browser_leases, {})

    def test_concurrent_start_and_test_only_one_reserves(self):
        entered, release = threading.Event(), threading.Event()
        original = self.spawn
        results = []

        def blocked_spawn(*args, **kwargs):
            entered.set()
            self.assertTrue(release.wait(2))
            return original(*args, **kwargs)

        self.runtime.process_factory = blocked_spawn
        thread = threading.Thread(target=lambda: results.append(
            self.runtime.start("a", self.config)))
        thread.start()
        self.assertTrue(entered.wait(2))
        release.set()
        with self.assertRaises(CameraRuntimeError):
            self.runtime.test("b", self.config)
        thread.join(2)
        self.assertFalse(thread.is_alive())
        self.assertEqual(len(results), 1)
        self.assertEqual(len(self.processes), 1)

    def test_cancelled_reservation_never_spawns(self):
        session, source = self.runtime._reserve("a", self.config, "start")
        self.runtime.stop("a")
        with self.assertRaises(CameraRuntimeError):
            self.runtime._spawn(session, source)
        self.assertEqual(self.processes, [])

    def test_probe_success_and_timeout_reap_release(self):
        self.assertEqual(self.runtime.test("a", self.config), {"status": "ok"})
        self.assertEqual(self.processes[-1].wait_timeouts, [20])
        self.assertEqual(self.runtime.sessions, {})
        self.assertEqual(self.invocations[0][0][-1], "camera_control.probe_worker")
        original = self.spawn

        def timeout_spawn(*args, **kwargs):
            process = original(*args, **kwargs)
            process.timeout = True
            return process

        self.runtime.process_factory = timeout_spawn
        self.assertEqual(self.runtime.test("a", self.config), {"status": "timeout"})
        self.assertTrue(self.processes[-1].killed)
        self.assertEqual(self.runtime.sessions, {})
        self.assertEqual(list(Path(self.temp.name).glob("session-*")), [])

    def test_stop_finalization_and_force_are_distinct(self):
        self.runtime.start("a", self.config)
        directory = self.runtime.sessions["a"].directory
        (directory / "finalized").touch()
        self.assertEqual(self.runtime.stop("a"),
                         {"status": "stopped", "finalized": True, "forced": False})
        self.runtime.start("a", self.config)
        self.processes[-1].timeout = True
        self.assertEqual(self.runtime.stop("a", grace=0),
                         {"status": "failed", "finalized": False, "forced": True})
        self.assertIsNone(self.runtime.preview("a"))

    def test_stopped_session_keeps_final_bounded_results_for_drain(self):
        self.runtime.start("a", self.config)
        session = self.runtime.sessions["a"]
        store = ResultStore(session.directory)
        store.publish_event({"track_id": 3, "status": "matched", "sku": "SKU"})
        (session.directory / "finalized").touch()
        result = self.runtime.stop("a")
        self.assertEqual(result["status"], "stopped")
        final = self.runtime.results("a", after=0)
        self.assertEqual(final["sequence"], 1)
        self.assertEqual(final["recognition_events"][0]["sku"], "SKU")
        self.assertFalse(final["gap"])

    def test_unreaped_worker_retains_reservation(self):
        self.runtime.start("a", self.config)
        process = self.processes[-1]
        with patch.object(process, "wait", side_effect=subprocess.TimeoutExpired("x", 1)):
            with self.assertRaisesRegex(CameraRuntimeError, "reaped"):
                self.runtime.stop("a", grace=0)
        self.assertIn("a", self.runtime.sessions)

    def test_spawn_errors_do_not_echo_source_and_release(self):
        self.runtime.process_factory = MagicMock(side_effect=OSError("SECRET"))
        with self.assertRaises(CameraRuntimeError) as error:
            self.runtime.start("a", self.config)
        self.assertNotIn("SECRET", str(error.exception))
        self.assertFalse(self.runtime.sessions)

    def test_rtsp_secrets_only_on_private_input_not_argv_status_or_environment(self):
        self.runtime.policy = CameraPolicy(
            frozenset(), frozenset({("192.168.1.25", 554)}), rtsp_enabled=True)
        self.runtime.secrets = MagicMock()
        self.runtime.secrets.decrypt.return_value = "rtsp://user:SECRET@192.168.1.25/live"
        config = CameraConfiguration("Remote", "RTSP", rtsp_host="192.168.1.25",
                                     rtsp_port=554, source_ciphertext="encrypted")
        self.runtime.start("remote", config)
        argv, options, payload = self.invocations[-1]
        self.assertEqual(argv[-1], "camera_control.session_worker")
        self.assertIn("SECRET", payload["source"])
        self.assertNotIn("SECRET", repr(argv))
        self.assertNotIn("env", options)
        self.assertNotIn("SECRET", repr(self.runtime.status("remote")))
        self.assertNotIn("SECRET", repr(self.runtime.sessions["remote"]))


class CaptureTests(unittest.TestCase):
    def setUp(self):
        self.policy = CameraPolicy(
            frozenset({0}), frozenset({("192.168.1.25", 554)}), rtsp_enabled=True)

    @staticmethod
    def resolver(*addresses):
        return MagicMock(return_value=[(2, 1, 6, "", (address, 554)) for address in addresses])

    def test_literal_ip_validation_and_credentials_preserved_only_in_source(self):
        url = "rtsp://user:SECRET@192.168.1.25/path?token=value"
        self.assertEqual(
            pinned_rtsp_source(url, self.policy),
            "rtsp://user:SECRET@192.168.1.25:554/path?token=value")
        for address in ("127.0.0.1", "::1", "169.254.169.254", "0.0.0.0",
                        "224.0.0.1", "100.100.100.200", "::ffff:127.0.0.1",
                        "168.63.129.16", "fd00:ec2::254", "0.1.2.3",
                        "255.255.255.255"):
            with self.subTest(address=address), self.assertRaises(CameraConfigurationError):
                bracketed = f"[{address}]" if ":" in address else address
                pinned_rtsp_source(f"rtsp://{bracketed}:554/live", self.policy)
        ipv6_policy = CameraPolicy(
            frozenset(), frozenset({("2606:4700:4700::1111", 8554)}), rtsp_enabled=True)
        self.assertEqual(
            pinned_rtsp_source("rtsp://[2606:4700:4700::1111]:8554/live", ipv6_policy),
            "rtsp://[2606:4700:4700::1111]:8554/live")
        resolver = self.resolver("192.168.1.25")
        with self.assertRaisesRegex(CameraConfigurationError, "Invalid RTSP URL or port"):
            pinned_rtsp_source("rtsp://camera.example/live", self.policy, resolver)
        resolver.assert_not_called()

    def test_literal_ipv6_allowlist_and_default_port(self):
        policy = CameraPolicy(
            frozenset(), frozenset({("2606:4700:4700::1111", 554)}),
            rtsp_enabled=True,
        )
        self.assertEqual(
            pinned_rtsp_source("rtsp://[2606:4700:4700::1111]/live", policy),
            "rtsp://[2606:4700:4700::1111]:554/live")
        with self.assertRaisesRegex(CameraConfigurationError, "No RTSP IP allowlist"):
            pinned_rtsp_source(
                "rtsp://[2606:4700:4700::1111]:1935/live", policy)

    def test_allowlist_before_capture_and_rtsp_timeouts(self):
        cv2 = MagicMock()
        cv2.CAP_FFMPEG = 1900
        cv2.CAP_PROP_OPEN_TIMEOUT_MSEC = 53
        cv2.CAP_PROP_READ_TIMEOUT_MSEC = 54
        cv2.VideoCapture.return_value.isOpened.return_value = True
        with self.assertRaises(CameraConfigurationError):
            open_capture("rtsp://192.168.1.26/live", self.policy, cv2)
        cv2.VideoCapture.assert_not_called()
        capture = open_capture("rtsp://user:SECRET@192.168.1.25/live", self.policy, cv2)
        self.assertIs(capture, cv2.VideoCapture.return_value)
        cv2.VideoCapture.assert_called_once_with(
            "rtsp://user:SECRET@192.168.1.25:554/live", 1900, [53, 5000, 54, 5000])

    def test_open_retry_limit_releases_failed_captures_and_redacts(self):
        cv2 = MagicMock()
        cv2.CAP_FFMPEG = 1900
        cv2.CAP_PROP_OPEN_TIMEOUT_MSEC = 53
        cv2.CAP_PROP_READ_TIMEOUT_MSEC = 54
        captures = [MagicMock() for _ in range(3)]
        for capture in captures:
            capture.isOpened.return_value = False
        cv2.VideoCapture.side_effect = captures
        with self.assertRaisesRegex(CameraConfigurationError, "^Camera could not be opened$"):
            open_capture("rtsp://user:SECRET@192.168.1.25/live", self.policy, cv2)
        self.assertEqual(cv2.VideoCapture.call_count, 3)
        self.assertTrue(all(capture.release.call_count == 1 for capture in captures))

    def test_read_retry_limit_and_probe_release(self):
        cv2 = MagicMock()
        capture = cv2.VideoCapture.return_value
        capture.isOpened.return_value = True
        capture.read.return_value = (False, None)
        with self.assertRaisesRegex(CameraConfigurationError, "^Camera returned no frame$"):
            probe("rtsp://192.168.1.25/live", self.policy, cv2)
        self.assertEqual(capture.read.call_count, 3)
        capture.release.assert_called_once()

    def test_probe_release_on_read_failure_and_no_model_imports(self):
        cv2 = MagicMock()
        capture = cv2.VideoCapture.return_value
        capture.isOpened.return_value = True
        capture.read.return_value = (False, None)
        with self.assertRaises(CameraConfigurationError):
            probe(0, self.policy, cv2)
        capture.release.assert_called_once()
        for filename in ("capture.py", "probe_worker.py", "worker_boot.py"):
            path = Path(__file__).resolve().parents[1] / "yolo-service/camera_control" / filename
            tree = ast.parse(path.read_text())
            imports = [node.module for node in ast.walk(tree) if isinstance(node, ast.ImportFrom)]
            self.assertFalse(any(name and ("detection" in name or "browser_camera" in name
                                          or "ultralytics" in name) for name in imports))

    def test_probe_entry_only_calls_capture_probe(self):
        stdin = MagicMock()
        stdin.buffer = io.BytesIO(b'{"source":0,"parent_pid":42}')
        cv2 = MagicMock()
        with patch.object(probe_worker.sys, "stdin", stdin), patch.object(
            probe_worker, "guard_parent"
        ) as guard, patch.object(probe_worker, "probe") as capture_probe, patch.dict(
            sys.modules, {"cv2": cv2, "ultralytics": None,
                          "camera_control.browser_camera": None,
                          "detection.recognition": None}
        ), patch.object(probe_worker.CameraPolicy, "from_environment", return_value=self.policy):
            probe_worker.main()
        guard.assert_called_once_with(42)
        capture_probe.assert_called_once_with(0, self.policy, cv2)

    def test_lifetime_guard_detects_owner_death(self):
        libc = MagicMock()
        libc.prctl.return_value = 0
        with patch("camera_control.worker_boot.ctypes.CDLL", return_value=libc), patch(
            "camera_control.worker_boot.os.getppid", return_value=99
        ):
            with self.assertRaises(RuntimeError):
                guard_parent(100)
            libc.prctl.assert_called_once_with(1, signal.SIGKILL, 0, 0, 0)


class WorkerTests(unittest.TestCase):
    def test_failed_finalization_never_writes_success_marker(self):
        cv2, capture, session = MagicMock(), MagicMock(), MagicMock()
        capture.read.return_value = (False, None)
        session.close.side_effect = RuntimeError("recognition failed")
        with tempfile.TemporaryDirectory() as directory, patch(
            "camera_control.session_worker.signal.signal"
        ), patch("camera_control.session_worker.open_capture", return_value=capture):
            with self.assertRaises(RuntimeError):
                run(0, Path(directory), cv2, lambda: session)
            self.assertTrue((Path(directory) / "finalizing").exists())
            self.assertFalse((Path(directory) / "finalized").exists())
            capture.release.assert_called_once()
        session.recognition_worker.shutdown()

    def test_capture_release_failure_still_finalizes_without_success_marker(self):
        cv2, capture, session = MagicMock(), MagicMock(), MagicMock()
        ordering = []
        capture.read.return_value = (False, None)

        def fail_release():
            ordering.append("release")
            raise OSError("sensitive driver detail")

        capture.release.side_effect = fail_release
        session.close.side_effect = lambda: ordering.append("finalize")

        with tempfile.TemporaryDirectory() as directory, patch(
            "camera_control.session_worker.signal.signal"
        ), patch("camera_control.session_worker.open_capture", return_value=capture):
            with self.assertRaisesRegex(
                RuntimeError, "^Camera capture could not be released$"
            ):
                run(0, Path(directory), cv2, lambda: session)
            self.assertTrue((Path(directory) / "finalizing").exists())
            self.assertFalse((Path(directory) / "finalized").exists())
            capture.release.assert_called_once()
            session.close.assert_called_once()

        self.assertEqual(ordering, ["release", "finalize"])
        session.recognition_worker.shutdown()

    def test_stop_releases_capture_before_flushing_pending_crops(self):
        cv2 = MagicMock()
        capture = MagicMock()
        session = MagicMock()
        ordering = []
        handlers = {}
        session.close.side_effect = lambda: ordering.append("finalize")
        capture.release.side_effect = lambda: ordering.append("release")

        def read():
            handlers[signal.SIGTERM]()
            return True, MagicMock()

        capture.read.side_effect = read
        with tempfile.TemporaryDirectory() as directory, patch(
            "camera_control.session_worker.signal.signal",
            side_effect=lambda sig, handler: handlers.update({sig: handler}),
        ), patch("camera_control.session_worker.open_capture", return_value=capture):
            run(0, Path(directory), cv2, lambda: session)
            self.assertTrue((Path(directory) / "finalized").exists())
            self.assertEqual(session.crop_saver.output_dir, str(Path(directory) / "crops"))
        self.assertEqual(ordering, ["release", "finalize"])
        session.process_frame.assert_not_called()
        session.recognition_worker.shutdown()

    def test_bounded_executor_backpressure_and_exception_recovery(self):
        executor = BoundedExecutor(capacity=1)
        self.addCleanup(executor.shutdown)
        entered, release, second = threading.Event(), threading.Event(), threading.Event()

        def work():
            entered.set()
            release.wait(2)
            raise ValueError("test")

        first = executor.submit(work)
        self.assertTrue(entered.wait(2))
        thread = threading.Thread(target=lambda: (
            executor.submit(lambda: None).result(), second.set()))
        thread.start()
        self.assertFalse(second.wait(.02))
        release.set()
        thread.join(2)
        self.assertTrue(second.is_set())
        with self.assertRaises(ValueError):
            first.result()


if __name__ == "__main__":
    unittest.main()
