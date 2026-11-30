"""Temporary unauthenticated camera-management API and page.

Security is deliberately out of scope here: the approved exposure relies on the
operator restricting ingress (for example Cloudflare Access). The page text
states that the link is discoverability, not protection.

No database connection, runtime directory or owner lock is created at import
time. The runtime singleton is constructed lazily on the first start/test call.
"""

import fcntl
import os
from pathlib import Path
from urllib.parse import unquote, urlsplit
import threading
from uuid import UUID

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import FileResponse, Response

from camera_control.capacity import lock as capacity_lock
from camera_control.configuration import (
    CameraConfiguration,
    CameraConfigurationError,
    CameraPolicy,
    CameraSecrets,
)
from camera_control.manager import camera_manager
from camera_control.repository import (
    CameraConflict,
    CameraRepository,
    CameraStorageError,
)
from camera_control.runtime import CameraRuntime, CameraRuntimeError


SERVICE_DIR = Path(__file__).resolve().parent.parent
STATIC_DIR = Path(__file__).resolve().parent / "static"

NOT_FOUND = "Камерата не е намерена."
INVALID_CONFIGURATION = "Невалидна конфигурация на камерата."
RTSP_DISABLED = "RTSP е изключен. Разрешете го само за лични тестове."
RTSP_KEY_MISSING = "Липсва ключът за криптиране на RTSP адресите на сървъра."
RTSP_URL_INVALID = "Невалиден RTSP адрес или порт."
RTSP_PORT_NOT_ALLOWLISTED = "Няма IP адрес в списъка за разрешения за този RTSP порт."
RTSP_IP_NOT_ALLOWLISTED = "RTSP IP адресът не е разрешен от конфигурацията на сървъра."
INVALID_CAMERA_POLICY = "Невалидни настройки за разрешените камери на сървъра."
INVALID_REVISION = "Невалидна ревизия."
STORAGE_UNAVAILABLE = "Хранилището за камери е недостъпно."
RUNTIME_UNAVAILABLE = "Средата за камери е недостъпна."
ACTIVE_CONFLICT = "Камерата е активна. Спрете я преди промяна или изтриване."
REVISION_CONFLICT = "Конфигурацията е променена. Презаредете и опитайте отново."
LEGACY_RUNNING = "Сървърната камера работи. Спрете я преди управлявана сесия."
START_UNAVAILABLE = "Камерата не може да бъде стартирана в момента."
SOURCE_NOT_ALLOWED = "Камерата не е разрешена от конфигурацията на сървъра."
RTSP_BLOCKED = (
    "RTSP е изключен. Разрешете го само за лични тестове."
)
BROWSER_TEST_UNAVAILABLE = "Браузър профил не може да бъде тестван от сървъра."
NO_PREVIEW = "Няма наличен кадър."

PUBLIC_FIELDS = (
    "id",
    "name",
    "kind",
    "usb_index",
    "rtsp_host",
    "rtsp_port",
    "revision",
    "created_at",
    "updated_at",
    "is_default",
)

_runtime = None
_runtime_lock = threading.Lock()

router = APIRouter()
router.add_event_handler("shutdown", lambda: shutdown_runtime())


def get_repository() -> CameraRepository:
    return CameraRepository()


def get_runtime() -> CameraRuntime:
    """Construct the module-level runtime only when capture is requested."""
    global _runtime
    if _runtime is None:
        with _runtime_lock:
            if _runtime is None:
                root = os.getenv("CAMERA_RUNTIME_DIR") or str(
                    SERVICE_DIR / "camera-runtime"
                )
                _runtime = CameraRuntime(
                    root,
                    CameraPolicy.from_environment(),
                    CameraSecrets(),
                )
    return _runtime


def shutdown_runtime() -> None:
    """Stop managed sessions and release the process owner lock on app shutdown."""
    global _runtime
    with _runtime_lock:
        runtime = _runtime
    if runtime is None:
        return
    close = getattr(runtime, "close", None)
    if callable(close):
        close()
    with _runtime_lock:
        if _runtime is runtime:
            _runtime = None


def managed_active() -> bool:
    """Report any managed server reservation or active browser lease."""
    runtime = _runtime
    if runtime is None:
        return _managed_owner_locked()
    try:
        return bool(runtime.sessions or runtime.browser_leases)
    except Exception:
        # Fail closed: an unreadable runtime must not permit a second owner.
        return True


def _managed_owner_locked() -> bool:
    """Fail closed when another API process owns the shared runtime lock."""
    root = os.getenv("CAMERA_RUNTIME_DIR") or str(SERVICE_DIR / "camera-runtime")
    try:
        descriptor = os.open(
            Path(root) / "owner.lock",
            os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0),
        )
    except FileNotFoundError:
        return False
    except OSError:
        return True
    try:
        try:
            fcntl.flock(descriptor, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            return True
        fcntl.flock(descriptor, fcntl.LOCK_UN)
        return False
    finally:
        os.close(descriptor)


def _policy_and_secrets():
    runtime = _runtime
    if runtime is not None:
        return runtime.policy, runtime.secrets
    return CameraPolicy.from_environment(), CameraSecrets()


def _require_rtsp_enabled():
    try:
        policy, _ = _policy_and_secrets()
    except CameraConfigurationError:
        raise HTTPException(status_code=503, detail=RUNTIME_UNAVAILABLE) from None
    if not policy.rtsp_enabled:
        raise HTTPException(status_code=409, detail=RTSP_BLOCKED)


def _public(row: dict) -> dict:
    """Whitelist public columns; never pass ciphertext or driver fields through."""
    item = {key: row.get(key) for key in PUBLIC_FIELDS}
    item["id"] = str(item["id"])
    item["is_default"] = bool(item["is_default"])
    for key in ("created_at", "updated_at"):
        value = item[key]
        if hasattr(value, "isoformat"):
            item[key] = value.isoformat()
    return item


def _camera_id(value: str) -> UUID:
    try:
        return UUID(value)
    except (AttributeError, TypeError, ValueError):
        raise HTTPException(status_code=404, detail=NOT_FOUND) from None


async def _json_object(request: Request) -> dict:
    """Parse a JSON object without letting framework errors echo request values."""
    try:
        payload = await request.json()
    except Exception:
        raise HTTPException(status_code=422, detail=INVALID_CONFIGURATION) from None
    if not isinstance(payload, dict):
        raise HTTPException(status_code=422, detail=INVALID_CONFIGURATION) from None
    return payload


def _prepare(payload: dict) -> CameraConfiguration:
    try:
        policy, secrets = _policy_and_secrets()
    except CameraConfigurationError as error:
        detail = (INVALID_CAMERA_POLICY
                  if str(error) == "Invalid camera policy configuration"
                  else RUNTIME_UNAVAILABLE)
        raise HTTPException(status_code=503, detail=detail) from None
    try:
        return CameraConfiguration.prepare(payload, policy, secrets)
    except CameraConfigurationError as error:
        status, detail = _configuration_failure(error, default=(422, INVALID_CONFIGURATION))
        raise HTTPException(status_code=status, detail=detail) from None


def _configuration_failure(error, default=(409, SOURCE_NOT_ALLOWED)):
    """Map known internal causes to fixed public text; never expose exception data."""
    messages = {
        "RTSP is disabled": (409, RTSP_DISABLED),
        "Camera credential key is unavailable": (503, RTSP_KEY_MISSING),
        "Invalid RTSP URL or port": (422, RTSP_URL_INVALID),
        "No RTSP IP allowlist is configured for this port":
            (422, RTSP_PORT_NOT_ALLOWLISTED),
        "RTSP IP endpoint is not allowlisted": (422, RTSP_IP_NOT_ALLOWLISTED),
        "Invalid camera policy configuration": (503, INVALID_CAMERA_POLICY),
    }
    return messages.get(str(error), default)


def _load(camera_id: UUID) -> CameraConfiguration:
    try:
        config = get_repository().load_configuration(camera_id)
    except CameraStorageError:
        raise HTTPException(status_code=503, detail=STORAGE_UNAVAILABLE) from None
    if config is None:
        raise HTTPException(status_code=404, detail=NOT_FOUND)
    return config


def _is_active(camera_id: str) -> bool:
    runtime = _runtime
    if runtime is None:
        return _managed_owner_locked()
    try:
        return runtime.status(camera_id).get("status") != "stopped"
    except Exception:
        # If activity cannot be proven, do not mutate or delete the profile.
        return True


def _parse_revision(request: Request) -> int:
    value = request.query_params.get("revision")
    try:
        revision = int(value)
    except (TypeError, ValueError):
        raise HTTPException(status_code=422, detail=INVALID_REVISION) from None
    if revision < 1:
        raise HTTPException(status_code=422, detail=INVALID_REVISION)
    return revision


def _reject_legacy_running() -> None:
    try:
        status = camera_manager.status()
    except Exception:
        raise HTTPException(status_code=503, detail=RUNTIME_UNAVAILABLE) from None
    if not isinstance(status, dict):
        raise HTTPException(status_code=503, detail=RUNTIME_UNAVAILABLE)
    if status.get("status") == "running":
        raise HTTPException(status_code=409, detail=LEGACY_RUNNING)


def _reject_any_active() -> None:
    """Default selection is global, so reject while any capture owns capacity."""
    if managed_active():
        raise HTTPException(status_code=409, detail=ACTIVE_CONFLICT)
    _reject_legacy_running()


def _runtime_or_unavailable() -> CameraRuntime:
    try:
        return get_runtime()
    except CameraConfigurationError as error:
        status, detail = _configuration_failure(
            error, default=(503, RUNTIME_UNAVAILABLE),
        )
        raise HTTPException(status_code=status, detail=detail) from None
    except CameraRuntimeError:
        raise HTTPException(status_code=503, detail=RUNTIME_UNAVAILABLE) from None
    except Exception:
        raise HTTPException(status_code=503, detail=RUNTIME_UNAVAILABLE) from None


def acquire_browser_lease(camera_id: str, lease_id: str) -> CameraRuntime:
    """Serialize legacy checks and browser ownership without blocking ASGI."""
    with capacity_lock:
        _reject_legacy_running()
        if camera_id != "legacy-browser":
            config = _load(UUID(camera_id))
            if config.kind != "BROWSER":
                raise HTTPException(status_code=409, detail=BROWSER_TEST_UNAVAILABLE)
        runtime = _runtime_or_unavailable()
        runtime.acquire_browser(camera_id, lease_id)
        return runtime


@router.get("/camera-management", include_in_schema=False)
def management_page():
    return FileResponse(STATIC_DIR / "camera-management.html")


@router.get("/camera-management.js", include_in_schema=False)
def management_javascript():
    return FileResponse(
        STATIC_DIR / "camera-management.js",
        media_type="application/javascript",
    )


@router.get("/api/yolo/cameras", include_in_schema=False)
def list_cameras():
    try:
        rows = get_repository().list()
    except CameraStorageError:
        raise HTTPException(status_code=503, detail=STORAGE_UNAVAILABLE) from None

    runtime = _runtime
    result = []
    for row in rows:
        item = _public(row)
        state = "stopped"
        if runtime is not None:
            try:
                status = runtime.status(item["id"])
                if isinstance(status, dict) and isinstance(status.get("status"), str):
                    state = status["status"]
            except Exception:
                state = "unavailable"
        item["status"] = state
        result.append(item)
    return result


@router.get("/api/yolo/cameras/default", include_in_schema=False)
def get_default_camera():
    try:
        identity = get_repository().default_id()
    except CameraStorageError:
        raise HTTPException(status_code=503, detail=STORAGE_UNAVAILABLE) from None
    return {"camera_id": str(identity) if identity else None}


@router.post("/api/yolo/cameras/default", include_in_schema=False)
async def set_default_camera(request: Request):
    payload = await _json_object(request)
    value = payload.get("camera_id")
    if value is not None and not isinstance(value, str):
        raise HTTPException(status_code=422, detail=INVALID_CONFIGURATION)
    identity = _camera_id(value) if value is not None else None
    with capacity_lock:
        _reject_any_active()
        repository = get_repository()
        try:
            if identity is not None:
                row = repository.get(identity)
                if row is None:
                    raise HTTPException(status_code=404, detail=NOT_FOUND)
            saved = repository.set_default(identity)
        except CameraConflict:
            raise HTTPException(status_code=409, detail=REVISION_CONFLICT) from None
        except CameraStorageError:
            raise HTTPException(status_code=503, detail=STORAGE_UNAVAILABLE) from None
    return {"camera_id": str(saved) if saved else None}


@router.post("/api/yolo/cameras", status_code=201, include_in_schema=False)
async def create_camera(request: Request):
    payload = await _json_object(request)
    config = _prepare(payload)
    try:
        row = get_repository().create(config)
    except CameraStorageError:
        raise HTTPException(status_code=503, detail=STORAGE_UNAVAILABLE) from None
    return _public(row)


def _rtsp_credential_keys():
    return {
        "username": ("rtsp_username", "username", "user", "rtsp_user"),
        "password": ("rtsp_password", "password", "pass", "rtsp_pass"),
        "clear": (
            "rtsp_clear_credentials", "clear_credentials",
            "remove_credentials", "clear_rtsp_credentials", "rtsp_clear_auth",
        ),
    }


def _extract_rtsp_credentials(source: str | None):
    if not isinstance(source, str) or "@" not in source:
        return None, None
    try:
        parsed = urlsplit(source)
    except ValueError:
        return None, None
    netloc = parsed.netloc
    if "@" not in netloc:
        return None, None
    userinfo = netloc.rsplit("@", 1)[0]
    if ":" in userinfo:
        username, password = userinfo.split(":", 1)
    else:
        username, password = userinfo, None
    return (unquote(username) if username else None,
            unquote(password) if password is not None else None)


def _credential_field(payload: dict, names: tuple[str, ...]):
    for name in names:
        if name in payload:
            value = payload[name]
            return value, True
    return None, False


@router.patch("/api/yolo/cameras/{camera_id}", include_in_schema=False)
async def replace_camera(camera_id: str, request: Request):
    identity = _camera_id(camera_id)
    payload = await _json_object(request)
    revision = payload.pop("revision", None)
    if type(revision) is not int or revision < 1:
        raise HTTPException(status_code=422, detail=INVALID_REVISION)

    keys = _rtsp_credential_keys()
    clear_value, clear_present = _credential_field(payload, keys["clear"])
    clear_credentials = clear_present and clear_value is True

    if payload.get("kind") == "RTSP":
        old_config = None
        try:
            old_config = get_repository().load_configuration(identity)
        except CameraStorageError:
            old_config = None
        if old_config is not None and getattr(old_config, "kind", None) == "RTSP":
            policy, secrets = _policy_and_secrets()
            old_source = None
            try:
                old_source = old_config.capture_source(policy, secrets)
            except Exception:
                old_source = None
            old_username, old_password = _extract_rtsp_credentials(old_source)

            new_username, username_present = _credential_field(payload, keys["username"])
            new_password, password_present = _credential_field(payload, keys["password"])

            resolved_username = old_username
            resolved_password = old_password
            if clear_credentials:
                resolved_username = resolved_password = None
            else:
                if username_present and isinstance(new_username, str) and new_username != "":
                    resolved_username = new_username
                if password_present and isinstance(new_password, str) and new_password != "":
                    resolved_password = new_password

            if clear_credentials:
                payload["rtsp_clear_credentials"] = True
            elif username_present or password_present or old_source is not None:
                if resolved_username is not None:
                    payload["rtsp_username"] = resolved_username
                if resolved_password is not None:
                    payload["rtsp_password"] = resolved_password

    config = _prepare(payload)
    with capacity_lock:
        if _is_active(str(identity)):
            raise HTTPException(status_code=409, detail=ACTIVE_CONFLICT)
        try:
            row = get_repository().replace(identity, revision, config)
        except CameraConflict:
            raise HTTPException(status_code=409, detail=REVISION_CONFLICT) from None
        except CameraStorageError:
            raise HTTPException(status_code=503, detail=STORAGE_UNAVAILABLE) from None
    return _public(row)


@router.delete("/api/yolo/cameras/{camera_id}", include_in_schema=False)
def delete_camera(camera_id: str, request: Request):
    identity = _camera_id(camera_id)
    revision = _parse_revision(request)
    with capacity_lock:
        if _is_active(str(identity)):
            raise HTTPException(status_code=409, detail=ACTIVE_CONFLICT)
        try:
            get_repository().delete(identity, revision)
        except CameraConflict:
            raise HTTPException(status_code=409, detail=REVISION_CONFLICT) from None
        except CameraStorageError:
            raise HTTPException(status_code=503, detail=STORAGE_UNAVAILABLE) from None
    return {"status": "deleted", "id": str(identity)}


@router.post("/api/yolo/cameras/{camera_id}/start", include_in_schema=False)
def start_camera(camera_id: str):
    identity = _camera_id(camera_id)
    with capacity_lock:
        config = _load(identity)
        if config.kind == "BROWSER":
            return {"status": "awaiting_browser", "page": "/camera"}
        if config.kind == "RTSP":
            _require_rtsp_enabled()

        _reject_legacy_running()
        runtime = _runtime_or_unavailable()
        try:
            return runtime.start(str(identity), config)
        except CameraConfigurationError as error:
            status, detail = _configuration_failure(error)
            raise HTTPException(status_code=status, detail=detail) from None
        except CameraRuntimeError:
            raise HTTPException(status_code=409, detail=START_UNAVAILABLE) from None


@router.post("/api/yolo/cameras/{camera_id}/stop", include_in_schema=False)
def stop_camera(camera_id: str):
    identity = _camera_id(camera_id)
    config = _load(identity)
    if config.kind == "BROWSER" or _runtime is None:
        return {"status": "stopped"}
    try:
        return _runtime.stop(str(identity))
    except CameraRuntimeError:
        raise HTTPException(status_code=409, detail=START_UNAVAILABLE) from None


@router.post("/api/yolo/cameras/{camera_id}/test", include_in_schema=False)
def test_camera(camera_id: str):
    identity = _camera_id(camera_id)
    with capacity_lock:
        config = _load(identity)
        if config.kind == "BROWSER":
            raise HTTPException(status_code=409, detail=BROWSER_TEST_UNAVAILABLE)
        if config.kind == "RTSP":
            _require_rtsp_enabled()

        _reject_legacy_running()
        runtime = _runtime_or_unavailable()
        try:
            return runtime.test(str(identity), config)
        except CameraConfigurationError as error:
            status, detail = _configuration_failure(error)
            raise HTTPException(status_code=status, detail=detail) from None
        except CameraRuntimeError:
            raise HTTPException(status_code=409, detail=START_UNAVAILABLE) from None


@router.get("/api/yolo/cameras/{camera_id}/status", include_in_schema=False)
def camera_status(camera_id: str):
    identity = _camera_id(camera_id)
    config = _load(identity)
    if _runtime is None:
        return {"status": "stopped"}
    try:
        return _runtime.status(str(identity))
    except Exception:
        raise HTTPException(status_code=503, detail=RUNTIME_UNAVAILABLE) from None


@router.get("/api/yolo/cameras/{camera_id}/preview", include_in_schema=False)
def camera_preview(camera_id: str):
    identity = _camera_id(camera_id)
    config = _load(identity)
    if config.kind not in ("USB", "RTSP") or _runtime is None:
        raise HTTPException(status_code=404, detail=NO_PREVIEW)
    try:
        image = _runtime.preview(str(identity))
    except Exception:
        raise HTTPException(status_code=503, detail=RUNTIME_UNAVAILABLE) from None
    if not image:
        raise HTTPException(status_code=404, detail=NO_PREVIEW)
    return Response(
        content=image,
        media_type="image/jpeg",
        headers={"Cache-Control": "no-store"},
    )
