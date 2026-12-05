// Component tests for the Features owned by harness-state@v1: workspace/runtime
// and ai/pi. Ports replaced with Test Doubles: the filesystem root, dpkg and a
// fake npm; node and the shared library are real.
import assert from 'node:assert/strict';
import {chmodSync, existsSync, lstatSync, mkdirSync, readFileSync, readlinkSync, statSync, symlinkSync, writeFileSync} from 'node:fs';
import {join} from 'node:path';
import {createHash} from 'node:crypto';
import {describe, it} from 'node:test';

import {errorLines, featureCopy, installedVersion, makeContainer, markInstalled, runFeature, snapshot, writeFile} from './harness.mjs';

const digest = (text) => createHash('sha256').update(text).digest('hex');

function runtimeFeature({corrupt = false} = {}) {
  const dir = featureCopy('workspace/runtime');
  const sums = [];
  for (const arch of ['amd64', 'arm64']) {
    const content = `#!/bin/sh\necho aibox-harness 1.0.0 ${arch}\n`;
    writeFile(join(dir, 'bin', `aibox-harness-linux-${arch}`), content, 0o755);
    sums.push(`${digest(corrupt ? `${content}x` : content)}  bin/aibox-harness-linux-${arch}\n`);
  }
  writeFile(join(dir, 'SHA256SUMS'), sums.join(''));
  return dir;
}

describe('workspace/runtime', () => {
  for (const arch of ['amd64', 'arm64']) {
    it(`installs the ${arch} binary as the only executable, mode 0755`, () => {
      const container = makeContainer({arch});
      const result = runFeature(runtimeFeature(), container);
      assert.equal(result.status, 0, result.output);
      const file = join(container.root, 'usr/local/bin/aibox-harness');
      assert.equal(statSync(file).mode & 0o777, 0o755);
      assert.match(readFileSync(file, 'utf8'), new RegExp(`1\\.0\\.0 ${arch}`));
      assert.equal(installedVersion(container, 'workspace/runtime'), '1.0.0');
      assert.deepEqual(snapshot(container).files.filter((f) => f.includes('usr/local')).map((f) => f.split(' ')[0]),
        ['usr/local/', 'usr/local/bin/', 'usr/local/bin/aibox-harness']);
    });
  }

  it('fails with VERIFICATION_FAILED when SHA256SUMS does not match and installs nothing', () => {
    const container = makeContainer();
    const result = runFeature(runtimeFeature({corrupt: true}), container);
    assert.notEqual(result.status, 0);
    assert.match(errorLines(result.output).join('\n'), /AIBOX_FEATURE_VERIFICATION_FAILED feature=workspace\/runtime/);
    assert.equal(existsSync(join(container.root, 'usr/local/bin/aibox-harness')), false);
  });

  it('fails when SHA256SUMS has no entry for the architecture', () => {
    const container = makeContainer({arch: 'arm64'});
    const dir = runtimeFeature();
    writeFileSync(join(dir, 'SHA256SUMS'), readFileSync(join(dir, 'SHA256SUMS'), 'utf8').split('\n').filter((l) => !l.includes('arm64')).join('\n'));
    const result = runFeature(dir, container);
    assert.match(errorLines(result.output).join('\n'), /VERIFICATION_FAILED/);
  });

  it('rejects another version and another target', () => {
    assert.match(errorLines(runFeature(runtimeFeature(), makeContainer(), {options: {version: '0.0.1'}}).output).join('\n'), /UNSUPPORTED_VERSION/);
    assert.match(errorLines(runFeature(runtimeFeature(), makeContainer({os: 'debian-12'})).output).join('\n'), /UNSUPPORTED_TARGET/);
  });
});

// A fake npm that records its arguments and creates the tree that npm ci makes.
function piContainer({npmFails = false} = {}) {
  const container = makeContainer();
  const bin = join(container.root, 'usr/local/bin');
  mkdirSync(bin, {recursive: true});
  symlinkSync(process.execPath, join(bin, 'node'));
  writeFile(join(bin, 'npm'), `#!/bin/sh
echo "$@" > "$FAKE_STATE/npm.args"
env | grep '^npm_config_' > "$FAKE_STATE/npm.env"
${npmFails ? 'exit 1' : ''}
prefix=""
while [ $# -gt 0 ]; do [ "$1" = --prefix ] && prefix=$2; shift; done
cli="$prefix/node_modules/@earendil-works/pi-coding-agent/dist/bundle"
mkdir -p "$cli"
printf '#!/usr/bin/env node\\nconsole.log("1.8.0")\\n' > "$cli/cli.js"
chmod 0644 "$cli/cli.js"
`, 0o755);
  markInstalled(container, 'node/node', '26.13.0');
  return container;
}

describe('ai/pi', () => {
  it('runs npm ci with the lockfile into a private prefix and links pi', () => {
    const container = piContainer();
    const result = runFeature(featureCopy('ai/pi'), container);
    assert.equal(result.status, 0, result.output);
    const args = readFileSync(join(container.state, 'npm.args'), 'utf8').trim();
    assert.match(args, /^ci --prefix \S+ --ignore-scripts --omit=dev --no-audit --no-fund$/);
    assert.doesNotMatch(args, /--before/);
    const env = readFileSync(join(container.state, 'npm.env'), 'utf8');
    assert.match(env, new RegExp(`npm_config_cache=${container.state}`));
    assert.match(env, new RegExp(`npm_config_logs_dir=${container.state}`));
    const link = join(container.root, 'usr/local/bin/pi');
    assert.equal(lstatSync(link).isSymbolicLink(), true);
    assert.equal(readlinkSync(link), '/usr/local/lib/aibox-pi/node_modules/@earendil-works/pi-coding-agent/dist/bundle/cli.js');
    assert.equal(statSync(join(container.root, readlinkSync(link))).mode & 0o111, 0o111);
    assert.ok(existsSync(join(container.root, 'usr/local/lib/aibox-pi/package-lock.json')));
    assert.equal(existsSync(join(container.root, 'usr/local/lib/node_modules')), false, 'the global node_modules stays unchanged');
    assert.equal(installedVersion(container, 'ai/pi'), '1.8.0');
  });

  it('fails with VERIFICATION_FAILED for a lockfile whose root integrity differs', () => {
    const container = piContainer();
    const dir = featureCopy('ai/pi');
    const file = join(dir, 'package-lock.json');
    writeFileSync(file, readFileSync(file, 'utf8').replace('sha512-0ZsEDc+', 'sha512-0ZsEDd+'));
    const result = runFeature(dir, container);
    assert.notEqual(result.status, 0);
    assert.match(errorLines(result.output).join('\n'), /AIBOX_FEATURE_VERIFICATION_FAILED feature=ai\/pi/);
    assert.equal(existsSync(join(container.root, 'usr/local/bin/pi')), false);
  });

  it('fails with DOWNLOAD_FAILED when npm ci fails', () => {
    const result = runFeature(featureCopy('ai/pi'), piContainer({npmFails: true}));
    assert.match(errorLines(result.output).join('\n'), /DOWNLOAD_FAILED/);
  });

  it('fails with DEPENDENCY_MISSING without node/node and rejects another version', () => {
    assert.match(errorLines(runFeature(featureCopy('ai/pi'), makeContainer()).output).join('\n'), /DEPENDENCY_MISSING/);
    assert.match(errorLines(runFeature(featureCopy('ai/pi'), piContainer(), {options: {version: '1.7.0'}}).output).join('\n'), /UNSUPPORTED_VERSION/);
  });
});

describe('ai/pi lockfile', () => {
  const lock = JSON.parse(readFileSync(join(featureCopy('ai/pi'), 'package-lock.json'), 'utf8'));
  it('has the shape harness-state@v1 requires', () => {
    assert.equal(lock.lockfileVersion, 3);
    assert.deepEqual(lock.packages[''].dependencies, {'@earendil-works/pi-coding-agent': '1.8.0'});
    assert.equal(lock.packages['node_modules/@earendil-works/pi-coding-agent'].integrity,
      'sha512-0ZsEDc+/Gl/ag6TNpPGecIWfC0DGsaVJonAT/8erGfBbSBwd8y/MQHZ+27uKT6SdWRsNjORQgcOz+dBILLep5g==');
    for (const [path, entry] of Object.entries(lock.packages)) {
      if (path === '') continue;
      assert.match(entry.resolved, /^https:\/\/registry\.npmjs\.org\//, path);
      assert.match(entry.integrity, /^sha512-/, path);
      assert.ok(!entry.link, path);
    }
  });
});
