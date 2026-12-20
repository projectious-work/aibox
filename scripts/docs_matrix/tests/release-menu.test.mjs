// The checkout's release-menu.js (docs-site/static/js/release-menu.js) in the minimal DOM of the legacy-client harness:
// it must do nothing for an unknown schemaVersion, an invalid manifest or a failing fetch (J-DM-14 b), and render only
// releases[] entries of a schema version 2 manifest. usage: node release-menu.test.mjs [REPO_ROOT]
import fs from "node:fs";
import vm from "node:vm";
import path from "node:path";
import assert from "node:assert/strict";

const root = path.resolve(process.argv[2] || ".");
const script = fs.readFileSync(path.join(root, "docs-site/static/js/release-menu.js"), "utf8");
const manifest = JSON.parse(fs.readFileSync(path.join(root, "docs/specs/docs-matrix/v1/fixtures/manifests/m03-matrix.json"), "utf8"));

const el = (tag) => { const o = { tag, children: [], attrs: {}, dataset: {}, href: "", className: "", _t: "", appendChild(c) { this.children.push(c); return c; },
  setAttribute(k, v) { this.attrs[k] = v; }, removeAttribute(k) { delete this.attrs[k]; }, addEventListener() {},
  set textContent(v) { this._t = v; }, get textContent() { return this._t; } };
  o.classList = { add(c) { o.className += " " + c; }, remove() {}, contains() { return false; } }; return o; };

async function run(fetchImpl, pageUrl = "https://example.invalid/aibox/v1.x/") {
  const menu = { dataset: { releaseManifest: "https://example.invalid/aibox/releases.json", currentBase: pageUrl }, result: null, replaceChildren(f) { this.result = f; },
    querySelectorAll: () => [], querySelector: () => null, addEventListener() {} };
  const errors = [];
  const ctx = { URL, console: { error: (...a) => errors.push(a), warn: (...a) => errors.push(a), log() {} }, window: { location: new URL(pageUrl), addEventListener() {} },
    fetch: fetchImpl, document: { querySelector: () => menu, querySelectorAll: () => [menu], createElement: el, createDocumentFragment: () => el("fragment"),
      addEventListener() {}, readyState: "complete" } };
  vm.runInNewContext(script, ctx);
  await new Promise((r) => setTimeout(r, 150));
  return { menu, errors };
}
const ok = (m) => async () => ({ ok: true, status: 200, json: async () => m, text: async () => JSON.stringify(m) });

for (const [name, doc] of [["unknown schemaVersion", { ...manifest, schemaVersion: 3 }], ["schemaVersion 1", { ...manifest, schemaVersion: 1 }],
  ["invalid manifest", { schemaVersion: 2 }], ["not an object", [1, 2]], ["null", null]]) {
  const { menu, errors } = await run(ok(doc));
  assert.equal(menu.result, null, `${name}: the Hugo-rendered list must stay untouched`);
  assert.equal(errors.length, 0, `${name}: nothing visible is raised`);
}
for (const [name, f] of [["failing fetch", async () => { throw new Error("offline"); }], ["HTTP 500", async () => ({ ok: false, status: 500, json: async () => ({}) })],
  ["bad JSON", async () => ({ ok: true, status: 200, json: async () => { throw new SyntaxError("x"); } })]]) {
  const { menu, errors } = await run(f);
  assert.equal(menu.result, null, `${name}: untouched`);
  assert.equal(errors.length, 0, `${name}: nothing raised`);
}
// a valid schema version 2 manifest: only releases[] entries, never a hidden one
const { menu } = await run(ok(manifest));
const hidden = new Set(manifest.lines.flatMap((l) => (l.hidden || []).map((h) => h.version)));
const shown = new Set(manifest.lines.flatMap((l) => l.releases.map((r) => r.version)));
assert.ok(menu.result, "a valid manifest renders");
if (menu.result) {
  const text = menu.result.children.map((li) => JSON.stringify(li)).join("");
  for (const v of hidden) assert.ok(!text.includes(`"${v}"`) && !text.includes(`_t":"${v}`), `hidden ${v} must not be rendered`);
  assert.ok([...shown].some((v) => text.includes(v)), "shown entries are rendered");
}
console.log("release-menu.js: ok");
