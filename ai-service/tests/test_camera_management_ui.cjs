// Static and mocked UI checks; no browser, network, camera or database.
const assert = require("node:assert/strict");
const fs = require("node:fs");
const vm = require("node:vm");
const path = require("node:path");

const html = fs.readFileSync(path.join(__dirname,
    "../yolo-service/camera_control/static/camera-management.html"), "utf8");
const js = fs.readFileSync(path.join(__dirname,
    "../yolo-service/camera_control/static/camera-management.js"), "utf8");

const options = [
    ["BROWSER", "Камера на устройството"],
    ["USB", "USB камера"],
    ["RTSP", "IP камера (RTSP)"],
];
for (const [value, label] of options) {
    assert.match(html, new RegExp(
        `<option value="${value}">${label.replace(/[()]/g, "\\$&")}</option>`));
}
assert.doesNotMatch(html, /SSRF|изходящия мрежов трафик/);
assert.doesNotMatch(html + js, /kindHint|лични тестове/i);
assert.match(js, /data\.detail/);
assert.doesNotMatch(html + js, /browserDefault|setBrowserDefault/);
assert.match(html, /текущия телефон или\s+компютър/);
assert.match(html, /camera-management.js\?v=7/);
assert.match(js, /\$\{API\}\/default/);
assert.match(js, /Направи основна/);
assert.match(html, /href="\/camera"/);
assert.match(html, /id="name"/);
assert.match(html, /id="usbIndex"/);
assert.match(html, /id="rtspUrl"/);
assert.match(html, /id="cameraForm"/);
assert.match(html, /id="cameraRows"/);
assert.match(html, /<h1>Управление на камери<\/h1>/);
assert.match(html, /class="page-subtitle"/);
assert.match(html, /\/stockvision[.]svg\?v=1/);
assert.match(html, /<summary>API документация<\/summary>/);
for (const page of [
    "../yolo-service/enrollment/static/index.html",
    "../yolo-service/enrollment/static/enroll.html",
    "../yolo-service/camera_control/static/camera.html",
    "../yolo-service/camera_control/static/camera-management.html",
    "../../inventory-service/src/main/resources/static/ui/index.html",
]) {
    const source = fs.readFileSync(path.join(__dirname, page), "utf8");
    if (page.includes("camera_control/static/camera.html")) {
        // Camera layout is owned separately; allow its API menu when present.
        assert.match(source,
            /<a href="\/camera-management">Управление на камери<\/a>\s*<\/nav>/);
        continue;
    }
    assert.match(source, /<summary>API документация<\/summary>/);
    assert.match(source,
        /<\/details>\s*<a href="\/camera-management"(?: aria-current="page")?>Управление на камери<\/a>\s*<\/nav>/,
        `${page} should expose camera management after API documentation`);
}
assert.doesNotMatch(js, /innerHTML/);
assert.match(js, /textContent/);

class Element {
    constructor(tag) {
        this.tagName = tag;
        this.children = [];
        this.textContent = "";
        this.className = "";
        this.dataset = {};
        this.hidden = false;
        this.value = "";
        this.type = "";
        this.href = "";
        this.disabled = false;
        this.colSpan = 0;
    }

    get firstChild() {
        return this.children[0] ?? null;
    }

    appendChild(child) {
        this.children.push(child);
    }

    removeChild(child) {
        this.children = this.children.filter(item => item !== child);
    }

    addEventListener() {
    }

    set innerHTML(_) {
        throw new Error("Unsafe HTML rendering");
    }
}

const elements = new Map();
const context = vm.createContext({
    document: {
        getElementById(id) {
            if (!elements.has(id)) elements.set(id, new Element("div"));
            return elements.get(id);
        },
        createElement(tag) {
            return new Element(tag);
        },
    },
    window: {
        addEventListener() {
        }, confirm() {
            return false;
        }
    },
    location: {},
    fetch: async () => ({ok: true, text: async () => "[]"}),
    console,
});
vm.runInContext(js, context);
const run = code => vm.runInContext(code, context);
const rows = elements.get("cameraRows");

run(`renderCameras([{id: "1", name: "<img onerror=alert(1)>", kind: "USB",
    usb_index: 0, revision: 3, status: "running"}], null)`);
assert.equal(rows.children.length, 2);
const row = rows.children[1];
assert.equal(row.children[0].textContent, "<img onerror=alert(1)>");
assert.equal(row.children[1].textContent, "USB камера");
assert.equal(row.children[2].textContent, "USB индекс 0");
assert.equal(row.children[3].textContent, "Не");
assert.equal(row.children[4].textContent, "Работи");
assert.equal(row.children[4].className, "status-running");
assert.equal(row.children[5].children[0].children[0].textContent, "Направи основна");

run(`renderCameras([{id: "2", name: "Remote", kind: "RTSP",
    rtsp_host: "camera.example", rtsp_port: 554, revision: 1,
    status: "stopped"}], null)`);
const remoteActions = rows.children[1].children[5].children[0].children;
assert.equal(remoteActions[0].textContent, "Направи основна");
assert.equal(remoteActions[2].textContent, "Старт");
assert.equal(remoteActions[2].disabled, false);
assert.equal(remoteActions[3].textContent, "Стоп");
assert.equal(remoteActions[4].textContent, "Тест");
assert.equal(remoteActions[4].disabled, false);

run("renderCameras([], null)");
assert.equal(rows.children.length, 1);
assert.equal(rows.children[0].children[3].textContent, "Да");
assert.equal(elements.get("emptyMessage").hidden, false);

const actions = row => row.children[5].children[0].children;
const defaults = () => rows.children.map(row => row.children[3].textContent);

function clickAction(row, action) {
    const button = actions(row).find(button => button.dataset.action === action);
    assert.ok(button, `Missing ${action}`);
    context.rowEvent = {target: {closest: () => button}};
    return run("onRowsClick(rowEvent)");
}

function assertBuiltin() {
    const builtin = rows.children[0];
    assert.equal(builtin.children[0].textContent, "Камера на устройството");
    assert.equal(builtin.children[4].textContent, "Няма данни");
    assert.equal(builtin.children[4].className, "");
    assert.equal(actions(builtin).some(button =>
        ["edit", "delete", "start", "stop", "test"].includes(button.dataset.action)), false);
    assert.ok(actions(builtin).some(link => link.href === "/camera"));
}

assertBuiltin();

(async () => {
    elements.get("kind").value = "RTSP";
    elements.get("name").value = "Demo";
    elements.get("rtspUrl").value = "rtsp://172.30.253.2:8554/demo";
    context.fetch = async () => ({
        ok: false,
        text: async () => JSON.stringify({
            detail: "RTSP IP адресът не е разрешен от конфигурацията на сървъра.",
        }),
    });
    await run(`submitForm({preventDefault() {}})`);
    assert.equal(
        elements.get("formMessage").textContent,
        "RTSP IP адресът не е разрешен от конфигурацията на сървъра.",
    );
    assert.equal(elements.get("formMessage").className, "message error");

    const remoteId = "11111111-1111-4111-8111-111111111111";
    const browserId = "22222222-2222-4222-8222-222222222222";
    const profiles = [
        {id: remoteId, name: "Remote", kind: "RTSP", status: "stopped", is_default: false},
        {
            id: browserId, name: "<script>alert(1)</script>", kind: "BROWSER",
            status: "running", is_default: true
        },
    ];
    let saved = [];
    let selected = null;
    let defaultFailure = false;
    let listFailure = false;
    let postFailure = false;
    let malformedDefault = false;
    let failReload = false;
    const calls = [];
    const response = (data, ok = true) => ({
        ok, text: async () => JSON.stringify(data),
    });
    context.fetch = async (url, options = {}) => {
        const method = options.method || "GET";
        calls.push({url, method, body: options.body && JSON.parse(options.body)});
        if (url.endsWith("/default")) {
            if (method === "POST") {
                if (postFailure) return response({detail: "<b>Selection failed</b>"}, false);
                selected = JSON.parse(options.body).camera_id;
                if (failReload) defaultFailure = true;
                return response({camera_id: selected});
            }
            if (defaultFailure) return response({detail: "Unavailable"}, false);
            return response(malformedDefault ? {} : {camera_id: selected});
        }
        assert.equal(url, "/api/yolo/cameras");
        assert.equal(method, "GET");
        if (listFailure) throw new Error("Network unavailable");
        return response(saved);
    };
    await run("loadCameras()");
    assertBuiltin();
    assert.deepEqual(defaults(), ["Да"]);
    assert.deepEqual(calls.map(call => call.method), ["GET", "GET"]);

    saved = profiles;
    selected = remoteId;
    await run("loadCameras()");
    assertBuiltin();
    assert.deepEqual(defaults(), ["Не", "Да", "Не"]);
    assert.equal(elements.get("emptyMessage").hidden, true);
    assert.equal(rows.children[2].children[0].textContent, profiles[1].name);
    assert.equal(rows.children[2].children[4].textContent, "Няма данни");
    assert.equal(rows.children[2].children[4].className, "");
    assert.ok(actions(rows.children[2]).some(button => button.dataset.action === "edit"));
    assert.ok(actions(rows.children[2]).some(button => button.dataset.action === "delete"));
    assert.ok(calls.every(call => call.method === "GET"), "Loading must not mutate selection");

    // Saved BROWSER profiles remain distinct from the built-in null selection.
    await clickAction(rows.children[2], "set-default");
    assert.equal(calls.at(-3).body.camera_id, browserId);
    assert.deepEqual(defaults(), ["Не", "Не", "Да"]);
    await clickAction(rows.children[0], "set-default");
    assert.deepEqual(calls.at(-3), {
        url: "/api/yolo/cameras/default", method: "POST", body: {camera_id: null},
    });
    assert.deepEqual(defaults(), ["Да", "Не", "Не"]);
    assertBuiltin();
    await run("loadCameras()");
    assert.deepEqual(defaults(), ["Да", "Не", "Не"]);

    await clickAction(rows.children[1], "set-default");
    assert.equal(selected, remoteId);
    assert.deepEqual(defaults(), ["Не", "Да", "Не"]);
    const before = calls.length;
    for (const action of ["edit", "delete", "start", "stop", "test"]) {
        context.rowEvent = {
            target: {
                closest: () => ({
                    dataset: {id: run("DEVICE_CAMERA.id"), action},
                })
            }
        };
        await run("onRowsClick(rowEvent)");
    }
    assert.equal(calls.length, before);
    assert.equal(run("state.editing"), null);

    postFailure = true;
    await clickAction(rows.children[0], "set-default");
    assert.deepEqual(defaults(), ["Не", "Да", "Не"]);
    assert.equal(selected, remoteId);
    assert.equal(elements.get("listMessage").textContent, "<b>Selection failed</b>");
    assert.equal(elements.get("listMessage").className, "message error");
    postFailure = false;

    // A successful write followed by a failed read must not claim a default.
    failReload = true;
    await clickAction(rows.children[0], "set-default");
    assert.deepEqual(defaults(), ["Недостъпно", "Недостъпно", "Недостъпно"]);
    assert.match(elements.get("listMessage").textContent, /по подразбиране е недостъпен/);
    assert.equal(elements.get("listMessage").className, "message error");
    assertBuiltin();
    failReload = false;
    defaultFailure = false;
    await run("loadCameras()");
    assert.deepEqual(defaults(), ["Да", "Не", "Не"]);

    malformedDefault = true;
    await run("loadCameras()");
    assert.deepEqual(defaults(), ["Недостъпно", "Недостъпно", "Недостъпно"]);
    malformedDefault = false;
    listFailure = true;
    defaultFailure = true;
    await run("loadCameras()");
    assertBuiltin();
    assert.deepEqual(defaults(), ["Недостъпно"]);
    assert.equal(elements.get("emptyMessage").hidden, true);
    assert.match(elements.get("listMessage").textContent, /Списъкът с профили е недостъпен/);
    assert.equal(run("camerasById.size"), 1, "Failed list load must clear stale actions");
    assert.ok(calls.every(call => !call.url.includes("builtin:")));
    assert.ok(calls.filter(call => call.body).every(call =>
        call.body.camera_id === null || [remoteId, browserId].includes(call.body.camera_id)));
    console.log("Camera management UI: builtin row, authoritative defaults, safe failures, saved profiles and existing controls passed");
})().catch(error => {
    console.error(error);
    process.exitCode = 1;
});
