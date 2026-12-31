// Offline checks of credential-transfer@v2 that need no executable: the
// recipe pages and the index of the v1 documentation site (J-CT-04), the four
// credential examples (J-CT-02) and the absence of canary-shaped strings, secret
// shapes and private-key armour in documentation, examples and fixtures (J-CT-03).
// The classification goldens are checked by the Go component tests.
import {execFileSync} from 'node:child_process';
import {readFileSync, readdirSync, existsSync, statSync} from 'node:fs';
import path from 'node:path';
import * as at from './paths.mjs';

const assert = (condition, message) => { if (!condition) throw new Error(message); };
const catalog = JSON.parse(readFileSync(path.join(at.credentialTransferV2, 'interfaces.json'), 'utf8'));
const sections = catalog.recipe.sections;
const slug = identifier => identifier.replaceAll('_', '-');
const jsonc = text => JSON.parse(text.split('\n').filter(line => !line.trimStart().startsWith('//')).join('\n'));
const tracked = directory => execFileSync('git', ['ls-files', '-z', '--', directory], {cwd: at.repo, encoding: 'utf8'}).split('\0').filter(Boolean);

// Hugo's automatic heading anchor for plain ASCII headings.
const anchor = heading => heading.toLowerCase().replace(/[^a-z0-9 -]/g, '').trim().replace(/ +/g, '-');

function recipe(mode, entry) {
  const file = path.join(at.repo, entry.recipePath);
  assert(existsSync(file), `${mode}: missing recipe ${entry.recipePath}`);
  const lines = readFileSync(file, 'utf8').split('\n');
  const body = [];
  let fence = false;
  lines.forEach(line => { if (/^```/.test(line)) fence = !fence; body.push(fence || /^```/.test(line) ? '' : line); });
  const headings = body.map((line, index) => ({line, index})).filter(({line}) => /^## /.test(line));
  const anchors = headings.map(({line}) => anchor(line.slice(3)));
  assert(JSON.stringify(anchors) === JSON.stringify(sections.map(slug)),
    `${mode}: level-2 headings are ${anchors} and must be ${sections.map(slug)} in order`);
  const section = name => {
    const position = sections.indexOf(name);
    return lines.slice(headings[position].index + 1, position + 1 < headings.length ? headings[position + 1].index : lines.length);
  };
  // Review card: one table, the field names verbatim, in order, grantsHostAccess `no`.
  const card = section('review_card').filter(line => line.startsWith('|'));
  assert(card[0].replace(/\s+/g, ' ') === '| Field | Value |', `${mode}: review card header`);
  const fields = card.slice(2).map(line => line.split('|')[1].trim());
  assert(JSON.stringify(fields) === JSON.stringify(catalog.recipe.reviewCard.map(name => `\`${name}\``)), `${mode}: review card fields ${fields}`);
  const grant = card.slice(2).find(line => line.includes('`grantsHostAccess`')).split('|')[2].trim();
  assert(grant === 'no', `${mode}: grantsHostAccess is "${grant}"`);
  // Configuration: exactly one fenced block.
  const config = section('configuration');
  const blocks = [];
  let open = null;
  for (const line of config) {
    if (/^```/.test(line)) { if (open) { blocks.push(open); open = null; } else open = []; } else if (open) open.push(line);
  }
  assert(blocks.length === 1 && !open, `${mode}: configuration has ${blocks.length} fenced blocks`);
  if (entry.example) {
    const source = readFileSync(path.join(at.examples, entry.example, '.devcontainer/devcontainer.json'), 'utf8').split('\n');
    const begin = source.indexOf(`// BEGIN recipe:${mode}`), end = source.indexOf(`// END recipe:${mode}`);
    assert(begin >= 0 && end > begin, `${mode}: example markers`);
    assert(blocks[0].join('\n') === source.slice(begin + 1, end).join('\n'), `${mode}: snippet differs from the marked region of ${entry.example}`);
  }
  const text = lines.join('\n');
  assert(new RegExp(`\\*\\*Status:\\*\\* ${entry.status}`).test(text), `${mode}: status line`);
  assert(/must not be approved without review/.test(text) && text.includes('broad_bind_mount'), `${mode}: sensitive-request statement`);
  for (const name of ['rotation', 'revocation']) assert(/Owner/.test(section(name).join(' ')), `${mode}: ${name} names no owner`);
  if (mode === 'env-var') assert(/holds no secret literal in `devcontainer.json`, Compose files, image metadata, the image, CLI arguments or logs/.test(text), 'env-var: no-literal statement');
  for (const name of ['risk', 'cleanup', 'rotation']) assert(section(name).join('').trim(), `${mode}: empty ${name}`);
  if (entry.status === 'manual') assert(/manual native workflow/.test(text) && /not (automate|advertise)|does not automate/.test(text) && /not tested/i.test(text), `${mode}: manual statement`);
  for (const sentence of ['Approval is a decision of the human operator outside the repository', 'only enforcement point', 'Removing a container retains its named home']) {
    assert(text.includes(sentence) || (sentence.startsWith('Removing') && /retains its named home|named home stays|stays/.test(text)), `${mode}: missing "${sentence}"`);
  }
  assert(/not_inspected|inspect.*does not read Compose/s.test(text), `${mode}: inspect statement`);
  if (mode === 'env-var') assert(/--env-file/.test(text) && /AIBOX_ENV_FILE/.test(text) && /do \*\*not\*\* inject/.test(text), 'env-var: --env-file statement');
  if (mode === 'agent-socket') assert(/ssh-add -c/.test(text) && /destination/.test(text), 'agent-socket: dedicated key advice');
  if (mode === 'file-bind') assert(/test ! -L/.test(text) && /root-owned stub/.test(text), 'file-bind: symlink check and stub warning');
  return text;
}

for (const [mode, entry] of Object.entries(catalog.modes)) recipe(mode, entry);

const index = readFileSync(path.join(at.repo, 'docs-site/content/docs/credentials/_index.md'), 'utf8');
for (const [mode, entry] of Object.entries(catalog.modes)) {
  const row = index.split('\n').find(line => line.startsWith('|') && line.includes(`[\`${mode}\`]`));
  assert(row, `index: no row for ${mode}`);
  assert(row.includes(`| ${entry.status} |`) && row.includes(`\`${entry.riskClass}\``), `index: status or risk class of ${mode}`);
}
assert(/does not read Compose files or Feature metadata/.test(index) && /not_inspected/.test(index), 'index: inspect statement');
assert(/entire home volume is sensitive/.test(index), 'index: home volume statement');
for (const kind of ['broad_bind_mount', 'runtime_socket_mount', 'privileged', 'host_namespace', 'host_hook', 'secret_literal', 'malicious-project']) assert(index.includes(kind), `index: sensitive request ${kind}`);

// Examples (J-CT-02).
for (const [name, example] of Object.entries(catalog.examples.credential)) {
  const root = path.join(at.repo, example.root);
  const files = tracked(example.root);
  assert(files.length > 0, `${name}: no tracked files`);
  const config = jsonc(readFileSync(path.join(root, '.devcontainer/devcontainer.json'), 'utf8'));
  assert(config.build?.dockerfile === 'Dockerfile' && config.build?.context === '.' && !config.image && !config.dockerComposeFile, `${name}: build shape`);
  assert(config.containerUser && config.containerUser === config.remoteUser, `${name}: users`);
  assert(!('aibox' in config) && !config.customizations && !config.features, `${name}: no aibox member, customization or feature`);
  const homes = config.mounts.filter(mount => typeof mount === 'string' && /target=\/home\/aibox(,|$)/.test(mount) && /type=volume/.test(mount));
  assert(homes.length === 1, `${name}: exactly one home mount`);
  for (const required of ['Dockerfile', 'install-tools.sh']) assert(existsSync(path.join(root, '.devcontainer', required)), `${name}: ${required}`);
  const ignore = readFileSync(path.join(root, '.gitignore'), 'utf8').split('\n');
  for (const entry of example.ignore) assert(ignore.includes(entry), `${name}: .gitignore lacks ${entry}`);
  for (const pattern of example.neverTracked) {
    const expression = new RegExp('^' + pattern.replace(/[.+^${}()|[\]\\]/g, '\\$&').replace(/\*/g, '.*') + '$');
    for (const file of files) assert(!expression.test(path.basename(file)) && !expression.test(path.relative(example.root, file)), `${name}: tracked ${file} matches ${pattern}`);
  }
  // Scope members equal the reference request set, member for member.
  const reference = jsonc(readFileSync(path.join(at.credentialTransferV2, 'fixtures/examples', `${name}.devcontainer.json`), 'utf8'));
  const scope = ['mounts', 'workspaceMount', 'containerEnv', 'remoteEnv', 'runArgs', 'privileged', 'capAdd', 'securityOpt', 'initializeCommand', 'features', 'dockerComposeFile'];
  for (const member of scope) assert(JSON.stringify(config[member]) === JSON.stringify(reference[member]), `${name}: scope member ${member} differs from the reference`);
  assert(config.build && !config.build.args && !config.build.options, `${name}: build.args or build.options present`);
  const text = readFileSync(path.join(root, '.devcontainer/devcontainer.json'), 'utf8');
  assert(text.includes(`// BEGIN recipe:${example.mode}`) && text.includes(`// END recipe:${example.mode}`), `${name}: markers`);
}

// Canary-shaped strings, secret shapes and private-key armour (J-CT-03 b).
// The sk- shape starts a word: "task-runner-production-east" is a host name, not a key.
const shapes = [/AIBOX-CANARY-[0-9a-f]{32}/, /gh[pousr]_[A-Za-z0-9]{36,}/, /github_pat_[A-Za-z0-9_]{22,}/, /(?<![A-Za-z0-9])sk-[A-Za-z0-9_-]{20,}/, /AKIA[0-9A-Z]{16}/,
  /-----BEGIN [A-Z ]*PRIVATE KEY-----/, /bearer [A-Za-z0-9._~+/-]{16,}=*/i];
function walk(directory, found = []) {
  for (const name of readdirSync(directory)) {
    const file = path.join(directory, name);
    if (statSync(file).isDirectory()) { if (!['node_modules', 'public', 'resources', '.git'].includes(name)) walk(file, found); } else found.push(file);
  }
  return found;
}
let scanned = 0;
const roots = ['docs', 'docs-site/content', 'examples', 'docs/specs/credential-transfer/v2/fixtures'].map(name => path.join(at.repo, name));
const frozenSpecs = path.join(at.repo, 'docs/specs') + path.sep;
const credentialFixtures = path.join(at.repo, 'docs/specs/credential-transfer/v2/fixtures') + path.sep;
for (const file of new Set(roots.flatMap(root => walk(root)))) {
  // Frozen versions moved below docs/ (MIG-002): the scan set is what it was, `docs` without specs/ plus that one fixture directory.
  if (file.startsWith(frozenSpecs) && !file.startsWith(credentialFixtures)) continue;
  if (/\.(png|jpg|jpeg|gif|webp|ico|woff2?|gz|zip|wheel|whl)$/i.test(file)) continue;
  const text = readFileSync(file, 'utf8');
  scanned += 1;
  // The frozen classification fixture holds synthetic secret-shaped values on purpose; only
  // the canary shape applies to the fixtures.
  const applicable = file.includes('/fixtures/') ? shapes.slice(0, 1) : shapes;
  for (const shape of applicable) assert(!shape.test(text), `${path.relative(at.repo, file)} matches ${shape}`);
}
console.log(`credential-transfer recipes, examples and ${scanned} scanned files: ok`);
