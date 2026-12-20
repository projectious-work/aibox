// Component tests for the audio Features of audio-bridge@v1: audio/voice (the atomic tool-catalog@v1
// Feature, AU-004 to AU-006) and audio/diagnostics (AU-051, AU-059). Ports replaced with Test
// Doubles: the filesystem root, dpkg and apt-get; node and the shared library are real.
import assert from 'node:assert/strict';
import {createHash} from 'node:crypto';
import {existsSync, readFileSync, statSync, writeFileSync} from 'node:fs';
import {join} from 'node:path';
import {describe, it} from 'node:test';

import {
  aptLog, errorLines, featureCopy, installedPackages, installedVersion, makeContainer, repoRoot, runFeature, snapshot, writeFile,
} from './harness.mjs';

const spec = JSON.parse(readFileSync(join(repoRoot, 'docs/specs/audio-bridge/v1/interfaces.json'), 'utf8'));
const digest = (text) => createHash('sha256').update(text).digest('hex');

describe('audio/voice', () => {
  const dir = featureCopy('audio/voice');
  const metadata = JSON.parse(readFileSync(join(dir, 'devcontainer-feature.json'), 'utf8'));

  it('declares no option and none of feature.mustNotDeclare (AU-004, AU-005)', () => {
    assert.deepEqual(metadata.options, {});
    for (const key of spec.feature.mustNotDeclare) assert.equal(key in metadata, false, `${key} must not be declared`);
  });

  it('installs exactly the four packages in one call and no aibox-audio (AU-006, AU-051)', () => {
    const container = makeContainer({available: spec.feature.packages});
    const result = runFeature(dir, container);
    assert.equal(result.status, 0, result.output);
    assert.deepEqual(installedPackages(container), [...spec.feature.packages].sort());
    const installs = aptLog(container).filter((line) => /\binstall\b/.test(line));
    assert.equal(installs.length, 1, installs.join('\n'));
    for (const name of spec.feature.packages) assert.match(installs[0], new RegExp(`\\b${name}\\b`));
    assert.equal(existsSync(join(container.root, 'usr/local/bin/aibox-audio')), false);
  });

  it('is all or none: a missing package fails the Feature and installs nothing', () => {
    const container = makeContainer({available: spec.feature.packages.slice(1)});
    const result = runFeature(dir, container);
    assert.notEqual(result.status, 0);
    assert.deepEqual(installedPackages(container), []);
  });
});

function diagnosticsFeature({corrupt = false} = {}) {
  const dir = featureCopy('audio/diagnostics');
  const sums = [];
  for (const arch of ['amd64', 'arm64']) {
    const content = `#!/bin/sh\necho aibox-audio 1.0.0 ${arch}\n`;
    writeFile(join(dir, 'bin', `aibox-audio-linux-${arch}`), content, 0o755);
    sums.push(`${digest(corrupt ? `${content}x` : content)}  bin/aibox-audio-linux-${arch}\n`);
  }
  writeFile(join(dir, 'SHA256SUMS'), sums.join(''));
  return dir;
}

describe('audio/diagnostics', () => {
  const manifest = JSON.parse(readFileSync(join(featureCopy('audio/diagnostics'), 'devcontainer-feature.json'), 'utf8'));

  it('has the manifest of ownedFeature.metadata and none of ownedFeature.mustNotDeclare (AU-059)', () => {
    assert.deepEqual(manifest, spec.ownedFeature.metadata);
    for (const key of spec.ownedFeature.mustNotDeclare) assert.equal(key in manifest, false, `${key} must not be declared`);
    assert.equal(spec.ownedFeature.refPattern.includes('audio/diagnostics'), true);
  });

  for (const arch of ['amd64', 'arm64']) {
    it(`installs the ${arch} binary as the only executable, mode 0755`, () => {
      const container = makeContainer({arch});
      const result = runFeature(diagnosticsFeature(), container);
      assert.equal(result.status, 0, result.output);
      const file = join(container.root, spec.ownedFeature.install.path.slice(1));
      assert.equal(statSync(file).mode & 0o777, 0o755);
      assert.match(readFileSync(file, 'utf8'), new RegExp(`1\\.0\\.0 ${arch}`));
      assert.equal(installedVersion(container, 'audio/diagnostics'), '1.0.0');
      assert.deepEqual(snapshot(container).files.filter((f) => f.includes('usr/local')).map((f) => f.split(' ')[0]),
        ['usr/local/', 'usr/local/bin/', 'usr/local/bin/aibox-audio']);
      assert.deepEqual(aptLog(container), []);
    });
  }

  it('fails with VERIFICATION_FAILED when SHA256SUMS does not match and installs nothing', () => {
    const container = makeContainer();
    const result = runFeature(diagnosticsFeature({corrupt: true}), container);
    assert.notEqual(result.status, 0);
    assert.match(errorLines(result.output).join('\n'), /AIBOX_FEATURE_VERIFICATION_FAILED feature=audio\/diagnostics/);
    assert.equal(existsSync(join(container.root, 'usr/local/bin/aibox-audio')), false);
  });

  it('fails when SHA256SUMS has no entry for the architecture or the package lacks the binary', () => {
    const dir = diagnosticsFeature();
    writeFileSync(join(dir, 'SHA256SUMS'), readFileSync(join(dir, 'SHA256SUMS'), 'utf8').split('\n').filter((l) => !l.includes('arm64')).join('\n'));
    assert.match(errorLines(runFeature(dir, makeContainer({arch: 'arm64'})).output).join('\n'), /VERIFICATION_FAILED/);
    assert.match(errorLines(runFeature(featureCopy('audio/diagnostics'), makeContainer()).output).join('\n'), /VERIFICATION_FAILED/);
  });

  it('refuses another version and another target at build time (AU-059)', () => {
    assert.match(errorLines(runFeature(diagnosticsFeature(), makeContainer(), {options: {version: '0.0.1'}}).output).join('\n'), /UNSUPPORTED_VERSION/);
    assert.match(errorLines(runFeature(diagnosticsFeature(), makeContainer({os: 'debian-12'})).output).join('\n'), /UNSUPPORTED_TARGET/);
  });

  it('does not depend on audio/voice and needs no package', () => {
    assert.deepEqual(spec.ownedFeature.dependsOn, []);
    assert.deepEqual(spec.ownedFeature.requires, []);
  });
});
