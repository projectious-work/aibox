// Component tests for the Feature workspace/review (workspace-review@v3 RV-003, RV-009, RV-082, RV-087).
// Ports replaced with Test Doubles as in theme.test.mjs: the filesystem root and curl (features/test/fakes).
// The pins file of the scenarios is a test pins file (the seam of install.sh); the packaged pins.json is checked as
// a document; the packaged file is verified, and a copy of it with one unverified entry is refused.
import assert from 'node:assert/strict';
import {spawnSync} from 'node:child_process';
import {createHash} from 'node:crypto';
import {existsSync, mkdirSync, readFileSync, readdirSync, statSync, symlinkSync, writeFileSync} from 'node:fs';
import {join} from 'node:path';
import {describe, it} from 'node:test';

import {loadCatalog, stageFeatures} from '../../scripts/v1-05-features.mjs';
import {errorLines, installedVersion, makeContainer, runFeature, serve, snapshot, tempDir, writeFile} from './harness.mjs';

const catalog = loadCatalog();
const digest = (data) => createHash('sha256').update(data).digest('hex');
const sourceDir = join(process.cwd(), 'features/src/workspace/review');
const deltaVersion = '0.23.0';
const dashVersion = '4.27.0';

function stagedPackage() {
  const bin = tempDir('bin');
  for (const arch of ['amd64', 'arm64']) writeFile(join(bin, `aibox-review-linux-${arch}`), `#!/bin/sh\necho aibox-review 1.0.0 ${arch}\n`, 0o755);
  const out = tempDir('stage');
  const staged = stageFeatures(catalog, {registry: 'localhost:5000/aibox-features', out, only: ['workspace/review'], runtimeBinDir: bin});
  return join(staged.namespaces[0].dir, 'review');
}

function scenario({arch = 'amd64', mutate = (pins) => pins} = {}) {
  const container = makeContainer({arch, installed: ['git']});
  const work = tempDir('delta');
  writeFile(join(work, 'delta-x/delta'), `#!/bin/sh\necho delta ${deltaVersion}\n`, 0o755);
  const archive = join(work, 'delta.tar.gz');
  const tar = spawnSync('tar', ['-czf', archive, '--sort=name', '--mtime=@0', '--owner=0', '--group=0', '-C', work, 'delta-x'], {encoding: 'utf8'});
  assert.equal(tar.status, 0, tar.stderr);
  const deltaSha = digest(readFileSync(archive));
  const deltaArch = arch === 'amd64' ? 'x86_64-unknown-linux-musl' : 'aarch64-unknown-linux-gnu';
  serve(container, `https://github.com/dandavison/delta/releases/download/${deltaVersion}/delta-${deltaVersion}-${deltaArch}.tar.gz`, archive);
  const dash = join(work, 'gh-dash');
  writeFile(dash, `#!/bin/sh\necho gh-dash ${dashVersion}\n`, 0o755);
  const dashSha = digest(readFileSync(dash));
  serve(container, `https://github.com/dlvhdr/gh-dash/releases/download/v${dashVersion}/gh-dash_v${dashVersion}_linux-${arch}`, dash);
  const item = (name, version, sha) => ({name, kind: 'release-archive', source: 'test', version, status: 'verified', check: 'test', sha256: {amd64: sha, arm64: sha}});
  const pins = {schemaVersion: 'aibox.review-pins/v1', items: [item('delta', deltaVersion, deltaSha), item('gh-dash', dashVersion, dashSha)]};
  const pinsFile = join(tempDir('pins'), 'pins.json');
  writeFileSync(pinsFile, `${JSON.stringify(mutate(pins), null, 2)}\n`);
  return {container, pinsFile, feature: stagedPackage(), deltaSha, dashSha};
}

const run = (s, options = {}) => runFeature(s.feature, s.container, {options, env: {AIBOX_REVIEW_PINS_FILE: s.pinsFile}});
const at = (s, path) => join(s.container.root, path);

describe('workspace/review', () => {
  for (const arch of ['amd64', 'arm64']) {
    it(`installs the ${arch} executables, the include, the profile hook and the marker`, () => {
      const s = scenario({arch});
      const result = run(s, {sshAliases: 'work=github.com,gh.corp=ghe.example.org'});
      assert.equal(result.status, 0, result.output);
      assert.match(readFileSync(at(s, 'usr/local/bin/aibox-review'), 'utf8'), new RegExp(`aibox-review 1\\.0\\.0 ${arch}`));
      assert.equal(statSync(at(s, 'usr/local/bin/aibox-review')).mode & 0o777, 0o755);
      assert.equal(statSync(at(s, 'usr/local/bin/delta')).mode & 0o777, 0o755);
      assert.equal(statSync(at(s, 'usr/local/lib/aibox/review/gh-dash')).mode & 0o777, 0o755);
      assert.equal(existsSync(at(s, 'usr/local/bin/gh-dash')), false, 'gh-dash is not on PATH (Q1)');
      assert.equal(statSync(at(s, 'etc/profile.d/aibox-review.sh')).mode & 0o777, 0o644);
      const marker = JSON.parse(readFileSync(at(s, 'usr/local/share/aibox/review/feature.json'), 'utf8'));
      assert.deepEqual(marker, {featureVersion: '1.0.0', sshAliases: 'work=github.com,gh.corp=ghe.example.org', deltaPinned: deltaVersion, ghDashPinned: dashVersion});
      assert.equal(readFileSync(at(s, 'usr/local/share/aibox/review/pins.json'), 'utf8'), readFileSync(s.pinsFile, 'utf8'));
      assert.equal(installedVersion(s.container, 'workspace/review'), '1.0.0');
      const included = spawnSync('git', ['config', '--file', at(s, 'etc/gitconfig'), '--get-all', 'include.path'], {encoding: 'utf8'});
      assert.equal(included.stdout, '~/.config/aibox/review/current/gitconfig\n');
    });
  }

  it('adds the include once and keeps the other content of /etc/gitconfig', () => {
    const s = scenario();
    writeFile(at(s, 'etc/gitconfig'), '[core]\n\teditor = vim\n[include]\n\tpath = ~/.config/aibox/review/current/gitconfig\n');
    assert.equal(run(s).status, 0);
    const text = readFileSync(at(s, 'etc/gitconfig'), 'utf8');
    assert.equal((text.match(/aibox\/review\/current\/gitconfig/g) ?? []).length, 1);
    assert.match(text, /editor = vim/);
    // a second run of the repeat guard changes nothing
    const before = snapshot(s.container);
    assert.equal(run(s).status, 0);
    assert.deepEqual(snapshot(s.container), before);
  });

  it('installs without workspace/theme, git-ui/lazygit and git-ui/gh (documented, not enforced)', () => {
    const s = scenario();
    for (const id of ['workspace/theme', 'git-ui/lazygit', 'git-ui/gh']) assert.ok(!installedVersion(s.container, id));
    assert.equal(run(s).status, 0);
  });

  it('validates sshAliases before any change and names the option', () => {
    const nine = Array.from({length: 9}, (_, i) => `a${i}=github.com`).join(',');
    for (const value of ['nopair', 'bad alias=github.com', 'a=Bad_Host', 'a=-x.com', 'a=github.com,', nine, 'a=', '=github.com']) {
      const s = scenario();
      const result = run(s, {sshAliases: value});
      assert.notEqual(result.status, 0, value);
      assert.match(errorLines(result.output).join('\n'), /option=sshAliases/, value);
      assert.equal(existsSync(at(s, 'usr/local/bin/aibox-review')), false, value);
    }
    const eight = Array.from({length: 8}, (_, i) => `a${i}=github.com`).join(',');
    assert.equal(run(scenario(), {sshAliases: eight}).status, 0);
  });

  it('refuses an unverified or null pin before any change', () => {
    for (const [mutate, reason] of [
      [(pins) => { pins.items[0].status = 'unverified'; return pins; }, /item=delta reason=status-is-not-verified/],
      [(pins) => { pins.items[0].sha256.amd64 = null; return pins; }, /item=delta reason=sha256-is-null/],
      [(pins) => { pins.items[1].version = null; return pins; }, /item=gh-dash reason=version-is-null/],
      [(pins) => { pins.items[1].sha256.amd64 = 'abc'; return pins; }, /item=gh-dash reason=sha256-has-the-wrong-length/],
      [(pins) => { pins.items.pop(); return pins; }, /item=gh-dash reason=missing-from-pins/],
    ]) {
      const s = scenario({mutate});
      const result = run(s);
      assert.notEqual(result.status, 0);
      assert.match(errorLines(result.output).join('\n'), reason);
      assert.match(errorLines(result.output).join('\n'), /AIBOX_FEATURE_VERIFICATION_FAILED feature=workspace\/review/);
      for (const path of ['usr/local/bin/aibox-review', 'usr/local/bin/delta', 'etc/gitconfig', 'etc/profile.d/aibox-review.sh', 'usr/local/share/aibox/review/feature.json']) {
        assert.equal(existsSync(at(s, path)), false, path);
      }
    }
  });

  it('ships verified pins, and refuses the packaged pins.json when one entry is unverified (RV-003)', () => {
    const real = JSON.parse(readFileSync(join(sourceDir, 'pins.json'), 'utf8'));
    assert.deepEqual(real.items.map((item) => item.status), ['verified', 'verified']);
    for (const index of [0, 1]) {
      const s = scenario();
      const copy = structuredClone(real);
      copy.items[index].status = 'unverified';
      writeFileSync(s.pinsFile, `${JSON.stringify(copy, null, 2)}\n`);
      const result = run(s);
      assert.notEqual(result.status, 0);
      assert.match(errorLines(result.output).join('\n'), new RegExp(`AIBOX_FEATURE_VERIFICATION_FAILED feature=workspace/review file=pins\\.json item=${copy.items[index].name} reason=status-is-not-verified`));
      assert.equal(existsSync(at(s, 'usr/local/bin/aibox-review')), false);
    }
  });

  it('fails when a fetched artifact differs from its pinned checksum or the package from SHA256SUMS', () => {
    for (const [item, file] of [[0, 'delta.tar.gz'], [1, 'gh-dash']]) {
      const s = scenario({mutate: (pins) => { pins.items[item].sha256.amd64 = '0'.repeat(64); return pins; }});
      const result = run(s);
      assert.notEqual(result.status, 0);
      assert.match(errorLines(result.output).join('\n'), new RegExp(`VERIFICATION_FAILED feature=workspace/review file=${file} algorithm=sha256`));
      assert.equal(existsSync(at(s, 'usr/local/bin/aibox-review')), false);
    }
    const t = scenario();
    writeFileSync(join(t.feature, 'bin/aibox-review-linux-amd64'), 'tampered');
    assert.match(errorLines(run(t).output).join('\n'), /VERIFICATION_FAILED .*file=bin\/aibox-review-linux-amd64/);
    assert.equal(existsSync(at(t, 'usr/local/bin/aibox-review')), false);
    const u = scenario();
    writeFileSync(join(u.feature, 'profile.d/aibox-review.sh'), '# tampered\n');
    assert.match(errorLines(run(u).output).join('\n'), /VERIFICATION_FAILED .*file=profile\.d\/aibox-review\.sh/);
  });

  it('reads the test pins seam only under a test root', () => {
    const text = readFileSync(join(sourceDir, 'install.sh'), 'utf8');
    assert.match(text, /if \[ -n "\$AF_ROOT" \] && \[ -n "\$\{AIBOX_REVIEW_PINS_FILE:-\}" \]/);
  });

  it('has a packaged pins.json that is canonical, valid against the schema and records its sources', () => {
    const text = readFileSync(join(sourceDir, 'pins.json'), 'utf8');
    const pins = JSON.parse(text);
    assert.equal(`${JSON.stringify(pins, null, 2)}\n`, text);
    assert.equal(pins.schemaVersion, 'aibox.review-pins/v1');
    assert.deepEqual(pins.items.map((item) => item.name), ['delta', 'gh-dash']);
    assert.match(pins.items[0].source, /github\.com\/dandavison\/delta\/releases/);
    assert.match(pins.items[1].source, /github\.com\/dlvhdr\/gh-dash\/releases/);
    for (const item of pins.items) {
      assert.match(item.version, /^[0-9]+\.[0-9]+\.[0-9]+$/);
      for (const arch of ['amd64', 'arm64']) assert.match(item.sha256[arch], /^[0-9a-f]{64}$/);
      assert.ok(item.check.length > 0);
    }
  });

  it('has the manifest of delivery.feature', () => {
    const metadata = JSON.parse(readFileSync(join(sourceDir, 'devcontainer-feature.json'), 'utf8'));
    assert.equal(metadata.id, 'review');
    assert.equal(metadata.version, '1.0.0');
    assert.deepEqual(Object.keys(metadata.options), ['version', 'sshAliases']);
    assert.deepEqual(metadata.options.version.enum, ['1.0.0']);
    assert.equal(metadata.options.sshAliases.default, '');
    assert.deepEqual(metadata.installsAfter, ['ghcr.io/projectious-work/aibox-features/workspace/runtime']);
    for (const forbidden of ['mounts', 'privileged', 'capAdd', 'securityOpt', 'init', 'entrypoint', 'containerEnv', 'onCreateCommand', 'postCreateCommand', 'postStartCommand']) {
      assert.equal(forbidden in metadata, false, forbidden);
    }
  });

  it('installs nothing at run time: no network call outside install.sh and no lifecycle hook', () => {
    const files = readdirSync(sourceDir, {recursive: true}).filter((f) => /\.sh$/.test(String(f)) && !String(f).startsWith('lib/'));
    for (const f of files) {
      if (String(f) === 'install.sh') continue;
      assert.doesNotMatch(readFileSync(join(sourceDir, String(f)), 'utf8'), /curl|wget|apt-get/, String(f));
    }
  });
});

describe('the profile hook (RV-087)', () => {
  const hook = join(sourceDir, 'profile.d/aibox-review.sh');

  function session({env = {}, commands, interactive = true, login = true, withTool = true, home = tempDir('home')}) {
    const bin = tempDir('bin');
    const log = join(home, 'hook.log');
    if (withTool) writeFile(join(bin, 'aibox-review'), '#!/bin/sh\necho "$@" >> "$FAKE_LOG"\nif [ -n "$FAKE_WRITES" ]; then mkdir -p "$HOME/.config/aibox/review/current" && echo "# generated" > "$HOME/.config/aibox/review/current/lazygit.yml"; fi\nsleep ${FAKE_SLEEP:-0}\necho STDOUT-OF-THE-TOOL\necho STDERR-OF-THE-TOOL >&2\nexit ${FAKE_EXIT:-0}\n', 0o755);
    const script = `. ${hook}; echo RC=$?; ${commands}`;
    const cmd = interactive ? `bash --noprofile --norc ${login ? '-l ' : ''}-i -c '${script.replace(/'/g, "'\\''")}'` : `bash --noprofile --norc -c '${script.replace(/'/g, "'\\''")}'`;
    const result = spawnSync('script', ['-qec', cmd, '/dev/null'], {
      encoding: 'utf8', env: {PATH: `${bin}:/usr/bin:/bin`, HOME: home, FAKE_LOG: log, TERM: 'xterm', ...env},
    });
    return {out: result.stdout.replace(/\r/g, ''), log: existsSync(log) ? readFileSync(log, 'utf8') : '', home};
  }

  it('is valid sh, sorts before the tmux entry and sets nothing but LG_CONFIG_FILE', () => {
    assert.equal(spawnSync('sh', ['-n', hook]).status, 0);
    assert.ok('aibox-review.sh' < 'aibox-tmux.sh');
    const text = readFileSync(hook, 'utf8').split('\n').filter((line) => !line.trim().startsWith('#')).join('\n');
    assert.doesNotMatch(text, /BROWSER|xdg-open|exec /);
    assert.deepEqual([...new Set([...text.matchAll(/\bexport ([A-Z_]+)/g)].map((m) => m[1]))], ['LG_CONFIG_FILE']);
  });

  const gen = (home) => `${home}/.config/aibox/review/current/lazygit.yml`;
  const nativeOf = (home) => `${home}/xdg/lazygit/config.yml`;
  const lg = (r) => (r.out.match(/LG=\[(.*)\]/) || [])[1];
  const probe = 'echo "LG=[${LG_CONFIG_FILE-UNSET}]"';

  it('renders first, then lists the generated file and the native file that exist, printing nothing (RV-087, RV-126)', () => {
    const home = tempDir('home');
    writeFile(nativeOf(home), '# native\n');
    const r = session({home, commands: probe, env: {XDG_CONFIG_HOME: join(home, 'xdg'), FAKE_WRITES: '1'}});
    assert.match(r.out, /RC=0/);
    assert.equal(lg(r), `${gen(home)},${nativeOf(home)}`, 'the generated file is made by the render of this very login, so the list follows the render');
    assert.equal(r.log, 'render --if-stale\n');
    assert.doesNotMatch(r.out, /OF-THE-TOOL/);
  });

  it('lists only the generated file where the native file is absent, a directory or a dangling link', () => {
    const cases = {
      absent: () => {},
      directory: (home) => mkdirSync(nativeOf(home), {recursive: true}),
      dangling: (home) => { mkdirSync(join(home, 'xdg/lazygit'), {recursive: true}); symlinkSync(join(home, 'nowhere'), nativeOf(home)); },
    };
    for (const [name, make] of Object.entries(cases)) {
      const home = tempDir('home');
      make(home);
      const r = session({home, commands: probe, env: {XDG_CONFIG_HOME: join(home, 'xdg'), FAKE_WRITES: '1'}});
      assert.equal(lg(r), gen(home), `native ${name}`);
    }
  });

  it('lists a native file that is a link to a regular file', () => {
    const home = tempDir('home');
    writeFile(join(home, 'real.yml'), '# real\n');
    mkdirSync(join(home, 'xdg/lazygit'), {recursive: true});
    symlinkSync(join(home, 'real.yml'), nativeOf(home));
    const r = session({home, commands: probe, env: {XDG_CONFIG_HOME: join(home, 'xdg'), FAKE_WRITES: '1'}});
    assert.equal(lg(r), `${gen(home)},${nativeOf(home)}`);
  });

  it('lists the native file alone where no generated file exists, and leaves the variable unset where neither qualifies', () => {
    const home = tempDir('home');
    writeFile(nativeOf(home), '# native\n');
    assert.equal(lg(session({home, commands: probe, env: {XDG_CONFIG_HOME: join(home, 'xdg')}})), nativeOf(home));
    const none = tempDir('home');
    const r = session({home: none, commands: probe, env: {XDG_CONFIG_HOME: join(none, 'xdg')}});
    assert.match(r.out, /RC=0/);
    assert.equal(lg(r), 'UNSET');
    const dirOnly = tempDir('home');
    mkdirSync(nativeOf(dirOnly), {recursive: true});
    mkdirSync(gen(dirOnly), {recursive: true});
    assert.equal(lg(session({home: dirOnly, commands: probe, env: {XDG_CONFIG_HOME: join(dirOnly, 'xdg')}})), 'UNSET', 'a directory is never listed');
  });

  it('does not list a native file that is created after the hook ran (the limit of RV-126)', () => {
    const home = tempDir('home');
    const r = session({home, commands: `mkdir -p ${home}/xdg/lazygit && echo '# later' > ${home}/xdg/lazygit/config.yml; ${probe}`, env: {XDG_CONFIG_HOME: join(home, 'xdg'), FAKE_WRITES: '1'}});
    assert.equal(lg(r), gen(home));
  });

  it('lists the files that exist where the render fails or hangs, and never fails the shell', () => {
    const home = tempDir('home');
    writeFile(gen(home), '# earlier generation\n');
    const failed = session({home, commands: probe, env: {FAKE_EXIT: '3'}});
    assert.match(failed.out, /RC=0/);
    assert.equal(lg(failed), gen(home));
    const home2 = tempDir('home');
    writeFile(gen(home2), '# earlier generation\n');
    const started = Date.now();
    const hung = session({home: home2, commands: probe, env: {FAKE_SLEEP: '30'}});
    assert.match(hung.out, /RC=0/);
    assert.equal(lg(hung), gen(home2));
    assert.ok(Date.now() - started < 10000, 'the limit of 2 seconds holds');
  });

  it('keeps a LG_CONFIG_FILE that is set, and does not fail the shell where the tool fails or hangs', () => {
    const kept = session({commands: 'echo LG=$LG_CONFIG_FILE', env: {LG_CONFIG_FILE: '/mine.yml', FAKE_EXIT: '3'}});
    assert.match(kept.out, /RC=0/);
    assert.match(kept.out, /LG=\/mine\.yml/);
    const started = Date.now();
    const slow = session({commands: 'echo done', env: {FAKE_SLEEP: '30'}});
    assert.match(slow.out, /RC=0/);
    assert.match(slow.out, /done/);
    assert.ok(Date.now() - started < 10000, 'the limit of 2 seconds holds');
  });

  it('does nothing in an interactive shell that is not a login shell (the recovery shell, RV-087)', () => {
    const r = session({login: false, commands: 'echo LG=[$LG_CONFIG_FILE]'});
    assert.match(r.out, /RC=0/);
    assert.match(r.out, /LG=\[\]/);
    assert.equal(r.log, '');
  });

  it('does nothing in a non-interactive shell or without the tool', () => {
    const non = session({interactive: false, commands: 'echo LG=[$LG_CONFIG_FILE]'});
    assert.match(non.out, /LG=\[\]/);
    assert.equal(non.log, '');
    const without = session({withTool: false, commands: 'echo LG=[$LG_CONFIG_FILE]'});
    assert.match(without.out, /LG=\[\]/);
  });
});
