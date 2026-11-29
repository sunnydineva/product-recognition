import assert from "node:assert/strict";
import {readFileSync} from "node:fs";
import test from "node:test";
import vm from "node:vm";

const root = new URL("../../main/resources/static/ui/", import.meta.url);
const app = readFileSync(new URL("app.js", root), "utf8").replace(/^import .*;\n/, "");
const core = readFileSync(new URL("core.js", root), "utf8");
const {request} = await import("data:text/javascript;base64," + Buffer.from(core).toString("base64"));
const flush = async () => { for (let i = 0; i < 20; i++) await Promise.resolve(); };
const product = id => ({id, sku: `SKU${id}`, name: `Name${id}`, stock: {quantity: 9}, active: true});
const page = (items = [product(1), product(2)], number = 0) =>
    ({content: items, number, first: number === 0, last: false, totalPages: 3, totalElements: 6});

function harness() {
    class Element {
        children = [];
        value = "";
        textContent = "";
        attributes = {};
        appendChild(child) { this.children.push(child); }
        replaceChildren() { this.children = []; }
        setAttribute(key, value) { this.attributes[key] = value; }
        focus() {}
    }
    // Only actual HTML IDs are available: missing form wiring fails the test.
    const html = readFileSync(new URL("index.html", root), "utf8");
    const elements = new Map([...html.matchAll(/id="([^"]+)"/g)].map(([, id]) => [id, new Element()]));
    const el = id => {
        assert.ok(elements.has(id), `Missing HTML element ${id}`);
        return elements.get(id);
    };
    const calls = [], timers = new Map();
    let clock = 0, timerId = 0;
    const context = vm.createContext({
        document: {getElementById: el, createElement: () => new Element()},
        URLSearchParams,
        setTimeout: (fn, delay) => { timers.set(++timerId, {fn, at: clock + delay}); return timerId; },
        clearTimeout: id => timers.delete(id),
        request: (path, options) => request(path, options, (url, init) => new Promise((resolve, reject) => {
            calls.push({url, ...init, reject, reply: (body, status = 200) =>
                resolve({ok: status < 400, status, json: async () => body})});
        })),
        sessionStorage: {},
        createAdjustments: () => ({pending: null}),
    });
    vm.runInContext(app, context);
    const tick = async ms => {
        clock += ms;
        for (const [id, timer] of timers) if (timer.at <= clock) { timers.delete(id); timer.fn(); }
        await flush();
    };
    const submit = id => el(id).onsubmit({preventDefault() {}});
    const input = (id, value) => { el(id).value = value; el(id).oninput(); };
    const run = code => vm.runInContext(code, context);
    const select = async id => {
        el("products").children[id - 1].children[5].children[0].onclick();
        calls.at(-1).reply(product(id));
        await flush();
        calls.at(-1).reply(page([]));
        await flush();
    };
    const setAdjustment = adjustment => {
        context.adjustmentForTest = adjustment;
        run("adjustments = adjustmentForTest");
    };
    return {el, calls, tick, submit, input, select, run, setAdjustment,
        selectedName: () => vm.runInContext("selected?.name", context)};
}

test("wired search debounces 350ms, resets pagination, rejects stale success/error immediately", async () => {
    const h = harness();
    h.calls[0].reply(page());
    await flush();
    const edit = h.el("products").children[0].children[5].children[0];
    assert.equal(edit.textContent, "Редактирай");
    assert.equal(edit.attributes["aria-label"], "Редактирай SKU1");
    h.el("productsNext").onclick();
    assert.match(h.calls[1].url, /page=1/);
    h.input("search", "milk");
    h.calls[1].reply(page([product(1)], 1));
    await flush();
    assert.equal(h.el("products").children.length, 0);
    assert.equal(h.el("productsNext").disabled, true);
    await h.tick(349);
    assert.equal(h.calls.length, 2);
    h.input("search", "milk tea");
    await h.tick(349);
    assert.equal(h.calls.length, 2);
    await h.tick(1);
    assert.match(h.calls[2].url, /page=0.*search=milk\+tea/);
    h.input("search", "coffee");
    h.calls[2].reject(new Error("stale error"));
    await flush();
    assert.doesNotMatch(h.el("productsStatus").textContent, /stale error/);
    // Enter and the search button both use native form submission.
    h.submit("searchForm");
    assert.match(h.calls[3].url, /page=0.*search=coffee/);
    await h.tick(350);
    assert.equal(h.calls.length, 4, "submit cancels pending debounce");
    h.calls[3].reply(page());
    await flush();
    assert.equal(h.el("products").children.length, 2);
});

test("wired name form PATCHes only name, blocks duplicates, preserves errors/drafts and stock inputs", async () => {
    const h = harness();
    h.calls[0].reply(page());
    await flush();
    await h.select(1);
    h.input("productName", "   ");
    await h.submit("productForm");
    assert.equal(h.calls.length, 3);
    h.input("productName", "a".repeat(256));
    await h.submit("productForm");
    assert.equal(h.calls.length, 3);
    h.input("productName", " New name ");
    h.el("quantity").value = "4";
    const save = h.submit("productForm");
    await h.submit("productForm");
    assert.equal(h.calls.length, 4);
    assert.equal(h.el("productFields").disabled, true);
    assert.equal(h.calls[3].url, "/api/inventory/v1/products/1");
    assert.equal(h.calls[3].method, "PATCH");
    assert.deepEqual(JSON.parse(h.calls[3].body), {name: "New name"});
    assert.deepEqual({...h.calls[3].headers}, {"Content-Type": "application/json"});
    h.calls[3].reply({}, 400);
    await save;
    assert.equal(h.el("productName").value, " New name ");
    assert.match(h.el("productStatus").textContent, /HTTP 400/);
    assert.equal(h.el("productFields").disabled, false);
    const retry = h.submit("productForm");
    h.calls[4].reply({...product(1), name: "New name"});
    await retry;
    assert.equal(h.el("productName").value, "New name");
    assert.equal(h.el("selectedHeading").textContent, "SKU1 — New name");
    assert.equal(h.el("quantity").value, "4");
    assert.equal(h.el("selectedStock").textContent, "Наличност: 9");
    assert.equal(h.calls.filter(c => c.method === "POST").length, 0);
});

test("selection and save responses cannot overwrite another selection; drafts survive refresh", async () => {
    const h = harness();
    h.calls[0].reply(page());
    await flush();
    h.el("products").children[0].children[5].children[0].onclick();
    const oldSelection = h.calls.at(-1);
    await h.select(2);
    oldSelection.reply(product(1));
    await flush();
    assert.equal(h.el("productName").value, "Name2");
    h.input("productName", "Draft2");
    const save = h.submit("productForm"), pending = h.calls.at(-1);
    await h.select(1);
    h.input("productName", "Draft1");
    pending.reply({...product(2), name: "Draft2"});
    await save;
    assert.equal(h.el("productName").value, "Draft1");
    assert.equal(h.el("selectedHeading").textContent, "SKU1 — Name1");
    assert.equal(h.el("productStatus").textContent, "");
    h.calls.at(-1).reply(page());
    await flush();
    h.el("refresh").onclick();
    h.calls.at(-1).reply({...product(1), stock: {quantity: 12}});
    await flush();
    h.calls.at(-1).reply(page([]));
    await flush();
    assert.equal(h.el("productName").value, "Draft1");
    assert.equal(h.el("selectedStock").textContent, "Наличност: 12");
});

test("successful stock correction remains successful when its refresh fails", async () => {
    const h = harness();
    h.calls[0].reply(page());
    await flush();
    await h.select(1);

    const adjustment = {
        pending: {productId: 1},
        async send() {
            this.pending = null;
            return {id: 44, quantityAfter: 10};
        },
    };
    h.setAdjustment(adjustment);
    const sending = h.run("sendAdjustment()");
    await flush();

    const productsRefresh = h.calls.at(-1);
    productsRefresh.reply(page());
    await flush();
    const stockRefresh = h.calls.at(-1);
    assert.equal(stockRefresh.url, "/api/inventory/v1/products/1");
    stockRefresh.reject(new Error("refresh unavailable"));
    await sending;

    assert.match(h.el("adjustStatus").textContent, /Приложено в inventory/);
    assert.doesNotMatch(h.el("adjustStatus").textContent, /отхвърлена/);
    assert.match(h.el("productsStatus").textContent, /Неуспешно обновяване на наличността/);
});

test("older stock refresh responses cannot overwrite a newer quantity", async () => {
    const h = harness();
    h.calls[0].reply(page());
    await flush();
    await h.select(1);

    h.el("refresh").onclick();
    const oldProductsRefresh = h.calls.at(-2);
    const oldStockRefresh = h.calls.at(-1);
    h.el("refresh").onclick();
    const newProductsRefresh = h.calls.at(-2);
    const newStockRefresh = h.calls.at(-1);

    newProductsRefresh.reply(page());
    oldProductsRefresh.reply(page());
    newStockRefresh.reply({...product(1), stock: {quantity: 14}});
    await flush();
    h.calls.at(-1).reply(page([]));
    await flush();
    oldStockRefresh.reply({...product(1), stock: {quantity: 12}});
    await flush();

    assert.equal(h.el("selectedStock").textContent, "Наличност: 14");
});

test("a failed save after switching cannot replace the new form status or lose the old draft", async () => {
    const h = harness();
    h.calls[0].reply(page());
    await flush();
    await h.select(1);
    h.input("productName", "Draft1");
    const save = h.submit("productForm"), pending = h.calls.at(-1);
    await h.select(2);
    h.input("productName", "Draft2");
    pending.reject(new Error("offline"));
    await save;
    assert.equal(h.el("productName").value, "Draft2");
    assert.equal(h.el("productStatus").textContent, "");
    assert.equal(h.el("productFields").disabled, false);
    await h.select(1);
    assert.equal(h.el("productName").value, "Draft1");
});

for (const success of [true, false]) {
    for (const getFirst of [true, false]) {
        for (const newerDraft of [true, false]) {
            test(`A→B→A: PATCH ${success ? "success" : "failure"}, GET ${
                getFirst ? "before" : "after"} PATCH, newer draft=${newerDraft}`, async () => {
                const h = harness();
                h.calls[0].reply(page());
                await flush();
                await h.select(1);
                h.input("productName", "Sent name");
                const save = h.submit("productForm");
                const patch = h.calls.at(-1);
                await h.submit("productForm");
                // Synthetic input also checks that a newer draft is never cleared by
                // the older save, even if an edit is delivered while fields are locked.
                if (newerDraft) h.input("productName", "Newer draft");
                await h.select(2);
                h.el("products").children[0].children[5].children[0].onclick();
                const get = h.calls.at(-1);
                const finishGet = async () => {
                    get.reply(product(1)); // Deliberately stale canonical name.
                    await flush();
                    h.calls.at(-1).reply(page([]));
                    await flush();
                };
                if (getFirst) await finishGet();
                assert.equal(h.el("productFields").disabled, true);
                await h.submit("productForm");
                assert.equal(h.calls.filter(c => c.method === "PATCH").length, 1,
                    "reselection must not permit a duplicate save");
                if (success) patch.reply({...product(1), name: "Canonical saved name"});
                else patch.reply({}, 400);
                await save;
                if (!getFirst) await finishGet();
                const canonical = success ? "Canonical saved name" : "Name1";
                assert.equal(h.el("selectedHeading").textContent, `SKU1 — ${canonical}`);
                assert.equal(h.selectedName(), canonical, "stock confirmation uses canonical name too");
                assert.equal(h.el("productName").value,
                    newerDraft ? "Newer draft" : success ? canonical : "Sent name");
                assert.equal(h.el("productFields").disabled, false);
                assert.equal(h.el("detail").hidden, false);
                assert.equal(h.el("productStatus").className, success ? "success" : "error");
                assert.match(h.el("productStatus").textContent,
                    success ? /Името е запазено/ : /Неуспешно запазване: HTTP 400/);
            });
        }
    }
}

test("enrollment moves existing name outside optional details without changing field wording", () => {
    const html = readFileSync(new URL("../../../../ai-service/yolo-service/enrollment/static/enroll.html",
        import.meta.url), "utf8");
    const data = html.match(/<section id="dataStep"[\s\S]*?<\/section>/)[0];
    const extra = data.match(/<details id="extraDetails">[\s\S]*?<\/details>/)[0];
    assert.equal((data.match(/id="name"/g) || []).length, 1);
    assert.match(data, /<label for="name">Име<\/label>\s*<input id="name" type="text" maxlength="255" autocomplete="off">/);
    assert.ok(data.indexOf('id="name"') < data.indexOf('id="extraDetails"'));
    assert.doesNotMatch(extra, /id="name"/);
    assert.match(extra, /<label for="note">Бележка<\/label>/);
    assert.match(extra, /<input id="note" type="text" maxlength="2000" autocomplete="off">/);
});
