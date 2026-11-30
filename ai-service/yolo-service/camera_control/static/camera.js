const camera = document.getElementById("camera");
const statusText = document.getElementById("status");

const startCameraButton = document.getElementById("startCamera");
const stopCameraButton = document.getElementById("stopCamera");
const managedPreview = document.getElementById("managedPreview");

const overlay = document.getElementById("overlay");
const overlayContext = overlay.getContext("2d");

const captureCanvas = document.createElement("canvas");
const captureContext = captureCanvas.getContext("2d");

let stream = null;
let socket = null;
let cameraRunning = false;
let frameTimer = null;
let resultDeadlineTimer = null;
let waitingForResults = false;
let managedTimer = null;
let managedObjectUrl = null;
let activeProfile = null;
let activeMode = null;
let eventSequence = 0;
let browserEventSequence = 0;
let browserEventGap = false;
let managedStopping = false;
let pageLeaving = false;

const RESULT_DEADLINE_MS = 120000;
const BROWSER_DEFAULT = {id: null, kind: "BROWSER"};

// Updates arrive with existing frame responses; never send frames from here.
const recognitionRows = new Map();
const pendingTracks = new Set();
const recognitionBody = document.getElementById("recognitionResults");
const recognitionLabels = {
    sent: "Изпратено",
    matched: "Разпознато",
    unknown: "Непознато",
    error: "Грешка",
};

const hasOwn = (object, key) => Object.prototype.hasOwnProperty.call(object, key);

function clearElement(node) {
    while (node.firstChild) node.removeChild(node.firstChild);
}

function closeSocket() {
    clearTimeout(resultDeadlineTimer);
    resultDeadlineTimer = null;
    waitingForResults = false;
    pendingTracks.clear();
    if (socket) {
        socket.close();
        socket = null;
    }
}

function finishResultWait() {
    const wasWaiting = waitingForResults;
    closeSocket();
    if (wasWaiting && !cameraRunning) {
        activeMode = null;
        startCameraButton.disabled = false;
        stopCameraButton.disabled = true;
        statusText.textContent = "Камерата е спряна.";
    }
}

function armResultWait() {
    if (waitingForResults && pendingTracks.size > 0) {
        statusText.textContent = "Изчакване на резултатите…";
    }
}

function renderRecognitionEvents(events, reset = false) {
    let changed = reset;
    for (const event of Array.isArray(events) ? events : []) {
        if (!event || !Number.isInteger(event.track_id) ||
            !hasOwn(recognitionLabels, event.status)) continue;
        changed = true;
        if (event.status === "sent") pendingTracks.add(event.track_id);
        else pendingTracks.delete(event.track_id);
        recognitionRows.delete(event.track_id);
        recognitionRows.set(event.track_id, event);
        if (recognitionRows.size > 50) {
            recognitionRows.delete(recognitionRows.keys().next().value);
        }
    }
    if (!changed) return;
    clearElement(recognitionBody);
    if (recognitionRows.size === 0) {
        const row = document.createElement("tr");
        const cell = document.createElement("td");
        cell.colSpan = 7;
        cell.textContent = "Все още няма изпратени обекти.";
        row.appendChild(cell);
        recognitionBody.appendChild(row);
        return;
    }
    for (const event of [...recognitionRows.values()].reverse()) {
        const row = document.createElement("tr");
        row.className = `recognition-${event.status}`;
        const date = new Date(event.time);
        const matched = event.status === "matched";
        const values = [
            event.track_id,
            matched && typeof event.sku === "string"
                ? event.sku.slice(0, 256) : "—",
            matched && typeof event.name === "string"
                ? event.name.slice(0, 255) : "—",
            matched && typeof event.note === "string"
                ? event.note.slice(0, 2000) : "—",
            matched && Number.isFinite(event.similarity)
                ? `${(event.similarity * 100).toFixed(1)}%` : "—",
            recognitionLabels[event.status],
            Number.isNaN(date.getTime()) ? "—" : date.toLocaleTimeString("bg-BG"),
        ];
        for (const value of values) {
            const cell = document.createElement("td");
            cell.textContent = String(value);
            row.appendChild(cell);
        }
        recognitionBody.appendChild(row);
    }
}

// ---------- Tracking ----------

function connectTracking() {
    closeSocket();
    recognitionRows.clear();
    renderRecognitionEvents([], true);
    browserEventSequence = 0;
    browserEventGap = false;
    const protocol = location.protocol === "https:" ? "wss:" : "ws:";

    const endpoint = `${protocol}//${location.host}/api/yolo/camera/ws`;
    const cameraQuery = activeProfile && activeProfile.id
        ? `?camera_id=${encodeURIComponent(activeProfile.id)}` : "";
    socket = new WebSocket(`${endpoint}${cameraQuery}`);

    const currentSocket = socket;

    currentSocket.addEventListener("open", () => {
        if (!cameraRunning || socket !== currentSocket) return;

        statusText.textContent = "Камерата работи.";
        sendFrame(currentSocket);
    });

    currentSocket.addEventListener("message", event => {
        if (socket !== currentSocket) return;

        try {
            const result = JSON.parse(event.data);
            const events = result.recognition_events;

            if (result.gap === true) browserEventGap = true;
            for (const item of Array.isArray(events) ? events : []) {
                if (!Number.isInteger(item.sequence)) continue;
                if (browserEventSequence && item.sequence > browserEventSequence + 1) {
                    browserEventGap = true;
                }
                browserEventSequence = Math.max(browserEventSequence, item.sequence);
            }

            if (Array.isArray(events) && events.length) {
                renderRecognitionEvents(events);
                armResultWait();
            }

            // Late results still arrive after the camera stops; keep them.
            if (!cameraRunning) return;

            if (result.error) {
                statusText.textContent = "Кадърът не може да бъде обработен.";
            } else if (Array.isArray(result.detections)) {
                const count = result.detections.length;

                statusText.textContent =
                    `${browserEventGap ? "Липсват резултати. " : ""}` +
                    `Камерата работи. Открити обекти: ${count}`;

                drawDetections(result);
            }
            // Event-only messages have no detections; keep the frame loop.
        } catch (error) {
            console.error("Tracking response error:", error);
            statusText.textContent = "Кадърът не може да бъде обработен.";
            return;
        }

        frameTimer = setTimeout(() => {
            sendFrame(currentSocket);
        }, 100);
    });


    currentSocket.addEventListener("close", () => {
        if (waitingForResults && socket === currentSocket) {
            finishResultWait();
        } else if (cameraRunning && socket === currentSocket) {
            statusText.textContent = "Връзката е прекъсната.";
        }
    });

    currentSocket.addEventListener("error", () => {
        if (cameraRunning && socket === currentSocket) {
            statusText.textContent = "Грешка във WebSocket връзката.";
        }
    });
}

function sendFrame(currentSocket) {
    if (
        !cameraRunning ||
        socket !== currentSocket ||
        currentSocket.readyState !== WebSocket.OPEN ||
        camera.videoWidth === 0
    ) {
        return;
    }

    const scale = Math.min(1, 640 / camera.videoWidth);

    captureCanvas.width = Math.round(camera.videoWidth * scale);
    captureCanvas.height = Math.round(camera.videoHeight * scale);

    captureContext.drawImage(
        camera,
        0,
        0,
        captureCanvas.width,
        captureCanvas.height
    );

    captureCanvas.toBlob(async blob => {
        if (
            !blob ||
            !cameraRunning ||
            socket !== currentSocket ||
            currentSocket.readyState !== WebSocket.OPEN
        ) {
            return;
        }

        try {
            const bytes = await blob.arrayBuffer();

            if (
                cameraRunning &&
                socket === currentSocket &&
                currentSocket.readyState === WebSocket.OPEN
            ) {
                currentSocket.send(bytes);
            }
        } catch (error) {
            console.error("Frame send error:", error);
        }
    }, "image/jpeg", 0.7);
}

function drawDetections(result) {
    overlay.width = result.width;
    overlay.height = result.height;

    overlayContext.clearRect(
        0, 0, overlay.width, overlay.height
    );

    overlayContext.lineWidth = 3;
    overlayContext.font = "18px sans-serif";

    for (const detection of result.detections) {
        const [x1, y1, x2, y2] = detection.bbox;

        overlayContext.strokeStyle = "#00ff66";
        overlayContext.fillStyle = "#00ff66";

        overlayContext.strokeRect(
            x1,
            y1,
            x2 - x1,
            y2 - y1
        );

        const label =
            `${detection.class_name} #${detection.track_id ?? "?"}`;

        overlayContext.fillText(
            label,
            x1,
            Math.max(20, y1 - 8)
        );
    }
}

function stopTracking() {
    cameraRunning = false;

    if (frameTimer !== null) {
        clearTimeout(frameTimer);
        frameTimer = null;
    }

    overlayContext.clearRect(
        0, 0, overlay.width, overlay.height
    );

    // Keep the socket briefly: DINOv2 may still finish tracks that were
    // submitted just before the camera stopped.
    if (socket && socket.readyState === WebSocket.OPEN) {
        waitingForResults = true;
        resultDeadlineTimer = setTimeout(
            finishResultWait, RESULT_DEADLINE_MS
        );
        socket.send(JSON.stringify({type: "stop"}));
        armResultWait();
    } else {
        closeSocket();
    }
}

// ---------- Camera ----------

async function openCamera() {
    if (!navigator.mediaDevices?.getUserMedia) {
        throw new Error(
            "Браузърът не поддържа камера или страницата не е отворена през HTTPS."
        );
    }

    stream = await navigator.mediaDevices.getUserMedia({
        video: {
            facingMode: {ideal: "environment"}
        },
        audio: false
    });
    if (pageLeaving) {
        stream.getTracks().forEach(track => track.stop());
        stream = null;
        return;
    }

    camera.srcObject = stream;
    await camera.play();
    camera.hidden = false;
    managedPreview.hidden = true;

    startCameraButton.disabled = true;
    stopCameraButton.disabled = false;

    cameraRunning = true;
    activeMode = "browser";
    statusText.textContent = "Камерата се стартира…";

    connectTracking();
}

async function stopCamera() {
    const stoppingProfile = activeProfile;
    const stoppingMode = activeMode;
    if (stoppingMode === "server" && stoppingProfile) {
        managedStopping = true;
        if (managedTimer !== null) {
            clearTimeout(managedTimer);
            managedTimer = null;
        }
        statusText.textContent = "Камерата се спира…";
        if (pageLeaving) {
            fetch(`/api/yolo/cameras/${encodeURIComponent(stoppingProfile.id)}/stop`, {
                method: "POST", keepalive: true,
            }).catch(() => {});
        } else {
            let stopResult = null;
            try {
                const response = await fetch(
                    `/api/yolo/cameras/${encodeURIComponent(stoppingProfile.id)}/stop`,
                    {method: "POST"},
                );
                stopResult = await response.json().catch(() => null);
                const finalResponse = await fetch(
                    `/api/yolo/cameras/${encodeURIComponent(stoppingProfile.id)}` +
                    `/results?after=${eventSequence}`,
                    {cache: "no-store"},
                );
                if (finalResponse.ok) consumeManagedResults(await finalResponse.json());
            } catch {
                stopResult = {status: "failed"};
            }
            statusText.textContent = stopResult?.status === "failed"
                ? "Камерата не се спря коректно."
                : "Камерата е спряна.";
        }
        cameraRunning = false;
        activeMode = null;
        managedStopping = false;
        startCameraButton.disabled = false;
        stopCameraButton.disabled = true;
        managedPreview.hidden = true;
        camera.hidden = true;
        if (managedObjectUrl) {
            URL.revokeObjectURL(managedObjectUrl);
            managedObjectUrl = null;
        }
        return;
    }

    stopTracking();
    if (stream) {
        stream.getTracks().forEach(track => track.stop());
        stream = null;
    }

    camera.srcObject = null;
    camera.hidden = activeProfile ? activeProfile.kind !== "BROWSER" : false;
    managedPreview.hidden = true;
    if (managedTimer !== null) {
        clearTimeout(managedTimer);
        managedTimer = null;
    }
    if (managedObjectUrl) {
        URL.revokeObjectURL(managedObjectUrl);
        managedObjectUrl = null;
    }

    startCameraButton.disabled = waitingForResults;
    stopCameraButton.disabled = true;

    if (!waitingForResults) {
        activeMode = null;
        statusText.textContent = "Камерата е спряна.";
    }
}

// ---------- Actions ----------

async function handleStartCamera() {
    const profile = activeProfile;
    if (!profile) {
        statusText.textContent = "Няма избрана камера.";
        return;
    }
    startCameraButton.disabled = true;
    statusText.textContent = "Отваряне на камерата...";
    activeProfile = profile;
    eventSequence = 0;
    recognitionRows.clear();
    renderRecognitionEvents([], true);

    try {
        if (profile.kind === "BROWSER") {
            await openCamera();
        } else {
            await openManagedCamera(profile);
        }
    } catch (error) {
        console.error("Camera error:", error);

        stopCamera();
        if (error.name === "NotAllowedError" || error.name === "PermissionDeniedError") {
            statusText.textContent = "Разреши достъп до камерата в браузъра.";
        } else if (error.name === "NotFoundError" || error.name === "DevicesNotFoundError") {
            statusText.textContent = "Не е намерена камера на това устройство.";
        } else {
            statusText.textContent = error.message || "Камерата не може да се стартира.";
        }
    }
}

function handleStopCamera() {
    stopCamera();
}

async function openManagedCamera(profile) {
    camera.hidden = true;
    managedPreview.hidden = false;
    const response = await fetch(
        `/api/yolo/cameras/${encodeURIComponent(profile.id)}/start`,
        {method: "POST"},
    );
    if (!response.ok) {
        const body = await response.json().catch(() => ({}));
        throw new Error(body.detail || "Сървърната камера не може да бъде стартирана.");
    }
    if (pageLeaving) {
        await fetch(`/api/yolo/cameras/${encodeURIComponent(profile.id)}/stop`, {
            method: "POST", keepalive: true,
        }).catch(() => {});
        return;
    }
    activeMode = "server";
    cameraRunning = true;
    stopCameraButton.disabled = false;
    statusText.textContent = "Камерата се стартира…";
    managedStopping = false;
    const poll = async () => {
        if (!cameraRunning || activeMode !== "server" || managedStopping) return;
        try {
            const [imageResponse, resultResponse, statusResponse] = await Promise.all([
                fetch(`/api/yolo/cameras/${encodeURIComponent(profile.id)}/preview`,
                    {cache: "no-store"}),
                fetch(`/api/yolo/cameras/${encodeURIComponent(profile.id)}/results?after=${eventSequence}`,
                    {cache: "no-store"}),
                fetch(`/api/yolo/cameras/${encodeURIComponent(profile.id)}/status`,
                    {cache: "no-store"}),
            ]);
            if (imageResponse.ok) {
                const blob = await imageResponse.blob();
                const nextUrl = URL.createObjectURL(blob);
                managedPreview.src = nextUrl;
                if (managedObjectUrl) URL.revokeObjectURL(managedObjectUrl);
                managedObjectUrl = nextUrl;
            }
            if (resultResponse.ok) {
                const result = await resultResponse.json();
                consumeManagedResults(result);
                const hasGap = result.gap === true;
                if (result.width && result.height) {
                    statusText.textContent =
                        `${hasGap ? "Липсват резултати. " : ""}` +
                        `Камерата работи. Открити обекти: ${result.detections.length}`;
                } else if (hasGap) {
                    statusText.textContent = "Липсват резултати.";
                }
            } else if (imageResponse.status === 404) {
                statusText.textContent = "Свързване…";
            }
            if (statusResponse.ok) {
                const current = await statusResponse.json();
                if (current.status === "failed" || current.status === "stopped") {
                    const stopResponse = await fetch(
                        `/api/yolo/cameras/${encodeURIComponent(profile.id)}/stop`,
                        {method: "POST"},
                    );
                    if (stopResponse.ok) {
                        const finalResponse = await fetch(
                            `/api/yolo/cameras/${encodeURIComponent(profile.id)}` +
                            `/results?after=${eventSequence}`,
                            {cache: "no-store"},
                        );
                        if (finalResponse.ok) {
                            consumeManagedResults(await finalResponse.json());
                        }
                    }
                    cameraRunning = false;
                    activeMode = null;
                    startCameraButton.disabled = false;
                    stopCameraButton.disabled = true;
                    managedPreview.hidden = true;
                    camera.hidden = true;
                    if (managedObjectUrl) {
                        URL.revokeObjectURL(managedObjectUrl);
                        managedObjectUrl = null;
                    }
                    statusText.textContent = current.status === "failed"
                        ? (profile.kind === "RTSP" ? "Не излъчва." : "Камерата спря с грешка.")
                        : "Камерата е спряна.";
                    return;
                }
            }
        } catch (error) {
            statusText.textContent = "Връзката е прекъсната.";
        }
        if (cameraRunning && activeMode === "server" && !managedStopping) {
            managedTimer = setTimeout(poll, 500);
        }
    };
    await poll();
}

function consumeManagedResults(result) {
    const events = Array.isArray(result.recognition_events)
        ? result.recognition_events : [];
    for (const event of events) {
        if (Number.isInteger(event.sequence)) {
            eventSequence = Math.max(eventSequence, event.sequence);
        }
    }
    renderRecognitionEvents(events);
    drawDetections(result);
    if (result.gap === true) statusText.textContent = "Липсват резултати.";
}

// ---------- Events ----------

startCameraButton.addEventListener("click", handleStartCamera);
stopCameraButton.addEventListener("click", handleStopCamera);

async function loadDefaultSource() {
    try {
        const defaultResponse = await fetch(
            "/api/yolo/cameras/default", {cache: "no-store"},
        );
        if (!defaultResponse.ok) throw new Error();
        const selection = await defaultResponse.json();
        if (!selection.camera_id) {
            activeProfile = BROWSER_DEFAULT;
        } else {
            const profilesResponse = await fetch(
                "/api/yolo/cameras", {cache: "no-store"},
            );
            if (!profilesResponse.ok) throw new Error();
            const profiles = await profilesResponse.json();
            activeProfile = profiles.find(
                item => item.id === selection.camera_id,
            ) || null;
            if (!activeProfile) throw new Error();
        }
        camera.hidden = activeProfile.kind !== "BROWSER";
        managedPreview.hidden = true;
        startCameraButton.disabled = false;
    } catch {
        activeProfile = null;
        statusText.textContent = "Няма избрана камера.";
        startCameraButton.disabled = true;
    }
}

window.addEventListener("pagehide", () => {
    pageLeaving = true;
    stopCamera();
    closeSocket();
});

loadDefaultSource();
