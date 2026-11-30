"""Idempotent development-only seed for the local MediaMTX RTSP demo."""

import os
from uuid import NAMESPACE_URL, uuid5

from camera_control.configuration import CameraConfiguration, CameraPolicy, CameraSecrets
from camera_control.repository import CameraRepository


DEMO_NAME = "Demo RTSP Camera"
DEMO_CAMERA_ID = uuid5(NAMESPACE_URL, "stockvision:local-rtsp-demo:v1")
DEFAULT_MEDIAMTX_IP = "172.30.253.2"


def demo_url():
    host = os.getenv("RTSP_DEMO_MEDIAMTX_IP", DEFAULT_MEDIAMTX_IP)
    return f"rtsp://{host}:8554/demo"


def seed_demo_camera(repository=None):
    """Create the demo profile if absent; never overwrite or change a chosen default."""
    repository = repository or CameraRepository()
    policy = CameraPolicy.from_environment()
    secrets = CameraSecrets()
    source = demo_url()
    config = CameraConfiguration.prepare(
        {"name": DEMO_NAME, "kind": "RTSP", "rtsp_url": source},
        policy, secrets,
    )

    existing = repository.get(DEMO_CAMERA_ID)
    if existing:
        if (
            existing.get("name") != DEMO_NAME
            or existing.get("kind") != "RTSP"
        ):
            raise ValueError("The fixed demo profile ID is occupied")
        if (existing.get("rtsp_host"), existing.get("rtsp_port")) != (
            config.rtsp_host, config.rtsp_port,
        ):
            existing = repository.replace(
                DEMO_CAMERA_ID, existing["revision"], config,
            )
        created = False
    else:
        conflicting_name = next(
            (row for row in repository.list()
             if row.get("name") == DEMO_NAME and row.get("id") != DEMO_CAMERA_ID),
            None,
        )
        if conflicting_name:
            raise ValueError("A different camera already uses the demo profile name")
        row = repository.create(config, identity=DEMO_CAMERA_ID)
        profile_id = row["id"]
        created = True

    profile_id = DEMO_CAMERA_ID if existing else profile_id
    default_id = repository.default_id()
    selected_as_default = default_id != profile_id
    if selected_as_default:
        repository.set_default(profile_id)
    return {
        "created": created,
        "camera_id": str(profile_id),
        "selected_as_default": selected_as_default,
    }


if __name__ == "__main__":
    try:
        from dotenv import load_dotenv
        from pathlib import Path

        load_dotenv(Path(__file__).resolve().parents[3] / ".env")
        result = seed_demo_camera()
    except Exception:
        raise SystemExit("Development camera seed failed; check local camera configuration.")
    print(
        "Demo RTSP Camera "
        + ("created" if result["created"] else "already exists")
        + (", set as default." if result["selected_as_default"] else ".")
        + f" Profile ID: {result['camera_id']}."
    )
