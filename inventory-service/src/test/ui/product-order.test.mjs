import assert from "node:assert/strict";
import {readFileSync} from "node:fs";
import test from "node:test";
import vm from "node:vm";

const root = new URL("../../main/resources/static/ui/", import.meta.url);
const app = readFileSync(new URL("app.js", root), "utf8").replace(/^import .*;\n/, "");
const html = readFileSync(new URL("index.html", root), "utf8");

test("product list requests newest products first, then uses id for stable ties", async () => {
    class Element {
        children = [];
        value = "";
        textContent = "";
        attributes = {};
        appendChild(child) { this.children.push(child); }
        replaceChildren() { this.children = []; }
        setAttribute(name, value) { this.attributes[name] = value; }
        focus() {}
    }

    const elements = new Map([...html.matchAll(/id="([^"]+)"/g)]
        .map(([, id]) => [id, new Element()]));
    const requests = [];
    const context = vm.createContext({
        document: {
            getElementById: id => elements.get(id),
            createElement: () => new Element(),
        },
        URLSearchParams,
        setTimeout,
        clearTimeout,
        request: async path => {
            requests.push(path);
            return {content: [], number: 0, first: true, last: true, totalPages: 0, totalElements: 0};
        },
        sessionStorage: {},
        createAdjustments: () => ({pending: null}),
    });

    vm.runInContext(app, context);
    await new Promise(resolve => setImmediate(resolve));

    const requestUrl = new URL(requests[0], "http://localhost");
    assert.deepEqual(requestUrl.searchParams.getAll("sort"), ["createdAt,desc", "id,desc"]);
});
