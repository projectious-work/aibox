// Runs a release-menu.js against a permissive DOM and a scripted fetch, and reports what it did.
// usage: node probe.mjs SCRIPT MODE PAGE_URL [MANIFEST_FILE]
//   MODE: ok (fetch answers MANIFEST_FILE), badjson (json() throws), status (ok false, 500), reject (fetch rejects)
// stdout: {"mutations":[...],"strings":[...],"uncaught":[...],"rendered":bool}
import fs from "node:fs";
import vm from "node:vm";
const [, , scriptPath, mode, pageUrl, manifestPath] = process.argv;
const log = { mutations: [], strings: [], uncaught: [] };
const note = (v) => { if (typeof v === "string") log.strings.push(v); };
const MUTATORS = new Set(["replaceChildren", "append", "appendChild", "prepend", "insertBefore", "insertAdjacentHTML", "replaceWith", "after", "before", "remove"]);
const SETTERS = new Set(["innerHTML", "outerHTML", "textContent", "innerText"]);
function proxy(name, visible) {
  const target = function () {};
  const store = {};
  return new Proxy(target, {
    get(_t, prop) {
      if (prop === Symbol.toPrimitive) return () => "";
      if (prop === "then" || typeof prop === "symbol") return undefined;
      if (prop in store) return store[prop];
      if (prop === "dataset") return store.dataset = (name === "menu" ? { releaseManifest: "https://example.invalid/releases.json", currentBase: pageUrl } : {});
      if (prop === "children" || prop === "childNodes") return [];
      if (prop === "length") return 0;
      if (prop === "classList") return { add() {}, remove() {}, toggle() {}, contains() { return false; } };
      if (["querySelector", "closest", "getElementById", "firstElementChild"].includes(prop) && name === "menu") return () => menuProxy;
      if (prop === "querySelectorAll" || prop === "getElementsByTagName") return () => (name === "menu" ? [menuProxy] : []);
      return (...args) => {
        args.forEach(note);
        if (visible && MUTATORS.has(prop)) log.mutations.push(`${name}.${String(prop)}`);
        if (prop === "createElement") return proxy("created", false);
        if (prop === "createDocumentFragment") return proxy("fragment", false);
        return proxy(`${name}.${String(prop)}`, visible);
      };
    },
    set(_t, prop, value) {
      note(value);
      if (visible && SETTERS.has(prop)) log.mutations.push(`${name}.${String(prop)}=`);
      store[prop] = value;
      return true;
    },
    apply() { return proxy(name + "()", visible); },
  });
}
const menuProxy = proxy("menu", true);
const body = proxy("body", true);
const manifest = mode === "ok" ? JSON.parse(fs.readFileSync(manifestPath, "utf8")) : null;
const response = {
  ok: { ok: true, status: 200, json: async () => manifest },
  badjson: { ok: true, status: 200, json: async () => { throw new SyntaxError("Unexpected token"); } },
  status: { ok: false, status: 500, json: async () => ({}) },
}[mode];
const fetch = mode === "reject" ? async () => { throw new TypeError("network"); } : async () => response;
const document = { querySelector: () => menuProxy, querySelectorAll: () => [menuProxy], getElementById: () => menuProxy, body,
  createElement: () => proxy("created", false), createDocumentFragment: () => proxy("fragment", false), addEventListener() {}, readyState: "complete" };
const win = { location: new URL(pageUrl), addEventListener() {}, alert: (m) => log.mutations.push("window.alert") };
process.on("uncaughtException", (e) => log.uncaught.push(String(e)));
process.on("unhandledRejection", (e) => log.uncaught.push(String(e)));
const ctx = { URL, window: win, fetch, document, console: { log() {}, warn() {}, error() {}, info() {} }, setTimeout, clearTimeout,
  alert: win.alert, location: win.location, Promise, JSON, Object, Array, String, Set, Map, Math, Number, Boolean, Error, TypeError };
ctx.globalThis = ctx;
try { vm.runInNewContext(fs.readFileSync(scriptPath, "utf8"), ctx); } catch (e) { log.uncaught.push(String(e)); }
await new Promise((r) => setTimeout(r, 300));
const rendered = log.mutations.some((m) => m.startsWith("menu."));
process.stdout.write(JSON.stringify({ ...log, rendered }));
