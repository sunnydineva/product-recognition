"""Capture boundary shared by managed USB and RTSP workers."""

from urllib.parse import urlsplit, urlunsplit

from camera_control.configuration import CameraConfigurationError, CameraPolicy


RTSP_OPEN_TIMEOUT_MS = 5_000
RTSP_READ_TIMEOUT_MS = 5_000
RTSP_OPEN_ATTEMPTS = 3
RTSP_READ_ATTEMPTS = 3


def pinned_rtsp_source(source, policy, resolver=None):
    """Validate and normalize an allowlisted literal IP endpoint.

    Literal IP URLs intentionally avoid DNS rebinding. ``resolver`` remains an
    optional compatibility seam for offline callers; RTSP hostnames are rejected.
    OpenCV/FFmpeg may follow server redirects, which this function cannot constrain.
    """
    policy.require_rtsp_enabled()
    host, port = policy.check_rtsp(source)
    parsed = urlsplit(source)
    userinfo = parsed.netloc.rsplit("@", 1)[0] + "@" if "@" in parsed.netloc else ""
    authority = f"[{host}]" if ":" in host else host
    return urlunsplit(("rtsp", f"{userinfo}{authority}:{port}",
                       parsed.path, parsed.query, ""))


def _release(capture):
    if capture is not None:
        try:
            capture.release()
        except Exception:
            pass


def open_capture(source, policy, cv2):
    if isinstance(source, str):
        pinned_source = pinned_rtsp_source(source, policy)
        try:
            params = [
                cv2.CAP_PROP_OPEN_TIMEOUT_MSEC, RTSP_OPEN_TIMEOUT_MS,
                cv2.CAP_PROP_READ_TIMEOUT_MSEC, RTSP_READ_TIMEOUT_MS,
            ]
            backend = cv2.CAP_FFMPEG
        except AttributeError:
            raise CameraConfigurationError("RTSP timeouts are unavailable") from None

        for _ in range(RTSP_OPEN_ATTEMPTS):
            capture = None
            try:
                capture = cv2.VideoCapture(pinned_source, backend, params)
                if capture.isOpened():
                    return capture
            except Exception:
                pass
            _release(capture)
        raise CameraConfigurationError("Camera could not be opened")

    policy.check_usb(source)
    capture = cv2.VideoCapture(source)
    if not capture.isOpened():
        _release(capture)
        raise CameraConfigurationError("Camera could not be opened")
    return capture


def read_frame(capture, attempts=1):
    """Read with finite retries; each RTSP read has the configured FFmpeg timeout."""
    for _ in range(attempts):
        try:
            success, frame = capture.read()
            if success and frame is not None and getattr(frame, "size", 1):
                return frame
        except Exception:
            continue
    raise CameraConfigurationError("Camera returned no frame")


def probe(source, policy, cv2):
    capture = open_capture(source, policy, cv2)
    try:
        read_frame(capture, RTSP_READ_ATTEMPTS if isinstance(source, str) else 1)
    finally:
        _release(capture)
