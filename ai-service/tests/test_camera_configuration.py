"""Offline camera foundation tests; no DB, DNS, capture or model access."""

import os
from pathlib import Path
import sys
import unittest
from unittest.mock import MagicMock, patch
from uuid import uuid4

from cryptography.fernet import Fernet
import psycopg

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "yolo-service"))

from camera_control.configuration import (
    CameraConfiguration, CameraConfigurationError, CameraPolicy, CameraSecrets,
)
from camera_control.repository import CameraConflict, CameraRepository, CameraStorageError


class ConfigurationTests(unittest.TestCase):
    def setUp(self):
        self.environment = patch.dict(os.environ, {}, clear=True)
        self.environment.start()
        self.addCleanup(self.environment.stop)
        self.policy = CameraPolicy(frozenset({0, 2}), frozenset({("192.168.1.25", 554)}),
                                   rtsp_enabled=True)
        self.secrets = CameraSecrets()

    def prepare(self, **values):
        return CameraConfiguration.prepare(values, self.policy, self.secrets)

    def test_three_types_and_browser_is_not_server_hardware(self):
        browser = self.prepare(name=" Browser ", kind="BROWSER")
        self.assertEqual(browser.name, "Browser")
        with self.assertRaisesRegex(CameraConfigurationError, "gesture"):
            browser.capture_source(self.policy, self.secrets)
        usb = self.prepare(name="USB", kind="USB", usb_index=2)
        self.assertEqual(usb.capture_source(self.policy, self.secrets), 2)
        os.environ["CAMERA_CREDENTIAL_KEY"] = Fernet.generate_key().decode()
        rtsp = self.prepare(name="Remote", kind="RTSP", rtsp_url="rtsp://192.168.1.25/live")
        self.assertEqual(rtsp.capture_source(self.policy, self.secrets),
                         "rtsp://192.168.1.25/live")

    def test_default_policy_denies_sources(self):
        policy = CameraPolicy.from_environment()
        self.assertEqual(policy.active_limit, 1)
        with self.assertRaises(CameraConfigurationError):
            policy.check_usb(0)
        with self.assertRaises(CameraConfigurationError):
            policy.check_rtsp("rtsp://192.168.1.25/live")

    def test_policy_exact_ip_port_pairs_and_hostname_rejection(self):
        os.environ.update(CAMERA_USB_INDICES="0, 2",
                          CAMERA_RTSP_ALLOWLIST="192.168.1.25:554,[2606:4700:4700::1111]:8554",
                          CAMERA_MAX_ACTIVE="2")
        policy = CameraPolicy.from_environment()
        self.assertEqual(policy.usb_indices, frozenset({0, 2}))
        self.assertFalse(policy.rtsp_enabled)
        self.assertEqual(policy.check_rtsp("rtsp://192.168.1.25/live"),
                         ("192.168.1.25", 554))
        self.assertEqual(policy.check_rtsp("rtsp://[2606:4700:4700::1111]:8554/live"),
                         ("2606:4700:4700::1111", 8554))
        for source in ("rtsp://192.168.1.25:8554/live",
                       "rtsp://192.168.1.26/live", "rtsp://camera.example/live"):
            with self.subTest(source=source), self.assertRaises(CameraConfigurationError):
                policy.check_rtsp(source)
        with self.assertRaisesRegex(CameraConfigurationError, "Invalid RTSP URL or port"):
            policy.check_rtsp("rtsp://camera.example:1935/live")
        with self.assertRaisesRegex(CameraConfigurationError, "Invalid camera policy"):
            with patch.dict(os.environ, {"CAMERA_RTSP_ALLOWLIST": "camera.example:554"}):
                CameraPolicy.from_environment()

    def test_rtsp_requires_explicit_opt_in_for_configuration(self):
        os.environ.update(
            CAMERA_RTSP_ALLOWLIST="192.168.1.25:554",
            CAMERA_CREDENTIAL_KEY=Fernet.generate_key().decode(),
        )
        with self.assertRaisesRegex(CameraConfigurationError, "RTSP is disabled"):
            CameraConfiguration.prepare(
                {"name": "Remote", "kind": "RTSP",
                 "rtsp_url": "rtsp://192.168.1.25/live"},
                CameraPolicy.from_environment(), self.secrets,
            )
        os.environ["CAMERA_RTSP_ENABLED"] = "1"
        enabled = CameraPolicy.from_environment()
        self.assertTrue(enabled.rtsp_enabled)
        config = CameraConfiguration.prepare(
            {"name": "Remote", "kind": "RTSP", "rtsp_url": "rtsp://192.168.1.25/live"},
            enabled, self.secrets,
        )
        self.assertEqual(config.kind, "RTSP")

    def test_invalid_policy_fails_closed(self):
        for key, value in [
            ("CAMERA_USB_INDICES", "-1"), ("CAMERA_USB_INDICES", "yes"),
            ("CAMERA_MAX_ACTIVE", "0"), ("CAMERA_MAX_ACTIVE", "33"),
            ("CAMERA_RTSP_ALLOWLIST", "camera.example"),
            ("CAMERA_RTSP_ALLOWLIST", "*.example:554"),
            ("CAMERA_RTSP_ALLOWLIST", "user:secret@camera.example:554"),
            ("CAMERA_RTSP_ALLOWLIST", "camera.example:554/path"),
            ("CAMERA_RTSP_ALLOWLIST", "[fe80::1%eth0]:554"),
            ("CAMERA_RTSP_ALLOWLIST", "127.0.0.1:554"),
            ("CAMERA_RTSP_ALLOWLIST", "192.168.1.25:0"),
            ("CAMERA_RTSP_ENABLED", "yes"),
        ]:
            with self.subTest(key=key, value=value), patch.dict(os.environ, {key: value}):
                with self.assertRaisesRegex(CameraConfigurationError, "^Invalid camera policy"):
                    CameraPolicy.from_environment()

    def test_invalid_source_does_not_echo_secrets(self):
        for source in (
            "https://192.168.1.25/SECRET", "rtsp://192.168.1.25:99999/SECRET",
            "rtsp://192.168.1.25/live#SECRET", "rtsp://192.168.1.25/\nSECRET",
            "rtsp://192.168.1.25\\SECRET", "rtsp:///SECRET", None,
            "rtsp://camera.example/live",
        ):
            with self.subTest(source=source):
                with self.assertRaises(CameraConfigurationError) as error:
                    self.prepare(name="Remote", kind="RTSP", rtsp_url=source)
                self.assertNotIn("SECRET", str(error.exception))

    def test_invalid_type_specific_fields(self):
        for values in [
            dict(kind="USB", usb_index=True), dict(kind="USB", usb_index="0"),
            dict(kind="USB", usb_index=-1), dict(kind="USB", usb_index=1),
            dict(kind="BROWSER", usb_index=0),
            dict(kind="BROWSER", rtsp_url="rtsp://192.168.1.25/live"),
            dict(kind="USB", usb_index=0, rtsp_url="rtsp://192.168.1.25/live"),
            dict(kind="RTSP", usb_index=0), dict(kind="FILE"),
            dict(kind="BROWSER", unexpected="field"),
        ]:
            with self.subTest(values=values), self.assertRaises(CameraConfigurationError):
                self.prepare(name="Camera", **values)
        for name in ("", " ", "x" * 121, "line\nbreak"):
            with self.assertRaises(CameraConfigurationError):
                self.prepare(name=name, kind="BROWSER")

    def test_encryption_covers_userinfo_path_and_query(self):
        os.environ["CAMERA_CREDENTIAL_KEY"] = Fernet.generate_key().decode()
        source = "rtsp://user:SECRET@192.168.1.25/private-path?token=PRIVATE"
        config = self.prepare(name="Remote", kind="RTSP", rtsp_url=source)
        self.assertEqual(config.rtsp_host, "192.168.1.25")
        self.assertEqual(config.capture_source(self.policy, self.secrets), source)
        for secret in ("SECRET", "private-path", "PRIVATE"):
            self.assertNotIn(secret, config.source_ciphertext)
            self.assertNotIn(secret, repr(config))
        self.assertNotIn(config.source_ciphertext, repr(config))

    def test_missing_invalid_wrong_key_and_tampering_fail_closed(self):
        source = "rtsp://192.168.1.25/live"
        for key in (None, "", "invalid"):
            if key is not None:
                os.environ["CAMERA_CREDENTIAL_KEY"] = key
            with self.assertRaises(CameraConfigurationError):
                self.prepare(name="Remote", kind="RTSP", rtsp_url=source)
        os.environ["CAMERA_CREDENTIAL_KEY"] = Fernet.generate_key().decode()
        encrypted = self.secrets.encrypt(source)
        with self.assertRaises(CameraConfigurationError):
            self.secrets.decrypt(encrypted[:-5] + "xxxxx")
        os.environ["CAMERA_CREDENTIAL_KEY"] = Fernet.generate_key().decode()
        with self.assertRaises(CameraConfigurationError):
            self.secrets.decrypt(encrypted)

    def test_rtsp_credentials_are_constructed_encoded_and_encrypted(self):
        os.environ["CAMERA_CREDENTIAL_KEY"] = Fernet.generate_key().decode()
        os.environ["CAMERA_RTSP_ENABLED"] = "1"
        policy = CameraPolicy.from_environment() if False else self.policy
        config = CameraConfiguration.prepare(
            {
                "name": "Remote",
                "kind": "RTSP",
                "rtsp_url": "rtsp://192.168.1.25/live?token=PUBLIC",
                "rtsp_username": "user name",
                "rtsp_password": "p@ss:word/?#",
            },
            self.policy,
            self.secrets,
        )
        self.assertEqual(config.rtsp_host, "192.168.1.25")
        source = config.capture_source(self.policy, self.secrets)
        self.assertEqual(
            source,
            "rtsp://user%20name:p%40ss%3Aword%2F%3F%23@192.168.1.25/live?token=PUBLIC",
        )
        for secret in ("user name", "p@ss", "word/?#"):
            self.assertNotIn(secret, config.source_ciphertext)
            self.assertNotIn(secret, repr(config))

    def test_rtsp_clear_credentials_removes_userinfo(self):
        os.environ["CAMERA_CREDENTIAL_KEY"] = Fernet.generate_key().decode()
        config = CameraConfiguration.prepare(
            {
                "name": "Remote",
                "kind": "RTSP",
                "rtsp_url": "rtsp://old:secret@192.168.1.25/live",
                "rtsp_clear_credentials": True,
            },
            self.policy,
            self.secrets,
        )
        self.assertEqual(
            config.capture_source(self.policy, self.secrets),
            "rtsp://192.168.1.25/live",
        )

    def test_policy_rechecked_after_save(self):
        os.environ["CAMERA_CREDENTIAL_KEY"] = Fernet.generate_key().decode()
        config = self.prepare(name="Remote", kind="RTSP", rtsp_url="rtsp://192.168.1.25/live")
        with self.assertRaises(CameraConfigurationError):
            config.capture_source(CameraPolicy(frozenset(), frozenset()), self.secrets)
        corrupt_metadata = CameraConfiguration(
            "Remote", "RTSP", rtsp_host="192.168.1.26", rtsp_port=554,
            source_ciphertext=config.source_ciphertext,
        )
        with self.assertRaises(CameraConfigurationError):
            corrupt_metadata.capture_source(self.policy, self.secrets)


class RepositoryTests(unittest.TestCase):
    def setUp(self):
        self.repository = CameraRepository()
        self.config = CameraConfiguration("Camera", "BROWSER")

    def test_parameterized_crud_public_projections_and_revision_checks(self):
        camera_id = uuid4()
        with patch.object(self.repository, "_execute", return_value={"id": camera_id}) as execute:
            self.repository.create(self.config)
            sql, parameters = execute.call_args.args
            self.assertNotIn("Camera", sql)
            self.assertEqual(parameters[1:3], ("Camera", "BROWSER"))
            self.assertNotIn("source_ciphertext", sql.split("RETURNING")[1])
            self.repository.replace(camera_id, 7, self.config)
            sql, parameters = execute.call_args.args
            self.assertIn("revision = revision + 1", sql)
            self.assertEqual(parameters[-2:], (camera_id, 7))
            self.repository.delete(camera_id, 8)
            self.assertEqual(execute.call_args.args[1], (camera_id, 8))
            self.repository.get(camera_id)
            self.assertNotIn("source_ciphertext", execute.call_args.args[0])
            self.repository.list()
            self.assertNotIn("source_ciphertext", execute.call_args.args[0])
            self.assertTrue(execute.call_args.kwargs["many"])

    def test_stale_mutations_fail(self):
        with patch.object(self.repository, "_execute", return_value=None):
            with self.assertRaises(CameraConflict):
                self.repository.replace(uuid4(), 1, self.config)
            with self.assertRaises(CameraConflict):
                self.repository.delete(uuid4(), 1)
            self.assertIsNone(self.repository.load_configuration(uuid4()))

    def test_transaction_context_and_bounded_database_timeouts(self):
        connection = MagicMock()
        cursor = connection.cursor.return_value.__enter__.return_value
        cursor.fetchall.return_value = [{"name": "Camera"}]
        with patch.dict(os.environ, {"DATABASE_URL": "postgresql://unused"}), patch(
            "camera_control.repository.psycopg.connect"
        ) as connect:
            connect.return_value.__enter__.return_value = connection
            self.assertEqual(self.repository.list(), [{"name": "Camera"}])
            self.assertEqual(connect.call_args.kwargs["connect_timeout"], 5)
            self.assertIn("statement_timeout=5000", connect.call_args.kwargs["options"])
            connect.return_value.__exit__.assert_called_once_with(None, None, None)

    def test_db_errors_are_sanitized_and_connection_not_retried(self):
        with patch.dict(os.environ, {"DATABASE_URL": "postgresql://SECRET"}), patch(
            "camera_control.repository.psycopg.connect",
            side_effect=psycopg.OperationalError("SECRET"),
        ) as connect:
            with self.assertRaises(CameraStorageError) as error:
                self.repository.list()
            self.assertNotIn("SECRET", str(error.exception))
            connect.assert_called_once()


if __name__ == "__main__":
    unittest.main()
