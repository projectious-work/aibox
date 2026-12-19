// Component tests for the Feature workspace/sidebar (harness-sidebar@v1 SB-003 to SB-006, SB-055, J-SB-08).
// Ports replaced with Test Doubles as in theme.test.mjs: the filesystem root (features/test/fakes). The pins file of
// the scenarios is a test pins file (the seam of install.sh); the packaged pins.json is checked as a document.
import assert from 'node:assert/strict';
import {existsSync, readFileSync, readdirSync, statSync, writeFileSync} from 'node:fs';
import {join} from 'node:path';
import {describe, it} from 'node:test';

import {loadCatalog, stageFeatures} from '../../scripts/v1-05-features.mjs';
import {errorLines, installedVersion, makeContainer, runFeature, tempDir, writeFile} from './harness.mjs';

const catalog = loadCatalog();
const sourceDir = join(process.cwd(), 'features/src/workspace/sidebar');
const specDir = join(process.cwd(), 'spec/harness-sidebar/v1');
const draftPins = readFileSync(join(specDir, 'fixtures/delivery/pins.draft.json'), 'utf8');
const verifiedPins = readFileSync(join(specDir, 'fixtures/delivery/pins.verified-example.json'), 'utf8');

function stagedPackage() {
  const bin = tempDir('bin');
  for (const arch of ['amd64', 'arm64']) writeFile(join(bin, `aibox-sidebar-linux-${arch}`), `#!/bin/sh\necho aibox-sidebar 1.0.0 ${arch}\n`, 0o755);
  const out = tempDir('stage');
  const staged = stageFeatures(catalog, {registry: 'localhost:5000/aibox-features', out, only: ['workspace/sidebar'], runtimeBinDir: bin});
  return join(staged.namespaces[0].dir, 'sidebar');
}

function scenario({arch = 'amd64', pins = draftPins} = {}) {
  const container = makeContainer({arch});
  const pinsFile = join(tempDir('pins'), 'pins.json');
  writeFileSync(pinsFile, pins);
  return {container, pinsFile, feature: stagedPackage()};
}

const run = (s) => runFeature(s.feature, s.container, {env: {AIBOX_SIDEBAR_PINS_FILE: s.pinsFile}});
const at = (s, path) => join(s.container.root, path);

function files(dir, base = dir) {
  if (!existsSync(dir)) return [];
  return readdirSync(dir).sort().flatMap((name) => {
    const path = join(dir, name);
    return statSync(path).isDirectory() ? files(path, base) : [path.slice(base.length + 1)];
  });
}

describe('workspace/sidebar', () => {
  for (const arch of ['amd64', 'arm64']) {
    it(`installs exactly the listed paths and the marker for ${arch} with the draft pins`, () => {
      const s = scenario({arch});
      const result = run(s);
      assert.equal(result.status, 0, result.output);
      assert.equal(statSync(at(s, 'usr/local/bin/aibox-sidebar')).mode & 0o777, 0o755);
      assert.match(readFileSync(at(s, 'usr/local/bin/aibox-sidebar'), 'utf8'), new RegExp(`aibox-sidebar 1\\.0\\.0 ${arch}`));
      const shared = at(s, 'usr/local/share/aibox');
      assert.deepEqual(files(shared), [
        '1.0.0/sidebar/pins.json', '1.0.0/sidebar/sidebar.tmux.conf', 'sidebar/feature.json', 'sidebar/sidebar.tmux.conf',
      ]);
      for (const path of ['1.0.0/sidebar/pins.json', '1.0.0/sidebar/sidebar.tmux.conf', 'sidebar/feature.json', 'sidebar/sidebar.tmux.conf']) {
        assert.equal(statSync(join(shared, path)).mode & 0o777, 0o644, path);
      }
      const snippet = readFileSync(join(specDir, 'fixtures/snippet/sidebar.tmux.conf'), 'utf8');
      assert.equal(readFileSync(join(shared, 'sidebar/sidebar.tmux.conf'), 'utf8'), snippet);
      assert.equal(readFileSync(join(shared, '1.0.0/sidebar/sidebar.tmux.conf'), 'utf8'), snippet);
      assert.equal(existsSync(at(s, 'etc/profile.d')), false, 'no profile.d file');
      const marker = JSON.parse(readFileSync(join(shared, 'sidebar/feature.json'), 'utf8'));
      assert.deepEqual(Object.keys(marker), ['featureVersion', 'assetRoot', 'items']);
      assert.equal(marker.featureVersion, '1.0.0');
      assert.equal(marker.assetRoot, '/usr/local/share/aibox/1.0.0/sidebar/');
      assert.deepEqual(marker.items.map((entry) => [entry.name, entry.kind, entry.value]), [['aibox-sidebar', 'built', '1.0.0'], ['claude-statusline', 'provider-source', null]]);
      assert.match(marker.items[0].sha256, /^[0-9a-f]{64}$/);
      assert.equal(installedVersion(s.container, 'workspace/sidebar'), '1.0.0');
    });
  }

  it('installs with the verified example and records its version in the marker', () => {
    const s = scenario({pins: verifiedPins});
    const result = run(s);
    assert.equal(result.status, 0, result.output);
    const marker = JSON.parse(readFileSync(at(s, 'usr/local/share/aibox/sidebar/feature.json'), 'utf8'));
    assert.equal(marker.items[1].value, '2.1');
    assert.equal(JSON.parse(readFileSync(at(s, 'usr/local/share/aibox/1.0.0/sidebar/pins.json'), 'utf8')).sources[0].metrics.weekly, 'unverified');
  });

  it('installs without workspace/terminal (documented, not enforced)', () => {
    const s = scenario();
    assert.ok(!installedVersion(s.container, 'workspace/terminal'));
    assert.equal(run(s).status, 0);
  });

  for (const [name, reason] of [
    ['pins-extra-member.json', /reason=check-member-missing-or-not-text/],
    ['pins-foreign-source.json', /reason=entry-is-not-for-claude-statusline/],
    ['pins-metric-missing.json', /reason=metric-/],
    ['pins-no-check.json', /reason=check-member-missing-or-not-text|reason=metrics-has/],
    ['pins-two-sources.json', /reason=source-entry-has-an-extra-member-or-there-is-a-second-entry/],
    ['pins-usage-metric.json', /reason=metric-weekly-missing-or-extra-metric|reason=metrics-has/],
    ['pins-verified-null-version.json', /reason=verified-metric-without-verifiedVersion/],
    ['pins-version-with-patch.json', /reason=verifiedVersion-is-not-null-or-major.minor/],
  ]) {
    it(`fails the build before any change for ${name}`, () => {
      const s = scenario({pins: readFileSync(join(specDir, 'fixtures/delivery/invalid', name), 'utf8')});
      const result = run(s);
      assert.notEqual(result.status, 0, result.output);
      const lines = errorLines(result.output).join('\n');
      assert.match(lines, /AIBOX_FEATURE_VERIFICATION_FAILED feature=workspace\/sidebar file=pins\.json/);
      assert.match(lines, reason);
      assert.equal(existsSync(at(s, 'usr/local/bin/aibox-sidebar')), false);
      assert.equal(existsSync(at(s, 'usr/local/share/aibox')), false);
    });
  }

  it('fails for a malformed file and for a missing file', () => {
    for (const pins of ['not json', '{}\n', draftPins.replace('"sources": [', '"sources": [\n    ,')]) {
      const s = scenario({pins});
      const result = run(s);
      assert.notEqual(result.status, 0);
      assert.match(errorLines(result.output).join('\n'), /AIBOX_FEATURE_VERIFICATION_FAILED feature=workspace\/sidebar file=pins\.json/);
      assert.equal(existsSync(at(s, 'usr/local/bin/aibox-sidebar')), false);
    }
  });

  it('fails when a package file differs from SHA256SUMS', () => {
    for (const path of ['bin/aibox-sidebar-linux-amd64', 'snippet/sidebar.tmux.conf', 'pins.json']) {
      const s = scenario();
      writeFileSync(join(s.feature, path), 'tampered');
      const result = run(s);
      assert.notEqual(result.status, 0);
      assert.match(errorLines(result.output).join('\n'), new RegExp(`VERIFICATION_FAILED feature=workspace/sidebar file=${path.replace(/\//g, '\\/')} algorithm=sha256`));
      assert.equal(existsSync(at(s, 'usr/local/bin/aibox-sidebar')), false);
    }
  });

  it('reads the test pins seam only under a test root', () => {
    const text = readFileSync(join(sourceDir, 'install.sh'), 'utf8');
    assert.match(text, /if \[ -n "\$AF_ROOT" \] && \[ -n "\$\{AIBOX_SIDEBAR_PINS_FILE:-\}" \]/);
  });

  it('has a packaged pins.json that is the draft or a verified entry, canonical and valid', () => {
    const text = readFileSync(join(sourceDir, 'pins.json'), 'utf8');
    const pins = JSON.parse(text);
    assert.equal(`${JSON.stringify(pins, null, 2)}\n`, text);
    assert.equal(pins.schemaVersion, 'aibox.sidebar-pins/v1');
    assert.equal(pins.sources.length, 1);
    const [source] = pins.sources;
    assert.equal(source.name, 'claude-statusline');
    for (const metric of ['context', 'fiveHour', 'weekly']) assert.match(source.metrics[metric], /^(verified|unverified)$/);
    if (Object.values(source.metrics).includes('verified')) assert.match(source.verifiedVersion, /^[0-9]+\.[0-9]+$/);
    else assert.equal(source.verifiedVersion, null, 'unverified until the host journey J-SB-19 passed');
  });

  it('packages the snippet of the contract byte for byte', () => {
    assert.equal(readFileSync(join(sourceDir, 'snippet/sidebar.tmux.conf'), 'utf8'), readFileSync(join(specDir, 'fixtures/snippet/sidebar.tmux.conf'), 'utf8'));
  });

  it('has the manifest of delivery.feature', () => {
    const metadata = JSON.parse(readFileSync(join(sourceDir, 'devcontainer-feature.json'), 'utf8'));
    assert.equal(metadata.id, 'sidebar');
    assert.equal(metadata.version, '1.0.0');
    assert.deepEqual(Object.keys(metadata.options), ['version']);
    assert.deepEqual(metadata.options.version.enum, ['1.0.0']);
    assert.deepEqual(metadata.installsAfter, [
      'ghcr.io/projectious-work/aibox-features/workspace/runtime',
      'ghcr.io/projectious-work/aibox-features/workspace/terminal',
    ]);
    for (const forbidden of ['dependsOn', 'requires', 'mounts', 'privileged', 'capAdd', 'securityOpt', 'init', 'entrypoint', 'containerEnv',
      'onCreateCommand', 'updateContentCommand', 'postCreateCommand', 'postStartCommand', 'postAttachCommand']) {
      assert.equal(forbidden in metadata, false, forbidden);
    }
  });

  it('installs no profile.d file and runs no command at container start', () => {
    const text = readFileSync(join(sourceDir, 'install.sh'), 'utf8');
    assert.doesNotMatch(text.replace(/^#.*$/gm, ''), /profile\.d|bashrc|user\.conf|[^.]tmux\.conf/);
  });
});
