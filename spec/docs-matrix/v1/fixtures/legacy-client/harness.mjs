// Runs one published release-menu.js against a manifest in a minimal DOM and prints the list it renders.
// usage: node harness.mjs SCRIPT MANIFEST PAGE_URL
import fs from "node:fs";
import vm from "node:vm";
const [, , scriptPath, manifestPath, pageUrl] = process.argv;
const manifest = JSON.parse(fs.readFileSync(manifestPath, "utf8"));
const el = (tag) => ({ tag, children: [], attrs: {}, href: "", _t: "", appendChild(c) { this.children.push(c); return c; }, setAttribute(k, v) { this.attrs[k] = v; },
  set textContent(v) { this._t = v; }, get textContent() { return this._t; } });
const menu = { dataset: { releaseManifest: "https://example.invalid/releases.json" }, result: null, replaceChildren(f) { this.result = f; } };
const ctx = { URL, window: { location: new URL(pageUrl) }, fetch: async () => ({ ok: true, json: async () => manifest }),
  document: { querySelector: () => menu, createElement: el, createDocumentFragment: () => el("fragment") } };
vm.runInNewContext(fs.readFileSync(scriptPath, "utf8"), ctx);
await new Promise((r) => setTimeout(r, 100));
const out = [];
for (const li of (menu.result ? menu.result.children : [])) {
  const c = li.children[0];
  out.push(c.tag === "h2" ? { heading: c.textContent } : { label: c.textContent, href: c.href, current: c.attrs["aria-current"] === "page" });
}
process.stdout.write(JSON.stringify(out));
