const API = "/api/yolo/cameras";

const form = document.getElementById("cameraForm");
const formHeading = document.getElementById("formHeading");
const nameInput = document.getElementById("name");
const kindSelect = document.getElementById("kind");
const usbFields = document.getElementById("usbFields");
const usbInput = document.getElementById("usbIndex");
const rtspFields = document.getElementById("rtspFields");
const rtspInput = document.getElementById("rtspUrl");
const kindHint = document.getElementById("kindHint");
const saveButton = document.getElementById("saveCamera");
const cancelEdit = document.getElementById("cancelEdit");
const formMessage = document.getElementById("formMessage");
const listMessage = document.getElementById("listMessage");
const rowsBody = document.getElementById("cameraRows");
const emptyMessage = document.getElementById("emptyMessage");
const refreshButton = document.getElementById("refreshCameras");

const state = { editing: null };
const camerasById = new Map();

const TYPE_LABELS = {
    BROWSER: "Камера на устройството",
    USB: "USB камера",
    RTSP: "IP камера (RTSP)",
};

const STATUS_LABELS = {
    stopped: "Спряна",
    starting: "Стартира",
    running: "Работи",
    finalizing: "Финализира",
    failed: "Грешка",
    testing: "Тества",
    ok: "Успешен тест",
    timeout: "Тестът изтече",
    unavailable: "Недостъпна",
    unknown: "Неизвестен",
};

function clearElement(node) {
    while (node.firstChild) node.removeChild(node.firstChild);
}

function showMessage(element, text, error) {
    element.textContent = text || "";
    element.className = error ? "message error" : "message";
}

function typeLabel(kind) {
    return TYPE_LABELS[kind] || "Неизвестен тип";
}

function statusLabel(status) {
    return STATUS_LABELS[status] || STATUS_LABELS.unknown;
}

function sourceLabel(camera) {
    if (camera.kind === "USB") return `USB индекс ${camera.usb_index ?? ""}`;
    if (camera.kind === "RTSP") {
        return `${camera.rtsp_host ?? ""}:${camera.rtsp_port ?? ""}`;
    }
    return "Браузър (клиент)";
}

async function request(url, options) {
    const response = await fetch(url, options);
    const text = await response.text();
    let data = null;
    if (text) {
        try {
            data = JSON.parse(text);
        } catch {
            data = null;
        }
    }
    if (!response.ok) {
        const detail = data && typeof data.detail === "string"
            ? data.detail
            : "Заявката не беше успешна.";
        throw new Error(detail);
    }
    return data;
}

function syncKindFields() {
    const kind = kindSelect.value;
    usbFields.hidden = kind !== "USB";
    rtspFields.hidden = kind !== "RTSP";
    if (kind === "USB") {
        kindHint.textContent =
            "Индексът трябва да е разрешен в CAMERA_USB_INDICES.";
    } else if (kind === "RTSP") {
        kindHint.textContent =
            "Въведете RTSP адреса на камерата.";
    } else {
        kindHint.textContent =
            "Браузърният профил не отваря сървърна камера. Използвайте /camera.";
    }
}

function resetForm() {
    state.editing = null;
    form.reset();
    kindSelect.value = "BROWSER";
    usbInput.value = "";
    rtspInput.value = "";
    syncKindFields();
    cancelEdit.hidden = true;
    saveButton.textContent = "Запази";
    formHeading.textContent = "Нова камера";
    showMessage(formMessage, "");
}

function startEdit(camera) {
    state.editing = camera;
    formHeading.textContent = "Редакция на камера";
    nameInput.value = camera.name ?? "";
    kindSelect.value = camera.kind;
    usbInput.value = camera.usb_index ?? "";
    rtspInput.value = "";
    syncKindFields();
    cancelEdit.hidden = false;
    saveButton.textContent = "Запази промените";
    showMessage(formMessage, camera.kind === "RTSP"
        ? "Въведете RTSP URL отново, за да запазите промените."
        : "");
}

function rowButton(label, action, camera, className) {
    const button = document.createElement("button");
    button.type = "button";
    button.textContent = label;
    button.dataset.action = action;
    button.dataset.id = String(camera.id);
    if (className) button.className = className;
    return button;
}

function renderCameras(cameras) {
    clearElement(rowsBody);
    if (!Array.isArray(cameras) || cameras.length === 0) {
        const row = document.createElement("tr");
        const cell = document.createElement("td");
        cell.colSpan = 6;
        cell.textContent = "Все още няма записани камери.";
        row.appendChild(cell);
        rowsBody.appendChild(row);
        emptyMessage.hidden = true;
        return;
    }

    emptyMessage.hidden = true;
    for (const camera of cameras) {
        if (!camera || typeof camera !== "object" || !camera.id) continue;
        const row = document.createElement("tr");

        const nameCell = document.createElement("td");
        nameCell.textContent = String(camera.name ?? "");
        row.appendChild(nameCell);

        const typeCell = document.createElement("td");
        typeCell.textContent = typeLabel(camera.kind);
        row.appendChild(typeCell);

        const sourceCell = document.createElement("td");
        sourceCell.textContent = sourceLabel(camera);
        row.appendChild(sourceCell);

        const revisionCell = document.createElement("td");
        revisionCell.textContent = String(camera.revision ?? "");
        row.appendChild(revisionCell);

        const statusCell = document.createElement("td");
        statusCell.textContent = statusLabel(camera.status);
        statusCell.className = camera.status === "running"
            ? "status-running"
            : camera.status === "failed" ? "status-failed" : "";
        row.appendChild(statusCell);

        const actionsCell = document.createElement("td");
        const actions = document.createElement("div");
        actions.className = "row-actions";
        actions.appendChild(rowButton("Редакция", "edit", camera));

        if (camera.kind === "USB") {
            actions.appendChild(rowButton("Старт", "start", camera));
            actions.appendChild(rowButton("Стоп", "stop", camera));
            actions.appendChild(rowButton("Тест", "test", camera));
        } else if (camera.kind === "RTSP") {
            actions.appendChild(rowButton("Старт", "start", camera));
            actions.appendChild(rowButton("Стоп", "stop", camera));
            actions.appendChild(rowButton("Тест", "test", camera));
        } else if (camera.kind === "BROWSER") {
            const link = document.createElement("a");
            link.href = "/camera";
            link.textContent = "Към /camera";
            actions.appendChild(link);
        }

        actions.appendChild(rowButton("Изтрий", "delete", camera, "danger"));
        actionsCell.appendChild(actions);
        row.appendChild(actionsCell);
        rowsBody.appendChild(row);
    }
}

async function loadCameras() {
    try {
        const cameras = await request(API, {headers: {"Accept": "application/json"}});
        camerasById.clear();
        if (Array.isArray(cameras)) {
            for (const camera of cameras) {
                if (camera && camera.id) camerasById.set(String(camera.id), camera);
            }
        }
        renderCameras(cameras);
        showMessage(listMessage, "");
    } catch (error) {
        showMessage(listMessage, error.message, true);
    }
}

async function submitForm(event) {
    event.preventDefault();
    showMessage(formMessage, "");

    const kind = kindSelect.value;
    const payload = {name: nameInput.value.trim(), kind};
    if (!payload.name) {
        showMessage(formMessage, "Въведете име на камерата.", true);
        return;
    }
    if (kind === "USB") {
        if (usbInput.value === "") {
            showMessage(formMessage, "Въведете USB индекс.", true);
            return;
        }
        const index = Number(usbInput.value);
        if (!Number.isInteger(index) || index < 0) {
            showMessage(formMessage, "USB индексът трябва да е цяло число.", true);
            return;
        }
        payload.usb_index = index;
    }
    if (kind === "RTSP") {
        if (!rtspInput.value.trim()) {
            showMessage(formMessage, "Въведете RTSP URL.", true);
            return;
        }
        payload.rtsp_url = rtspInput.value.trim();
    }

    try {
        if (state.editing) {
            payload.revision = state.editing.revision;
            await request(`${API}/${encodeURIComponent(state.editing.id)}`, {
                method: "PATCH",
                headers: {"Content-Type": "application/json"},
                body: JSON.stringify(payload),
            });
            resetForm();
            showMessage(formMessage, "Промените са запазени.");
        } else {
            await request(API, {
                method: "POST",
                headers: {"Content-Type": "application/json"},
                body: JSON.stringify(payload),
            });
            resetForm();
            showMessage(formMessage, "Камерата е добавена.");
        }
        await loadCameras();
    } catch (error) {
        showMessage(formMessage, error.message, true);
    }
}

async function performAction(camera, action) {
    showMessage(listMessage, "");
    try {
        const result = await request(
            `${API}/${encodeURIComponent(camera.id)}/${action}`,
            {method: "POST"},
        );
        if (action === "start" && result && result.status === "awaiting_browser") {
            showMessage(listMessage, "Браузърната камера се отваря на /camera.");
        } else {
            showMessage(listMessage,
                `Готово: ${statusLabel(result && result.status)}.`);
        }
        await loadCameras();
    } catch (error) {
        showMessage(listMessage, error.message, true);
    }
}

async function removeCamera(camera) {
    if (!window.confirm(`Да се изтрие ли „${camera.name}“?`)) return;
    try {
        await request(
            `${API}/${encodeURIComponent(camera.id)}` +
            `?revision=${encodeURIComponent(camera.revision)}`,
            {method: "DELETE"},
        );
        if (state.editing && state.editing.id === camera.id) resetForm();
        showMessage(listMessage, "Камерата е изтрита.");
        await loadCameras();
    } catch (error) {
        showMessage(listMessage, error.message, true);
    }
}

function onRowsClick(event) {
    const button = event.target.closest("button[data-action]");
    if (!button) return;
    const camera = camerasById.get(button.dataset.id);
    if (!camera) return;
    const action = button.dataset.action;
    if (action === "edit") {
        startEdit(camera);
    } else if (action === "delete") {
        removeCamera(camera);
    } else {
        performAction(camera, action);
    }
}

function init() {
    kindSelect.addEventListener("change", syncKindFields);
    form.addEventListener("submit", submitForm);
    cancelEdit.addEventListener("click", resetForm);
    refreshButton.addEventListener("click", loadCameras);
    rowsBody.addEventListener("click", onRowsClick);
    syncKindFields();
    loadCameras();
}

window.addEventListener("DOMContentLoaded", init);
