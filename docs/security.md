# Camera management and RTSP security

This file holds operator/developer security details. Customer-facing pages
intentionally keep concise setup hints and do not describe deployment
internals.

## Access and deployment

The camera-management API and `/camera` are application-level unauthenticated.
In the current personal development deployment, Cloudflare Access is the
ingress gate. Access only protects requests that traverse that tunnel; it is
not application authentication, does not protect direct service ports, and
does not restrict server egress. Do not remove or broaden the Access policy.

RTSP is a personal-development/testing feature. `CAMERA_RTSP_ENABLED` defaults
to `0`; enabling it is not authorization for production or other external
users. Before any such use, implement and verify OS/network egress isolation
that also constrains redirected connections. This repository does not
implement or verify that isolation. Do not disable a host firewall to test.

OpenCV/FFmpeg may follow RTSP redirects. The application validates and pins
the initial destination but cannot constrain redirect targets, so redirects
may bypass the initial IP allowlist and create SSRF exposure. The IP checks,
timeouts, Cloudflare Access and application allowlist are not an SSRF
sandbox. Do not claim redirect safety.

## RTSP URL and IP allowlist

RTSP URLs and operator settings accept literal IPv4/IPv6 addresses only;
hostnames, wildcards, userinfo in the allowlist and implicit ports are
rejected. The configured destination must be an exact IP:port pair. Existing
loopback, link-local, unspecified, multicast, reserved, metadata and shared
address exclusions remain active; private camera IPs can be explicitly
allowlisted.

The development test source is local Docker MediaMTX plus FFmpeg. It lives on
a dedicated bridge network with static MediaMTX address
`172.30.253.2:8554`; neither service publishes a host/LAN port. FFmpeg reads a
user-supplied file from `demo/videos/` through a read-only bind mount, loops it,
and publishes RTSP over TCP to MediaMTX. The host YOLO service connects directly
to `rtsp://172.30.253.2:8554/demo`, and local `.env` allowlists only
`172.30.253.2:8554`. Verify the chosen subnet does not overlap local Docker or
host routes before starting the profile. Do not add `ports:`, alter the system
firewall, or change Cloudflare Access.

`RTSP_DEMO_VIDEO_DIR` selects the host directory and
`RTSP_DEMO_VIDEO_FILE` its filename. The directory is mounted read-only. To
change the file path, recreate the FFmpeg container; no image rebuild is
needed. Put a user-provided MP4 in the configured directory. The application
does not use public streams for this demo.

## Required settings

- `CAMERA_RTSP_ENABLED`: exactly `1` for personal testing; default `0`.
- `CAMERA_RTSP_ALLOWLIST`: exact comma-separated IP:port pairs. Empty denies
  all destinations. Local development uses `172.30.253.2:8554` only.
- `RTSP_DEMO_MEDIAMTX_IP`: static private bridge address used by MediaMTX and
  the local demo seed; default `172.30.253.2`.
- `RTSP_DEMO_VIDEO_DIR` and `RTSP_DEMO_VIDEO_FILE`: host mount directory and
  file name for the FFmpeg source.
- `CAMERA_CREDENTIAL_KEY`: a Fernet key held in operator secret storage,
  separate from the database password. The complete URL, including path and
  credentials, is encrypted at rest. Missing/invalid keys fail closed. Loss
  makes saved encrypted sources unrecoverable; rotation requires a reviewed
  decrypt/re-encrypt operation.
- `CAMERA_RUNTIME_DIR`: one shared local-filesystem path for all API workers
  that may manage cameras. The default is `yolo-service/camera-runtime`.
- `CAMERA_MAX_ACTIVE`: managed capture/probe and browser leases share this
  capacity; default `1`.

Generate a key locally only when configuring a new environment:

```sh
python -c 'from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())'
```

Never log, commit, paste into tickets, or return the key or a full credentialed
URL. Public responses expose only redacted profile metadata. Keep root `.env`,
model weights, database credentials and generated camera artifacts out of git.

## Recognition side effects and local verification

A successful DINOv2 match normally attempts to publish a Kafka
`DECREASE`-by-one event. The Demo RTSP profile uses the same RecognitionPipeline
and event publishing behavior as other camera profiles. Each matched product
may decrease inventory by one; unknown results do not publish a decrease.
Camera-based verification must be brief, supervised and use only the seeded
local MediaMTX profile. The standalone saved-crop HTTP example is a separate
manual operation, is not a dry-run, and must not be invoked for this workflow.

Live camera checks should be brief, manually started, and stopped after
verification. Check the returned status, frame dimensions, preview, and
recognition events independently. A successful camera frame does not prove
YOLO tracking, DINOv2 recognition, Kafka delivery, or authoritative warehouse
inventory. Inspect any inventory event/quantity change produced by a matched
demo track and stop the camera promptly after the controlled test.

Start the local RTSP source after placing the user-provided file at
`demo/videos/demo-camera.mp4`:

```sh
docker compose --profile rtsp-demo up -d
```

`RTSP_DEMO_VIDEO_DIR` selects the read-only-mounted host directory and
`RTSP_DEMO_VIDEO_FILE` its path inside it. Recreate the FFmpeg container after
changing either value; rebuilding the image is unnecessary.

The development demo seed uses a stable ID and upserts only that managed demo
row. It refuses to take over another profile with the same name, preserves all
other profiles, and selects the demo as the global default. The profile
requires the development settings and camera database migrations to be present.
