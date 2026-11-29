# Managed cameras — configuration, runtime and temporary management exposure

## Management exposure (temporary, UNAUTHENTICATED)

`camera_control/management.py` now wires the approved management surface into
`api.py`:

- `GET/POST /api/yolo/cameras`, `PATCH/DELETE /api/yolo/cameras/{id}` — CRUD
  using `CameraConfiguration.prepare` and revision-checked repository calls.
  Public responses whitelist metadata only; ciphertext, RTSP URLs and
  credentials are never returned.
- `POST /api/yolo/cameras/{id}/start|stop|test`,
  `GET /api/yolo/cameras/{id}/status|preview` — server sessions go through
  `CameraRuntime`; BROWSER start returns `{"status":"awaiting_browser",
  "page":"/camera"}` without reserving capture. RTSP uses the same managed
  tracking worker as USB when the explicit development opt-in is enabled.
- `GET /camera-management` and `/camera-management.js` — Bulgarian management
  page. It states that the link is **not protection**, RTSP defaults off, and
  redirect SSRF risk requires verified system egress isolation before production.
- `CAMERA_RUNTIME_DIR` selects the private runtime root. It defaults to
  `yolo-service/camera-runtime/`. The runtime singleton and owner lock are
  created lazily on the first start/test request; importing the router creates
  nothing.
- Legacy and managed server capture share one explicit guard: legacy
  `/api/yolo/camera/start` returns 409 while a managed reservation exists, and
  managed start/test return 409 while the legacy worker is running. A shared
  in-process lock serializes the check-and-reserve step, and managed
  patch/delete take the same lock before checking for an active session. Browser
  WebSocket sessions remain client-local and unmanaged in this phase.
- Storage failures map to a fixed 503; runtime/policy failures map to fixed
  409/503 messages. No exception text, SQL, driver output or source URL is
  placed in a response.

**Risk:** this interface is intentionally unauthenticated. Restrict ingress
(for example with Cloudflare Access) until authentication is added. A link
inside “API документация” is discoverability only.

**Not verified here:** the V5 migration was not applied, no live database or
real camera capture was exercised. Tests use mocked repository/runtime and
OpenCV/network boundaries only.

## Runtime foundation (internal)

`runtime.py`, `capture.py`, `probe_worker.py`, `session_worker.py` and
`worker_boot.py` provide a Linux-only runtime. The management routes use it for
USB start/test/stop; legacy manager, PID file, preview and browser routes keep
their existing behavior. No import constructs an owner or launches a worker.
Do not claim global ownership across API processes until every adapter uses the
same runtime root.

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
  Default deadline is 5 seconds (maximum 30); timeout requests termination,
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
  uses SIGTERM. No live process/signal/capture verification was performed.
- RTSP validation requires a literal IPv4/IPv6 address, an exact allowlisted
  IP:port, and rejects loopback/link-local/unspecified/multicast/reserved/known
  metadata and shared-address space. Private LAN camera addresses remain usable.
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

Remaining exposure gates: browser gesture handling, bounded browser event
transport and session track history, readiness/error reporting (a spawned
process is not a ready camera), and API lifecycle cleanup. RTSP additionally
requires verified system egress isolation for any production/external use.
Legacy and managed server capture are guarded in both directions,
but browser sessions are still client-local and unmanaged. Runtime `close()` is
explicit; callers must retain the owner lock when cleanup raises. Shutdown can
take the sum of bounded per-session deadlines. STOP racing a probe waits for its
bounded probe operation before taking the session operation lock.

The management routes and page are installed, but the migration and live
capture paths were not executed in this change. Treat them as code-reviewed
interfaces, not as proof of operational readiness. New policy settings now
constrain managed start/test, but legacy routes still use their existing
implementation. Do not rely on the management page as an access-control layer.

## Persistence and configuration

AI owns `database/migrations/V5__create_camera_configurations.sql`, using the
existing AI Flyway mount/database, not inventory Flyway. Apply it only through
the operator's reviewed migration procedure; nothing applies it on import or
opens a database connection at startup. Configuration stores BROWSER, USB or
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
  empty denies all. Example `192.168.1.20:554,[2001:db8::10]:8554`.
  DNS names, wildcard, path, userinfo or implicit port are rejected. Only
  `rtsp://` URLs with an allowlisted IP:port are accepted.
- `CAMERA_MAX_ACTIVE`: default 1, accepted range 1–32. Counts managed
  start/test reservations together; browser sessions remain client-local and
  are not yet counted.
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
Literal IPs avoid DNS rebinding for the configured endpoint, but RTSP redirect
destinations are not constrained by this OpenCV/FFmpeg stack. No redirect safety
is claimed. **System-level egress isolation is mandatory before production or
external users; until implemented and verified, leave RTSP disabled.** Do not
pass a decrypted source via argv, logs, status or preview URLs.

## Pending phases / acceptance gates

1. Single manager ownership across API processes; shared global capacity and
   exclusive source reservations for start/test; no duplicate USB/RTSP capture.
2. Isolated per-session trackers/previews; headless server workers; bounded
   queues, worker deadlines and cleanup; capture-only test subprocess importing
   no tracker/recognizer and publishing no inventory event.
3. Browser profile start needs a client gesture, not server `VideoCapture`.
   Integrate legacy browser/server flows explicitly, preserving response shapes.
4. STOP releases capture and **finalizes pending best crops**. Recognition can
   publish DECREASE after capture stops. Expose finalizing/failure states;
   hard-kill timeout must not be reported as successful complete finalization.
5. CRUD `/api/yolo/cameras`, start/stop/test/status/preview and the
   `/camera-management` page are implemented with offline regression tests.
    The V5 migration, live database and real USB/RTSP capture remain unverified.
    RTSP is development-only; system egress isolation remains a mandatory
    production/external-user gate.

## Exposure and deferred menu patch

The approved initial management interface is **UNAUTHENTICATED**. A link hidden
under “API документация” is discoverability only, **not security**. Operators
will configure Cloudflare Access separately. This change does not create or
assume any Access policy. Restrict ingress until that protection is verified.

The new page includes this link inside its own API документация `<details>`.
The coordinator should still add the same link **inside the existing API
документация `<details>`**, next to YOLO API, in
`inventory-service/src/main/resources/static/ui/index.html` and
`ai-service/yolo-service/enrollment/static/index.html` (and any other shared
menu copies they own). Do not add it to main navigation:

```html
<a href="/camera-management">Управление на камери</a>
```

Those files and existing camera/enrollment Bulgarian copy are untouched here.
