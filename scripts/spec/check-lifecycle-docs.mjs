// Offline check of the lifecycle documentation of environment-lifecycle@v1
// (LC-282, LC-300, LC-301, J-LC-26). Usage: check-lifecycle-docs.mjs [<built-site-dir>]
//
// * every page of interfaces.json docs.pages exists, with exactly the level-2
//   headings of docs.sections in order (Hugo anchor = the identifier);
// * every phrase of docs.mustMention is on its page;
// * every `aibox ...` command in a code fence or in code font is one of docs.examples;
// * the statements that the phase brief and LC-141 add (purge only with
//   --purge-home and the typed confirmation, host hooks refused with the follow-up V1-09,
//   Compose purge refused with the follow-up V1-20, ID-bound approval) are present;
// * where a built site is given, each level-2 anchor exists in the built page.
import {readFileSync, existsSync} from 'node:fs';
import path from 'node:path';
import * as at from './paths.mjs';

const spec = JSON.parse(readFileSync(path.join(at.environmentLifecycle, 'interfaces.json'), 'utf8'));
const docs = spec.docs;
const site = process.argv[2];
const problems = [];
const anchor = heading => heading.toLowerCase().replace(/[^a-z0-9 -]/g, '').trim().replace(/ +/g, '-');
const pages = {};

for (const page of docs.pages) {
  const file = path.join(at.repo, page);
  const name = path.basename(page);
  if (!existsSync(file)) { problems.push(`missing page ${page}`); continue; }
  const text = readFileSync(file, 'utf8');
  pages[name] = text;
  const lines = text.split('\n');
  let fence = false;
  const headings = [];
  for (const line of lines) {
    if (/^```/.test(line)) { fence = !fence; continue; }
    if (!fence && /^## /.test(line)) headings.push(anchor(line.slice(3)));
  }
  const want = docs.sections[name];
  if (want && JSON.stringify(headings) !== JSON.stringify(want)) problems.push(`${name}: level-2 anchors are ${headings}, want ${want}`);
  for (const phrase of docs.mustMention[name] || []) if (!text.includes(phrase)) problems.push(`${name}: missing phrase ${JSON.stringify(phrase)}`);
  // Commands: fenced lines and code spans that start with `aibox `.
  const commands = [];
  fence = false;
  for (const line of lines) {
    if (/^```/.test(line)) { fence = !fence; continue; }
    if (fence) { if (/^aibox /.test(line)) commands.push(line); continue; }
    for (const match of line.matchAll(/`(aibox [^`]*)`/g)) commands.push(match[1]);
  }
  for (const command of commands) if (!docs.examples.includes(command)) problems.push(`${name}: command is not one of docs.examples: ${command}`);
  if (site) {
    const built = path.join(site, 'docs', 'lifecycle', name === '_index.md' ? '' : name.replace(/\.md$/, ''), 'index.html');
    const html = existsSync(built) ? readFileSync(built, 'utf8') : '';
    if (!html) problems.push(`${name}: not in the built site (${built})`);
    for (const id of want || []) if (!new RegExp(`<h2 id="?${id}"?[ >]`).test(html)) problems.push(`${name}: built page has no level-2 heading with the anchor ${id}`);
  }
}

const all = Object.values(pages).join('\n').replace(/\s+/g, ' ');
const statements = [
  ['retention.md', 'only with `--purge-home`'],
  ['retention.md', 'typed confirmation'],
  ['approval.md', 'follow-up in V1-09'],
  ['compose.md', 'follow-up in V1-20'],
  ['compose.md', 'purge_not_supported'],
  ['approval.md', 'bound to the ID and the digest'],
  ['retention.md', 'does not revoke any token'],
  ['retention.md', 'sensitive data'],
  ['commands.md', 'does not cover'],
  ['index', 'native tools stay the diagnosis path'],
];
for (const [page, statement] of statements) {
  const text = (page === 'index' ? all : (pages[page] || '').replace(/\s+/g, ' '));
  if (!text.includes(statement)) problems.push(`missing statement in ${page}: ${statement}`);
}
for (const problem of problems) console.error(problem);
console.log(`lifecycle documentation: ${docs.pages.length} pages, ${docs.examples.length} examples, failed ${problems.length}`);
process.exit(problems.length ? 1 : 0);
