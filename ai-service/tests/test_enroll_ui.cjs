// Deterministic browser stubs: no real camera, model, requests or stock writes.
const assert = require("node:assert/strict");
const fs = require("node:fs");
const vm = require("node:vm");
const path = require("node:path");
class Element {
    constructor() { this.value = ""; this.children = []; this.dataset = {}; this.hidden = false; }
    append(...children) { this.children.push(...children); }
    appendChild(child) { this.children.push(child); }
    replaceChildren() { this.children = []; }
    removeAttribute(name) { delete this[name]; }
    focus() {}
    pause() {}
    play() { return Promise.resolve(); }
    set innerHTML(_) { throw Error("Unsafe HTML"); }
}
const elements = new Map();
const get = id => { if (!elements.has(id)) elements.set(id, new Element()); return elements.get(id); };
let stopped = 0, failCamera = false, failPreview = false, failApprove = false;
const calls = [], forms = [];
const recorderInstances = [];
class Recorder {
    static isTypeSupported() { return true; }
    constructor() { this.listeners = {}; recorderInstances.push(this); }
    addEventListener(name, callback) { this.listeners[name] = callback; }
    start() { this.state = "recording"; }
    stop() {
        this.state = "inactive";
        this.listeners.dataavailable({data: new Blob(["video"])});
        this.listeners.stop();
    }
}
class Form {
    constructor() { this.fields = {}; forms.push(this); }
    append(key, value) { this.fields[key] = value; }
}
const context = vm.createContext({
    document: {
        getElementById: get, createElement: () => new Element(), createTextNode: text => text,
        querySelectorAll: () => [{dataset: {index: "0"}}],
    },
    window: {MediaRecorder: Recorder, addEventListener() {}}, MediaRecorder: Recorder,
    navigator: {mediaDevices: {getUserMedia: async () => {
        if (failCamera) throw Error("denied");
        return {getTracks: () => [{stop() { stopped++; }}]};
    }}},
    URL: {createObjectURL: () => "blob:test", revokeObjectURL() {}},
    Blob, FormData: Form, setTimeout: () => 1, clearTimeout() {},
    fetch: async (url, options) => {
        calls.push({url, options});
        if (url.endsWith("/preview")) {
            if (failPreview) throw Error("offline");
            return {ok: true, json: async () => ({
                session_id: "session-" + forms.length,
                detections: [{image_id: "img1", image: "data:image/jpeg;base64,"}],
            })};
        }
        if (url.endsWith("/approve")) {
            if (failApprove) throw Error("offline");
            return {ok: true, json: async () => ({sku: "B", approved_count: 1})};
        }
        throw Error("db check offline");
    },
});
const run = code => vm.runInContext(code, context);
vm.runInContext(fs.readFileSync(path.join(__dirname,
    "../yolo-service/enrollment/static/enroll.js"), "utf8"), context);

(async () => {
    // No SKU is needed to capture; stop manually, no upload until details submitted.
    await get("startCamera").onclick();
    const capture = get("record").onclick();
    assert.equal(run("recording"), true);
    get("stopRecording").onclick();
    await capture;
    assert.equal(calls.length, 0);
    assert.ok(run("clip.size") > 0);
    assert.ok(stopped > 0);
    get("continue").onclick();
    assert.equal(get("dataStep").hidden, false);
    assert.equal(get("captureStep").hidden, true);
    await get("detailsForm").onsubmit({preventDefault() {}});
    assert.equal(calls.length, 0, "blank SKU rejected");
    get("sku").value = "A";
    get("name").value = "<b>Product</b>";
    get("initialQuantity").value = "5";
    failPreview = true;
    await get("detailsForm").onsubmit({preventDefault() {}});
    assert.ok(run("clip.size") > 0);
    assert.equal(get("dataStep").hidden, false);
    failPreview = false;
    await get("detailsForm").onsubmit({preventDefault() {}});
    assert.equal(forms.at(-1).fields.sku, "A");
    assert.equal(forms.at(-1).fields.initial_quantity, "5");
    assert.equal(get("reviewStep").hidden, false);
    assert.match(get("summary").textContent, /<b>Product<\/b>/);
    const previews = forms.length;
    get("backDetails").onclick();
    get("name").value = "Changed";
    await get("detailsForm").onsubmit({preventDefault() {}});
    assert.equal(forms.length, previews, "reuse preview for same SKU");
    get("backDetails").onclick();
    get("sku").value = "B";
    await get("detailsForm").onsubmit({preventDefault() {}});
    assert.equal(forms.length, previews + 1, "new SKU needs new session");
    failCamera = true;
    await get("retryRecording").onclick();
    assert.ok(run("clip.size") > 0, "permission denial preserves clip");
    assert.equal(get("sku").value, "B");
    failApprove = true;
    await get("approveImages").onclick();
    assert.equal(run("approved"), false);
    assert.ok(run("currentSessionId"));
    failApprove = false;
    const firstApproval = get("approveImages").onclick();
    await get("approveImages").onclick(); // ignored while busy
    await firstApproval;
    assert.equal(run("approved"), true);
    assert.equal(get("nextProduct").hidden, false);
    assert.equal(run("clip"), null);
    assert.match(get("dbStatus").textContent, /записът вече е потвърден/);
    const approvals = calls.filter(call => call.url.endsWith("/approve"));
    assert.equal(approvals.length, 2); // one failed, one successful
    assert.equal(JSON.parse(approvals.at(-1).options.body).initial_quantity, 5);
    assert.equal(JSON.parse(approvals.at(-1).options.body).name, "Changed");
    get("nextProduct").onclick();
    assert.equal(get("sku").value, "");
    assert.equal(get("initialQuantity").value, "0");
    assert.equal(get("captureStep").hidden, false);
    console.log("Enrollment wizard: capture-first, navigation, retry, SKU binding, metadata, approval and reset passed");
})().catch(error => { console.error(error); process.exitCode = 1; });
