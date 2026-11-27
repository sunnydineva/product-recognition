const camera = document.getElementById("camera");
const statusText = document.getElementById("status");

const startCameraButton = document.getElementById("startCamera");
const stopCameraButton = document.getElementById("stopCamera");

const overlay = document.getElementById("overlay");
const overlayContext = overlay.getContext("2d");

const captureCanvas = document.createElement("canvas");
const captureContext = captureCanvas.getContext("2d");

let stream = null;
let socket = null;
let cameraRunning = false;
let frameTimer = null;
let resultIdleTimer = null;
let resultDeadlineTimer = null;
let waitingForResults = false;

const RESULT_IDLE_MS = 3000;
const RESULT_DEADLINE_MS = 120000;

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
    clearTimeout(resultIdleTimer);
    clearTimeout(resultDeadlineTimer);
    resultIdleTimer = resultDeadlineTimer = null;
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
        statusText.textContent = "Камерата е спряна.";
    }
}

function armResultWait() {
    if (!waitingForResults) return;
    clearTimeout(resultIdleTimer);
    resultIdleTimer = null;
    // Wait for submitted tracks; close shortly after the last terminal event.
    if (pendingTracks.size === 0) {
        resultIdleTimer = setTimeout(finishResultWait, RESULT_IDLE_MS);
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
    const protocol = location.protocol === "https:" ? "wss:" : "ws:";

    socket = new WebSocket(
        `${protocol}//${location.host}/api/yolo/camera/ws`
    );

    const currentSocket = socket;

    currentSocket.addEventListener("open", () => {
        if (!cameraRunning || socket !== currentSocket) return;

        statusText.textContent = "Камерата работи. YOLO е свързан.";
        sendFrame(currentSocket);
    });

    currentSocket.addEventListener("message", event => {
        if (socket !== currentSocket) return;

        try {
            const result = JSON.parse(event.data);
            const events = result.recognition_events;

            console.log("YOLO result:", result);

            if (Array.isArray(events) && events.length) {
                renderRecognitionEvents(events);
                armResultWait();
            }

            // Late results still arrive after the camera stops; keep them.
            if (!cameraRunning) return;

            if (result.error) {
                statusText.textContent = `YOLO error: ${result.error}`;
            } else if (Array.isArray(result.detections)) {
                const count = result.detections.length;

                statusText.textContent =
                    `YOLO обработва кадри. Открити обекти: ${count}`;

                drawDetections(result);
            }
            // Event-only messages have no detections; keep the frame loop.
        } catch (error) {
            console.error("Tracking response error:", error);
            statusText.textContent = `Грешка при обработка: ${error.message}`;
            return;
        }

        frameTimer = setTimeout(() => {
            sendFrame(currentSocket);
        }, 100);
    });


    currentSocket.addEventListener("close", () => {
        if (cameraRunning && socket === currentSocket) {
            statusText.textContent = "YOLO връзката е прекъсната.";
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
        armResultWait();
    } else {
        closeSocket();
    }
}

// ---------- Camera ----------

async function openCamera() {
    stopCamera();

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

    camera.srcObject = stream;
    await camera.play();

    startCameraButton.disabled = true;
    stopCameraButton.disabled = false;

    cameraRunning = true;
    statusText.textContent = "Свързване с YOLO...";

    connectTracking();
}

function stopCamera() {
    stopTracking();

    if (stream) {
        stream.getTracks().forEach(track => track.stop());
        stream = null;
    }

    camera.srcObject = null;

    startCameraButton.disabled = false;
    stopCameraButton.disabled = true;

    statusText.textContent = waitingForResults
        ? "Камерата е спряна. Изчакване на последни резултати…"
        : "Камерата е спряна.";
}

// ---------- Actions ----------

async function handleStartCamera() {
    startCameraButton.disabled = true;
    statusText.textContent = "Отваряне на камерата...";

    try {
        await openCamera();
    } catch (error) {
        console.error("Camera error:", error);

        stopCamera();

        statusText.textContent =
            `Грешка: ${error.name} - ${error.message}`;
    }
}

function handleStopCamera() {
    stopCamera();
}

// ---------- Events ----------

startCameraButton.addEventListener("click", handleStartCamera);
stopCameraButton.addEventListener("click", handleStopCamera);

window.addEventListener("pagehide", () => {
    stopCamera();
    closeSocket();
});
