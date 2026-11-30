# Managed cameras — configuration, runtime and temporary management exposure

## Management exposure (temporary, UNAUTHENTICATED)

`camera_control/management.py` now wires the approved management surface into
`api.py`:

- `GET/POST /api/yolo/cameras`, `PATCH/DELETE /api/yolo/cameras/{id}` — CRUD
  using `CameraConfiguration.prepare` and revision-checked repository calls.
  `GET/POST /api/yolo/cameras/default` reads/sets the singleton global default;
  a profile delete clears the reference through `ON DELETE SET NULL`.
  Public responses whitelist metadata only; ciphertext, RTSP URLs and
  credentials are never returned.
- `POST /api/yolo/cameras/{id}/start|stop|test`,
  `GET /api/yolo/cameras/{id}/status|preview` — server sessions go through
  `CameraRuntime`; BROWSER start returns `{"status":"awaiting_browser",
  "page":"/camera"}` without reserving capture. RTSP uses the same managed
  tracking worker as USB when the explicit development opt-in is enabled.
- `GET /camera-management` and `/camera-management.js` — Bulgarian management
  page. The global default can be a saved server profile or the virtual
  browser-camera source; RTSP defaults off outside local development.
- `CAMERA_RUNTIME_DIR` selects the private runtime root. It defaults to
  `yolo-service/camera-runtime/`. The runtime singleton and owner lock are
  created lazily on the first start/test request; importing the router creates
  nothing.
- Legacy and managed server capture share one explicit guard: legacy
  `/api/yolo/camera/start` returns 409 while a managed reservation exists, and
  managed start/test return 409 while the legacy worker is running. A shared
  in-process lock serializes the check-and-reserve step, and managed
  patch/delete/default changes take the same lock before checking for activity.
  Browser WebSocket sessions reserve the same runtime owner and
  `CAMERA_MAX_ACTIVE` capacity as server sessions; disconnect/stop releases
  the lease. Default changes are refused while any browser or server session
  is active.
- `/camera` reads the global default from management. A null default selects
  the local browser camera; a saved USB/RTSP default selects server capture.
  There is no profile selector on this page. Browser capture is opened only
  after an explicit Start click and sends JPEG frames through the preserved
  `/api/yolo/camera/ws` contract. USB/RTSP use the server worker and
  bounded no-store preview/result endpoints. Both paths use the same
  `RecognitionPipeline` for BGR tracking, crops and recognition.
- Server workers atomically publish a private latest preview and a bounded
  latest-result snapshot. Recognition events use a fixed 100-entry sequence
  ring; clients are told when their cursor fell behind. Result JSON is capped
  at 256 KiB and excludes source/credential fields.
- Storage failures map to a fixed 503; runtime/policy failures map to fixed
  409/503 messages. No exception text, SQL, driver output or source URL is
  placed in a response.

**Risk:** this interface is intentionally unauthenticated. Restrict ingress
(for example with Cloudflare Access) until authentication is added. A link
inside “API документация” is discoverability only.

**Local dev verification (2026-11-29):** AI Flyway V5/V6 were applied to the
development database. The local MediaMTX RTSP source connected over TCP,
decoded frames, and the managed worker published preview/results and finalized
on Stop. DINOv2 returned a match and the inventory consumer recorded one
DECREASE. No Cloudflare Access or system firewall rules were changed.

## Runtime foundation (internal)

`runtime.py`, `capture.py`, `probe_worker.py`, `session_worker.py` and
`worker_boot.py` provide a Linux-only managed runtime for USB/RTSP start,
test/stop, and browser leases. The legacy camera route retains its existing
worker and shares the in-process capacity guard. No import constructs an owner
or launches a worker. All API workers must use the same `CAMERA_RUNTIME_DIR`;
its OS owner lock prevents competing managed runtimes, and CRUD/default
mutations fail closed if another process holds that lock.

- `CameraRuntime(root)` holds a nonblocking `flock` on `root/owner.lock`.
  Every future adapter/API process must use **one identical, operator-owned
  root**; different roots are not mutually exclusive. The private root should
  be on a local filesystem, not NFS. Child processes inherit the lock descriptor,
  preventing a second owner while an orphan is still alive. No old PID is read
  or signaled; no stale worker is adopted or automatically resumed.
- Reservations cover camera ID, source and capacity, including probes. USB
  aliases reserve the same index; RTSP reserves the whole configured host/port,
  not individual URLs. Dead workers retain reservations until explicit stop.
- Sources travel through an anonymous temporary file as stdin, never argv.
  Child stdout/stderr go to `/dev/null`, including native diagnostics.
  Private randomized session directories contain separate previews. Preview
  images are capped at 2 MiB; preview data is unannotated in this internal worker.
- Probes use a **separate entry point with no tracking/recognition imports**.
  Default deadline is 20 seconds (maximum 30); timeout requests termination,
  kills and reaps within a further 3 seconds. They never instantiate a session,
  flush crops or publish events. If reaping fails, capacity stays reserved.
- Tracking workers instantiate a fresh existing `BrowserCameraSession`, with
  isolated model/tracker/crop state and recognition backpressure (8 outstanding
  jobs). SIGTERM stops frame intake; capture is released before pending crops
  are finalized. Parent default grace is 20 seconds (maximum 30), followed by
  kill/reap within 3 seconds. Forced/incomplete shutdown reports failure and
  `finalized: false`, not successful finalization. Finalization may still publish
  DECREASE **after capture stops**; a forced kill can lose unfinished work.
- Owner death uses Linux `PR_SET_PDEATHSIG(SIGKILL)` with a parent-PID race
  check. This abnormal path cannot guarantee crop finalization. Normal stop
  uses SIGTERM. A local capture/start/stop smoke test passed; owner-death
  signaling was not exercised.
- RTSP accepts literal IPv4/IPv6 addresses only; DNS hostnames are rejected.
  Exact IP:port entries are required in `CAMERA_RTSP_ALLOWLIST`. Loopback/link-local/
  unspecified/multicast/reserved/known metadata and shared-address space are
  rejected. Private LAN camera addresses remain usable.
  OpenCV/FFmpeg receives finite open/read timeouts; failed open/read operations
  have a bounded three attempts and failed capture objects are released.
- `CAMERA_RTSP_ENABLED=1` is a **personal-development/testing-only opt-in**;
  default `0` blocks RTSP start/test. The URL is passed to the existing shared
  recognition worker, not a new capture-only runtime. RTSP redirects are not
  constrained by OpenCV/FFmpeg. Literal IP validation and timeouts do **not**
  make redirect targets safe and do not eliminate SSRF.

**Mandatory production gate:** system-level network egress isolation is required
before production or external users. Keep `CAMERA_RTSP_ENABLED=0` until an
operator has implemented and verified an OS/network egress policy that also
constrains redirected connections. This repository does not implement or verify
that isolation. Cloudflare Access only gates ingress and is not egress isolation.

Remaining exposure gates: readiness/error reporting (a spawned process is not
necessarily a ready camera) and the unauthenticated management surface. RTSP additionally
requires verified system egress isolation for any production/external use.
Legacy and managed server capture are guarded in both directions. Browser
leases count against the same runtime capacity, but browser capture itself
remains local to the user device. Runtime `close()` is explicit; callers must
retain the owner lock when cleanup raises. Shutdown can
take the sum of bounded per-session deadlines. STOP racing a probe waits for its
bounded probe operation before taking the session operation lock.

Migrations and live camera paths are operator-managed and must be verified in
each target environment. V5/V6 are applied in the current development
database. RTSP checks apply to managed capture; the legacy camera route keeps
its existing implementation. The management page is not an access-control
layer.

## Persistence and configuration

A repository owner applies AI migrations through the existing AI Flyway
mount/database, not inventory Flyway. V5 creates camera profiles; V6 creates
the singleton default-profile reference. Both were applied to the current dev
database via the project's Flyway compose service; nothing applies them on
import or opens a database connection at startup. Configuration stores BROWSER, USB or
RTSP profiles, never running state. Startup must remain manual, without resume.

The repository uses existing `DATABASE_URL` and psycopg with bounded connect,
statement and lock timeouts. Public projections omit encrypted sources.
Replacement/deletion require an expected revision; stale/missing rows conflict.
Full replacement of an RTSP configuration must resupply its URL. Management
routes validate with `CameraConfiguration.prepare` and check revision values;
database revision checks do not prevent capture races, so active sessions are
also rejected before mutation/deletion.

Settings in root `.env.example`:

- `CAMERA_USB_INDICES`: comma-separated server device indices; empty denies all.
- `CAMERA_RTSP_ENABLED`: must be exactly `1` to enable RTSP, default `0`.
  Keep disabled except for personal development/testing. It is not a production
  safety switch; verify system egress isolation first.
- `CAMERA_RTSP_ALLOWLIST`: comma-separated **exact literal IP:port pairs**;
  empty denies all. Hostnames, wildcard, path, userinfo or implicit port are
  rejected. This development repository uses a local MediaMTX RTSP source;
  hostnames and public RTSP streams are not used for the demo.
- `CAMERA_MAX_ACTIVE`: default 1, accepted range 1–32. Counts managed
  start/test reservations and active browser WebSocket leases together.
- `CAMERA_RUNTIME_DIR`: optional private runtime root for the lazy managed
  runtime; defaults to `yolo-service/camera-runtime/`. It must be on a local
  filesystem owned by the service user.
- `CAMERA_CREDENTIAL_KEY`: separate Fernet key, not a database password.
  `cryptography` and `psycopg[binary]` are direct requirements. Generate a key
  offline with the command in `.env.example`. Keep it in operator secret
  storage, separately backed up from the DB. Loss makes saved sources
  unrecoverable. Rotation requires a separately reviewed decrypt/re-encrypt
  procedure; replacing the key alone will not rotate existing ciphertext.

The **whole RTSP URL** is encrypted (userinfo, path and query can all hold
credentials), even for a URL without a password. Missing/invalid keys fail
closed before persistence. Public metadata includes name, kind, host and port,
not URL or ciphertext. Operators must not put passwords in camera names.
Configuration errors never echo the input or driver diagnostics.

IP allowlisting and private-network checks are validation, not an SSRF sandbox.
RTSP redirects are not constrained by OpenCV/FFmpeg. No redirect safety is
claimed. **System-level egress isolation is mandatory before production or
external users; until implemented and verified, leave RTSP disabled.** Do not
pass a decrypted source via argv, logs, status or preview URLs.

## Security and operational notes

Access boundaries, RTSP/redirect limitations, environment settings, local
MediaMTX setup and recognition side effects are documented in
[`docs/security.md`](../../../docs/security.md). Do not put these infrastructure
warnings back into customer-facing UI copy.

For the local RTSP source, place the user-provided video at
`demo/videos/demo-camera.mp4` (or set `RTSP_DEMO_VIDEO_DIR` and
`RTSP_DEMO_VIDEO_FILE` in ignored root `.env`), then run:

```sh
docker compose --profile rtsp-demo up -d
```

Only the RTSP demo containers join their dedicated private bridge; no RTSP port
is published to the host/LAN. The video directory is mounted read-only.
Changing the configured video path requires recreating the FFmpeg container,
not rebuilding its image.
