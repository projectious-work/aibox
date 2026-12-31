// Component tests for the Feature workspace/terminal (terminal-workspace@v3 TW-008, TW-019 to TW-022).
// Ports replaced with Test Doubles: the filesystem root, dpkg, apt and curl (features/test/fakes) and
// unzip (the fake unpacks gzip tar files). The Feature package is staged by the publish code with
// stand-in executables; the pins file is a test pins file (the seam of install.sh).
import assert from 'node:assert/strict';
import {spawnSync} from 'node:child_process';
import {createHash} from 'node:crypto';
import {existsSync, lstatSync, readFileSync, statSync, writeFileSync} from 'node:fs';
import {join} from 'node:path';
import {describe, it} from 'node:test';

import {loadCatalog, stageFeatures} from '../../scripts/v1-05-features.mjs';
import {errorLines, installedVersion, makeContainer, runFeature, serve, tempDir, writeFile} from './harness.mjs';

const catalog = loadCatalog();
const binaries = ['aibox', 'aibox-tmux', 'aibox-agent-signal', 'aibox-status'];
const digest = (data) => createHash('sha256').update(data).digest('hex');
const commit = (letter) => letter.repeat(40);

// A gzip tar archive with one top directory holding the given files; returns its path and SHA-256.
function archive(name, top, files) {
  const dir = tempDir(`archive-${name}`);
  for (const [path, content] of Object.entries(files)) writeFile(join(dir, top, path), content, path.endsWith('.sh') || path === 'yazi' || path === 'lnav' ? 0o755 : 0o644);
  const file = join(dir, `${name}.tgz`);
  const result = spawnSync('tar', ['-czf', file, '--sort=name', '--mtime=@0', '--owner=0', '--group=0', '-C', dir, top], {encoding: 'utf8'});
  assert.equal(result.status, 0, result.stderr);
  return {file, sha256: digest(readFileSync(file))};
}

function stagedPackage() {
  const bin = tempDir('bin');
  for (const name of binaries) {
    for (const arch of ['amd64', 'arm64']) writeFile(join(bin, `${name}-linux-${arch}`), `#!/bin/sh\necho ${name} 1.0.0 ${arch}\n`, 0o755);
  }
  const out = tempDir('stage');
  const staged = stageFeatures(catalog, {registry: 'localhost:5000/aibox-features', out, only: ['workspace/terminal'], runtimeBinDir: bin});
  return join(staged.namespaces[0].dir, 'terminal');
}

// A fake container with every third-party artifact served and a test pins file that is verified.
function scenario({arch = 'amd64', mutate = (pins) => pins} = {}) {
  const container = makeContainer({arch, available: ['tmux', 'unzip']});
  writeFileSync(join(container.state, 'versions-tmux'), '3.5a-3\n');
  const yazi = archive('yazi', 'yazi-x', {yazi: '#!/bin/sh\necho Yazi 25.5.31\n', ya: 'x'});
  const lnav = archive('lnav', 'lnav-0.13.2', {lnav: '#!/bin/sh\necho lnav 0.13.2\n'});
  const plugins = Object.fromEntries(['powerkit', 'vim-tmux-navigator', 'tmux-sensible', 'tmux-yank'].map((name, index) => [name,
    {...archive(name, `${name}-repo`, {'plugin.sh': '#!/bin/sh\n', 'README.md': name}), commit: commit('abcd'[index])}]));
  const yaziArch = arch === 'amd64' ? 'x86_64' : 'aarch64';
  const lnavArch = arch === 'amd64' ? 'x86_64' : 'arm64';
  serve(container, `https://github.com/sxyazi/yazi/releases/download/v25.5.31/yazi-${yaziArch}-unknown-linux-gnu.zip`, yazi.file);
  serve(container, `https://github.com/tstack/lnav/releases/download/v0.13.2/lnav-0.13.2-linux-musl-${lnavArch}.zip`, lnav.file);
  const repos = {powerkit: 'fabioluciano/tmux-powerkit', 'vim-tmux-navigator': 'christoomey/vim-tmux-navigator',
    'tmux-sensible': 'tmux-plugins/tmux-sensible', 'tmux-yank': 'tmux-plugins/tmux-yank'};
  for (const [name, plugin] of Object.entries(plugins)) serve(container, `https://github.com/${repos[name]}/archive/${plugin.commit}.tar.gz`, plugin.file);
  const item = (name, kind, extra) => ({name, kind, source: 'test', status: 'verified', check: 'test', ...extra});
  const both = (value) => ({amd64: value, arm64: value});
  const pins = {
    schemaVersion: 'aibox.terminal-pins/v1',
    items: [
      item('tmux', 'debian-package', {version: '3.5a-3'}),
      item('yazi', 'release-archive', {version: '25.5.31', sha256: both(yazi.sha256)}),
      item('lnav', 'release-archive', {version: '0.13.2', sha256: both(lnav.sha256)}),
      ...Object.entries(plugins).map(([name, plugin]) => item(name, 'git-archive', {version: null, commit: plugin.commit, sha256: {any: plugin.sha256}})),
    ],
  };
  const pinsFile = join(tempDir('pins'), 'pins.json');
  writeFileSync(pinsFile, `${JSON.stringify(mutate(pins), null, 2)}\n`);
  return {container, pinsFile, feature: stagedPackage()};
}

const run = (s, options = {}) => runFeature(s.feature, s.container, {options, env: {AIBOX_TERMINAL_PINS_FILE: s.pinsFile}});
const at = (s, path) => join(s.container.root, path);

describe('workspace/terminal', () => {
  for (const arch of ['amd64', 'arm64']) {
    it(`installs the ${arch} executables, plugins, entry and marker`, () => {
      const s = scenario({arch});
      const result = run(s, {configPath: '/workspaces/p/.devcontainer/devcontainer.json'});
      assert.equal(result.status, 0, result.output);
      for (const name of binaries) {
        assert.equal(statSync(at(s, `usr/local/bin/${name}`)).mode & 0o777, 0o755);
        assert.match(readFileSync(at(s, `usr/local/bin/${name}`), 'utf8'), new RegExp(`${name} 1\\.0\\.0 ${arch}`));
      }
      for (const name of ['yazi', 'lnav']) assert.equal(statSync(at(s, `usr/local/bin/${name}`)).mode & 0o777, 0o755);
      assert.equal(statSync(at(s, 'etc/profile.d/aibox-tmux.sh')).mode & 0o777, 0o644);
      const root = 'usr/local/share/aibox/1.1.0/terminal';
      assert.equal(readFileSync(at(s, `${root}/tmux/plugins/tmux-yank/.aibox-pin`), 'utf8'), `${commit('d')}\n`);
      assert.ok(existsSync(at(s, `${root}/tmux/plugins/tmux-powerkit/plugin.sh`)));
      assert.ok(existsSync(at(s, `${root}/tmux/powerkit-plugins/aibox_log.sh`)));
      assert.equal(readFileSync(at(s, `${root}/harness/aibox-attention.entries.json`), 'utf8'),
        readFileSync(join(process.cwd(), 'docs/specs/terminal-workspace/v3/fixtures/managed/aibox-attention.entries.json'), 'utf8'));
      const marker = JSON.parse(readFileSync(at(s, 'usr/local/share/aibox/terminal/feature.json'), 'utf8'));
      assert.equal(marker.featureVersion, '1.1.0');
      assert.equal(marker.configPath, '/workspaces/p/.devcontainer/devcontainer.json');
      assert.equal(marker.assetRoot, '/usr/local/share/aibox/1.1.0/terminal/');
      assert.deepEqual(marker.items.map((entry) => entry.name), ['tmux', 'yazi', 'lnav', 'powerkit', 'vim-tmux-navigator', 'tmux-sensible', 'tmux-yank',
        ...binaries, 'aibox-attention.entries.json']);
      assert.equal(marker.items.find((entry) => entry.name === 'tmux').value, '3.5a-3');
      assert.equal(installedVersion(s.container, 'workspace/terminal'), '1.1.0');
      assert.equal(existsSync(at(s, 'usr/local/share/aibox/terminal/.feature.json.1')), false);
    });
  }

  it('installs nothing of TPM, resurrect or continuum and no symbolic link', () => {
    const s = scenario();
    assert.equal(run(s).status, 0);
    const listing = spawnSync('find', [s.container.root, '-iname', '*tpm*', '-o', '-iname', '*resurrect*', '-o', '-iname', '*continuum*', '-o', '-type', 'l'], {encoding: 'utf8'});
    assert.equal(listing.stdout.trim(), '');
  });

  it('refuses an unverified pin with VERIFICATION_FAILED before any change', () => {
    const s = scenario({mutate: (pins) => { pins.items[1].status = 'unverified'; return pins; }});
    const result = run(s);
    assert.notEqual(result.status, 0);
    assert.match(errorLines(result.output).join('\n'), /AIBOX_FEATURE_VERIFICATION_FAILED feature=workspace\/terminal file=pins.json item=yazi reason=status-is-not-verified/);
    assert.equal(existsSync(at(s, 'usr/local/bin/aibox-tmux')), false);
    assert.equal(existsSync(at(s, 'usr/local/share/aibox/terminal/feature.json')), false);
  });

  it('refuses a verified pin with a null value or checksum', () => {
    for (const [mutate, reason] of [
      [(pins) => { pins.items[2].sha256.amd64 = null; return pins; }, /item=lnav reason=sha256-is-null/],
      [(pins) => { pins.items[3].commit = null; return pins; }, /item=powerkit reason=commit-is-null/],
      [(pins) => { pins.items[0].version = null; return pins; }, /item=tmux reason=version-is-null/],
    ]) {
      const result = run(scenario({mutate}));
      assert.notEqual(result.status, 0);
      assert.match(errorLines(result.output).join('\n'), reason);
    }
  });

  it('refuses the packaged pins.json while any entry is unverified', () => {
    const packaged = JSON.parse(readFileSync(join(process.cwd(), 'features/src/workspace/terminal/pins.json'), 'utf8'));
    const open = packaged.items.find((item) => item.status !== 'verified');
    if (!open) return; // every pin is verified: the refusal of an unverified pin is tested above
    const s = scenario();
    const result = runFeature(s.feature, s.container, {});
    assert.notEqual(result.status, 0);
    assert.match(errorLines(result.output).join('\n'), new RegExp(`AIBOX_FEATURE_VERIFICATION_FAILED .*item=${open.name} reason=status-is-not-verified`));
  });

  it('pins the Yazi version that workspace/preview expects (yaziPin)', () => {
    const items = (feature) => JSON.parse(readFileSync(join(process.cwd(), `features/src/workspace/${feature}/pins.json`), 'utf8')).items;
    assert.equal(items('terminal').find((item) => item.name === 'yazi').version, items('preview').find((item) => item.name === 'yazi-assets').yaziPin);
  });

  it('ignores the test pins seam in a real build (empty root)', () => {
    const text = readFileSync(join(process.cwd(), 'features/src/workspace/terminal/install.sh'), 'utf8');
    assert.match(text, /if \[ -n "\$AF_ROOT" \] && \[ -n "\$\{AIBOX_TERMINAL_PINS_FILE:-\}" \]/);
  });

  it('fails when a fetched artifact differs from its pinned checksum', () => {
    const s = scenario({mutate: (pins) => { pins.items[1].sha256.amd64 = '0'.repeat(64); return pins; }});
    const result = run(s);
    assert.notEqual(result.status, 0);
    assert.match(errorLines(result.output).join('\n'), /AIBOX_FEATURE_VERIFICATION_FAILED feature=workspace\/terminal file=yazi.zip algorithm=sha256/);
    assert.equal(existsSync(at(s, 'usr/local/bin/aibox-tmux')), false);
  });

  it('fails when SHA256SUMS does not match a package file', () => {
    const s = scenario();
    writeFileSync(join(s.feature, 'bin/aibox-tmux-linux-amd64'), 'tampered');
    const result = run(s);
    assert.match(errorLines(result.output).join('\n'), /VERIFICATION_FAILED .*file=bin\/aibox-tmux-linux-amd64/);
    assert.equal(existsSync(at(s, 'usr/local/bin/aibox')), false);
  });

  it('fails when the tmux candidate is not the pinned version', () => {
    const s = scenario({mutate: (pins) => { pins.items[0].version = '9.9-9'; return pins; }});
    const result = run(s);
    assert.match(errorLines(result.output).join('\n'), /AIBOX_FEATURE_PACKAGE_UNAVAILABLE .*package=tmux=9.9-9/);
  });

  it('rejects another version, another target and a relative configPath', () => {
    assert.match(errorLines(run(scenario(), {version: '0.0.1'}).output).join('\n'), /UNSUPPORTED_VERSION/);
    const other = scenario();
    other.container = makeContainer({os: 'debian-12', available: ['tmux']});
    assert.match(errorLines(run(other).output).join('\n'), /UNSUPPORTED_TARGET/);
    assert.match(run(scenario(), {configPath: 'relative/devcontainer.json'}).output, /configPath must be empty or an absolute path/);
  });

  it('declares no lifecycle hook, mount, privilege or environment', () => {
    const metadata = JSON.parse(readFileSync(join(process.cwd(), 'features/src/workspace/terminal/devcontainer-feature.json'), 'utf8'));
    for (const key of ['mounts', 'privileged', 'capAdd', 'securityOpt', 'init', 'entrypoint', 'containerEnv', 'onCreateCommand',
      'updateContentCommand', 'postCreateCommand', 'postStartCommand', 'postAttachCommand', 'initializeCommand', 'dependsOn']) {
      assert.equal(Object.hasOwn(metadata, key), false, key);
    }
    assert.deepEqual(metadata.installsAfter, ['ghcr.io/projectious-work/aibox-features/workspace/runtime']);
  });
});

describe('/etc/profile.d/aibox-tmux.sh', () => {
  const script = join(process.cwd(), 'features/src/workspace/terminal/profile.d/aibox-tmux.sh');
  // The shell is not interactive in a test, so `-i` is simulated with `set -i` through sh -i on a
  // closed standard input; the terminal checks need a pty, so only the negative cases are run here.
  function sourced(env, flags = '') {
    const bin = tempDir('profile-bin');
    writeFile(join(bin, 'aibox-tmux'), '#!/bin/sh\necho started "$@"\n', 0o755);
    return spawnSync('sh', [...(flags ? [flags] : []), '-c', `. ${script}; echo after`], {
      encoding: 'utf8', env: {PATH: `${bin}:/usr/bin:/bin`, ...env}, stdio: ['ignore', 'pipe', 'pipe'],
    });
  }
  it('prints and does nothing in a non-interactive shell', () => {
    const result = sourced({});
    assert.equal(result.stdout, 'after\n');
  });
  it('does nothing inside tmux, with the opt-out and without a terminal', () => {
    for (const env of [{TMUX: '/tmp/x,1,0'}, {AIBOX_TMUX_AUTOSTART: '0'}, {}]) {
      assert.equal(sourced(env, '-i').stdout, 'after\n');
    }
  });
  it('exports YAZI_CONFIG_HOME before the exec unless a native yazi directory exists (TW-291)', () => {
    const cases = JSON.parse(readFileSync(join(process.cwd(), 'docs/specs/terminal-workspace/v3/fixtures/refresh/yazi-config-home-cases.json'), 'utf8')).cases;
    const bin = tempDir('profile-bin');
    writeFile(join(bin, 'aibox-tmux'), '#!/bin/sh\necho "YAZI=${YAZI_CONFIG_HOME-unset}"\n', 0o755);
    for (const c of cases) {
      const cfg = tempDir('xdg');
      const other = join(cfg, 'elsewhere');
      const yazi = join(cfg, 'yazi');
      if (c.nativeYazi === 'directory') spawnSync('mkdir', ['-p', yazi]);
      if (c.nativeYazi === 'regular-file') writeFile(yazi, 'x');
      if (c.nativeYazi === 'link-to-directory') { spawnSync('mkdir', ['-p', other]); spawnSync('ln', ['-s', other, yazi]); }
      if (c.nativeYazi === 'link-to-file') { writeFile(other, 'x'); spawnSync('ln', ['-s', other, yazi]); }
      if (c.nativeYazi === 'broken-link') spawnSync('ln', ['-s', join(cfg, 'missing'), yazi]);
      const result = spawnSync('script', ['-qec', `sh -i -c '. ${script}; echo after'`, '/dev/null'], {
        encoding: 'utf8', env: {PATH: `${bin}:/usr/bin:/bin`, XDG_CONFIG_HOME: cfg, HOME: cfg},
      });
      const want = c.exported ? `YAZI=${c.value.replace('$XDG_CONFIG_HOME', cfg)}` : 'YAZI=unset';
      assert.match(result.stdout, new RegExp(want.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')), c.id);
    }
  });
  it('exports YAZI_CONFIG_HOME in every interactive shell: with the opt-out, inside tmux and without aibox-tmux (TW-291, TW-021)', () => {
    const cfg = tempDir('xdg');
    const bin = tempDir('profile-bin');
    writeFile(join(bin, 'aibox-tmux'), '#!/bin/sh\necho started\n', 0o755);
    const want = `${cfg}/aibox/generated/current/yazi`;
    const probe = `. ${script}; echo "YCH=\${YAZI_CONFIG_HOME-unset}"`;
    for (const [label, env, withBin] of [['opt-out', {AIBOX_TMUX_AUTOSTART: '0'}, true], ['inside tmux', {TMUX: '/tmp/x,1,0'}, true], ['no aibox-tmux', {}, false]]) {
      const result = spawnSync('bash', ['--noprofile', '--norc', '-i', '-c', probe], {
        encoding: 'utf8', stdio: ['ignore', 'pipe', 'pipe'],
        env: {PATH: withBin ? `${bin}:/usr/bin:/bin` : '/usr/bin:/bin', XDG_CONFIG_HOME: cfg, HOME: cfg, ...env},
      });
      assert.match(result.stdout, new RegExp(`YCH=${want.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')}`), label);
    }
    // A native directory still wins, also with the opt-out.
    spawnSync('mkdir', ['-p', join(cfg, 'yazi')]);
    const native = spawnSync('bash', ['--noprofile', '--norc', '-i', '-c', probe], {encoding: 'utf8', stdio: ['ignore', 'pipe', 'pipe'], env: {PATH: `${bin}:/usr/bin:/bin`, XDG_CONFIG_HOME: cfg, HOME: cfg, AIBOX_TMUX_AUTOSTART: '0'}});
    assert.match(native.stdout, /YCH=unset/);
  });
  it('is valid POSIX shell and mentions exec aibox-tmux session once', () => {
    const text = readFileSync(script, 'utf8');
    assert.equal((text.match(/exec aibox-tmux session/g) ?? []).length, 1);
    assert.equal(spawnSync('sh', ['-n', script]).status, 0);
    assert.equal(lstatSync(script).isFile(), true);
  });
});
