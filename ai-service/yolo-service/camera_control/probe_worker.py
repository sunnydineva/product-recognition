"""Dedicated subprocess entry point: capture only, no tracker/recognizer cleanup."""

import json
import os
import sys

from camera_control.capture import probe
from camera_control.configuration import CameraPolicy
from camera_control.worker_boot import guard_parent


def main():
    # Parent also redirects OS descriptors, including OpenCV native output.
    payload = json.loads(sys.stdin.buffer.read(8193))
    guard_parent(payload["parent_pid"])
    os.environ["OPENCV_FFMPEG_CAPTURE_OPTIONS"] = "rtsp_transport;tcp"
    import cv2

    probe(payload["source"], CameraPolicy.from_environment(), cv2)


if __name__ == "__main__":
    try:
        main()
    except Exception:
        sys.exit(1)
