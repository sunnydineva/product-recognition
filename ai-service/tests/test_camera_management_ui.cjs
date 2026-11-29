// Static and render-only checks; no browser, network, camera or database.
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
assert.doesNotMatch(html + js, /не е защита|CAMERA_RTSP_ALLOWLIST|CAMERA_RTSP_ENABLED|SSRF|egress|продукционна среда/);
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
    get firstChild() { return this.children[0] ?? null; }
    appendChild(child) { this.children.push(child); }
    removeChild(child) { this.children = this.children.filter(item => item !== child); }
    addEventListener() {}
    set innerHTML(_) { throw new Error("Unsafe HTML rendering"); }
}

const elements = new Map();
const context = vm.createContext({
    document: {
        getElementById(id) {
            if (!elements.has(id)) elements.set(id, new Element("div"));
            return elements.get(id);
        },
        createElement(tag) { return new Element(tag); },
    },
    window: {addEventListener() {}, confirm() { return false; }},
    location: {},
    fetch: async () => ({ok: true, text: async () => "[]"}),
    console,
});
vm.runInContext(js, context);
const run = code => vm.runInContext(code, context);
const rows = elements.get("cameraRows");

run(`renderCameras([{id: "1", name: "<img onerror=alert(1)>", kind: "USB",
    usb_index: 0, revision: 3, status: "running"}])`);
assert.equal(rows.children.length, 1);
const row = rows.children[0];
assert.equal(row.children[0].textContent, "<img onerror=alert(1)>");
assert.equal(row.children[1].textContent, "USB камера");
assert.equal(row.children[2].textContent, "USB индекс 0");
assert.equal(row.children[3].textContent, "3");
assert.equal(row.children[4].textContent, "Работи");
assert.equal(row.children[4].className, "status-running");
assert.equal(row.children[5].children[0].children[0].textContent, "Редакция");

run(`renderCameras([{id: "2", name: "Remote", kind: "RTSP",
    rtsp_host: "camera.example", rtsp_port: 554, revision: 1,
    status: "stopped"}])`);
const remoteActions = rows.children[0].children[5].children[0].children;
assert.equal(remoteActions[1].textContent, "Старт");
assert.equal(remoteActions[1].disabled, false);
assert.equal(remoteActions[2].textContent, "Стоп");
assert.equal(remoteActions[3].textContent, "Тест");
assert.equal(remoteActions[3].disabled, false);

run("renderCameras([])");
assert.equal(rows.children.length, 1);
assert.equal(rows.children[0].children[0].colSpan, 6);

console.log("Camera management UI: three types, concise hints, text-only rendering, RTSP controls passed");
