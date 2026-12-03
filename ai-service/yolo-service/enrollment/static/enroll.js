const el = id => document.getElementById(id);
const camera = el("camera");
let stream = null, recorder = null, recordingTimer = null;
let cameraVersion = 0, step = "capture", busy = false, recording = false;
let clip = null, mimeType = "", playbackUrl = null;
let currentSessionId = null, currentDetections = [], prepared = null, approved = false;
let pageHidden = false;
let primaryCropId = null;
const MAX_VIDEO_BYTES = 25 * 1024 * 1024;

function message(text) { el("status").textContent = text; }
function showStep(next) {
    step = next;
    for (const name of ["capture", "data", "review"]) el(name + "Step").hidden = name !== next;
    el("steps").textContent = `${{capture: 1, data: 2, review: 3}[next]} / 3 — ${
        {capture: "Заснемане", data: "Данни", review: "Потвърждение"}[next]}`;
    controls();
    el(next + "Heading").focus();
}
function controls() {
    el("startCamera").hidden = !!clip || recording;
    el("startCamera").disabled = busy;
    el("startCamera").textContent = stream ? "Затвори камерата" : "Отвори камерата";
    el("record").hidden = !!clip || recording;
    el("record").disabled = !stream || busy;
    el("stopRecording").hidden = !recording;
    el("recordedActions").hidden = !clip || recording;
    el("detailsFields").disabled = busy;
    el("reviewNavigation").hidden = approved;
    for (const id of ["retake", "continue", "backDetails", "retryRecording"]) el(id).disabled = busy;
    el("approveImages").disabled = busy || approved;
    el("nextProduct").hidden = !approved;
}
function stopCamera() {
    ++cameraVersion;
    if (stream) stream.getTracks().forEach(track => track.stop());
    stream = null;
    camera.srcObject = null;
}
function clearPlayback() {
    camera.pause();
    camera.removeAttribute("src");
    camera.controls = false;
    if (playbackUrl) URL.revokeObjectURL(playbackUrl);
    playbackUrl = null;
}
async function openCamera() {
    stopCamera();
    const version = cameraVersion;
    const next = await navigator.mediaDevices.getUserMedia({
        video: {facingMode: {ideal: "environment"}}, audio: false,
    });
    if (version !== cameraVersion) { next.getTracks().forEach(track => track.stop()); return; }
    clearPlayback();
    stream = next;
    camera.srcObject = stream;
    await camera.play();
}
function resetPreview() {
    // The API has no DELETE session endpoint. Old sessions expire using server TTL.
    currentSessionId = null;
    currentDetections = [];
    primaryCropId = null;
    prepared = null;
    el("previewImages").replaceChildren();
    el("previewActions").hidden = true;
    el("approvalStatus").textContent = el("dbStatus").textContent = "";
}
function supportedMimeType() {
    if (!window.MediaRecorder) throw new Error("Браузърът не поддържа запис на видео.");
    const type = ["video/webm;codecs=vp8", "video/webm", "video/mp4"]
        .find(value => MediaRecorder.isTypeSupported(value));
    if (!type) throw new Error("Няма поддържан формат за запис.");
    return type;
}
function recordVideo(type) {
    return new Promise((resolve, reject) => {
        const chunks = [];
        let bytes = 0, failed = false;
        recorder = new MediaRecorder(stream, {mimeType: type});
        const active = recorder;
        function cleanup() {
            clearTimeout(recordingTimer);
            recordingTimer = null;
            recorder = null;
        }
        active.addEventListener("dataavailable", event => {
            bytes += event.data.size;
            if (bytes > MAX_VIDEO_BYTES) {
                failed = true;
                if (active.state !== "inactive") active.stop();
            } else if (event.data.size) chunks.push(event.data);
        });
        active.addEventListener("error", () => {
            failed = true;
            cleanup();
            reject(new Error("Грешка при запис. Опитай отново."));
        });
        active.addEventListener("stop", () => {
            cleanup();
            if (failed) return reject(new Error("Записът е неуспешен или надвишава 25 MiB. Направи по-кратък запис."));
            const result = new Blob(chunks, {type});
            if (!result.size) return reject(new Error("Записът е празен. Опитай отново."));
            resolve(result);
        });
        active.start(250);
        recordingTimer = setTimeout(() => { if (active.state === "recording") active.stop(); }, 12000);
    });
}
async function handleRecord() {
    if (!stream || busy || recording) return;
    try {
        mimeType = supportedMimeType();
        recording = busy = true;
        controls();
        message("Записване… до 12 секунди. Можеш да спреш по-рано.");
        const result = await recordVideo(mimeType);
        if (pageHidden) return;
        resetPreview();
        clip = result;
        stopCamera();
        playbackUrl = URL.createObjectURL(clip);
        camera.src = playbackUrl;
        camera.controls = true;
        camera.pause();
        message("Записът е готов. Прегледай го и продължи към данните.");
    } catch (error) {
        message(error.message);
    } finally {
        stopCamera();
        busy = recording = false;
        controls();
    }
}
async function handleRetake() {
    if (busy) return;
    // Keep old video/metadata until access to the camera succeeds.
    busy = true;
    controls();
    try {
        await openCamera();
        clip = null;
        resetPreview();
        showStep("capture");
        message("Камерата е готова. Данните за продукта са запазени.");
    } catch (error) {
        stopCamera();
        if (clip && !playbackUrl) {
            playbackUrl = URL.createObjectURL(clip);
            camera.src = playbackUrl;
            camera.controls = true;
            camera.pause();
        }
        message("Неуспешно отваряне на камерата: " + error.message);
    } finally { busy = false; controls(); }
}
function metadata() {
    const sku = el("sku").value.trim();
    if (!sku || sku.length > 128) throw new Error("Въведи SKU / баркод до 128 символа.");
    const raw = el("initialQuantity").value.trim();
    const initial_quantity = raw ? Number(raw) : 0;
    if ((raw && !/^[0-9]+$/.test(raw)) || !Number.isSafeInteger(initial_quantity) ||
        initial_quantity > 2147483647) throw new Error("Количеството трябва да е цяло число от 0 до 2147483647.");
    const name = el("name").value.trim(), note = el("note").value.trim();
    if (name.length > 255 || note.length > 2000) throw new Error("Името е до 255 символа, бележката — до 2000.");
    return {sku, name, note, initial_quantity};
}
async function jsonRequest(url, options) {
    const response = await fetch(url, options);
    const result = await response.json();
    if (!response.ok) throw new Error(typeof result.detail === "string" ? result.detail : `Грешка HTTP ${response.status}`);
    return result;
}
async function handlePrepare(event) {
    event.preventDefault();
    if (busy || !clip) return;
    try {
        const details = metadata();
        busy = true;
        controls();
        message("Изпращане и подготовка на изображенията…");
        // Reuse preview only if the recorded clip and SKU are unchanged.
        if (!currentSessionId || prepared?.sku !== details.sku) {
            const form = new FormData();
            form.append("video", clip, mimeType.includes("mp4") ? "product.mp4" : "product.webm");
            for (const [key, value] of Object.entries(details)) form.append(key, String(value));
            const result = await jsonRequest("/api/yolo/products/preview", {method: "POST", body: form});
            currentSessionId = result.session_id ?? null;
            renderPreview(result.detections || []);
        }
        prepared = details;
        el("summary").textContent = `SKU: ${details.sku}\nИме: ${details.name || "—"}\nБележка: ${details.note || "—"}\nНачално количество: ${details.initial_quantity} (само за нов SKU)`;
        showStep("review");
        message(currentSessionId && currentDetections.length
            ? "Избери снимките и запази продукта."
            : "Няма подходящи изображения. Направи нов запис.");
    } catch (error) {
        message(`Неуспешна подготовка: ${error.message}. Видеото и данните са запазени.`);
    } finally { busy = false; controls(); }
}
function renderPreview(detections) {
    currentDetections = detections;
    primaryCropId = null;
    el("previewImages").replaceChildren();
    for (const [index, detection] of detections.entries()) {
        const item = document.createElement("div");
        item.className = "crop";
        const image = document.createElement("img");
        image.src = detection.image;
        image.alt = `Изображение ${index + 1}`;
        const label = document.createElement("label");
        const primaryLabel = document.createElement("label");
        const primary = document.createElement("input");
        primary.type = "radio";
        primary.name = "primaryCrop";
        primary.checked = false;
        primary.onchange = () => { primaryCropId = detection.image_id; el("primaryImage").value = ""; };
        primaryLabel.append(primary, document.createTextNode(" Основна"));
        const checkbox = document.createElement("input");
        checkbox.type = "checkbox";
        checkbox.checked = true;
        checkbox.className = "crop-checkbox";
        checkbox.dataset.index = String(index);
        label.append(checkbox, document.createTextNode(` Снимка ${index + 1}`));
        item.append(image, label, primaryLabel);
        el("previewImages").appendChild(item);
    }
    el("previewActions").hidden = !currentSessionId || !detections.length;
}
el("primaryImage").onchange = () => {
    if (el("primaryImage").files.length) {
        primaryCropId = null;
        document.querySelectorAll('input[name="primaryCrop"]').forEach(radio => { radio.checked = false; });
    }
};
async function handleApprove() {
    if (busy || approved || !currentSessionId || !prepared) return;
    const image_ids = [...document.querySelectorAll(".crop-checkbox:checked")]
        .map(input => currentDetections[Number(input.dataset.index)].image_id);
    if (!image_ids.length || image_ids.some(id => !id)) return message("Избери поне една валидна снимка.");
    busy = true;
    controls();
    try {
        const result = await jsonRequest("/api/yolo/products/approve", {
            method: "POST", headers: {"Content-Type": "application/json"},
            body: JSON.stringify({session_id: currentSessionId, image_ids,
                name: prepared.name, note: prepared.note, initial_quantity: prepared.initial_quantity}),
        });
        const primaryImage = el("primaryImage").files[0];
        let primaryImageStatus = " Основна снимка не е избрана.";
        if (primaryImage || primaryCropId) {
            const form = new FormData();
            if (primaryImage) form.append("image", primaryImage);
            else {
                form.append("session_id", currentSessionId);
                form.append("image_id", primaryCropId);
            }
            try {
                await jsonRequest(`/api/yolo/products/${encodeURIComponent(result.sku)}/primary-image`,
                    {method: "POST", body: form});
                primaryImageStatus = " Основното изображение е добавено в опашката за качване.";
            } catch {
                primaryImageStatus = " Изображението не е добавено в опашката; опитай да го качиш отделно по-късно.";
            }
        }
        approved = true;
        clip = null;
        clearPlayback();
        el("previewActions").hidden = true;
        el("approvalStatus").textContent =
            `Записани ${result.approved_count} снимки за SKU ${result.sku}.${primaryImageStatus}`;
        message("Продуктът е записан в AI. Доставката и прилагането в inventory не са потвърдени от този екран.");
        try {
            const db = await jsonRequest(`/api/yolo/products/db-status/${encodeURIComponent(result.sku)}`);
            el("dbStatus").textContent = `В AI базата: ${db.embedding_count} ембединга.`;
        } catch {
            el("dbStatus").textContent = "Последващата проверка е неуспешна; записът вече е потвърден.";
        }
    } catch (error) {
        message(`Няма потвърждение: ${error.message}. При прекъсната връзка провери продукта преди повторен запис.`);
    } finally { busy = false; controls(); }
}
el("startCamera").onclick = async () => {
    if (busy) return;
    busy = true; controls();
    try {
        if (stream) { stopCamera(); message("Камерата е затворена."); }
        else { await openCamera(); message("Камерата е готова."); }
    } catch (error) { stopCamera(); message("Неуспешно отваряне на камерата: " + error.message); }
    finally { busy = false; controls(); }
};
el("record").onclick = handleRecord;
el("stopRecording").onclick = () => { if (recorder?.state === "recording") recorder.stop(); };
el("continue").onclick = () => { if (!busy && clip) { camera.pause(); message(""); showStep("data"); } };
el("backCapture").onclick = () => { if (!busy) { message(""); showStep("capture"); } };
el("backDetails").onclick = () => { if (!busy) { message(""); showStep("data"); } };
el("retake").onclick = el("retryRecording").onclick = handleRetake;
el("detailsForm").onsubmit = handlePrepare;
el("approveImages").onclick = handleApprove;
el("nextProduct").onclick = () => {
    if (busy || !approved) return;
    resetPreview();
    el("sku").value = el("name").value = el("note").value = "";
    el("initialQuantity").value = "0";
    el("extraDetails").open = false;
    approved = false;
    message("");
    showStep("capture");
};
window.addEventListener("pagehide", () => {
    pageHidden = true;
    if (recorder?.state === "recording") recorder.stop();
    stopCamera();
    clearPlayback();
});
window.addEventListener("pageshow", () => {
    pageHidden = false;
    if (clip && !playbackUrl) {
        playbackUrl = URL.createObjectURL(clip);
        camera.src = playbackUrl;
        camera.controls = true;
        camera.pause();
    }
    controls();
});
controls();
