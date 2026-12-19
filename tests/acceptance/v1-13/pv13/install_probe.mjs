// Runs the Feature install.sh of workspace/preview in a test root (the Test Doubles of features/test) and prints one JSON line:
//   {status, output, root, state}. The expectations are the specification's, written in j_install.py; this file only drives the installer.
// usage: node install_probe.mjs <repo> '<json: {arch, os, vimrc (string|null), vimAvailable}>'
import {cpSync, existsSync, mkdtempSync, readFileSync, writeFileSync} from 'node:fs';
import {tmpdir} from 'node:os';
import {join} from 'node:path';
import {pathToFileURL} from 'node:url';

const [repo, spec] = process.argv.slice(2);
const opt = {arch: 'amd64', os: 'debian-13', vimrc: null, vimAvailable: true, ...JSON.parse(spec)};
const imp = (p) => import(pathToFileURL(join(repo, p)).href);
const {loadCatalog, stageFeatures} = await imp('scripts/v1-05-features.mjs');
const h = await imp('features/test/harness.mjs');
const executables = ['aibox-preview', 'aibox-tex', 'aibox-copy', 'aibox-pdf-server'];
const bin = h.tempDir('bin');
for (const arch of ['amd64', 'arm64']) for (const name of executables) h.writeFile(join(bin, `${name}-linux-${arch}`), `#!/bin/sh\necho ${name} 1.0.0 ${arch}\n`, 0o755);
const out = h.tempDir('stage');
const staged = stageFeatures(loadCatalog(), {registry: 'localhost:5000/aibox-features', out, only: ['workspace/preview'], runtimeBinDir: bin});
const feature = join(staged.namespaces[0].dir, 'preview');
const container = h.makeContainer({os: opt.os, arch: opt.arch, available: opt.vimAvailable ? ['vim'] : []});
writeFileSync(join(container.state, 'versions-vim'), '2:9.1.1230-2+deb13u2\n');
const pins = JSON.parse(readFileSync(join(feature, 'pins.json'), 'utf8'));
const table = Object.fromEntries(readFileSync(join(feature, 'SHA256SUMS'), 'utf8').trim().split('\n').map((l) => l.split(/  +/).reverse()));
for (const item of pins.items) if (item.kind === 'built') { item.status = 'verified'; item.sha256 = {amd64: table[`bin/${item.name}-linux-amd64`], arm64: table[`bin/${item.name}-linux-arm64`]}; }
const pinsFile = join(h.tempDir('pins'), 'pins.json');
writeFileSync(pinsFile, JSON.stringify(pins, null, 2) + '\n');
if (opt.vimrc !== null) h.writeFile(join(container.root, 'etc/vim/vimrc.local'), opt.vimrc);
if (opt.tamper) writeFileSync(join(feature, opt.tamper), 'tampered\n', {flag: 'a'});
if (opt.dropEntry) writeFileSync(join(feature, 'SHA256SUMS'), readFileSync(join(feature, 'SHA256SUMS'), 'utf8').split('\n').filter((l) => !l.endsWith('  ' + opt.dropEntry)).join('\n'));
const r = h.runFeature(feature, container, {env: {AIBOX_PREVIEW_PINS_FILE: pinsFile}});
const lines = (f) => (existsSync(join(container.state, f)) ? readFileSync(join(container.state, f), 'utf8').split('\n').filter(Boolean) : []);
// the harness removes its directories when this process exits: the finished root is copied out for the caller (who removes it)
const keep = mkdtempSync(join(tmpdir(), 'pv13-install-'));
cpSync(container.root, join(keep, 'root'), {recursive: true, verbatimSymlinks: true});
console.log(JSON.stringify({status: r.status, output: r.output, root: join(keep, 'root'), keep, curl: lines('curl.log'), apt: lines('apt.log'), installed: lines('installed')}));
