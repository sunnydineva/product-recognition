const API = "/api/yolo/cameras";

const form = document.getElementById("cameraForm");
const formHeading = document.getElementById("formHeading");
const nameInput = document.getElementById("name");
const kindSelect = document.getElementById("kind");
const usbFields = document.getElementById("usbFields");
const usbInput = document.getElementById("usbIndex");
const rtspFields = document.getElementById("rtspFields");
const rtspInput = document.getElementById("rtspUrl");
const rtspUsernameInput = document.getElementById("rtspUsername");
const rtspPasswordInput = document.getElementById("rtspPassword");
const toggleRtspPassword = document.getElementById("toggleRtspPassword");
const clearRtspCredentials = document.getElementById("clearRtspCredentials");
const saveButton = document.getElementById("saveCamera");
const cancelEdit = document.getElementById("cancelEdit");
const formMessage = document.getElementById("formMessage");
const listMessage = document.getElementById("listMessage");
const rowsBody = document.getElementById("cameraRows");
const emptyMessage = document.getElementById("emptyMessage");
const refreshButton = document.getElementById("refreshCameras");

const state = {editing: null};
const camerasById = new Map();
// UI-only ID cannot collide with saved UUIDs and must never reach the API.
const DEVICE_CAMERA = Object.freeze({
    id: "builtin:device-camera",
    name: "Камера на устройството",
    kind: "BROWSER",
    revision: "—",
});

const TYPE_LABELS = {
    BROWSER: "Вградена камера",
    USB: "USB камера",
    RTSP: "IP камера",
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
    return "Устройство";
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
}

function resetForm() {
    state.editing = null;
    form.reset();
    kindSelect.value = "BROWSER";
    usbInput.value = "";
    rtspInput.value = "";
    rtspUsernameInput.value = "";
    rtspPasswordInput.value = "";
    rtspPasswordInput.type = "password";
    toggleRtspPassword.textContent = "Покажи";
    clearRtspCredentials.checked = false;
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
    rtspUsernameInput.value = "";
    rtspPasswordInput.value = "";
    rtspPasswordInput.type = "password";
    toggleRtspPassword.textContent = "Покажи";
    clearRtspCredentials.checked = false;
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

function renderCameras(cameras, defaultId) {
    clearElement(rowsBody);
    camerasById.clear();
    const savedCameras = Array.isArray(cameras)
        ? cameras.filter(camera => camera && typeof camera === "object" &&
            camera.id && camera.id !== DEVICE_CAMERA.id)
        : [];

    emptyMessage.hidden = savedCameras.length !== 0;
    for (const camera of [DEVICE_CAMERA, ...savedCameras]) {
        camerasById.set(String(camera.id), camera);
        const builtin = camera === DEVICE_CAMERA;
        const isDefault = defaultId !== undefined &&
            defaultId === (builtin ? null : camera.id);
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

        const defaultCell = document.createElement("td");
        defaultCell.textContent = defaultId === undefined
            ? "Недостъпно" : isDefault ? "Да" : "Не";
        row.appendChild(defaultCell);

        const statusCell = document.createElement("td");
        statusCell.textContent = camera.kind === "BROWSER"
            ? "Няма данни" : statusLabel(camera.status);
        statusCell.className = camera.kind === "BROWSER" ? "" : camera.status === "running"
            ? "status-running"
            : camera.status === "failed" ? "status-failed" : "";
        row.appendChild(statusCell);
        const actionsCell = document.createElement("td");
        const actions = document.createElement("div");
        actions.className = "row-actions";

        if (!isDefault) {
            actions.appendChild(
                rowButton("Направи основна", "set-default", camera, "full-width")
            );
        }

        if (!builtin) {
            actions.appendChild(
                rowButton("Редакция", "edit", camera, "secondary full-width")
            );
        }

        if (camera.kind === "USB" || camera.kind === "RTSP") {
            actions.appendChild(
                rowButton("Старт", "start", camera)
            );

            actions.appendChild(
                rowButton("Стоп", "stop", camera, "secondary")
            );

            actions.appendChild(
                rowButton("Тест", "test", camera, "secondary full-width")
            );
        } else if (camera.kind === "BROWSER") {
            const link = document.createElement("a");
            link.href = "/camera";
            link.textContent = "Към камера";
            link.className = "full-width";
            actions.appendChild(link);
        }

        if (!builtin) {
            actions.appendChild(
                rowButton("Изтрий", "delete", camera, "danger full-width")
            );
        }

        actionsCell.appendChild(actions);
        row.appendChild(actionsCell);


        rowsBody.appendChild(row);
    }
}

async function loadCameras() {
    renderCameras([]);
    emptyMessage.hidden = true;
    showMessage(listMessage, "Зареждане...");
    const [list, selection] = await Promise.allSettled([
        request(API, {headers: {"Accept": "application/json"}}),
        request(`${API}/default`, {headers: {"Accept": "application/json"}}),
    ]);
    const errors = [];
    const cameras = list.status === "fulfilled" && Array.isArray(list.value)
        ? list.value : null;
    if (!cameras) errors.push("Списъкът с профили е недостъпен.");
    let defaultId;
    if (selection.status === "fulfilled" && selection.value &&
        (selection.value.camera_id === null ||
            (typeof selection.value.camera_id === "string" && selection.value.camera_id))) {
        defaultId = selection.value.camera_id;
    } else {
        errors.push("Изборът по подразбиране е недостъпен.");
    }
    renderCameras(cameras, defaultId);
    if (!cameras) emptyMessage.hidden = true;
    showMessage(listMessage, errors.join(" "), errors.length > 0);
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
        const username = rtspUsernameInput.value.trim();
        const password = rtspPasswordInput.value;
        if (username) payload.rtsp_username = username;
        if (password) payload.rtsp_password = password;
        if (clearRtspCredentials.checked) {
            payload.rtsp_clear_credentials = true;
        }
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
    if (camera === DEVICE_CAMERA && action !== "set-default") return;
    showMessage(listMessage, "");
    try {
        if (action === "set-default") {
            await request(`${API}/default`, {
                method: "POST",
                headers: {"Content-Type": "application/json"},
                body: JSON.stringify({camera_id: camera === DEVICE_CAMERA ? null : camera.id}),
            });
            await loadCameras();
            return;
        }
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
    if (camera === DEVICE_CAMERA && action !== "set-default") return;
    if (action === "edit") {
        startEdit(camera);
    } else if (action === "delete") {
        removeCamera(camera);
    } else {
        return performAction(camera, action);
    }
}

toggleRtspPassword.addEventListener("click", () => {
    if (rtspPasswordInput.type === "password") {
        rtspPasswordInput.type = "text";
        toggleRtspPassword.textContent = "Скрий";
    } else {
        rtspPasswordInput.type = "password";
        toggleRtspPassword.textContent = "Покажи";
    }
});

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
