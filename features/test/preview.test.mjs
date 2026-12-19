// Component tests for the Feature workspace/preview (workspace-preview@v1 PV-002 to PV-012, PV-073, PV-090).
// Ports replaced with Test Doubles as in theme.test.mjs: the filesystem root, apt and dpkg (features/test/fakes).
// The pins file of the scenarios is a test pins file (the seam of install.sh); the packaged pins.json is checked
// as a document.
import assert from 'node:assert/strict';
import {existsSync, lstatSync, readFileSync, readlinkSync, statSync, writeFileSync} from 'node:fs';
import {join} from 'node:path';
import {describe, it} from 'node:test';

import {loadCatalog, stageFeatures} from '../../scripts/v1-05-features.mjs';
import {errorLines, installedVersion, makeContainer, runFeature, tempDir, writeFile} from './harness.mjs';

const catalog = loadCatalog();
const executables = ['aibox-preview', 'aibox-tex', 'aibox-copy', 'aibox-pdf-server'];
const aliases = {'pdf-watch': 'aibox-preview', 'open-in-editor': 'aibox-preview', 'aibox-size-tree': 'aibox-preview',
  'aibox-latex-build': 'aibox-tex', 'aibox-latex-watch': 'aibox-tex'};
const vimVersion = '2:9.1.1230-2+deb13u2';

function stagedPackage() {
  const bin = tempDir('bin');
  for (const arch of ['amd64', 'arm64']) for (const name of executables) writeFile(join(bin, `${name}-linux-${arch}`), `#!/bin/sh\necho ${name} 1.0.0 ${arch}\n`, 0o755);
  const out = tempDir('stage');
  const staged = stageFeatures(catalog, {registry: 'localhost:5000/aibox-features', out, only: ['workspace/preview'], runtimeBinDir: bin});
  return join(staged.namespaces[0].dir, 'preview');
}

const sums = (feature) => Object.fromEntries(readFileSync(join(feature, 'SHA256SUMS'), 'utf8').trim().split('\n').map((line) => line.split(/  +/).reverse()));

function scenario({arch = 'amd64', mutate = (pins) => pins, vimAvailable = true} = {}) {
  const container = makeContainer({arch, available: vimAvailable ? ['vim'] : []});
  writeFileSync(join(container.state, 'versions-vim'), `${vimVersion}\n`);
  const feature = stagedPackage();
  const packaged = JSON.parse(readFileSync(join(feature, 'pins.json'), 'utf8'));
  const table = sums(feature);
  for (const item of packaged.items) {
    if (item.kind === 'built') {
      item.status = 'verified';
      item.sha256 = {amd64: table['bin/' + item.name + '-linux-amd64'], arm64: table['bin/' + item.name + '-linux-arm64']};
    }
  }
  const pinsFile = join(tempDir('pins'), 'pins.json');
  writeFileSync(pinsFile, `${JSON.stringify(mutate(packaged), null, 2)}\n`);
  return {container, pinsFile, feature};
}

const run = (s) => runFeature(s.feature, s.container, {env: {AIBOX_PREVIEW_PINS_FILE: s.pinsFile}});
const at = (s, path) => join(s.container.root, path);

describe('workspace/preview', () => {
  for (const arch of ['amd64', 'arm64']) {
    it(`installs the ${arch} executables, the aliases, the assets, one Vim block and the marker`, () => {
      const s = scenario({arch});
      const result = run(s);
      assert.equal(result.status, 0, result.output);
      for (const name of executables) {
        assert.equal(statSync(at(s, `usr/local/bin/${name}`)).mode & 0o777, 0o755);
        assert.match(readFileSync(at(s, `usr/local/bin/${name}`), 'utf8'), new RegExp(`${name} 1\\.0\\.0 ${arch}`));
      }
      for (const [alias, target] of Object.entries(aliases)) {
        assert.ok(lstatSync(at(s, `usr/local/bin/${alias}`)).isSymbolicLink());
        assert.equal(readlinkSync(at(s, `usr/local/bin/${alias}`)), target);
      }
      const root = at(s, 'usr/local/share/aibox/1.0.0/preview');
      for (const file of ['yazi/yazi.toml', 'yazi/keymap.toml', 'yazi/init.lua', 'vim/aibox.vim', 'SHA256SUMS']) assert.ok(existsSync(join(root, file)), file);
      assert.ok(!existsSync(join(root, 'yazi/theme.toml')));
      const vimrc = readFileSync(at(s, 'etc/vim/vimrc.local'), 'utf8');
      assert.equal(vimrc, '" aibox-managed:preview BEGIN\nsource /usr/local/share/aibox/1.0.0/preview/vim/aibox.vim\n" aibox-managed:preview END\n');
      const marker = JSON.parse(readFileSync(at(s, 'usr/local/share/aibox/preview/feature.json'), 'utf8'));
      assert.equal(marker.featureVersion, '1.0.0');
      assert.equal(marker.assetRoot, '/usr/local/share/aibox/1.0.0/preview/');
      assert.match(marker.yaziPin, /^\d+\.\d+\.\d+$/);
      assert.equal(installedVersion(s.container, 'workspace/preview'), '1.0.0');
    });
  }

  it('keeps the rest of vimrc.local byte for byte and replaces its own block in place', () => {
    const s = scenario();
    const original = '" site settings\nset nocompatible\n" aibox-managed:preview BEGIN\nsource /old/vim/aibox.vim\n" aibox-managed:preview END\n" tail\nset ruler\n';
    writeFile(at(s, 'etc/vim/vimrc.local'), original);
    assert.equal(run(s).status, 0);
    const vimrc = readFileSync(at(s, 'etc/vim/vimrc.local'), 'utf8');
    assert.equal(vimrc, original.replace('source /old/vim/aibox.vim', 'source /usr/local/share/aibox/1.0.0/preview/vim/aibox.vim'));
    const t = scenario();
    writeFile(at(t, 'etc/vim/vimrc.local'), 'set ruler');
    assert.equal(run(t).status, 0);
    assert.ok(readFileSync(at(t, 'etc/vim/vimrc.local'), 'utf8').startsWith('set ruler\n" aibox-managed:preview BEGIN\n'));
  });

  it('refuses an unverified or null pin before any change', () => {
    for (const [mutate, reason] of [
      [(pins) => { pins.items.find((i) => i.name === 'aibox-tex').status = 'unverified'; return pins; }, /item=aibox-tex reason=status-is-not-verified/],
      [(pins) => { pins.items.find((i) => i.name === 'aibox-copy').sha256.amd64 = null; return pins; }, /item=aibox-copy reason=sha256-is-null/],
      [(pins) => { pins.items.find((i) => i.name === 'yazi-assets').yaziPin = null; return pins; }, /item=yazi-assets reason=yaziPin-is-null/],
      [(pins) => { pins.items.find((i) => i.name === 'yazi-assets').sha256.any = 'a'.repeat(64); return pins; }, /item=yazi-assets reason=sha256-differs-from-the-shipped-assets/],
      [(pins) => { pins.items.find((i) => i.name === 'vim').version = null; return pins; }, /item=vim reason=version-is-null/],
      [(pins) => { pins.items.find((i) => i.name === 'aibox-pdf-server').sha256.amd64 = 'b'.repeat(64); return pins; }, /item=aibox-pdf-server reason=sha256-differs-from-the-shipped-executable/],
    ]) {
      const s = scenario({mutate});
      const result = run(s);
      assert.notEqual(result.status, 0);
      assert.match(errorLines(result.output).join('\n'), reason);
      assert.match(errorLines(result.output).join('\n'), /AIBOX_FEATURE_VERIFICATION_FAILED feature=workspace\/preview/);
      assert.equal(existsSync(at(s, 'usr/local/bin/aibox-preview')), false);
      assert.equal(existsSync(at(s, 'usr/local/share/aibox/preview/feature.json')), false);
    }
  });

  it('fails when the package differs from SHA256SUMS', () => {
    const s = scenario();
    writeFileSync(join(s.feature, 'bin/aibox-tex-linux-amd64'), 'tampered');
    const result = run(s);
    assert.notEqual(result.status, 0);
    assert.match(errorLines(result.output).join('\n'), /VERIFICATION_FAILED .*file=bin\/aibox-tex-linux-amd64/);
    assert.equal(existsSync(at(s, 'usr/local/bin/aibox-tex')), false);
    const t = scenario();
    writeFileSync(join(t.feature, 'share/yazi/yazi.toml'), '# changed\n');
    assert.match(errorLines(run(t).output).join('\n'), /VERIFICATION_FAILED .*file=share\/yazi\/yazi.toml/);
  });

  it('fails without changes where the base does not offer the pinned vim', () => {
    const s = scenario({vimAvailable: false});
    const result = run(s);
    assert.notEqual(result.status, 0);
    assert.match(errorLines(result.output).join('\n'), /PACKAGE_UNAVAILABLE/);
    assert.equal(existsSync(at(s, 'usr/local/bin/aibox-preview')), false);
  });

  it('refuses an unsupported base', () => {
    const container = makeContainer({os: 'debian-12', available: ['vim']});
    const s = scenario();
    const result = runFeature(s.feature, container, {env: {AIBOX_PREVIEW_PINS_FILE: s.pinsFile}});
    assert.notEqual(result.status, 0);
  });

  it('ships a packaged pins.json whose yazi-assets digest and vim version are recorded', () => {
    const pins = JSON.parse(readFileSync(join(process.cwd(), 'features/src/workspace/preview/pins.json'), 'utf8'));
    const names = pins.items.map((i) => i.name);
    assert.deepEqual(names, ['aibox-preview', 'aibox-tex', 'aibox-copy', 'aibox-pdf-server', 'yazi-assets', 'vim', 'preview-sidecar-image', 'preview-sidecar-image-release']);
    const assets = pins.items.find((i) => i.name === 'yazi-assets');
    assert.equal(assets.status, 'verified');
    assert.match(assets.yaziPin, /^\d+\.\d+\.\d+$/);
    assert.match(assets.sha256.any, /^[0-9a-f]{64}$/);
  });
});
