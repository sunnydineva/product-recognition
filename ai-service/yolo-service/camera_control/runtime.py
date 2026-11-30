"""Unexposed single-owner runtime. Legacy/browser adapters are not installed yet."""

from dataclasses import dataclass, field
import fcntl
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import threading
from uuid import uuid4

from camera_control.configuration import CameraPolicy, CameraSecrets
from camera_control.results import ResultStore


class CameraRuntimeError(RuntimeError):
    pass


@dataclass
class Session:
    camera_id: str
    token: str
    source_key: tuple = field(repr=False)
    directory: Path
    process: object = field(default=None, repr=False)
    operation: threading.Lock = field(default_factory=threading.Lock, repr=False)
    mode: str = "start"


class CameraRuntime:
    def __init__(self, root, policy=None, secrets=None, process_factory=None):
        self.policy = policy or CameraPolicy.from_environment()
        self.secrets = secrets or CameraSecrets()
        self.root = Path(root).absolute()
        self.root.mkdir(mode=0o700, parents=True, exist_ok=True)
        if self.root.is_symlink() or self.root.stat().st_uid != os.getuid():
            raise CameraRuntimeError("Unsafe camera runtime directory")
        os.chmod(self.root, 0o700)
        fd = os.open(self.root / "owner.lock", os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600)
        self.owner = os.fdopen(fd, "w")
        try:
            fcntl.flock(self.owner, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            self.owner.close()
            raise CameraRuntimeError("Camera runtime already owned") from None
        self.process_factory = process_factory or subprocess.Popen
        self.lock = threading.Lock()
        self.sessions = {}
        self.browser_leases = {}
        self.completed_results = {}
        self.closed = False

    def _reserve(self, camera_id, config, mode):
        source = config.capture_source(self.policy, self.secrets)
        # Reserve whole RTSP endpoint: paths/credentials cannot bypass ownership.
        key = (config.kind, config.usb_index) if config.kind == "USB" else (
            config.kind, config.rtsp_host, config.rtsp_port)
        with self.lock:
            if self.closed:
                raise CameraRuntimeError("Camera runtime is closed")
            if camera_id in self.sessions or any(s.source_key == key for s in self.sessions.values()):
                raise CameraRuntimeError("Camera source is busy")
            if len(self.sessions) + len(self.browser_leases) >= self.policy.active_limit:
                raise CameraRuntimeError("Camera capacity reached")
            directory = Path(tempfile.mkdtemp(prefix="session-", dir=self.root))
            session = Session(
                camera_id, uuid4().hex, key, directory, mode=mode,
            )
            self.sessions[camera_id] = session
            self.completed_results.pop(camera_id, None)
            return session, source

    def _spawn(self, session, source):
        module = "probe_worker" if session.mode == "test" else "session_worker"
        payload = json.dumps({
            "source": source,
            "directory": str(session.directory),
            "parent_pid": os.getpid(),
        }).encode()
        if len(payload) > 8192:
            raise CameraRuntimeError("Camera configuration is too large")
        # A regular anonymous file avoids blocking stdin writes if the child hangs.
        with tempfile.TemporaryFile() as pipe:
            pipe.write(payload)
            pipe.seek(0)
            with self.lock:
                if self.closed or self.sessions.get(session.camera_id) is not session:
                    raise CameraRuntimeError("Camera session was cancelled")
                session.process = self.process_factory(
                    [sys.executable, "-m", f"camera_control.{module}"],
                    cwd=Path(__file__).resolve().parent.parent,
                    stdin=pipe, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                    close_fds=True, pass_fds=(self.owner.fileno(),),
                    start_new_session=True,
                )

    def _release(self, session):
        shutil.rmtree(session.directory, ignore_errors=True)
        with self.lock:
            if self.sessions.get(session.camera_id) is session:
                del self.sessions[session.camera_id]

    def _terminate(self, session, grace):
        process = session.process
        if process is None:
            return False
        forced = False
        if process.poll() is None:
            process.terminate()
        try:
            process.wait(timeout=grace)
        except subprocess.TimeoutExpired:
            forced = True
            process.kill()
            try:
                process.wait(timeout=3)
            except subprocess.TimeoutExpired:
                # Retain reservation/owner lock: never claim released capacity.
                raise CameraRuntimeError("Camera worker could not be reaped") from None
        return forced

    def start(self, camera_id, config):
        session, source = self._reserve(camera_id, config, "start")
        with session.operation:
            try:
                self._spawn(session, source)
            except Exception:
                if session.process is not None:
                    self._terminate(session, 0)
                self._release(session)
                raise CameraRuntimeError("Camera worker could not be started") from None
        return {"status": "starting", "session_id": session.token}

    def test(self, camera_id, config, timeout=20):
        if not 0 < timeout <= 30:
            raise CameraRuntimeError("Invalid probe deadline")
        session, source = self._reserve(camera_id, config, "test")
        with session.operation:
            try:
                self._spawn(session, source)
                try:
                    code = session.process.wait(timeout=timeout)
                except subprocess.TimeoutExpired:
                    self._terminate(session, 0)
                    return {"status": "timeout"}
                return {"status": "ok" if code == 0 else "failed"}
            except CameraRuntimeError:
                raise
            except Exception:
                if session.process is not None:
                    self._terminate(session, 0)
                raise CameraRuntimeError("Camera probe failed") from None
            finally:
                if session.process is None or session.process.poll() is not None:
                    self._release(session)

    def stop(self, camera_id, grace=20):
        if not 0 <= grace <= 30:
            raise CameraRuntimeError("Invalid shutdown deadline")
        with self.lock:
            session = self.sessions.get(camera_id)
        if session is None:
            return {"status": "stopped"}
        with session.operation:
            forced = self._terminate(session, grace)
            finalized = (session.directory / "finalized").exists()
            failed = (forced or session.process is None or session.process.returncode != 0
                      or (session.mode == "start" and not finalized))
            if session.mode == "start":
                with self.lock:
                    self.completed_results[camera_id] = ResultStore.read_directory(
                        session.directory,
                    )
                    while len(self.completed_results) > 32:
                        self.completed_results.pop(next(iter(self.completed_results)))
            self._release(session)
            return {"status": "failed" if failed else "stopped",
                    "finalized": finalized and not failed, "forced": forced}

    def status(self, camera_id):
        with self.lock:
            if any(owner == camera_id for owner in self.browser_leases.values()):
                return {"status": "running", "source": "browser"}
            session = self.sessions.get(camera_id)
            if session is None:
                return {"status": "stopped"}
            process = session.process
            state = "starting" if process is None else (
                "failed" if process.poll() is not None else
                "finalizing" if (session.directory / "finalizing").exists() else
                "testing" if session.mode == "test" else "running")
            return {"status": state, "session_id": session.token}

    def preview(self, camera_id):
        with self.lock:
            session = self.sessions.get(camera_id)
            if session is None or session.mode != "start":
                return None
            try:
                return (session.directory / "preview.jpg").read_bytes()
            except OSError:
                return None

    def acquire_browser(self, camera_id, lease_id):
        with self.lock:
            if self.closed:
                raise CameraRuntimeError("Camera runtime is closed")
            if (lease_id in self.browser_leases or camera_id in self.sessions
                    or camera_id in self.browser_leases.values()):
                raise CameraRuntimeError("Camera source is busy")
            if len(self.sessions) + len(self.browser_leases) >= self.policy.active_limit:
                raise CameraRuntimeError("Camera capacity reached")
            self.browser_leases[lease_id] = camera_id

    def release_browser(self, lease_id):
        with self.lock:
            self.browser_leases.pop(lease_id, None)

    def results(self, camera_id, after=None):
        with self.lock:
            session = self.sessions.get(camera_id)
            if session is None or session.mode != "start":
                snapshot = self.completed_results.get(camera_id)
                if snapshot is None:
                    return None
                state = dict(snapshot)
                events = state.get("recognition_events", [])
                oldest = events[0].get("sequence", 0) if events else state.get("sequence", 0) + 1
                state["recognition_events"] = (
                    events if after is None else [
                        item for item in events
                        if isinstance(item, dict) and item.get("sequence", 0) > after
                    ]
                )
                state["gap"] = after is not None and after < oldest - 1
                return state
            directory = session.directory
        return ResultStore.read_directory(directory, after)

    def close(self):
        with self.lock:
            self.closed = True
            cameras = list(self.sessions)
            self.browser_leases.clear()
        for camera_id in cameras:
            self.stop(camera_id)
        fcntl.flock(self.owner, fcntl.LOCK_UN)
        self.owner.close()
