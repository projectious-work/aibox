#!/usr/bin/env node
// Generates and stages aibox tool Feature sources from the V1-05 interface
// catalog (docs/specs/tool-catalog/v1/catalog/v1-05-features.json).
//
// For each Feature directory features/src/<catalog-id>/ that holds a
// hand-written install.sh, this script owns three generated files (and for a
// bundle also install.sh, so every catalog bundle is generated whole):
//   devcontainer-feature.json  metadata derived from the catalog entry
//   lib/aibox-feature.sh       copy of the shared library features/lib/aibox-feature.sh
//   lib/catalog.sh             the entry's guard data (targets, versions, requires, coupling)
// Each Feature is packaged alone, so the shared library travels as a copy;
// `check` fails when any copy or generated file drifts.
//
// Usage:
//   node scripts/v1-05-features.mjs generate
//   node scripts/v1-05-features.mjs check [--complete]
//   node scripts/v1-05-features.mjs stage --registry <host>/<prefix> --out <dir> [--feature <id>]... [--runtime-bin-dir <dir>]
// Common option: --features-dir <dir> (default features/src).
import {
  chmodSync, cpSync, existsSync, mkdirSync, readFileSync, readdirSync, statSync, writeFileSync,
} from 'node:fs';
import {createHash} from 'node:crypto';
import {dirname, join, relative, resolve, sep} from 'node:path';
import {fileURLToPath} from 'node:url';

const repoRoot = resolve(dirname(fileURLToPath(import.meta.url)), '..');
const catalogPath = join(repoRoot, 'docs/specs/tool-catalog/v1/catalog/v1-05-features.json');
// tool-catalog@v1 is frozen and has no ai/pi, no workspace/runtime, no audio/diagnostics and no
// workspace/terminal. harness-state@v2 owns the first two (interfaces.json ownedFeatures),
// audio-bridge@v1 the third (interfaces.json ownedFeature) and terminal-workspace@v3 the fourth
// (interfaces.json delivery.feature) until the next tool-catalog version takes the rows over; they
// are appended to the catalog as extensions.
// The tool of workspace/terminal: the Feature installs several programs (delivery.items); the
// catalog row names the entry program and the documentation page.
const terminalTool = {name: 'aibox-tmux', docsUrl: 'docs-site/content/docs/workspace/_index.md'};
// The tool of workspace/theme (workspace-theme@v1 delivery.feature): the helper aibox-theme; the Feature also installs
// Starship, the shell init and a marker.
const themeTool = {name: 'aibox-theme', docsUrl: 'docs-site/content/docs/workspace/themes.md'};
// The tool of workspace/sidebar (harness-sidebar@v2 delivery.feature): the helper aibox-sidebar; the Feature also installs
// the pins, the tmux snippet and a marker.
const sidebarTool = {name: 'aibox-sidebar', docsUrl: 'docs-site/content/docs/workspace/sidebar/_index.md'};
// The tool of workspace/preview (workspace-preview@v3 feature): the executable aibox-preview; the Feature also installs
// aibox-tex, aibox-copy, aibox-pdf-server, the Yazi assets and the Vim defaults.
const previewTool = {name: 'aibox-preview', docsUrl: 'docs-site/content/docs/workspace/preview.md'};
// The tool of workspace/review (workspace-review@v2 delivery.feature): the helper aibox-review; the Feature also installs
// delta, gh-dash, one include of /etc/gitconfig, the profile hook and a marker.
const reviewTool = {name: 'aibox-review', docsUrl: 'docs-site/content/docs/workspace/review/_index.md'};
const ownedFeatureSources = [
  {path: join(repoRoot, 'docs/specs/harness-state/v2/interfaces.json'), extension: 'harness-state@v2',
    rows: (json) => Object.keys(json.ownedFeatures).filter((name) => name !== 'note').map((key) => json.ownedFeatures[key])},
  {path: join(repoRoot, 'docs/specs/audio-bridge/v1/interfaces.json'), extension: 'audio-bridge@v1',
    rows: (json) => [json.ownedFeature]},
  {path: join(repoRoot, 'docs/specs/terminal-workspace/v3/interfaces.json'), extension: 'terminal-workspace@v3',
    rows: (json) => [{...json.delivery.feature, tool: terminalTool, optionalAfter: json.delivery.feature.installsAfter}]},
  {path: join(repoRoot, 'docs/specs/workspace-theme/v1/interfaces.json'), extension: 'workspace-theme@v1',
    rows: (json) => [{...json.delivery.feature, tool: themeTool, requires: [], optionalAfter: json.delivery.feature.installsAfter}]},
  {path: join(repoRoot, 'docs/specs/harness-sidebar/v2/interfaces.json'), extension: 'harness-sidebar@v2',
    rows: (json) => [{...json.delivery.feature, tool: sidebarTool, requires: [], optionalAfter: json.delivery.feature.installsAfter}]},
  {path: join(repoRoot, 'docs/specs/workspace-preview/v3/interfaces.json'), extension: 'workspace-preview@v3',
    rows: (json) => [{...json.feature, tool: previewTool, requires: [], optionalAfter: json.feature.installsAfter}]},
  {path: join(repoRoot, 'docs/specs/workspace-review/v2/interfaces.json'), extension: 'workspace-review@v2',
    rows: (json) => [{...json.delivery.feature, tool: reviewTool, requires: [], optionalAfter: json.delivery.feature.installsAfter}]},
];
const repositoryBlob = 'https://github.com/projectious-work/aibox/blob/main/';
const libraryPath = join(repoRoot, 'features/lib/aibox-feature.sh');
const defaultFeaturesDir = join(repoRoot, 'features/src');
export const toolCatalogPage = join(repoRoot, 'docs-site/content/docs/tool-catalog.md');
// The header names the catalog by its former location (spec/ instead of docs/specs/). Published Feature packages carry it, and the frozen
// Features (V1-11, V1-12, V1-18) must stay byte-equal, so the text does not follow the move to docs/specs/ (MIG-002).
const generatedHeader = 'Generated by scripts/v1-05-features.mjs from spec/tool-catalog/v1/catalog/v1-05-features.json; do not edit.'; // standards-v3-paths: keep

// A Feature of an ownedFeatures block in the shape of a catalog row. A block with a `metadata`
// member (audio-bridge@v1) fixes the manifest, which is then written as it states.
export function ownedFeatureRow(entry, extension = 'harness-state@v2') {
  const tool = {...entry.tool};
  if (tool.docsUrl && !/^https?:\/\//.test(tool.docsUrl)) tool.docsUrl = repositoryBlob + tool.docsUrl;
  return {
    id: entry.id, group: entry.group, role: entry.role, owner: entry.owner, featureVersion: entry.featureVersion,
    targets: entry.targets, options: entry.options, dependsOn: entry.dependsOn ?? [], requires: entry.requires ?? [],
    tools: [tool], extension, ...(entry.metadata ? {metadata: entry.metadata} : {}),
    ...(entry.optionalAfter ? {optionalAfter: entry.optionalAfter} : {}),
  };
}

export function loadCatalog(path = catalogPath) {
  const catalog = JSON.parse(readFileSync(path, 'utf8'));
  if (path === catalogPath) {
    for (const source of ownedFeatureSources) {
      for (const entry of source.rows(JSON.parse(readFileSync(source.path, 'utf8')))) {
        if (catalog.features.some((f) => f.id === entry.id)) {
          throw new Error(`tool-catalog@v1 now has ${entry.id}; retire the ${source.extension} owned Feature block (D18)`);
        }
        catalog.features.push(ownedFeatureRow(entry, source.extension));
      }
    }
  }
  return catalog;
}

const major = (version) => version.split('.')[0];

// The dependsOn reference for a catalog Feature: aibox Features at
// <registry>/<id>:<major> with no options, upstream Features at their digest.
export function dependencyReference(catalog, id) {
  const feature = featureById(catalog, id);
  if (feature.owner === 'upstream') return [feature.upstream.ref, feature.upstream.options ?? {}];
  return [`${catalog.registry}/${id}:${major(feature.featureVersion)}`, {}];
}

function featureById(catalog, id) {
  const feature = catalog.features.find((f) => f.id === id);
  if (!feature) throw new Error(`catalog has no Feature ${id}`);
  return feature;
}

function featureName(id) {
  return id.split('/').at(-1);
}

export function renderMetadata(feature, catalog) {
  if (feature.metadata) return `${JSON.stringify(feature.metadata, null, 2)}\n`;
  const tools = feature.tools.map((t) => t.name);
  const metadata = {
    id: featureName(feature.id),
    version: feature.featureVersion,
    name: feature.role === 'bundle' ? `${feature.group} bundle` : tools.join(', '),
    description: feature.role === 'bundle'
      ? `Installs every ${feature.group} member Feature through dependsOn (aibox catalog ID ${feature.id}).`
      : `Installs ${tools.join(', ')} (aibox catalog ID ${feature.id}).`,
  };
  const docs = feature.tools.find((t) => t.docsUrl)?.docsUrl;
  if (docs) metadata.documentationURL = docs;
  metadata.options = Object.fromEntries(Object.entries(feature.options).map(([key, option]) => {
    const rendered = {type: option.type};
    if (option.enum) rendered.enum = option.enum;
    rendered.default = option.default;
    rendered.description = option.description
      ?? (key === 'version' ? `Version of ${tools.join(', ')} to install.` : key);
    return [key, rendered];
  }));
  if (feature.dependsOn.length > 0) {
    metadata.dependsOn = Object.fromEntries(feature.dependsOn.map((id) => dependencyReference(catalog, id)));
  }
  const after = [...feature.requires, ...(feature.optionalAfter ?? [])];
  if (after.length > 0) {
    metadata.installsAfter = after.map((id) => `${catalog.registry}/${id}`);
  }
  if (feature.containerEnv) metadata.containerEnv = {...feature.containerEnv};
  return `${JSON.stringify(metadata, null, 2)}\n`;
}

const shellWord = /^[A-Za-z0-9._:/|= +-]*$/;
function shellAssign(name, value) {
  if (!shellWord.test(value)) throw new Error(`unsafe catalog value for ${name}: ${value}`);
  return `${name}='${value}'\n`;
}

export function renderCatalogShell(feature, catalog) {
  const targets = feature.targets.map((id) => {
    const t = catalog.targets.find((target) => target.id === id);
    if (!t) throw new Error(`${feature.id}: unknown target ${id}`);
    return [t.distro, t.versionId, t.release, t.architecture, t.id].join(':');
  });
  const version = feature.options.version;
  const coupling = feature.versionCoupling;
  let table = '';
  if (coupling?.rule === 'table') {
    table = Object.entries(coupling.table ?? {})
      .map(([own, allowed]) => `${own}=${[allowed].flat().join('|')}`).join(' ');
  }
  return [
    `# ${generatedHeader}\n`,
    shellAssign('AIBOX_FEATURE_ID', feature.id),
    shellAssign('AIBOX_FEATURE_TARGETS', targets.join(' ')),
    shellAssign('AIBOX_FEATURE_VERSIONS', version ? version.enum.join(' ') : ''),
    shellAssign('AIBOX_FEATURE_DEFAULT_VERSION', version ? version.default : ''),
    shellAssign('AIBOX_FEATURE_REQUIRES', feature.requires.join(' ')),
    shellAssign('AIBOX_FEATURE_COUPLING_FEATURE', coupling?.feature ?? ''),
    shellAssign('AIBOX_FEATURE_COUPLING_RULE', coupling?.rule ?? ''),
    shellAssign('AIBOX_FEATURE_COUPLING_TABLE', table),
  ].join('');
}

// A bundle installs nothing itself: the Dev Container CLI installs its
// members through dependsOn. Its install.sh only applies the guards.
export function renderBundleInstall(feature) {
  return [
    '#!/bin/sh',
    `# ${generatedHeader}`,
    `# ${feature.id}: bundle of the ${feature.group} group. It installs nothing itself;`,
    '# the Dev Container CLI installs every member through dependsOn.',
    'set -eu',
    'feature_dir=$(cd "${0%/*}" && pwd)',
    '. "$feature_dir/lib/catalog.sh"',
    '. "$feature_dir/lib/aibox-feature.sh"',
    'af_init',
    'af_finish',
    '',
  ].join('\n');
}

// Generated files for one Feature, keyed by path relative to its directory.
// Bundles are generated completely, including install.sh.
export function renderFeatureFiles(feature, catalog) {
  const files = {
    'devcontainer-feature.json': renderMetadata(feature, catalog),
    'lib/aibox-feature.sh': readFileSync(libraryPath, 'utf8'),
    'lib/catalog.sh': renderCatalogShell(feature, catalog),
  };
  if (feature.role === 'bundle') files['install.sh'] = renderBundleInstall(feature);
  return files;
}

const bundleIds = (catalog) => catalog.features.filter((f) => f.role === 'bundle').map((f) => f.id);

// Feature source directories: every directory holding an install.sh.
export function featureDirectories(featuresDir = defaultFeaturesDir) {
  const found = [];
  const walk = (dir) => {
    if (existsSync(join(dir, 'install.sh'))) found.push(relative(featuresDir, dir).split(sep).join('/'));
    for (const name of readdirSync(dir).sort()) {
      const path = join(dir, name);
      if (statSync(path).isDirectory()) walk(path);
    }
  };
  if (existsSync(featuresDir)) walk(featuresDir);
  return found;
}

// Returns a list of problems; empty when sources match the catalog.
export function checkSources(catalog, {featuresDir = defaultFeaturesDir, complete = false} = {}) {
  const problems = [];
  const owned = new Map(catalog.features.filter((f) => f.owner === 'aibox').map((f) => [f.id, f]));
  const present = featureDirectories(featuresDir);
  for (const id of bundleIds(catalog)) {
    if (!present.includes(id)) problems.push(`features/src/${id}/install.sh is missing; run generate`);
  }
  for (const id of present) {
    const feature = owned.get(id);
    if (!feature) {
      problems.push(`features/src/${id} is not an aibox-owned catalog Feature`);
      continue;
    }
    if (present.some((other) => other !== id && other.startsWith(`${id}/`))) {
      problems.push(`features/src/${id} contains another Feature and would package it`);
    }
    for (const [path, expected] of Object.entries(renderFeatureFiles(feature, catalog))) {
      const file = join(featuresDir, id, path);
      if (!existsSync(file)) problems.push(`features/src/${id}/${path} is missing; run generate`);
      else if (readFileSync(file, 'utf8') !== expected) problems.push(`features/src/${id}/${path} differs from the catalog; run generate`);
      else if (path === 'install.sh' && !(statSync(file).mode & 0o111)) problems.push(`features/src/${id}/install.sh is not executable; run generate`);
    }
  }
  if (!existsSync(toolCatalogPage) || readFileSync(toolCatalogPage, 'utf8') !== renderToolCatalogPage(catalog)) {
    problems.push('docs-site/content/docs/tool-catalog.md differs from the catalog; run docs');
  }
  if (complete) {
    for (const id of owned.keys()) {
      if (!present.includes(id)) problems.push(`aibox-owned Feature ${id} has no sources under features/src/${id}`);
    }
  }
  return problems;
}

export function generateSources(catalog, {featuresDir = defaultFeaturesDir} = {}) {
  const owned = new Map(catalog.features.filter((f) => f.owner === 'aibox').map((f) => [f.id, f]));
  const written = [];
  for (const id of new Set([...featureDirectories(featuresDir), ...bundleIds(catalog)])) {
    const feature = owned.get(id);
    if (!feature) throw new Error(`features/src/${id} is not an aibox-owned catalog Feature`);
    for (const [path, content] of Object.entries(renderFeatureFiles(feature, catalog))) {
      const file = join(featuresDir, id, path);
      const executable = path === 'install.sh';
      if (existsSync(file) && readFileSync(file, 'utf8') === content
        && (!executable || statSync(file).mode & 0o111)) continue;
      mkdirSync(dirname(file), {recursive: true});
      writeFileSync(file, content, executable ? {mode: 0o755} : undefined);
      if (executable) chmodSync(file, 0o755);
      written.push(`features/src/${id}/${path}`);
    }
  }
  return written;
}

// The user reference page for the tool catalog, generated from the catalog
// so it cannot drift (docs-site/content/docs/tool-catalog.md).
const md = (text) => String(text).replaceAll('|', '\\|');
const code = (text) => `\`${text}\``;

function featureReference(catalog, feature) {
  return feature.owner === 'upstream'
    ? feature.upstream.ref
    : `${catalog.registry}/${feature.id}:${major(feature.featureVersion)}`;
}

function versionsCell(feature) {
  const option = feature.options.version;
  if (option) {
    return option.enum.map((v) => (v === option.default ? `**${v}**` : v)).join(', ');
  }
  if (feature.owner === 'upstream') {
    return Object.entries(feature.upstream.options ?? {}).map(([k, v]) => `${k}=${v}`).join(', ') || '—';
  }
  const fixed = feature.tools.map((t) => t.version && `${t.name} ${t.version}`).filter(Boolean);
  const packages = feature.tools.flatMap((t) => t.checks.filter((c) => c.kind === 'package')
    .map((c) => `${c.package} ${c.version}`));
  if (fixed.length === 0 && packages.length > 0) return `${packages.join(', ')} (Debian base snapshot)`;
  if (fixed.length > 0) return fixed.join(', ');
  const from = feature.tools.find((t) => t.versionFrom)?.versionFrom;
  return from ? `follows ${code(from)}` : '—';
}

function needsCell(feature) {
  const parts = [];
  if (feature.requires.length > 0) parts.push(`select ${feature.requires.map(code).join(', ')}`);
  if (feature.dependsOn.length > 0 && feature.role !== 'bundle') parts.push(`adds ${feature.dependsOn.map(code).join(', ')}`);
  return parts.join('; ') || '—';
}

export function renderToolCatalogPage(fullCatalog) {
  // The page documents tool-catalog@v1 only; owned Features of harness-state@v2
  // have their own pages (docs/harnesses).
  const catalog = {...fullCatalog, features: fullCatalog.features.filter((f) => !f.extension)};
  const byId = new Map(catalog.features.map((f) => [f.id, f]));
  const owned = catalog.features.filter((f) => f.owner === 'aibox');
  const allTargets = catalog.targets.map((t) => t.id).join(' ');
  const odd = catalog.features.filter((f) => [...f.targets].sort().join(' ') !== [...catalog.targets.map((t) => t.id)].sort().join(' '));
  if (odd.length > 0) throw new Error(`tool catalog page assumes uniform targets (${allTargets}); differs: ${odd.map((f) => f.id).join(', ')}`);
  const lines = [];
  const push = (...l) => lines.push(...l);
  push('---',
    'title: Tool catalog',
    'description: "Select, version and remove the optional tools of an aibox v1 workspace."',
    'weight: 30',
    '---',
    '',
    `<!-- ${generatedHeader} Run scripts/v1-05-features.sh docs. -->`,
    '',
    '# Tool catalog',
    '',
    'Optional tools are standard Dev Container Features. A project selects a',
    'tool by adding its Feature to the `features` object of',
    '`.devcontainer/devcontainer.json` and rebuilding the container; aibox does',
    'not install tools itself, and `customizations.aibox` never installs tools.',
    '',
    '> **Preview status:** the aibox Features are not published to',
    `> ${code(catalog.registry)} yet, and they are not submitted to the public`,
    '> Feature index. The references below are the planned ones. Acceptance',
    '> tests publish the Features to a local registry with',
    '> `scripts/v1-05-features.sh publish --registry <host>/<prefix>` from a',
    '> source checkout.',
    '',
    `The catalog has ${catalog.features.length} Features: ${owned.length} owned by aibox and`,
    `${catalog.features.length - owned.length} upstream Features that aibox references by digest.`,
    '',
    '## Select a tool',
    '',
    'Add the Feature reference with its options, then rebuild:',
    '',
    '```jsonc',
    '{',
    '  "features": {',
    `    "${catalog.registry}/node/node:1": {"version": "${byId.get('node/node').options.version.default}"},`,
    `    "${catalog.registry}/node/pnpm:1": {}`,
    '  }',
    '}',
    '```',
    '',
    '- **Versions.** A Feature with a `version` option accepts only the listed',
    '  values; the default is shown in bold. Anything else, including `latest`,',
    '  a range or a URL, fails the build. Omit the option to get the default.',
    '- **Dependencies.** Features listed under "adds" are installed',
    '  automatically. Features listed under "select" are runtimes you choose',
    '  yourself, at any offered version; the build fails if one is missing.',
    '- **Disable a tool** by removing its Feature and rebuilding. There is no',
    '  `enabled` option.',
    '- **Bundles.** A `.../all` Feature installs every member of its group at',
    '  default options. Selecting a bundle together with one of its members at',
    '  another version fails, because one tool cannot have two versions.',
    '- **Debian packages** come from the base image\'s configured repositories;',
    '  the base\'s Debian snapshot, not the Feature, fixes their version.',
    '- **Upstream Features** are referenced by digest with the listed options.',
    '',
    '## Supported targets',
    '',
    'Every Feature supports these targets; any other base fails before it',
    'changes the image:',
    '',
    '| Target | Distribution | Architecture |',
    '|---|---|---|',
    ...catalog.targets.map((t) => `| ${code(t.id)} | ${t.distro[0].toUpperCase()}${t.distro.slice(1)} ${t.versionId} (${t.release}) | ${t.architecture} |`),
    '',
    '## Build errors',
    '',
    'A failing Feature writes one line',
    '`aibox-feature error <CODE> feature=<catalog-id> <detail>` and stops the',
    'build.',
    '',
    '| Code | Meaning |',
    '|---|---|',
    ...catalog.errors.map((e) => `| ${code(e.code)} | ${md(e.when)} |`),
    '',
    '## Features',
    '',
    'Atomic groups install all of their tools as one Feature; semantic groups',
    'have one Feature per tool and an `all` bundle.',
    '');
  for (const group of catalog.groups) {
    push(`### ${group.id}`, '', `Shape: ${group.shape}.`, '',
      '| Feature | Reference | Tools | Versions | Needs | License |', '|---|---|---|---|---|---|');
    for (const id of group.features) {
      const f = byId.get(id);
      const tools = f.role === 'bundle'
        ? `all members`
        : f.tools.map((t) => (t.commands.length > 0 ? `${t.name} (${t.commands.map(code).join(', ')})` : t.name)).join('; ');
      const licenses = [...new Set(f.tools.map((t) => t.license))].join('; ') || '—';
      push(`| ${code(f.id)} | ${code(featureReference(catalog, f))} | ${md(tools)} | ${md(versionsCell(f))} | ${needsCell(f)} | ${md(licenses)} |`);
    }
    push('');
  }
  push('## Removed v0 tools', '',
    'These v0 addon tools have no v1 Feature:', '',
    '| v0 tool | Reason | Decision |', '|---|---|---|',
    ...catalog.removed.map((r) => `| ${code(r.row)} | ${md(r.reason)} | ${r.decision} |`),
    '',
    '## Compatibility notes', '',
    'What a project migrated from v0 may notice:', '',
    '| Note | Affected v0 tools | Detail |', '|---|---|---|',
    ...catalog.compatibilityNotes.map((n) => `| ${n.id} | ${n.rows.map(code).join(', ')} | ${md(n.note)} |`),
    '');
  return lines.join('\n');
}

export function parseRegistry(value) {
  const match = /^([A-Za-z0-9.-]+(?::[0-9]+)?)\/([a-z0-9]+(?:[._-][a-z0-9]+)*(?:\/[a-z0-9]+(?:[._-][a-z0-9]+)*)*)$/.exec(value ?? '');
  if (!match) throw new Error(`--registry must be <host>/<prefix>, for example localhost:5000/aibox-features; got ${JSON.stringify(value ?? '')}`);
  return {host: match[1], prefix: match[2]};
}

// Rewrites aibox references in published metadata to the target registry;
// upstream references are left unchanged.
export function rewriteMetadata(metadata, catalog, registry) {
  const from = `${catalog.registry}/`;
  const to = `${registry}/`;
  const rewrite = (ref) => (ref.startsWith(from) ? to + ref.slice(from.length) : ref);
  const result = {...metadata};
  if (metadata.dependsOn) {
    result.dependsOn = Object.fromEntries(Object.entries(metadata.dependsOn).map(([ref, opts]) => [rewrite(ref), opts]));
  }
  if (metadata.installsAfter) result.installsAfter = metadata.installsAfter.map(rewrite);
  return result;
}

// Features that ship executables built from this repository: the executables of each and the
// other package files that its SHA256SUMS covers (paths relative to the Feature directory).
export const shippedFeatures = new Map([
  ['workspace/runtime', {binaries: ['aibox-harness'], covered: []}],
  ['audio/diagnostics', {binaries: ['aibox-audio'], covered: []}],
  ['workspace/terminal', {binaries: ['aibox', 'aibox-tmux', 'aibox-agent-signal', 'aibox-status'],
    covered: ['harness', 'profile.d', 'tmux/powerkit-plugins', 'pins.json']}],
  ['workspace/theme', {binaries: ['aibox-theme'], covered: ['profile.d', 'init', 'pins.json']}],
  ['workspace/sidebar', {binaries: ['aibox-sidebar'], covered: ['snippet', 'pins.json']}],
  ['workspace/preview', {binaries: ['aibox-preview', 'aibox-tex', 'aibox-copy', 'aibox-pdf-server'], covered: ['share', 'pins.json']}],
  ['workspace/review', {binaries: ['aibox-review'], covered: ['profile.d', 'pins.json']}],
]);
const runtimeArchitectures = ['amd64', 'arm64'];

function filesUnder(root, path) {
  const full = join(root, path);
  if (!existsSync(full)) throw new Error(`${full} is missing`);
  if (!statSync(full).isDirectory()) return [path];
  return readdirSync(full).sort().flatMap((name) => filesUnder(root, `${path}/${name}`));
}

// workspace/runtime, audio/diagnostics and workspace/terminal ship the binaries that the publish step built from the
// commit under publication, and a SHA256SUMS file over them (and, for workspace/terminal, over the
// other package files) that install.sh verifies (harness-state@v2 ownedFeatures[workspace/runtime]
// .tool.shipping, audio-bridge@v1 ownedFeature.tool.shipping, terminal-workspace@v3 delivery.feature.shipping, workspace-theme@v1 aibox-theme, harness-sidebar@v2 delivery.feature.shipping).
function addRuntimeBinaries(target, runtimeBinDir, featureId) {
  if (!runtimeBinDir) throw new Error(`${featureId} needs --runtime-bin-dir with the binaries built from this commit`);
  const {binaries, covered} = shippedFeatures.get(featureId);
  mkdirSync(join(target, 'bin'), {recursive: true});
  const lines = [];
  for (const binary of binaries) {
    for (const architecture of runtimeArchitectures) {
      const name = `${binary}-linux-${architecture}`;
      const source = join(runtimeBinDir, name);
      if (!existsSync(source)) throw new Error(`${source} is missing`);
      const content = readFileSync(source);
      writeFileSync(join(target, 'bin', name), content, {mode: 0o755});
      chmodSync(join(target, 'bin', name), 0o755);
      lines.push(`${createHash('sha256').update(content).digest('hex')}  bin/${name}\n`);
    }
  }
  for (const path of covered.flatMap((entry) => filesUnder(target, entry))) {
    lines.push(`${createHash('sha256').update(readFileSync(join(target, path))).digest('hex')}  ${path}\n`);
  }
  writeFileSync(join(target, 'SHA256SUMS'), lines.join(''));
}

// Copies the selected Features into one directory per publish namespace and
// returns [{namespace, dir, features}] for `devcontainer features publish`.
export function stageFeatures(catalog, {registry, out, only = [], featuresDir = defaultFeaturesDir, runtimeBinDir}) {
  const {host, prefix} = parseRegistry(registry);
  const problems = checkSources(catalog, {featuresDir, complete: only.length === 0});
  const owned = catalog.features.filter((f) => f.owner === 'aibox').map((f) => f.id);
  for (const id of only) {
    if (!owned.includes(id)) problems.push(`--feature ${id} is not an aibox-owned catalog Feature`);
    else if (!existsSync(join(featuresDir, id, 'install.sh'))) problems.push(`--feature ${id} has no sources under features/src/${id}`);
  }
  if (problems.length > 0) throw new Error(problems.join('\n'));
  const selected = only.length > 0 ? [...new Set(only)] : owned;
  const namespaces = new Map();
  for (const id of selected) {
    const parent = id.split('/').slice(0, -1).join('/');
    const namespace = parent ? `${prefix}/${parent}` : prefix;
    if (!namespaces.has(namespace)) {
      namespaces.set(namespace, {namespace, dir: join(out, `namespace-${namespaces.size + 1}`), features: []});
    }
    const entry = namespaces.get(namespace);
    const target = join(entry.dir, featureName(id));
    cpSync(join(featuresDir, id), target, {recursive: true});
    if (shippedFeatures.has(id)) addRuntimeBinaries(target, runtimeBinDir, id);
    const metadataFile = join(target, 'devcontainer-feature.json');
    const metadata = JSON.parse(readFileSync(metadataFile, 'utf8'));
    writeFileSync(metadataFile, `${JSON.stringify(rewriteMetadata(metadata, catalog, `${host}/${prefix}`), null, 2)}\n`);
    entry.features.push(id);
  }
  return {host, prefix, namespaces: [...namespaces.values()]};
}

function parseArgs(argv) {
  const args = {command: argv[0], only: [], complete: false};
  for (let i = 1; i < argv.length; i += 1) {
    const flag = argv[i];
    const value = () => {
      if (i + 1 >= argv.length) throw new Error(`${flag} needs a value`);
      i += 1;
      return argv[i];
    };
    if (flag === '--registry') args.registry = value();
    else if (flag === '--out') args.out = value();
    else if (flag === '--feature') args.only.push(value());
    else if (flag === '--features-dir') args.featuresDir = resolve(value());
    else if (flag === '--runtime-bin-dir') args.runtimeBinDir = resolve(value());
    else if (flag === '--complete') args.complete = true;
    else throw new Error(`unknown argument ${flag}`);
  }
  return args;
}

function main(argv) {
  const args = parseArgs(argv);
  const catalog = loadCatalog();
  const featuresDir = args.featuresDir ?? defaultFeaturesDir;
  switch (args.command) {
    case 'generate': {
      const written = generateSources(catalog, {featuresDir});
      for (const file of written) console.log(`wrote ${file}`);
      return 0;
    }
    case 'docs': {
      writeFileSync(toolCatalogPage, renderToolCatalogPage(catalog));
      console.log('wrote docs-site/content/docs/tool-catalog.md');
      return 0;
    }
    case 'check': {
      const problems = checkSources(catalog, {featuresDir, complete: args.complete});
      for (const problem of problems) console.error(problem);
      if (problems.length === 0) console.log(`Feature sources match the catalog (${featureDirectories(featuresDir).length} Features).`);
      return problems.length === 0 ? 0 : 1;
    }
    case 'stage': {
      if (!args.out) throw new Error('stage needs --out <dir>');
      const staged = stageFeatures(catalog, {registry: args.registry, out: resolve(args.out), only: args.only, featuresDir, runtimeBinDir: args.runtimeBinDir});
      for (const {namespace, dir} of staged.namespaces) console.log(`${staged.host}\t${namespace}\t${dir}`);
      return 0;
    }
    default:
      throw new Error('usage: v1-05-features.mjs generate | docs | check [--complete] | stage --registry <host>/<prefix> --out <dir> [--feature <id>]... [--runtime-bin-dir <dir>]');
  }
}

if (process.argv[1] && resolve(process.argv[1]) === fileURLToPath(import.meta.url)) {
  try {
    process.exitCode = main(process.argv.slice(2));
  } catch (error) {
    console.error(`v1-05-features: ${error.message}`);
    process.exitCode = 1;
  }
}
