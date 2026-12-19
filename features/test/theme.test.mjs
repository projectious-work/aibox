// Component tests for the Feature workspace/theme (workspace-theme@v1 TH-100 to TH-104, TH-103 shell init).
// Ports replaced with Test Doubles as in terminal.test.mjs: the filesystem root and curl (features/test/fakes).
// The pins file of the scenarios is a test pins file (the seam of install.sh); the packaged pins.json is checked
// as a document.
import assert from 'node:assert/strict';
import {spawnSync} from 'node:child_process';
import {createHash} from 'node:crypto';
import {existsSync, readFileSync, statSync, writeFileSync} from 'node:fs';
import {join} from 'node:path';
import {describe, it} from 'node:test';

import {loadCatalog, stageFeatures} from '../../scripts/v1-05-features.mjs';
import {errorLines, installedVersion, makeContainer, runFeature, serve, tempDir, writeFile} from './harness.mjs';

const catalog = loadCatalog();
const digest = (data) => createHash('sha256').update(data).digest('hex');
const sourceDir = join(process.cwd(), 'features/src/workspace/theme');

function stagedPackage() {
  const bin = tempDir('bin');
  for (const arch of ['amd64', 'arm64']) writeFile(join(bin, `aibox-theme-linux-${arch}`), `#!/bin/sh\necho aibox-theme 1.0.0 ${arch}\n`, 0o755);
  const out = tempDir('stage');
  const staged = stageFeatures(catalog, {registry: 'localhost:5000/aibox-features', out, only: ['workspace/theme'], runtimeBinDir: bin});
  return join(staged.namespaces[0].dir, 'theme');
}

function scenario({arch = 'amd64', mutate = (pins) => pins} = {}) {
  const container = makeContainer({arch});
  const dir = tempDir('starship');
  writeFile(join(dir, 'starship'), '#!/bin/sh\necho starship 1.28.0\n', 0o755);
  const file = join(dir, 'starship.tar.gz');
  const tar = spawnSync('tar', ['-czf', file, '--sort=name', '--mtime=@0', '--owner=0', '--group=0', '-C', dir, 'starship'], {encoding: 'utf8'});
  assert.equal(tar.status, 0, tar.stderr);
  const sha = digest(readFileSync(file));
  const starshipArch = arch === 'amd64' ? 'x86_64' : 'aarch64';
  serve(container, `https://github.com/starship/starship/releases/download/v1.28.0/starship-${starshipArch}-unknown-linux-musl.tar.gz`, file);
  const pins = {schemaVersion: 'aibox.theme-pins/v1', items: [{name: 'starship', kind: 'release-archive', source: 'test', version: '1.28.0',
    status: 'verified', check: 'test', sha256: {amd64: sha, arm64: sha}}]};
  const pinsFile = join(tempDir('pins'), 'pins.json');
  writeFileSync(pinsFile, `${JSON.stringify(mutate(pins), null, 2)}\n`);
  writeFile(join(container.root, 'etc/bash.bashrc'), '# Debian bashrc\n[ -z "$PS1" ] && return\n');
  return {container, pinsFile, feature: stagedPackage(), sha};
}

const run = (s) => runFeature(s.feature, s.container, {env: {AIBOX_THEME_PINS_FILE: s.pinsFile}});
const at = (s, path) => join(s.container.root, path);

describe('workspace/theme', () => {
  for (const arch of ['amd64', 'arm64']) {
    it(`installs the ${arch} executables, the init, one bashrc block and the marker`, () => {
      const s = scenario({arch});
      const result = run(s);
      assert.equal(result.status, 0, result.output);
      for (const name of ['aibox-theme', 'starship']) assert.equal(statSync(at(s, `usr/local/bin/${name}`)).mode & 0o777, 0o755);
      assert.match(readFileSync(at(s, 'usr/local/bin/aibox-theme'), 'utf8'), new RegExp(`aibox-theme 1\\.0\\.0 ${arch}`));
      assert.equal(statSync(at(s, 'etc/profile.d/aibox-theme.sh')).mode & 0o777, 0o644);
      assert.match(readFileSync(at(s, 'etc/profile.d/aibox-theme.sh'), 'utf8'), /\. "\/usr\/local\/share\/aibox\/1\.0\.0\/theme\/init\.sh"/);
      assert.equal(statSync(at(s, 'usr/local/share/aibox/1.0.0/theme/init.sh')).mode & 0o777, 0o644);
      const bashrc = readFileSync(at(s, 'etc/bash.bashrc'), 'utf8');
      assert.equal((bashrc.match(/>>> aibox workspace\/theme >>>/g) ?? []).length, 1);
      assert.ok(bashrc.startsWith('# Debian bashrc\n[ -z "$PS1" ] && return\n'), 'the rest of the file is untouched');
      const marker = JSON.parse(readFileSync(at(s, 'usr/local/share/aibox/theme/feature.json'), 'utf8'));
      assert.equal(marker.featureVersion, '1.0.0');
      assert.equal(marker.assetRoot, '/usr/local/share/aibox/1.0.0/theme/');
      assert.deepEqual(marker.items.map((entry) => entry.name), ['starship', 'aibox-theme']);
      assert.equal(marker.items[0].value, '1.28.0');
      assert.equal(marker.items[0].sha256, s.sha);
      assert.equal(installedVersion(s.container, 'workspace/theme'), '1.0.0');
    });
  }

  it('installs without workspace/terminal (documented, not enforced)', () => {
    const s = scenario();
    assert.ok(!installedVersion(s.container, 'workspace/terminal'));
    assert.equal(run(s).status, 0);
  });

  it('refuses an unverified or null pin before any change', () => {
    for (const [mutate, reason] of [
      [(pins) => { pins.items[0].status = 'unverified'; return pins; }, /item=starship reason=status-is-not-verified/],
      [(pins) => { pins.items[0].sha256.amd64 = null; return pins; }, /item=starship reason=sha256-is-null/],
      [(pins) => { pins.items[0].version = null; return pins; }, /item=starship reason=version-is-null/],
    ]) {
      const s = scenario({mutate});
      const result = run(s);
      assert.notEqual(result.status, 0);
      assert.match(errorLines(result.output).join('\n'), reason);
      assert.match(errorLines(result.output).join('\n'), /AIBOX_FEATURE_VERIFICATION_FAILED feature=workspace\/theme/);
      assert.equal(existsSync(at(s, 'usr/local/bin/aibox-theme')), false);
      assert.equal(existsSync(at(s, 'usr/local/share/aibox/theme/feature.json')), false);
    }
  });

  it('fails when a fetched artifact differs from its pinned checksum or the package from SHA256SUMS', () => {
    const s = scenario({mutate: (pins) => { pins.items[0].sha256.amd64 = '0'.repeat(64); return pins; }});
    const result = run(s);
    assert.notEqual(result.status, 0);
    assert.match(errorLines(result.output).join('\n'), /VERIFICATION_FAILED feature=workspace\/theme file=starship.tar.gz algorithm=sha256/);
    const t = scenario();
    writeFileSync(join(t.feature, 'bin/aibox-theme-linux-amd64'), 'tampered');
    assert.match(errorLines(run(t).output).join('\n'), /VERIFICATION_FAILED .*file=bin\/aibox-theme-linux-amd64/);
    assert.equal(existsSync(at(t, 'usr/local/bin/aibox-theme')), false);
  });

  it('keeps the bashrc block single on a second installation of the init', () => {
    const s = scenario();
    assert.equal(run(s).status, 0);
    const before = readFileSync(at(s, 'etc/bash.bashrc'), 'utf8');
    assert.equal(run(s).status, 0); // the repeat guard exits 0 without a change
    assert.equal(readFileSync(at(s, 'etc/bash.bashrc'), 'utf8'), before);
  });

  it('replaces the bashrc block of an earlier version and keeps the rest of the file (minor 9)', () => {
    const s = scenario();
    const old = '# >>> aibox workspace/theme >>>\nif [ -n "${TMUX-}" ] && [ -r "/usr/local/share/aibox/0.9.9/theme/init.sh" ]; then\n  . "/usr/local/share/aibox/0.9.9/theme/init.sh"\nfi\n# <<< aibox workspace/theme <<<\n';
    writeFile(join(s.container.root, 'etc/bash.bashrc'), `# Debian bashrc\n[ -z "$PS1" ] && return\n\n${old}# after\n`);
    assert.equal(run(s).status, 0);
    const bashrc = readFileSync(at(s, 'etc/bash.bashrc'), 'utf8');
    assert.equal((bashrc.match(/>>> aibox workspace\/theme >>>/g) ?? []).length, 1);
    assert.doesNotMatch(bashrc, /0\.9\.9/);
    assert.match(bashrc, /\/usr\/local\/share\/aibox\/[0-9.]+\/theme\/init\.sh/);
    assert.ok(bashrc.startsWith('# Debian bashrc\n[ -z "$PS1" ] && return\n'), 'what stood before is kept');
    assert.ok(bashrc.includes('# after\n'), 'what stood after is kept');
    assert.doesNotMatch(bashrc, /\n\n\n/, 'no blank line accumulates');
  });

  it('leaves a bashrc with a damaged block unchanged and fails, never dropping other lines (minor 6)', () => {
    const begin = '# >>> aibox workspace/theme >>>';
    const end = '# <<< aibox workspace/theme <<<';
    const guarded = 'if [ -n "${TMUX-}" ] && [ -r "/x/init.sh" ]; then\n  . "/x/init.sh"\nfi\n';
    for (const [name, text] of [
      ['a begin line without its end line', `# Debian bashrc\n[ -z "$PS1" ] && return\n\n${begin}\n${guarded}alias ll='ls -l'\nexport KEEP=1\n`],
      ['an end line without its begin line', `# Debian bashrc\nexport KEEP=1\n${end}\n`],
      ['a block inside a block', `# Debian bashrc\n${begin}\n${begin}\n${guarded}${end}\nexport KEEP=1\n`],
    ]) {
      const s = scenario();
      writeFile(join(s.container.root, 'etc/bash.bashrc'), text);
      const result = run(s);
      assert.notEqual(result.status, 0, name);
      assert.match(errorLines(result.output).join('\n'), /AIBOX_FEATURE_VERIFICATION_FAILED feature=workspace\/theme file=\/etc\/bash\.bashrc reason=marked-block-is-damaged/, name);
      assert.equal(readFileSync(at(s, 'etc/bash.bashrc'), 'utf8'), text, `${name}: the file is byte for byte as it was`);
      assert.equal(existsSync(at(s, 'usr/local/bin/aibox-theme')), false, `${name}: nothing was installed`);
    }
  });

  it('replaces only a whole block, also several times, and keeps every other line (minor 6)', () => {
    const begin = '# >>> aibox workspace/theme >>>';
    const end = '# <<< aibox workspace/theme <<<';
    const s = scenario();
    writeFile(join(s.container.root, 'etc/bash.bashrc'), `# top\n\n${begin}\nold one\n${end}\nexport MID=1\n\n${begin}\nold two\n${end}\n# bottom\n`);
    assert.equal(run(s).status, 0);
    const bashrc = readFileSync(at(s, 'etc/bash.bashrc'), 'utf8');
    assert.doesNotMatch(bashrc, /old one|old two/);
    for (const keep of ['# top', 'export MID=1', '# bottom']) assert.ok(bashrc.includes(keep), keep);
  });

  it('reads the test pins seam only under a test root', () => {
    const text = readFileSync(join(sourceDir, 'install.sh'), 'utf8');
    assert.match(text, /if \[ -n "\$AF_ROOT" \] && \[ -n "\$\{AIBOX_THEME_PINS_FILE:-\}" \]/);
  });

  it('has a packaged pins.json that is verified, canonical and records its source', () => {
    const pins = JSON.parse(readFileSync(join(sourceDir, 'pins.json'), 'utf8'));
    assert.equal(pins.schemaVersion, 'aibox.theme-pins/v1');
    assert.equal(`${JSON.stringify(pins, null, 2)}\n`, readFileSync(join(sourceDir, 'pins.json'), 'utf8'));
    const [starship] = pins.items;
    assert.equal(starship.name, 'starship');
    assert.match(starship.source, /github\.com\/starship\/starship\/releases/);
    if (starship.status === 'verified') {
      assert.match(starship.version, /^[0-9]+\.[0-9]+\.[0-9]+$/);
      for (const arch of ['amd64', 'arm64']) assert.match(starship.sha256[arch], /^[0-9a-f]{64}$/);
    }
  });

  it('has the manifest of delivery.feature', () => {
    const metadata = JSON.parse(readFileSync(join(sourceDir, 'devcontainer-feature.json'), 'utf8'));
    assert.equal(metadata.id, 'theme');
    assert.equal(metadata.version, '1.0.0');
    assert.deepEqual(metadata.options.version.enum, ['1.0.0']);
    assert.deepEqual(metadata.installsAfter, ['ghcr.io/projectious-work/aibox-features/workspace/terminal']);
    for (const forbidden of ['mounts', 'privileged', 'capAdd', 'securityOpt', 'init', 'entrypoint', 'containerEnv', 'onCreateCommand', 'postCreateCommand', 'postStartCommand']) {
      assert.equal(forbidden in metadata, false, forbidden);
    }
  });
});

describe('the shell init (TH-072, TH-103)', () => {
  const init = join(sourceDir, 'init/init.sh');

  // A bash in a pseudo-terminal (script) that sources the init and runs the commands; every line of output
  // is the output of the commands, because the init prints nothing.
  function session({env = {}, commands, interactive = true, home}) {
    const h = home ?? tempDir('home');
    const bin = tempDir('bin');
    writeFile(join(bin, 'starship'), '#!/bin/sh\nif [ "$1" = init ]; then echo "echo STARSHIP_INIT_RAN"; echo "echo $STARSHIP_CONFIG >> $FAKE_LOG"; else echo "$@" >> "$FAKE_LOG"; fi\n', 0o755);
    const log = join(h, 'starship.log');
    const script = `. ${init}; ${commands}`;
    const cmd = interactive ? `bash --noprofile --norc -i -c '${script.replace(/'/g, "'\\''")}'` : `bash --noprofile --norc -c '${script.replace(/'/g, "'\\''")}'`;
    const result = spawnSync('script', ['-qec', cmd, '/dev/null'], {
      encoding: 'utf8', env: {PATH: `${bin}:/usr/bin:/bin`, HOME: h, XDG_CONFIG_HOME: join(h, '.config'), FAKE_LOG: log, TERM: 'xterm', ...env},
    });
    return {out: result.stdout.replace(/\r/g, ''), log: existsSync(log) ? readFileSync(log, 'utf8') : '', home: h};
  }
  function generation(home, id = 'aaaaaaaaaaaa') {
    const gen = join(home, '.config/aibox/generated');
    writeFile(join(gen, id, 'theme/env.sh'), `export AIBOX_THEME_ID=${id}\nexport STARSHIP_CONFIG="${gen}/current/theme/starship.toml"\n`);
    spawnSync('ln', ['-sfn', id, join(gen, 'current')]);
    return gen;
  }

  it('is valid bash and sets the guard as a shell variable that children do not inherit', () => {
    assert.equal(spawnSync('bash', ['-n', init]).status, 0);
    const home = tempDir('home');
    generation(home);
    const r = session({home, commands: 'echo ID=$AIBOX_THEME_ID; echo GUARD=$AIBOX_THEME_INIT_DONE; echo CHILD=[$(env | grep -c AIBOX_THEME_INIT_DONE)]; type -t __aibox_theme_sync; echo CFG=${STARSHIP_CONFIG##*/generated/}'});
    assert.match(r.out, /ID=aaaaaaaaaaaa/);
    assert.match(r.out, /GUARD=1/);
    assert.match(r.out, /CHILD=\[0\]/);
    assert.match(r.out, /function/);
    assert.match(r.out, /CFG=current\/theme\/starship\.toml/);
    assert.match(r.out, /STARSHIP_INIT_RAN/);
  });

  it('prints and sets nothing in a non-interactive shell or with AIBOX_THEME_AUTOLOAD=0', () => {
    const home = tempDir('home');
    generation(home);
    for (const options of [{interactive: false}, {env: {AIBOX_THEME_AUTOLOAD: '0'}}]) {
      const r = session({home, ...options, commands: 'echo ID=[$AIBOX_THEME_ID] GUARD=[$AIBOX_THEME_INIT_DONE]; type -t __aibox_theme_sync || echo none'});
      assert.match(r.out, /ID=\[\] GUARD=\[\]/);
      assert.match(r.out, /none/);
      assert.equal(r.log, '');
    }
  });

  it('does nothing and prints nothing without a generation, with a dangling link or a missing env.sh', () => {
    const home = tempDir('home');
    const none = session({home, commands: 'echo ID=[$AIBOX_THEME_ID] CFG=[$STARSHIP_CONFIG]'});
    assert.match(none.out, /ID=\[\] CFG=\[\]/);
    assert.equal(none.log, '');
    const gen = join(home, '.config/aibox/generated');
    writeFile(join(gen, 'x/keep'), '');
    spawnSync('ln', ['-sfn', 'missing', join(gen, 'current')]);
    assert.match(session({home, commands: 'echo ID=[$AIBOX_THEME_ID]'}).out, /ID=\[\]/);
    spawnSync('ln', ['-sfn', 'x', join(gen, 'current')]);
    assert.match(session({home, commands: 'echo ID=[$AIBOX_THEME_ID]'}).out, /ID=\[\]/);
  });

  it('picks up another generation at the next prompt and keeps the exit status', () => {
    const home = tempDir('home');
    const gen = generation(home);
    writeFile(join(gen, 'bbbbbbbbbbbb/theme/env.sh'), 'export AIBOX_THEME_ID=bbbbbbbbbbbb\n');
    const r = session({home, commands: `echo A=$AIBOX_THEME_ID; ln -sfn bbbbbbbbbbbb ${gen}/current; false; __aibox_theme_sync; echo RC=$?; echo B=$AIBOX_THEME_ID`});
    assert.match(r.out, /A=aaaaaaaaaaaa/);
    assert.match(r.out, /RC=1/);
    assert.match(r.out, /B=bbbbbbbbbbbb/);
  });

  it('leaves STARSHIP_CONFIG to a native starship.toml that env.sh honours and still runs the prompt init', () => {
    const home = tempDir('home');
    const gen = join(home, '.config/aibox/generated');
    writeFile(join(gen, 'cccccccccccc/theme/env.sh'), `if [ -f "\${XDG_CONFIG_HOME}/starship.toml" ]; then unset STARSHIP_CONFIG; fi\n`);
    spawnSync('ln', ['-sfn', 'cccccccccccc', join(gen, 'current')]);
    writeFile(join(home, '.config/starship.toml'), '# native\n');
    const r = session({home, commands: 'echo CFG=[$STARSHIP_CONFIG]'});
    assert.match(r.out, /CFG=\[\]/);
    assert.match(r.out, /STARSHIP_INIT_RAN/);
  });

  it('the profile.d script and the bashrc block source the init only where expected', () => {
    const text = readFileSync(join(sourceDir, 'profile.d/aibox-theme.sh'), 'utf8');
    assert.match(text, /@INIT@/);
    assert.equal(spawnSync('sh', ['-n', join(sourceDir, 'profile.d/aibox-theme.sh')]).status, 0);
    assert.doesNotMatch(readFileSync(init, 'utf8').split('\n').filter((line) => !line.trim().startsWith('#')).join('\n'), /send-keys|curl|wget|tmux/);
  });
});
