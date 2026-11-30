// Minimal DOM/socket stubs; no dependencies, camera or network.
const assert = require("node:assert/strict");
const fs = require("node:fs");
const vm = require("node:vm");
const path = require("node:path");

class Element {
    constructor() { this.children = []; this.textContent = ""; }
    get firstChild() { return this.children[0] ?? null; }
    appendChild(child) { this.children.push(child); }
    removeChild(child) { this.children = this.children.filter(item => item !== child); }
    replaceChildren() { this.children = []; }
    addEventListener() {}
    dispatchEvent() {}
    getContext() { return {clearRect() {}}; }
    set innerHTML(_) { throw new Error("Unsafe HTML rendering"); }
}
const elements = new Map();
let timers = 0;
let cameraRequests = 0;
class Socket {
    static OPEN = 1;
    constructor(url) {
        this.url = url;
        this.listeners = {};
        this.readyState = 1;
        this.sent = [];
    }
    addEventListener(name, fn) { this.listeners[name] = fn; }
    send(value) { this.sent.push(value); }
    close() { this.readyState = 3; }
}
const context = vm.createContext({
    document: {
        getElementById(id) {
            if (!elements.has(id)) elements.set(id, new Element());
            return elements.get(id);
        },
        createElement() { return new Element(); },
    },
    window: {addEventListener() {}},
    location: {protocol: "https:", host: "offline"},
    WebSocket: Socket, console,
    Event: class Event {},
    fetch: async url => ({
        ok: true,
        async json() {
            return String(url).includes("/default")
                ? {camera_id: null}
                : [];
        },
    }),
    URL: {createObjectURL() { return "blob:offline"; }, revokeObjectURL() {}},
    navigator: {mediaDevices: {getUserMedia() {
        cameraRequests++;
        return Promise.reject(new Error("must be user-triggered"));
    }}},
    setTimeout() { timers++; return timers; }, clearTimeout() {},
});
vm.runInContext(fs.readFileSync(path.join(__dirname,
    "../yolo-service/camera_control/static/camera.js"), "utf8"), context);
assert.equal(cameraRequests, 0, "page load must not request camera permission");
const run = code => vm.runInContext(code, context);
const body = elements.get("recognitionResults");
const html = fs.readFileSync(path.join(__dirname,
    "../yolo-service/camera_control/static/camera.html"), "utf8");
assert.match(html, /<div class="camera-container">[\s\S]*?<video[\s\S]*?<\/video>[\s\S]*?<img id="managedPreview"[\s\S]*?<canvas id="overlay"><\/canvas>[\s\S]*?<\/div>/,
    "browser/server previews and detection overlay must share the positioned camera container");
assert.doesNotMatch(html, /cameraProfile|sourceChoice|API документация|page-subtitle|Технически подробности|DINOv2/);
assert.match(html, /<th scope="col">ID<\/th>/);
assert.match(fs.readFileSync(path.join(__dirname,
    "../yolo-service/camera_control/static/camera.js"), "utf8"),
    /\/api\/yolo\/cameras\/default/);
assert.match(html, /video\[hidden\][\s\S]*?#managedPreview\[hidden\]\s*\{\s*display:\s*none !important;/);
const cameraContainerStyle = html.match(/\.camera-container\s*\{([^}]*)\}/)?.[1] ?? "";
const overlayStyle = html.match(/\.camera-container canvas\s*\{([^}]*)\}/)?.[1] ?? "";
assert.match(cameraContainerStyle, /padding:\s*0\s*;/,
    "camera container must not leave a gap around the video");
assert.match(overlayStyle, /inset:\s*0\s*;/,
    "detection overlay must touch the video window edges");
assert.match(overlayStyle, /width:\s*100%\s*;/);
assert.match(overlayStyle, /height:\s*100%\s*;/);
for (const heading of ["ID", "SKU", "Име", "Бележка", "Сходство (%)", "Статус", "Час"]) {
    assert.match(html, new RegExp(`<th scope="col">${heading.replace(/[()%]/g, "\\$&")}</th>`));
}
run("renderRecognitionEvents([], true)");
assert.equal(body.children[0].children[0].colSpan, 7);
run(`renderRecognitionEvents(Array.from({length: 70}, (_, track_id) =>
    ({track_id, status: "sent", time: "2026-11-26T12:00:00Z"})))`);
assert.equal(body.children.length, 50);
assert.equal(body.children[49].children[0].textContent, "20");
assert.equal(body.children[49].children[5].textContent, "Изпратено");
run(`renderRecognitionEvents([{track_id: 69, status: "matched",
    sku: "<img onerror=alert(1)>", name: "<b>Product</b>", note: "<script>x</script>",
    similarity: .875, time: "2026-11-26T12:00:01Z"}])`);
assert.equal(body.children.length, 50);
assert.equal(body.children[0].children[0].textContent, "69");
assert.equal(body.children[0].children[1].textContent, "<img onerror=alert(1)>");
assert.equal(body.children[0].children[2].textContent, "<b>Product</b>");
assert.equal(body.children[0].children[3].textContent, "<script>x</script>");
assert.equal(body.children[0].children[4].textContent, "87.5%");
assert.equal(body.children[0].children[5].textContent, "Разпознато");
assert.equal(body.children[0].className, "recognition-matched");
const unchangedRow = body.children[0];
run("renderRecognitionEvents([]); renderRecognitionEvents(undefined)");
assert.equal(body.children[0], unchangedRow);
run('renderRecognitionEvents([null, {track_id: 1, status: "__proto__"}])');
assert.equal(body.children[0], unchangedRow);
assert.equal(body.children.length, 50);
assert.equal(timers, 0);
run("activeProfile = {id: 'offline'}; cameraRunning = true; connectTracking(); oldSocket = socket");
assert.equal(body.children.length, 1);
run(`socket.listeners.message({data: JSON.stringify({error: "test",
    recognition_events: [{track_id: 1, status: "unknown"}]})})`);
assert.equal(body.children[0].children[5].textContent, "Непознато");
assert.equal(timers, 1); // Only the pre-existing frame-response scheduling.
run(`socket.listeners.message({data: JSON.stringify({
    recognition_events: [{track_id: 7, status: "sent",
        sequence: 1, time: "2026-11-26T12:00:02Z"}]})})`);
assert.equal(run("pendingTracks.size"), 1);
assert.equal(timers, 2); // Frame scheduling for the sent event.
run("stopTracking()");
assert.equal(body.children.length, 2);
assert.equal(body.children[0].children[5].textContent, "Изпратено");
assert.equal(body.children[1].children[5].textContent, "Непознато");
assert.equal(run("socket !== null"), true, "tracking socket stays open through finalization");
assert.equal(run("pendingTracks.size"), 1);
assert.deepEqual(JSON.parse(run("socket.sent[0]")), {type: "stop"});
run(`socket.listeners.message({data: JSON.stringify({
    recognition_events: [{track_id: 7, status: "matched", sku: "LATE",
        sequence: 2, similarity: .5, time: "2026-11-26T12:00:02Z"}]})})`);
assert.equal(run("pendingTracks.size"), 0);
assert.equal(body.children[0].children[1].textContent, "LATE");
assert.equal(body.children[0].children[5].textContent, "Разпознато");
run(`socket.listeners.message({data: JSON.stringify({
    recognition_events: [{track_id: 8, status: "sent", sequence: 4}]})})`);
assert.equal(run("browserEventGap"), true, "browser event sequence gaps are surfaced");
run("finishResultWait()");
assert.equal(run("socket"), null);
run("activeProfile = {id: 'offline'}; cameraRunning = true; connectTracking()");
run(`oldSocket.listeners.message({data: JSON.stringify({
    recognition_events: [{track_id: 1, status: "matched", sku: "stale"}]})})`);
assert.equal(body.children[0].children[0].colSpan, 7);

(async () => {
    await run("loadDefaultSource()");
    assert.equal(run("activeProfile.kind"), "BROWSER");
    assert.equal(run("activeProfile.id"), null,
        "a null global default means the implicit browser camera");
    assert.equal(cameraRequests, 0, "resolving the browser default must not request capture");
    run("cameraRunning = true; connectTracking(); browserSocket = socket");
    assert.ok(run("browserSocket.url").endsWith("/api/yolo/camera/ws"),
        "virtual Browser default uses the preserved unqualified WebSocket route");
    assert.equal(cameraRequests, 0, "connecting the route still requires a Start gesture");
    run("cameraRunning = false; closeSocket()");

    context.fetch = async url => {
        if (String(url).endsWith("/default")) {
            return {ok: true, json: async () => ({camera_id: "managed-1"})};
        }
        if (String(url).endsWith("/api/yolo/cameras")) {
            return {
                ok: true,
                json: async () => [{
                    id: "managed-1", kind: "RTSP", name: "Demo RTSP Camera",
                }],
            };
        }
        throw new Error(`Unexpected default-source request: ${url}`);
    };
    await run("loadDefaultSource()");
    assert.equal(run("activeProfile.id"), "managed-1");
    assert.equal(run("activeProfile.kind"), "RTSP");
    assert.equal(elements.get("camera").hidden, true);
    assert.equal(elements.get("managedPreview").hidden, true,
        "only one viewport element is visible before Start");

    const requests = [];
    const firstSnapshot = {
        width: 320, height: 568, detections: [], sequence: 0,
        recognition_events: [], gap: false,
    };
    const finalSnapshot = {
        width: 320, height: 568, detections: [], sequence: 1,
        recognition_events: [{
            track_id: 7, status: "matched", sku: "FINAL-SKU",
            sequence: 1, time: "2026-11-29T18:00:00Z",
        }],
        gap: false,
    };
    context.fetch = async (url, options = {}) => {
        const path = String(url);
        requests.push([path, options.method || "GET"]);
        if (path.endsWith("/start")) return {ok: true};
        if (path.endsWith("/preview")) return {ok: false, status: 404};
        if (path.endsWith("/status")) {
            return {ok: true, json: async () => ({status: "failed"})};
        }
        if (path.endsWith("/stop")) {
            return {ok: true, json: async () => ({status: "failed"})};
        }
        if (path.includes("/results")) {
            const resultCount = requests.filter(([requestPath]) =>
                requestPath.includes("/results")).length;
            return {
                ok: true,
                json: async () => resultCount > 1 ? finalSnapshot : firstSnapshot,
            };
        }
        throw new Error(`Unexpected test request: ${path}`);
    };
    await run("handleStartCamera()");
    assert.ok(requests.some(([url, method]) =>
        url.endsWith("/status") && method === "GET"));
    assert.ok(requests.some(([url, method]) =>
        url.endsWith("/stop") && method === "POST"));
    assert.equal(run("cameraRunning"), false);
    assert.equal(elements.get("camera").hidden, true);
    assert.equal(elements.get("managedPreview").hidden, true,
        "failed RTSP source hides stale previews");
    assert.equal(elements.get("status").textContent, "Не излъчва.");
    assert.equal(body.children[0].children[1].textContent, "FINAL-SKU");
    console.log("Camera UI: worker failure/status polling and final server results passed");
})().catch(error => {
    console.error(error);
    process.exitCode = 1;
});
