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
    getContext() { return {clearRect() {}}; }
    set innerHTML(_) { throw new Error("Unsafe HTML rendering"); }
}
const elements = new Map();
let timers = 0;
class Socket {
    static OPEN = 1;
    constructor() { this.listeners = {}; this.readyState = 1; }
    addEventListener(name, fn) { this.listeners[name] = fn; }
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
    setTimeout() { timers++; return timers; }, clearTimeout() {},
});
vm.runInContext(fs.readFileSync(path.join(__dirname,
    "../yolo-service/camera_control/static/camera.js"), "utf8"), context);
const run = code => vm.runInContext(code, context);
const body = elements.get("recognitionResults");
const html = fs.readFileSync(path.join(__dirname,
    "../yolo-service/camera_control/static/camera.html"), "utf8");
assert.match(html, /<div class="camera-container">[\s\S]*?<video[\s\S]*?<\/video>[\s\S]*?<canvas id="overlay"><\/canvas>[\s\S]*?<\/div>/,
    "video and detection overlay must share the positioned camera container");
const cameraContainerStyle = html.match(/\.camera-container\s*\{([^}]*)\}/)?.[1] ?? "";
const overlayStyle = html.match(/\.camera-container canvas\s*\{([^}]*)\}/)?.[1] ?? "";
assert.match(cameraContainerStyle, /padding:\s*0\s*;/,
    "camera container must not leave a gap around the video");
assert.match(overlayStyle, /inset:\s*0\s*;/,
    "detection overlay must touch the video window edges");
assert.match(overlayStyle, /width:\s*100%\s*;/);
assert.match(overlayStyle, /height:\s*100%\s*;/);
for (const heading of ["Track ID", "SKU", "Име", "Бележка", "Сходство (%)", "Статус", "Час"]) {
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
run("cameraRunning = true; connectTracking(); oldSocket = socket");
assert.equal(body.children.length, 1);
run(`socket.listeners.message({data: JSON.stringify({error: "test",
    recognition_events: [{track_id: 1, status: "unknown"}]})})`);
assert.equal(body.children[0].children[5].textContent, "Непознато");
assert.equal(timers, 1); // Only the pre-existing frame-response scheduling.
run(`socket.listeners.message({data: JSON.stringify({
    recognition_events: [{track_id: 7, status: "sent",
        time: "2026-11-26T12:00:02Z"}]})})`);
assert.equal(run("pendingTracks.size"), 1);
assert.equal(timers, 2); // Frame scheduling for the sent event.
run("stopTracking()");
assert.equal(body.children.length, 2);
assert.equal(body.children[0].children[5].textContent, "Изпратено");
assert.equal(body.children[1].children[5].textContent, "Непознато");
assert.equal(run("socket !== null"), true, "socket kept for late results");
assert.equal(run("pendingTracks.size"), 1);
assert.equal(run("resultIdleTimer"), null, "no idle close while pending");
run(`socket.listeners.message({data: JSON.stringify({
    recognition_events: [{track_id: 7, status: "matched", sku: "LATE",
        similarity: .5, time: "2026-11-26T12:00:02Z"}]})})`);
assert.equal(run("pendingTracks.size"), 0);
assert.notEqual(run("resultIdleTimer"), null, "idle close after last result");
assert.equal(body.children[0].children[1].textContent, "LATE");
assert.equal(body.children[0].children[5].textContent, "Разпознато");
run("finishResultWait()");
assert.equal(run("socket"), null);
run("cameraRunning = true; connectTracking()");
run(`oldSocket.listeners.message({data: JSON.stringify({
    recognition_events: [{track_id: 1, status: "matched", sku: "stale"}]})})`);
assert.equal(body.children[0].children[0].colSpan, 7);
assert.equal(timers, 4);
console.log("Camera UI: metadata columns, bounds, safe text, correlation, late results, reset, stale socket and pacing passed");
