// Runs one published release-menu.js against a manifest in a minimal DOM and prints the list it renders.
// usage: node harness.mjs SCRIPT MANIFEST PAGE_URL [CURRENT_BASE]
import fs from "node:fs";
import vm from "node:vm";
const [, , scriptPath, manifestPath, pageUrl, currentBase] = process.argv;
const manifest = JSON.parse(fs.readFileSync(manifestPath, "utf8"));
const el = (tag) => { const o = { tag, children: [], attrs: {}, href: "", className: "", _t: "", appendChild(c) { this.children.push(c); return c; }, setAttribute(k, v) { this.attrs[k] = v; },
  set textContent(v) { this._t = v; }, get textContent() { return this._t; } };
  o.classList = { add(c) { o.className += " " + c; } }; return o; };
const menu = { dataset: { releaseManifest: "https://example.invalid/releases.json", currentBase: currentBase || pageUrl }, result: null, replaceChildren(f) { this.result = f; } };
const ctx = { URL, window: { location: new URL(pageUrl) }, fetch: async () => ({ ok: true, json: async () => manifest }),
  document: { querySelector: () => menu, createElement: el, createDocumentFragment: () => el("fragment") } };
vm.runInNewContext(fs.readFileSync(scriptPath, "utf8"), ctx);
await new Promise((r) => setTimeout(r, 100));
const out = [];
for (const li of (menu.result ? menu.result.children : [])) {
  const c = li.children[0];
  out.push(/^h[1-6]$/.test(c.tag) ? { heading: c.textContent } : { label: c.textContent, href: c.href, current: c.attrs["aria-current"] === "page" });
}
process.stdout.write(JSON.stringify(out));
