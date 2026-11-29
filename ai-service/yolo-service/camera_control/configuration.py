"""Camera configuration boundaries; no capture, DNS, model or network side effects."""

import ipaddress
import os
import re
from dataclasses import dataclass, field
from urllib.parse import urlsplit

from cryptography.fernet import Fernet, InvalidToken


class CameraConfigurationError(ValueError):
    """Safe, fixed messages only: never interpolate camera inputs or secrets."""


def canonical_host(value: str) -> str:
    if "%" in value:
        raise CameraConfigurationError("Invalid RTSP host")
    try:
        return str(ipaddress.ip_address(value))
    except ValueError:
        pass
    try:
        host = value.encode("idna").decode("ascii").lower()
    except (UnicodeError, AttributeError):
        raise CameraConfigurationError("Invalid RTSP host") from None
    if (
        len(host) > 253
        or not host
        or any(not re.fullmatch(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?", part)
               for part in host.split("."))
        or re.fullmatch(r"[0-9.]+", host)
    ):
        raise CameraConfigurationError("Invalid RTSP host")
    return host


def _rtsp_ip(value: str) -> str:
    """RTSP endpoints must use literal IPs; DNS names are not accepted."""
    if "%" in value:
        raise CameraConfigurationError("Invalid RTSP host")
    try:
        address = ipaddress.ip_address(value)
    except ValueError:
        raise CameraConfigurationError("RTSP requires a literal IP address") from None
    address = getattr(address, "ipv4_mapped", None) or address
    if (
        address.is_loopback or address.is_link_local or address.is_unspecified
        or address.is_multicast or address.is_reserved
        or address in ipaddress.ip_network("100.64.0.0/10")
        or address in ipaddress.ip_network("0.0.0.0/8")
        or str(address) in ("168.63.129.16", "fd00:ec2::254")
    ):
        raise CameraConfigurationError("RTSP destination is not permitted")
    return str(address)


def rtsp_endpoint(source: str) -> tuple[str, int]:
    if (
        not isinstance(source, str) or not 1 <= len(source) <= 4096
        or any(character.isspace() or ord(character) < 32 or ord(character) == 127
               for character in source)
        or "\\" in source
    ):
        raise CameraConfigurationError("Invalid RTSP source")
    try:
        parsed = urlsplit(source)
        if parsed.scheme != "rtsp" or not parsed.hostname or parsed.fragment:
            raise ValueError
        host = _rtsp_ip(parsed.hostname)
        port = parsed.port if parsed.port is not None else 554
        if not 1 <= port <= 65535:
            raise ValueError
        return host, port
    except ValueError:
        raise CameraConfigurationError("Invalid RTSP source") from None


@dataclass(frozen=True)
class CameraPolicy:
    usb_indices: frozenset[int]
    rtsp_endpoints: frozenset[tuple[str, int]]
    active_limit: int = 1
    rtsp_enabled: bool = False

    @classmethod
    def from_environment(cls):
        """Empty source allowlists deny connections; malformed settings fail closed."""
        try:
            usb = os.getenv("CAMERA_USB_INDICES", "")
            indices = frozenset(int(item.strip()) for item in usb.split(",") if item.strip())
            if any(index < 0 for index in indices):
                raise ValueError
            limit = int(os.getenv("CAMERA_MAX_ACTIVE", "1"))
            if limit < 1 or limit > 32:
                raise ValueError
            enabled_value = os.getenv("CAMERA_RTSP_ENABLED", "0")
            if enabled_value not in ("0", "1"):
                raise ValueError
            enabled = enabled_value == "1"
            endpoints = set()
            for item in os.getenv("CAMERA_RTSP_ALLOWLIST", "").split(","):
                item = item.strip()
                if not item:
                    continue
                parsed = urlsplit("rtsp://" + item)
                if (
                    parsed.username is not None or parsed.password is not None
                    or parsed.path or parsed.query or parsed.fragment
                    or parsed.port is None
                ):
                    raise ValueError
                endpoints.add(rtsp_endpoint("rtsp://" + item))
            return cls(indices, frozenset(endpoints), limit, enabled)
        except ValueError:
            raise CameraConfigurationError("Invalid camera policy configuration") from None

    def check_usb(self, index: int) -> None:
        if type(index) is not int or index not in self.usb_indices:
            raise CameraConfigurationError("USB index is not allowed")

    def check_rtsp(self, source: str) -> tuple[str, int]:
        endpoint = rtsp_endpoint(source)
        if endpoint not in self.rtsp_endpoints:
            raise CameraConfigurationError("RTSP endpoint is not allowed")
        return endpoint

    def require_rtsp_enabled(self) -> None:
        if not self.rtsp_enabled:
            raise CameraConfigurationError("RTSP is disabled")


class CameraSecrets:
    """Authenticated encryption of the ENTIRE URL, including path/query credentials."""

    def _cipher(self) -> Fernet:
        try:
            key = os.environ["CAMERA_CREDENTIAL_KEY"]
            return Fernet(key.encode("ascii"))
        except (KeyError, ValueError, UnicodeError):
            raise CameraConfigurationError("Camera credential key is unavailable") from None

    def encrypt(self, source: str) -> str:
        return self._cipher().encrypt(source.encode("utf-8")).decode("ascii")

    def decrypt(self, ciphertext: str) -> str:
        try:
            return self._cipher().decrypt(ciphertext.encode("ascii")).decode("utf-8")
        except (InvalidToken, UnicodeError, ValueError):
            raise CameraConfigurationError("Camera source cannot be decrypted") from None


@dataclass(frozen=True)
class CameraConfiguration:
    name: str
    kind: str
    usb_index: int | None = None
    rtsp_host: str | None = None
    rtsp_port: int | None = None
    source_ciphertext: str | None = field(default=None, repr=False)

    @classmethod
    def prepare(cls, values: dict, policy: CameraPolicy, secrets: CameraSecrets):
        """Validate a full replacement. RTSP edits must resupply the source URL."""
        allowed = {"name", "kind", "usb_index", "rtsp_url"}
        if not isinstance(values, dict) or set(values) - allowed:
            raise CameraConfigurationError("Unknown camera configuration fields")
        name, kind = values.get("name"), values.get("kind")
        if (
            not isinstance(name, str) or not 1 <= len(name.strip()) <= 120
            or any(ord(character) < 32 or ord(character) == 127 for character in name)
        ):
            raise CameraConfigurationError("Invalid camera name")
        if kind not in ("BROWSER", "USB", "RTSP"):
            raise CameraConfigurationError("Invalid camera type")
        usb, source = values.get("usb_index"), values.get("rtsp_url")
        if kind == "BROWSER":
            if usb is not None or source is not None:
                raise CameraConfigurationError("Browser profiles cannot have a server source")
            return cls(name.strip(), kind)
        if kind == "USB":
            if source is not None:
                raise CameraConfigurationError("USB cameras cannot have an RTSP source")
            policy.check_usb(usb)
            return cls(name.strip(), kind, usb_index=usb)
        if usb is not None:
            raise CameraConfigurationError("RTSP cameras cannot have a USB index")
        policy.require_rtsp_enabled()
        host, port = policy.check_rtsp(source)
        return cls(name.strip(), kind, rtsp_host=host, rtsp_port=port,
                   source_ciphertext=secrets.encrypt(source))

    def capture_source(self, policy: CameraPolicy, secrets: CameraSecrets) -> int | str:
        """Recheck operator policy on use, not just when configuration was saved."""
        if self.kind == "USB":
            policy.check_usb(self.usb_index)
            return self.usb_index
        if self.kind == "RTSP":
            policy.require_rtsp_enabled()
            source = secrets.decrypt(self.source_ciphertext)
            if policy.check_rtsp(source) != (self.rtsp_host, self.rtsp_port):
                raise CameraConfigurationError("Camera endpoint does not match stored source")
            return source
        raise CameraConfigurationError("Browser profiles require a client camera gesture")
