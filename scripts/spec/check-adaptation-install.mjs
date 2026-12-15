// Install check of an adapted copy of a Tool Feature in the component harness of features/test (offline, no aibox binary).
// usage: node check-adaptation-install.mjs <emit-dir>
// <emit-dir> comes from `check-guidance-fixtures.py emit-live <emit-dir>`: tree/ (the adapted copy), omit-R3/ and omit-R4/ (the
// copy without that step), archives/k9s_<version>_<arch>.tar.gz and params.json.
import {cpSync, chmodSync, existsSync, readFileSync, statSync} from 'node:fs';
import {join} from 'node:path';
import {fileURLToPath} from 'node:url';
import {dirname} from 'node:path';
const here = dirname(fileURLToPath(import.meta.url));
const {makeContainer, serve, runFeature, snapshot, tempDir, installedVersion, errorLines, repoRoot} = await import(join(here, '../../features/test/harness.mjs'));
import {createHash} from 'node:crypto';
import {readdirSync} from 'node:fs';

const emit = process.argv[2];
if (!emit) { console.error('usage: check-adaptation-install.mjs <emit-dir>'); process.exit(2); }
const params = JSON.parse(readFileSync(join(emit, 'params.json'), 'utf8'));
const version = params.version;
let failures = 0;
const ok = (cond, what) => { if (!cond) { failures += 1; console.error(`FAIL ${what}`); } };

function treeDigest(dir) {
  const h = createHash('sha256');
  const walk = (d) => readdirSync(d, {withFileTypes: true}).sort((a, b) => (a.name < b.name ? -1 : 1)).forEach((e) => {
    const p = join(d, e.name);
    if (e.isDirectory()) walk(p); else { h.update(p.slice(dir.length)); h.update(readFileSync(p)); }
  });
  walk(dir);
  return h.digest('hex');
}
function copyTree(name) {
  const target = join(tempDir('adapted'), 'feature');
  cpSync(join(emit, name), target, {recursive: true});
  chmodSync(join(target, 'install.sh'), 0o755);
  return target;
}
const url = (v, arch) => `https://github.com/derailed/k9s/releases/download/v${v}/k9s_Linux_${arch}.tar.gz`;
const archive = (arch) => join(emit, 'archives', `k9s_${version}_${arch}.tar.gz`);

const exemplar = join(repoRoot, 'features/src/kubernetes/k9s');
const before = treeDigest(exemplar);

for (const arch of ['amd64', 'arm64']) {
  // the added version installs
  let c = makeContainer({arch});
  serve(c, url(version, arch), archive(arch));
  let r = runFeature(copyTree('tree'), c, {options: {version}});
  ok(r.status === 0, `${arch}: install of ${version} exits 0 (${r.output.trim().slice(-200)})`);
  const bin = join(c.root, 'usr/local/bin/k9s');
  ok(existsSync(bin) && (statSync(bin).mode & 0o111) !== 0, `${arch}: k9s installed and executable`);
  ok(installedVersion(c, `local/${params.id}`) === version, `${arch}: the install marker of local/${params.id} holds ${version}`);
  // an unlisted version fails before any change
  c = makeContainer({arch});
  serve(c, url(version, arch), archive(arch));
  const snap = snapshot(c);
  r = runFeature(copyTree('tree'), c, {options: {version: '0.0.1'}});
  ok(r.status !== 0 && r.output.includes('AIBOX_FEATURE_UNSUPPORTED_VERSION'), `${arch}: unlisted version gives AIBOX_FEATURE_UNSUPPORTED_VERSION`);
  ok(JSON.stringify(snapshot(c)) === JSON.stringify(snap), `${arch}: the unlisted version changed nothing`);
  // a corrupted archive fails verification
  c = makeContainer({arch});
  serve(c, url(version, arch), archive(arch === 'amd64' ? 'arm64' : 'amd64'));
  r = runFeature(copyTree('tree'), c, {options: {version}});
  ok(r.status !== 0 && r.output.includes('AIBOX_FEATURE_VERIFICATION_FAILED'), `${arch}: corrupted archive gives AIBOX_FEATURE_VERIFICATION_FAILED`);
  // omission of R3 or R4 is detected
  for (const [omit, expectCode] of [['omit-R3', 'AIBOX_FEATURE_UNSUPPORTED_VERSION'], ['omit-R4', null]]) {
    c = makeContainer({arch});
    serve(c, url(version, arch), archive(arch));
    r = runFeature(copyTree(omit), c, {options: {version}});
    ok(r.status !== 0 && (!expectCode || r.output.includes(expectCode)), `${arch}: ${omit} makes the install fail`);
  }
}
ok(treeDigest(exemplar) === before, 'the exemplar source tree is unchanged');
if (failures) { console.error(`${failures} failure(s)`); process.exit(1); }
console.log('adaptation install check ok');
