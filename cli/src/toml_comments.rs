//! Keep the user's comments when aibox rewrites `aibox.toml`.
//!
//! aibox re-renders the file from the parsed config (or edits it with
//! `toml_edit`, which drops the comments of removed or replaced items). Every
//! such write passes the old and the new text through [`keep_user_comments`]:
//!
//! 1. Both texts are scanned into *items* (table headers, keys, list entries,
//!    closing brackets) and *comments*.
//! 2. Comments that aibox writes itself are recognised by comparing them with
//!    freshly rendered configs; all others belong to the user.
//! 3. Each user comment is put back next to the item it belonged to, following
//!    settings that moved to a new place.

use std::collections::{BTreeMap, BTreeSet};

use crate::config::{AddonToolsSection, AiboxConfig};

// ---------------------------------------------------------------------------
// Scanning
// ---------------------------------------------------------------------------

#[derive(Debug, Clone, Copy, PartialEq)]
enum Kind {
    Header,
    Key,
    /// A key whose list value continues on further lines.
    Open,
    Entry,
    Close,
}

#[derive(Debug, Clone)]
struct Item {
    /// Dotted path with legacy spellings mapped to the current ones.
    path: String,
    /// The path as written.
    raw: String,
    kind: Kind,
    line: usize,
    end_line: usize,
}

#[derive(Debug, Clone)]
struct Comment {
    line: usize,
    /// Byte offset of `#` in its line.
    column: usize,
    /// The comment starting at `#`.
    text: String,
    own_line: bool,
}

#[derive(Debug, Default)]
struct Scan {
    lines: Vec<String>,
    items: Vec<Item>,
    comments: Vec<Comment>,
}

impl Scan {
    fn new(source: &str) -> Self {
        let mut scanner = Scanner {
            chars: source.chars().collect(),
            pos: 0,
            line: 0,
            line_start: 0,
            out: Scan {
                lines: source.lines().map(str::to_string).collect(),
                ..Scan::default()
            },
        };
        scanner.run();
        scanner.out
    }

    fn previous_item(&self, line: usize) -> Option<usize> {
        self.items.iter().rposition(|item| item.line < line)
    }

    fn next_item(&self, line: usize) -> Option<usize> {
        self.items.iter().position(|item| item.line > line)
    }

    fn item_on(&self, line: usize) -> Option<usize> {
        self.items
            .iter()
            .rposition(|item| item.line <= line && line <= item.end_line)
    }

    fn find(&self, path: &str) -> Option<usize> {
        self.items.iter().position(|item| item.path == path)
    }

    fn is_blank(&self, line: usize) -> bool {
        self.lines.get(line).is_some_and(|l| l.trim().is_empty())
    }
}

struct Scanner {
    chars: Vec<char>,
    pos: usize,
    line: usize,
    line_start: usize,
    out: Scan,
}

impl Scanner {
    fn peek(&self) -> Option<char> {
        self.chars.get(self.pos).copied()
    }

    fn bump(&mut self) -> Option<char> {
        let c = self.peek()?;
        self.pos += 1;
        if c == '\n' {
            self.line += 1;
            self.line_start = self.pos;
        }
        Some(c)
    }

    fn comment(&mut self) {
        let before: String = self.chars[self.line_start..self.pos].iter().collect();
        let mut text = String::new();
        while self.peek().is_some_and(|c| c != '\n') {
            text.extend(self.bump());
        }
        self.out.comments.push(Comment {
            line: self.line,
            column: before.len(),
            text: text.trim_end().to_string(),
            own_line: before.trim().is_empty(),
        });
    }

    /// Skip blanks, newlines and comments.
    fn trivia(&mut self) {
        while let Some(c) = self.peek() {
            match c {
                '#' => self.comment(),
                c if c.is_whitespace() => {
                    self.bump();
                }
                _ => break,
            }
        }
    }

    fn string(&mut self) -> String {
        let Some(quote) = self.bump() else {
            return String::new();
        };
        let triple =
            self.peek() == Some(quote) && self.chars.get(self.pos + 1).copied() == Some(quote);
        if triple {
            self.bump();
            self.bump();
        }
        let mut value = String::new();
        let mut run = 0;
        while let Some(c) = self.bump() {
            if c == quote {
                if !triple {
                    break;
                }
                run += 1;
                if run == 3 {
                    // Up to two more quotes belong to the string.
                    while self.peek() == Some(quote) {
                        self.bump();
                    }
                    break;
                }
                continue;
            }
            run = 0;
            value.push(c);
            if c == '\\' && quote == '"' {
                value.extend(self.bump());
            }
        }
        value
    }

    /// Read a (dotted, possibly quoted) key up to `=` or `]`.
    fn key(&mut self) -> String {
        let mut key = String::new();
        while let Some(c) = self.peek() {
            match c {
                '=' | ']' | '\n' | '#' => break,
                '"' | '\'' => key.push_str(&self.string()),
                c => {
                    self.bump();
                    if !c.is_whitespace() {
                        key.push(c);
                    }
                }
            }
        }
        key
    }

    /// Skip one value and return its source text.
    fn value(&mut self) -> String {
        let start = self.pos;
        let mut end = self.pos;
        let mut depth = 0usize;
        while let Some(c) = self.peek() {
            match c {
                '"' | '\'' => {
                    self.string();
                }
                '[' | '{' => {
                    depth += 1;
                    self.bump();
                }
                ']' | '}' if depth > 0 => {
                    depth -= 1;
                    self.bump();
                }
                '#' if depth > 0 => self.comment(),
                ',' | ']' | '}' | '#' | '\n' if depth == 0 => break,
                _ => {
                    self.bump();
                }
            }
            if !c.is_whitespace() && c != '#' {
                end = self.pos;
            }
        }
        self.chars[start..end].iter().collect()
    }

    fn push(&mut self, path: &str, kind: Kind, line: usize) {
        self.out.items.push(Item {
            path: canonical(path),
            raw: path.to_string(),
            kind,
            line,
            end_line: line,
        });
    }

    fn run(&mut self) {
        let mut table = String::new();
        let mut repeats: BTreeMap<String, usize> = BTreeMap::new();
        loop {
            self.trivia();
            let Some(c) = self.peek() else { break };
            let line = self.line;
            if c == '[' {
                self.bump();
                let array = self.peek() == Some('[');
                if array {
                    self.bump();
                }
                table = self.key();
                if array {
                    let n = repeats.entry(table.clone()).or_default();
                    table = format!("{table}#{n}");
                    *n += 1;
                }
                while self.peek() == Some(']') {
                    self.bump();
                }
                self.push(&table, Kind::Header, line);
                continue;
            }
            let key = self.key();
            if self.peek() != Some('=') {
                self.bump();
                continue;
            }
            self.bump();
            while matches!(self.peek(), Some(' ' | '\t')) {
                self.bump();
            }
            let path = if table.is_empty() {
                key
            } else {
                format!("{table}.{key}")
            };
            if self.peek() == Some('[') {
                self.list(&path, line);
            } else {
                self.push(&path, Kind::Key, line);
                let index = self.out.items.len() - 1;
                self.value();
                self.out.items[index].end_line = self.line;
            }
        }
    }

    fn list(&mut self, path: &str, line: usize) {
        let first = self.out.items.len();
        self.push(path, Kind::Key, line);
        self.bump();
        let mut seen: BTreeMap<String, usize> = BTreeMap::new();
        let mut entries = Vec::new();
        loop {
            self.trivia();
            match self.peek() {
                None => break,
                Some(']') => break,
                Some(',') => {
                    self.bump();
                }
                Some(_) => {
                    let entry_line = self.line;
                    let start = self.pos;
                    let id = entry_id(&self.value());
                    if self.pos == start {
                        self.bump();
                        continue;
                    }
                    let n = seen.entry(id.clone()).or_default();
                    entries.push((format!("{path}[{id}#{n}]"), entry_line));
                    *n += 1;
                }
            }
        }
        let close_line = self.line;
        self.bump();
        if close_line == line {
            return;
        }
        self.out.items[first].kind = Kind::Open;
        for (path, entry_line) in entries {
            if entry_line != line {
                self.push(&path, Kind::Entry, entry_line);
            }
        }
        self.push(&format!("{path}]"), Kind::Close, close_line);
    }
}

/// What identifies a list entry across rewrites.
fn entry_id(value: &str) -> String {
    let unquote = |v: &str| v.trim().trim_matches(['"', '\'']).to_string();
    if let Some(body) = value.strip_prefix('{') {
        for key in ["harness", "name", "source"] {
            for field in body.trim_end_matches('}').split(',') {
                if let Some((name, v)) = field.split_once('=')
                    && name.trim() == key
                {
                    return unquote(v);
                }
            }
        }
    }
    unquote(value)
}

/// Map legacy locations of settings to their present place.
fn canonical(path: &str) -> String {
    const RENAMES: &[(&str, &str)] = &[
        ("aibox.version", "container.image.release_version"),
        ("aibox.base", "container.image.base"),
        ("container.image.version", "container.image.release_version"),
        ("image.version", "container.image.release_version"),
        ("image", "container.image"),
        ("metadata.name", "aibox.project_name"),
        ("metadata", "aibox"),
        ("appearance", "customization"),
        ("agents", "ai.agents"),
        ("mcp", "ai.mcp"),
        ("skills.include", "skills.enabled"),
        (
            "context.schema_version",
            "processkit.context.schema_version",
        ),
        ("ai.providers", "ai.harnesses"),
        (
            "customization.tmux.status.model_providers",
            "customization.tmux.status.model-providers",
        ),
    ];
    if let Some(rest) = path.strip_prefix("ai.harness.") {
        let name = rest.split('.').next().unwrap_or(rest);
        return format!("ai.harnesses[{name}#0]");
    }
    // In the order of the list: a renamed table can hold a renamed one.
    let mut path = path.to_string();
    for (old, new) in RENAMES {
        if let Some(rest) = path.strip_prefix(old)
            && (rest.is_empty() || rest.starts_with(['.', '[', ']', '#']))
        {
            path = format!("{new}{rest}");
        }
    }
    expand_addon_group(&path).unwrap_or(path)
}

/// `addons.go.supply-chain…` is rewritten as the addon the group stands for.
fn expand_addon_group(path: &str) -> Option<String> {
    let rest = path.strip_prefix("addons.")?;
    let (parent, rest) = rest.split_once('.')?;
    let (group, tail) = rest.split_at(rest.find(['.', '[', ']', '#']).unwrap_or(rest.len()));
    let target = crate::addon_loader::get_addon(parent)?.groups.get(group)?;
    Some(format!("addons.{target}{tail}"))
}

// ---------------------------------------------------------------------------
// Which comments are aibox's own?
// ---------------------------------------------------------------------------

fn normalize(comment: &str) -> String {
    comment
        .trim_start()
        .strip_prefix('#')
        .unwrap_or(comment)
        .split_whitespace()
        .collect::<Vec<_>>()
        .join(" ")
}

/// Lines such as `#` or `# =====` that users write just as aibox does.
fn is_ambiguous(norm: &str) -> bool {
    norm.chars().all(|c| "=-+|# ".contains(c))
}

/// Phrases that only comments of earlier aibox versions contain.
const OUTDATED_WORDING: &[&str] = &[
    "Complete addon catalog",
    "aibox addon list",
    "aibox addon info",
    "aibox addon add",
    "`aibox sync`",
];

/// Comment lines that aibox 0.25 and later wrote and no longer writes. Only
/// these exact lines, and only in a file that aibox wrote.
const RETIRED_LINES: &[&str] = &[
    "# Controls mount paths (e.g. /root vs /home/<user>/.vim)",
    "(dracula, nord, moonlight, projectious) keep their selected concrete theme.",
    "- ayu-dark, ayu-mirage, ayu-light, night-owl, night-owl-light, moonlight",
    "- catppuccin-mocha, catppuccin-macchiato, catppuccin-frappe, catppuccin-latte",
    "- dracula, nord, gruvbox-dark, gruvbox-light",
    "- material, material-ocean, material-palenight, material-lighter",
    "- modelstatus_<provider>: per-provider AI status segment; enabled through [customization.tmux.status.model-providers]",
    "- projectious (aibox extension)",
    "- rose-pine, rose-pine-moon, rose-pine-dawn",
    "- solarized-dark, solarized-light, github-dark, github-light",
    "- tokyo-night, tokyo-night-storm, tokyo-night-day",
    "Anthropic anthropic ANTHROPIC_API_KEY",
    "Auto-allow / deny MCP tools by glob pattern. processkit's own MCP tools are",
    "Default tmux layout. Options: dev | focus | cowork | cowork-swap | browse | ai",
    "Each configured provider becomes one PowerKit segment when enabled, for example OAI ✓ or ANT !!.",
    "Enable harnesses through their [ai.harness.<name>] table below.",
    "Fresh projects list the standard processkit operating skills explicitly.",
    "Global mode overlay. `auto` follows the host OS appearance when detectable.",
    "Global mode overlay. `auto` preserves the selected concrete theme.",
    "Google google GEMINI_API_KEY",
    "Mistral mistral MISTRAL_API_KEY",
    "Model providers (optional): declare which API keys are available.",
    "Multi-variant: ayu, catppuccin, dracula, everforest, github, gruvbox,",
    "OpenAI openai OPENAI_API_KEY",
    "Options include tmux-powerkit families: gruvbox, catppuccin, tokyo-night,",
    "Options: default | plain | minimal | nerd-font | pastel | bracketed | arrow",
    "Options: gruvbox-dark | catppuccin-mocha | catppuccin-latte | dracula | tokyo-night | nord | projectious",
    "Other rows use PowerKit plugin IDs.",
    "Paired families follow light/dark variants; genuinely dark-only themes",
    "Per-harness install controls. `enabled` participates in generated",
    "Practical symbol candidates from Nerd Fonts: Kubernetes/cloud/network/uptime",
    "Provider Config value Env var",
    "Solo (mode ignored): andromeeda, aurora-x, houston, laserwave,",
    "Solo families (see list above) ignore mode.",
    "Symbols: ✓ ok, ! degraded, !! outage, ? unknown.",
    "Theme families (31 total):",
    "Theme families (34 total):",
    "Tokens are never written to git config; Git asks `gh auth git-credential` at runtime.",
    "Use enabled[] for additions and disabled[] for explicit removals. Core",
    "[ai.mcp.gateway] — processkit MCP topology. Options for mode: auto | granular | stdio | daemon-proxy",
    "[ai.mcp.gateway] — processkit MCP topology. Options for mode: auto | granular | stdio | daemon-proxy | aggregate",
    "`harness_order` controls tmux layout semantics: 1st, 2nd, 3rd harness.",
    "agent/MCP config; `install` selects the in-container CLI recipe.",
    "already use icon defaults below; aibox runtime metrics stay text labels by",
    "claude, codex, gemini, aider, continue, cursor, copilot, opencode, hermes.",
    "default because no universally recognized LOG/OOM/PROC/MCP/MIG glyph exists.",
    "enabled: false avoids background status-page calls by default; set true to render configured providers.",
    "for user-added MCP servers. See:",
    "github-cache-ttl-seconds: local repo + GitHub issue/PR count cache TTL.",
    "kanagawa, material, min, night-owl, one-dark, rose-pine, slack,",
    "line1-left supports tmux-native entries: session, windows.",
    "monokai, moonlight, nord, plastic, poimandres, projectious, red,",
    "nord, and projectious. See docs for the full variant list.",
    "pre-approved separately via the skill-gate preauth spec — these patterns are",
    "rose-pine, material, solarized, github, ayu, night-owl, moonlight, plus dracula,",
    "skills are always installed; disabling one only triggers a doctor warning.",
    "solarized, tokyo-night, vitesse, vscode",
    "tmux status presentation. Options: powerline | plain | disabled",
    "tmux-powerkit popular themes and variants supported by aibox:",
    "user = \"root\" # User inside the container. Options: root, aibox, or any username",
    "{branch}, {harness}, {agent}, {task}, {message}, {elapsed}.",
];

#[derive(Default)]
struct Generated {
    /// Own-line comments: how often one rendered file contains them.
    lines: BTreeMap<String, usize>,
    /// The same, keyed by the item the comment stands in front of.
    placed: BTreeMap<(String, String), usize>,
    trailing: BTreeSet<String>,
    /// `code` of commented-out `code # documentation` lines.
    documented: BTreeSet<String>,
    addon_headers: Vec<String>,
    /// The old file was written by aibox, so outdated wording may occur.
    outdated_wording: bool,
}

impl Generated {
    fn add(&mut self, rendered: &str) {
        let scan = Scan::new(rendered);
        let mut lines: BTreeMap<String, usize> = BTreeMap::new();
        let mut placed: BTreeMap<(String, String), usize> = BTreeMap::new();
        for comment in &scan.comments {
            let norm = normalize(&comment.text);
            if !comment.own_line {
                self.trailing.insert(norm);
                continue;
            }
            if let Some((code, _)) = norm.split_once(" # ") {
                self.documented.insert(code.to_string());
            }
            let next = scan
                .next_item(comment.line)
                .map(|i| scan.items[i].path.clone())
                .unwrap_or_default();
            *placed.entry((norm.clone(), next)).or_default() += 1;
            *lines.entry(norm).or_default() += 1;
        }
        for (key, count) in lines {
            let slot = self.lines.entry(key).or_default();
            *slot = (*slot).max(count);
        }
        for (key, count) in placed {
            let slot = self.placed.entry(key).or_default();
            *slot = (*slot).max(count);
        }
    }

    /// Catalog lines whose wording changes with addon and skill versions.
    fn catalog_line(&self, norm: &str) -> bool {
        norm.starts_with("Addon catalog fingerprint:")
            || self.addon_headers.iter().any(|h| norm.starts_with(h))
            || self.outdated_wording && OUTDATED_WORDING.iter().any(|w| norm.contains(w))
            || self.outdated_wording && RETIRED_LINES.contains(&norm)
            || norm
                .split_once(" # ")
                .is_some_and(|(code, doc)| self.documented.contains(code) && doc.contains("; "))
    }

    fn trailing_is_generated(&self, norm: &str) -> bool {
        self.trailing.contains(norm)
            || norm == "custom skill override"
            || (norm.contains("; default o") && norm.contains("; options: {}"))
    }

    /// One flag per comment of `scan`: `true` for the user's comments.
    fn user_comments(&self, scan: &Scan) -> Vec<bool> {
        let norms: Vec<String> = scan.comments.iter().map(|c| normalize(&c.text)).collect();
        let mut user = vec![true; norms.len()];
        let mut lines = self.lines.clone();
        let mut placed = self.placed.clone();
        let plain = |i: usize| scan.comments[i].own_line && !is_ambiguous(&norms[i]);

        // First the comments standing where aibox writes them, then those
        // whose setting has moved.
        for (i, comment) in scan.comments.iter().enumerate() {
            if !comment.own_line {
                user[i] = !self.trailing_is_generated(&norms[i]);
                continue;
            }
            if !plain(i) {
                continue;
            }
            let next = scan
                .next_item(comment.line)
                .map(|n| scan.items[n].path.clone())
                .unwrap_or_default();
            if let Some(count) = placed.get_mut(&(norms[i].clone(), next))
                && *count > 0
                && let Some(total) = lines.get_mut(&norms[i])
                && *total > 0
            {
                *count -= 1;
                *total -= 1;
                user[i] = false;
            }
        }
        for i in 0..norms.len() {
            if !plain(i) || !user[i] {
                continue;
            }
            if let Some(total) = lines.get_mut(&norms[i])
                && *total > 0
            {
                *total -= 1;
                user[i] = false;
            } else if self.catalog_line(&norms[i]) {
                user[i] = false;
            }
        }

        // Lines such as `#` count at the place where aibox writes them. Those
        // next to aibox's own comments are taken first.
        let mut ambiguous: Vec<(usize, usize)> = (0..norms.len())
            .filter(|&i| scan.comments[i].own_line && is_ambiguous(&norms[i]))
            .map(|i| {
                let neighbours = plain_neighbours(scan, &norms, i);
                let rank = if neighbours.iter().any(|&n| !user[n]) {
                    0
                } else if neighbours.is_empty() {
                    1
                } else {
                    2
                };
                (rank, i)
            })
            .collect();
        ambiguous.sort();
        // A rule directly above or below a comment of aibox is part of its
        // block, wherever the block stood and however many the file has.
        let framing: Vec<bool> = (0..norms.len())
            .map(|i| is_rule(&norms[i]) && frames_generated(scan, &norms, &user, i))
            .collect();
        for (rank, i) in ambiguous {
            let next = scan
                .next_item(scan.comments[i].line)
                .map(|n| scan.items[n].path.clone())
                .unwrap_or_default();
            user[i] = match placed.get_mut(&(norms[i].clone(), next)) {
                Some(count) if *count > 0 => {
                    *count -= 1;
                    false
                }
                Some(_) => true,
                // The setting behind it has moved.
                None => !(lines.contains_key(&norms[i]) && rank < 2),
            };
            user[i] &= !framing[i];
        }
        user
    }
}

/// A line such as `# =====`, as around the title of a section.
fn is_rule(norm: &str) -> bool {
    norm.len() >= 10 && norm.chars().all(|c| c == '=')
}

/// Whether the line above or below comment `i` is a comment of aibox with words.
fn frames_generated(scan: &Scan, norms: &[String], user: &[bool], i: usize) -> bool {
    let line = scan.comments[i].line;
    [i.checked_sub(1), Some(i + 1)]
        .into_iter()
        .flatten()
        .any(|n| {
            scan.comments.get(n).is_some_and(|c| {
                c.own_line && c.line.abs_diff(line) == 1 && !is_ambiguous(&norms[n]) && !user[n]
            })
        })
}

/// The closest unambiguous comments above and below in the same block.
fn plain_neighbours(scan: &Scan, norms: &[String], i: usize) -> Vec<usize> {
    let adjacent = |a: usize, b: usize| {
        scan.comments[b].own_line
            && scan.comments[a].own_line
            && scan.comments[a].line.abs_diff(scan.comments[b].line) == 1
    };
    let above = (0..i)
        .rev()
        .take_while(|&n| adjacent(n, n + 1))
        .find(|&n| !is_ambiguous(&norms[n]));
    let below = (i + 1..norms.len())
        .take_while(|&n| adjacent(n - 1, n))
        .find(|&n| !is_ambiguous(&norms[n]));
    above.into_iter().chain(below).collect()
}

/// Render the configs whose comments can be found in `old` or `new`.
fn generated_comments(old: &str, new: &str) -> Generated {
    let mut generated = Generated::default();
    let render = crate::container::serialize_config_with_comments;
    let parsed: Vec<AiboxConfig> = [new, old]
        .into_iter()
        .filter_map(|text| AiboxConfig::from_str(text).ok())
        .collect();
    for config in &parsed {
        generated.add(&render(config));
    }

    let minimal = "[aibox]\nversion = \"latest\"\n[container]\nname = \"aibox\"\n";
    if let Ok(mut base) = AiboxConfig::from_str(minimal) {
        if let Some(config) = parsed.first() {
            base.processkit = config.processkit.clone();
        }
        generated.add(&render(&base));
        let mut every_addon = base.clone();
        for addon in crate::addon_loader::all_addons() {
            every_addon.addons.addons.insert(
                addon.name.clone(),
                AddonToolsSection {
                    tools: Default::default(),
                    groups: Default::default(),
                },
            );
        }
        generated.add(&render(&every_addon));
    }
    generated.add(crate::migration::DEFAULT_PROCESSKIT_BLOCK);
    generated.outdated_wording = old.contains("# aibox.toml — single source of truth");
    generated.addon_headers = crate::addon_loader::all_addons()
        .iter()
        .map(|addon| format!("{}/{} — ", addon.category, addon.name))
        .collect();
    generated
}

// ---------------------------------------------------------------------------
// Putting the comments back
// ---------------------------------------------------------------------------

/// A comment of the user together with its surroundings in the old file.
struct Kept {
    raw: String,
    norm: String,
    own_line: bool,
    previous: Option<usize>,
    next: Option<usize>,
    /// The item on the same line (trailing comments).
    on: Option<usize>,
    blank_before: bool,
    blank_after: bool,
    /// The surrounding lines, closest first, up to the next item.
    above: Vec<String>,
    below: Vec<String>,
}

const BLANK: &str = "\n";
const ITEM: &str = "\0";

/// What each line says when comparing two files: a blank line, a comment of
/// aibox, or `None` for items. Comments of the user are left out.
fn descriptions(scan: &Scan, user: &[bool]) -> Vec<Option<String>> {
    (0..scan.lines.len())
        .filter_map(|line| {
            if scan.is_blank(line) {
                return Some(Some(BLANK.to_string()));
            }
            // One comment per line at most, in line order.
            let comment = scan.comments.binary_search_by_key(&line, |c| c.line);
            match comment.ok().filter(|&i| scan.comments[i].own_line) {
                Some(i) if user.get(i) == Some(&true) => None,
                Some(i) => Some(Some(normalize(&scan.comments[i].text))),
                None => Some(None),
            }
        })
        .collect()
}

/// The descriptions from `lines` on, up to the next item.
fn context<'a>(lines: impl Iterator<Item = &'a Option<String>>) -> Vec<String> {
    lines
        .map_while(Clone::clone)
        .chain(std::iter::once(ITEM.to_string()))
        .collect()
}

fn kept_comments(scan: &Scan, user: &[bool]) -> Vec<Kept> {
    // Lines of the user are left out, so count the others in front of each.
    let described = descriptions(scan, user);
    let mut position = Vec::with_capacity(scan.lines.len());
    let mut at = 0;
    for line in 0..scan.lines.len() {
        position.push(at);
        let comment = scan.comments.binary_search_by_key(&line, |c| c.line);
        let users =
            comment.is_ok_and(|i| scan.comments[i].own_line && user[i] && !scan.is_blank(line));
        at += usize::from(!users);
    }
    scan.comments
        .iter()
        .zip(user)
        .filter(|(_, is_user)| **is_user)
        .map(|(comment, _)| {
            let line = comment.line;
            Kept {
                raw: if comment.own_line {
                    scan.lines[line].trim_end().to_string()
                } else {
                    let code = &scan.lines[line][..comment.column];
                    scan.lines[line][code.trim_end().len()..]
                        .trim_end()
                        .to_string()
                },
                norm: normalize(&comment.text),
                own_line: comment.own_line,
                previous: scan.previous_item(line),
                next: scan.next_item(line),
                on: (!comment.own_line).then(|| scan.item_on(line)).flatten(),
                blank_before: line > 0 && scan.is_blank(line - 1),
                blank_after: scan.is_blank(line + 1),
                above: context(described[..position[line]].iter().rev()),
                // A trailing comment's own line is not below it.
                below: context(
                    described[position[line]..]
                        .iter()
                        .skip(usize::from(!comment.own_line)),
                ),
            }
        })
        .collect()
}

/// Positions of all user comments, used to detect that nothing moved.
fn signature(scan: &Scan, user: &[bool]) -> Vec<(String, bool, String, String)> {
    let path = |i: Option<usize>| i.map(|i| scan.items[i].raw.clone()).unwrap_or_default();
    let mut all: Vec<_> = kept_comments(scan, user)
        .into_iter()
        .map(|k| {
            let (a, b) = if k.own_line {
                (path(k.previous), path(k.next))
            } else {
                (path(k.on), String::new())
            };
            (k.norm, k.own_line, a, b)
        })
        .collect();
    all.sort();
    all
}

/// Remove user comments that an in-place edit left in `new`.
fn strip(new: &str, generated: &Generated) -> String {
    let scan = Scan::new(new);
    let user = generated.user_comments(&scan);
    let mut lines: Vec<Option<String>> = scan.lines.iter().cloned().map(Some).collect();
    for (comment, _) in scan.comments.iter().zip(&user).filter(|(_, u)| **u) {
        let line = &mut lines[comment.line];
        if comment.own_line {
            *line = None;
        } else if let Some(text) = line {
            text.truncate(comment.column);
            text.truncate(text.trim_end().len());
        }
    }
    join(lines.into_iter().flatten())
}

fn join(lines: impl Iterator<Item = String>) -> String {
    let mut out = String::new();
    for line in lines {
        out.push_str(&line);
        out.push('\n');
    }
    out
}

/// Write single-line lists on several lines where comments belong inside them.
fn expand_lists(new: String, paths: &BTreeSet<String>) -> String {
    let scan = Scan::new(&new);
    let mut lines = scan.lines.clone();
    for item in scan.items.iter().rev() {
        if item.kind != Kind::Key || !paths.contains(&item.path) || item.line != item.end_line {
            continue;
        }
        let line = &scan.lines[item.line];
        let comment = scan
            .comments
            .iter()
            .find(|c| c.line == item.line)
            .map(|c| c.column);
        let code = line[..comment.unwrap_or(line.len())].trim_end();
        let Some((head, list)) = code.split_once('=') else {
            continue;
        };
        let Some(body) = list
            .trim()
            .strip_prefix('[')
            .and_then(|l| l.strip_suffix(']'))
        else {
            continue;
        };
        let mut expanded = vec![format!("{head}= [")];
        let mut scanner = Scanner {
            chars: body.chars().collect(),
            pos: 0,
            line: 0,
            line_start: 0,
            out: Scan::default(),
        };
        while scanner.peek().is_some() {
            scanner.trivia();
            let value = scanner.value();
            if !value.is_empty() {
                expanded.push(format!("    {value},"));
            }
            scanner.bump();
        }
        let tail = comment.map_or(String::new(), |c| format!("  {}", &line[c..]));
        expanded.push(format!("]{tail}"));
        lines.splice(item.line..=item.line, expanded);
    }
    join(lines.into_iter())
}

/// Lines of `scan` that hold a commented-out setting or table, by path.
fn commented_out(scan: &Scan) -> BTreeMap<String, usize> {
    let mut found = BTreeMap::new();
    let mut table = String::new();
    let mut header_line = None;
    for comment in scan.comments.iter().filter(|c| c.own_line) {
        let current = scan
            .items
            .iter()
            .rev()
            .find(|i| i.kind == Kind::Header && i.line < comment.line);
        if current.map(|i| i.line) != header_line {
            header_line = current.map(|i| i.line);
            table = current.map(|i| i.path.clone()).unwrap_or_default();
        }
        let norm = normalize(&comment.text);
        if let Some(name) = norm.strip_prefix('[').and_then(|r| r.split_once(']')) {
            table = canonical(name.0.trim_matches(['[', ']']));
            found.entry(table.clone()).or_insert(comment.line);
        } else if let Some((key, _)) = norm.split_once('=') {
            let key = key.trim();
            if !key.is_empty() && !key.contains([' ', '{', '(']) {
                let path = if table.is_empty() {
                    key.to_string()
                } else {
                    format!("{table}.{key}")
                };
                found.entry(canonical(&path)).or_insert(comment.line);
            }
        }
    }
    found
}

/// Where a comment goes: between two items of the new file.
struct Place {
    /// Lines `from..to` hold only comments and blank lines.
    from: usize,
    to: usize,
    /// Without a better hint: at the start or at the end of that range.
    at_start: bool,
}

fn gap_before(scan: &Scan, item: usize) -> Place {
    let to = scan.items[item].line;
    let from = item
        .checked_sub(1)
        .map_or(0, |p| scan.items[p].end_line + 1);
    Place {
        from: from.min(to),
        to,
        at_start: false,
    }
}

fn gap_after(scan: &Scan, item: usize) -> Place {
    let from = scan.items[item].end_line + 1;
    let to = scan
        .items
        .get(item + 1)
        .map_or(scan.lines.len(), |i| i.line);
    Place {
        from,
        to: to.max(from),
        at_start: true,
    }
}

fn end_of_file(scan: &Scan) -> Place {
    Place {
        from: scan.items.last().map_or(0, |i| i.end_line + 1),
        to: scan.lines.len(),
        at_start: false,
    }
}

/// The item of `new` that stands for `old.items[index]`.
///
/// The same spelling wins: an edited file can hold the old and the new one.
fn matching(old: &Scan, new: &Scan, index: usize) -> Option<usize> {
    let wanted = &old.items[index];
    new.items
        .iter()
        .position(|item| item.raw == wanted.raw)
        .or_else(|| new.find(&wanted.path))
}

fn place_own_line(
    old: &Scan,
    new: &Scan,
    templates: &BTreeMap<String, usize>,
    kept: &Kept,
) -> Place {
    let Some(next) = kept.next else {
        return end_of_file(new);
    };
    let follows_previous = kept.previous.is_some() && kept.blank_after && !kept.blank_before;
    let primary = match kept.previous {
        Some(previous) if follows_previous => previous,
        _ => next,
    };
    let after = |old_item: usize| {
        matching(old, new, old_item).map(|mut item| {
            // Behind a setting that is now a list means behind its `]`.
            if old.items[old_item].kind != Kind::Open && new.items[item].kind == Kind::Open {
                let close = format!("{}]", new.items[item].path);
                item = new.find(&close).unwrap_or(item);
            }
            gap_after(new, item)
        })
    };
    let before = |old_item: usize| matching(old, new, old_item).map(|i| gap_before(new, i));

    let direct = if follows_previous {
        after(primary)
    } else {
        before(primary)
    };
    if let Some(place) = direct {
        return place;
    }
    // The setting is now only mentioned in a comment of aibox.
    if let Some(&line) = templates.get(&old.items[primary].path) {
        let previous = new.items.iter().rposition(|i| i.end_line < line);
        let following = new.next_item(line);
        return Place {
            from: previous.map_or(0, |p| new.items[p].end_line + 1),
            to: line,
            at_start: false,
        }
        .clamp(following.map_or(new.lines.len(), |i| new.items[i].line));
    }
    let other = if follows_previous {
        before(next)
    } else {
        kept.previous.and_then(after)
    };
    other
        .or_else(|| (next..old.items.len()).find_map(before))
        .or_else(|| (0..next).rev().find_map(after))
        .unwrap_or_else(|| end_of_file(new))
}

/// A title between two rules.
const WORDS_OF_A_HEADING: usize = 3;

impl Place {
    fn clamp(mut self, limit: usize) -> Self {
        self.to = self.to.min(limit);
        self.from = self.from.min(self.to);
        self
    }

    /// The line in front of which the comment is inserted.
    fn line(&self, lines: &[Option<String>], kept: &Kept) -> usize {
        // `ITEM` closes the context at an item and at the edges of the file.
        let around = |at: usize| {
            let above = lines[..at].iter().rev().map(Option::as_deref);
            let below = lines[at..].iter().map(Option::as_deref);
            (
                matching_lines(above, &kept.above),
                matching_lines(below, &kept.below),
            )
        };
        let score = |at: usize| {
            let (above, below) = around(at);
            above + below
        };
        let positions = self.from..=self.to;
        // The first of equally good positions wins.
        let best = |at: &usize| std::cmp::Reverse(score(*at));
        let near = if self.at_start {
            positions.min_by_key(best)
        } else {
            positions.rev().min_by_key(best)
        }
        .unwrap_or(self.to);
        // A block of aibox can move away from the setting it stood before. A
        // comment at its heading goes with it: elsewhere more of the comment
        // lines around it are the same.
        let wording = |line: &&String| *line != BLANK && *line != ITEM;
        let near_score = score(near);
        // Every line of the file is looked at only where that can change
        // anything, so that thousands of comments stay quick.
        if kept.above.iter().chain(&kept.below).filter(wording).count() < WORDS_OF_A_HEADING
            || near_score == kept.above.len() + kept.below.len()
        {
            return near;
        }
        let mut far = (near_score, near);
        for at in 0..=lines.len() {
            let (above, below) = around(at);
            let found = above + below;
            if found > near_score
                && found >= far.0
                && kept.above[..above]
                    .iter()
                    .chain(&kept.below[..below])
                    .filter(wording)
                    .count()
                    >= WORDS_OF_A_HEADING
            {
                far = (found, at);
            }
        }
        far.1
    }
}

fn matching_lines<'a>(found: impl Iterator<Item = Option<&'a str>>, wanted: &[String]) -> usize {
    let found = found
        .map(|line| line.unwrap_or(ITEM))
        .chain(std::iter::once(ITEM));
    let mut count = 0;
    for (line, wanted) in found.zip(wanted) {
        if line != wanted {
            break;
        }
        count += 1;
        if line == ITEM {
            break;
        }
    }
    count
}

fn weave(old: &Scan, new_text: &str, kept: &[Kept]) -> String {
    let new = Scan::new(new_text);
    let templates = commented_out(&new);
    let lines = descriptions(&new, &[]);
    let mut inserted: BTreeMap<usize, Vec<&Kept>> = BTreeMap::new();
    let mut trailing: BTreeMap<usize, &str> = BTreeMap::new();
    let mut displaced = Vec::new();

    for comment in kept {
        if comment.own_line {
            let place = place_own_line(old, &new, &templates, comment);
            inserted
                .entry(place.line(&lines, comment))
                .or_default()
                .push(comment);
            continue;
        }
        let target = comment.on.and_then(|on| {
            let item = &new.items[matching(old, &new, on)?];
            Some(match (old.items[on].kind, item.kind) {
                (Kind::Key, Kind::Open) => new
                    .find(&format!("{}]", item.path))
                    .map_or(item.line, |c| new.items[c].line),
                (_, Kind::Open) => item.line,
                _ => item.end_line,
            })
        });
        match target {
            Some(line) if !trailing.contains_key(&line) => {
                trailing.insert(line, &comment.raw);
            }
            _ => displaced.push((comment, target)),
        }
    }

    // Trailing comments without a free line become lines of their own.
    let mut own_lines: Vec<(usize, Kept)> = Vec::new();
    for (comment, target) in displaced {
        let mut moved = Kept {
            raw: comment.raw.clone(),
            norm: comment.norm.clone(),
            own_line: true,
            previous: comment.on.and_then(|on| on.checked_sub(1)),
            next: comment.on,
            on: None,
            blank_before: false,
            blank_after: false,
            above: Vec::new(),
            below: vec![ITEM.to_string()],
        };
        let line = match target {
            Some(line) => line,
            None => place_own_line(old, &new, &templates, &moved).line(&lines, &moved),
        };
        let indent = new.lines.get(line).map_or(0, |l| {
            if l.trim_start().starts_with(']') {
                4
            } else {
                l.len() - l.trim_start().len()
            }
        });
        moved.raw = format!("{}{}", " ".repeat(indent), moved.raw.trim_start());
        own_lines.push((line, moved));
    }
    for (line, comment) in &own_lines {
        inserted.entry(*line).or_default().push(comment);
    }

    let mut out: Vec<String> = Vec::new();
    let mut want_blank = false;
    for index in 0..=new.lines.len() {
        for comment in inserted.get(&index).into_iter().flatten() {
            if (comment.blank_before || want_blank)
                && out.last().is_some_and(|l| !l.trim().is_empty())
            {
                out.push(String::new());
            }
            out.push(comment.raw.clone());
            want_blank = comment.blank_after;
        }
        let Some(line) = new.lines.get(index) else {
            break;
        };
        // Nothing separates a heading of aibox from its table, so no blank line
        // goes between them, whatever stood behind the comment before.
        let under_heading = line.starts_with('[')
            && index > 0
            && new.lines[index - 1].starts_with('#')
            && is_rule(&normalize(&new.lines[index - 1]));
        if want_blank && !under_heading && !line.trim().is_empty() {
            out.push(String::new());
        }
        want_blank = false;
        match trailing.get(&index) {
            Some(comment) => {
                let end = new
                    .comments
                    .iter()
                    .find(|c| c.line == index)
                    .map_or(line.len(), |c| c.column);
                out.push(format!("{}{comment}", line[..end].trim_end()));
            }
            None => out.push(line.clone()),
        }
    }
    join(out.into_iter())
}

/// Return `new` with every comment the user wrote in `old`.
pub(crate) fn keep_user_comments(old: &str, new: String) -> String {
    if Scan::new(old).comments.is_empty() {
        return new;
    }
    let generated = generated_comments(old, &new);
    keep(old, new, &generated)
}

fn keep(old: &str, new: String, generated: &Generated) -> String {
    let old_scan = Scan::new(old);
    let user = generated.user_comments(&old_scan);
    if !user.contains(&true) {
        return new;
    }
    let new_scan = Scan::new(&new);
    if signature(&old_scan, &user) == signature(&new_scan, &generated.user_comments(&new_scan)) {
        return new;
    }
    let kept = kept_comments(&old_scan, &user);
    let inside_lists: BTreeSet<String> = kept
        .iter()
        .filter_map(|comment| {
            let item = &old_scan.items[comment.on.or(comment.next)?];
            match item.kind {
                Kind::Entry => item.path.split_once('[').map(|(list, _)| list.to_string()),
                Kind::Close => Some(item.path.trim_end_matches(']').to_string()),
                Kind::Open if !comment.own_line => Some(item.path.clone()),
                _ => None,
            }
        })
        .collect();
    let base = expand_lists(strip(&new, generated), &inside_lists);
    let woven = weave(&old_scan, &base, &kept);
    checked(woven, new, &kept)
}

/// Comments must never change a setting. Should weaving them in ever do so,
/// write the new settings as they are, with the comments at the end.
fn checked(woven: String, new: String, kept: &[Kept]) -> String {
    let settings = |text: &str| toml::from_str::<toml::Table>(text).ok();
    if settings(&woven).is_some_and(|woven| Some(woven) == settings(&new)) {
        return woven;
    }
    crate::output::warn("Could not keep comments in place in aibox.toml; moved them to the end");
    let comments = join(kept.iter().map(|comment| comment.raw.trim().to_string()));
    format!("{new}\n{comments}")
}

#[cfg(test)]
mod tests {
    use super::*;

    fn render(toml: &str) -> String {
        // The catalog is global and changes what is rendered: load it before
        // the first render of any test, not in the middle of another.
        let addons = std::path::Path::new(env!("CARGO_MANIFEST_DIR")).join("../addons");
        let _ = crate::addon_loader::init_from_dir(&addons);
        crate::container::serialize_config_with_comments(&AiboxConfig::from_str(toml).unwrap())
    }

    /// What `apply` does to a file: render it and keep the user's comments.
    fn rewrite(old: &str) -> String {
        keep_user_comments(old, render(old))
    }

    fn base() -> String {
        render(
            "[aibox]\nversion = \"latest\"\n[container]\nname = \"demo\"\n\
             [addons.python.tools]\npython = {}\n",
        )
    }

    fn assert_once(text: &str, needle: &str) {
        assert_eq!(text.matches(needle).count(), 1, "{needle:?} in:\n{text}");
    }

    fn insert(text: &str, before: &str, added: &str) -> String {
        assert!(text.contains(before), "{before:?} missing");
        text.replacen(before, &format!("{added}{before}"), 1)
    }

    #[test]
    fn generated_file_is_unchanged() {
        let base = base();
        assert_eq!(rewrite(&base), base);
    }

    #[test]
    fn user_comments_stay_in_place_and_survive_a_second_rewrite() {
        let mut old = base();
        old = insert(
            &old,
            "[container]\n",
            "# MARK table\n#\n# MARK second line\n",
        );
        old = insert(&old, "hostname = ", "# MARK before hostname\n");
        old = insert(&old, "[container.image]", "# user = \"MARK-disabled\"\n");
        old = old.replacen(
            "[container.paths]\n",
            "[container.paths] # MARK header\n",
            1,
        );
        old = old.replacen(
            "kind       = \"Workspace\"",
            "kind       = \"Workspace\" # MARK trailing",
            1,
        );
        old = old.replacen(
            "# Container name used by docker/podman",
            "# MARK replaced",
            1,
        );
        old = insert(&old, "#   { harness = \"codex\"", "    # MARK entry\n");
        old.push_str("\n# MARK end of file\n# keep = true\n");

        let new = rewrite(&old);
        for needle in [
            "# MARK table",
            "# MARK second line",
            "# MARK before hostname",
            "# user = \"MARK-disabled\"",
            "# MARK header",
            "# MARK trailing",
            "# MARK replaced",
            "# MARK entry",
            "# MARK end of file",
            "# keep = true",
        ] {
            assert_once(&new, needle);
        }
        assert!(
            new.contains("# MARK table\n#\n# MARK second line\n[container]\n"),
            "{new}"
        );
        assert!(new.contains("# MARK before hostname\nhostname = "));
        assert!(new.contains("[container.paths] # MARK header\n"));
        assert!(new.ends_with("\n\n# MARK end of file\n# keep = true\n"));
        assert_eq!(new, old);
        assert_eq!(rewrite(&new), new);
    }

    #[test]
    fn comments_follow_moved_settings_and_lists() {
        let old = "\
# MARK top
[aibox]
# MARK version
version = \"latest\" # MARK pinned
base = \"debian\" # MARK base

[container]
name = \"demo\"
user = \"root\" # MARK root

[customization]
# MARK theme
theme = \"nord\"

[customization.tmux.status.layout]
line2-left = [
    # MARK above uptime
    \"uptime\", # MARK uptime
    # \"cpu\", MARK off
]
# MARK last
";
        let new = rewrite(old);
        assert_eq!(new.matches("MARK").count(), 10, "{new}");
        assert!(new.contains("release_version = \"latest\" # MARK pinned"));
        assert!(new.contains("\"debian\" # MARK base"));
        assert!(new.contains("# MARK theme\ntheme  = \"nord\""));
        assert!(new.contains(
            "line2-left = [\n    # MARK above uptime\n    \"uptime\", # MARK uptime\n    \
             # \"cpu\", MARK off\n]\n"
        ));
        assert!(new.ends_with("# MARK last\n"));
        toml::from_str::<toml::Value>(&new).unwrap();
        assert_eq!(rewrite(&new), new);
    }

    #[test]
    fn in_place_edit_that_replaces_a_list_keeps_its_comments() {
        let old = "[skills]\nenabled = [\n    # MARK why\n    \"a\", # MARK a\n]\n";
        let edited = "[skills]\nenabled = [\"a\", \"b\"]\n".to_string();
        let new = keep_user_comments(old, edited);
        assert_eq!(
            new,
            "[skills]\nenabled = [\n    # MARK why\n    \"a\", # MARK a\n    \"b\",\n]\n"
        );
    }

    const HAND_WRITTEN: &str = "\
[aibox]
version = \"latest\"

[container]
name = \"demo\"

[[ai.mcp.servers]]
name = \"one\"
command = \"uv\"
args = [\"run\"]

[[ai.mcp.servers]]
name = \"two\"
command = \"npx\"

[customization]
theme = \"nord\"
";

    /// Comments with and without blank lines around them, in hand-written and
    /// in rendered files: a second rewrite changes nothing, not even blanks.
    #[test]
    fn second_rewrite_is_byte_identical() {
        second_rewrites(false);
    }

    #[test]
    #[ignore = "takes minutes in a debug build"]
    fn second_rewrite_is_byte_identical_at_every_position() {
        second_rewrites(true);
    }

    /// Positions out of `range` for each of `forms` forms of a comment: every
    /// one, or without `all` a single one per form, spread over the range.
    fn positions(
        range: std::ops::RangeInclusive<usize>,
        forms: usize,
        all: bool,
    ) -> Vec<(usize, usize)> {
        let (first, length) = (*range.start(), range.clone().count());
        if all {
            range
                .flat_map(|at| (0..forms).map(move |form| (at, form)))
                .collect()
        } else {
            (0..forms)
                .map(|form| (first + form * length / forms, form))
                .collect()
        }
    }

    fn second_rewrites(all: bool) {
        let generated_base = render(HAND_WRITTEN);
        let mut wrong = Vec::new();
        for base in [HAND_WRITTEN.to_string(), generated_base] {
            let lines: Vec<&str> = base.lines().collect();
            // Around the extra servers, where the renderer adds blank lines.
            let first = lines
                .iter()
                .position(|l| *l == "[[ai.mcp.servers]]")
                .unwrap();
            let rendered = render(&base);
            let generated = generated_comments(&base, &rendered);
            let forms = ["# MARK", "\n# MARK", "# MARK\n", "\n# MARK\n", ""];
            let around = first.saturating_sub(2)..=(first + 16).min(lines.len());
            for (at, form) in positions(around, forms.len(), all) {
                let added = forms[form];
                let mut old: Vec<&str> = lines.clone();
                if !added.is_empty() {
                    old.insert(at, added);
                }
                let old = join(old.into_iter().map(str::to_string));
                let once = keep(&old, rendered.clone(), &generated);
                let twice = keep_user_comments(&once, render(&once));
                if once != twice {
                    wrong.push((at, added, once, twice));
                }
            }
        }
        assert!(
            wrong.is_empty(),
            "{} cases, first: {:#?}",
            wrong.len(),
            wrong.first()
        );
    }

    /// The writes of `aibox apply` to the file, in their order.
    fn apply(root: &std::path::Path) -> String {
        use crate::migration::*;
        migrate_aibox_toml_structure(root).unwrap();
        migrate_retired_addons(root).unwrap();
        migrate_retired_addon_tools(root).unwrap();
        migrate_misplaced_addon_tools(root).unwrap();
        migrate_processkit_context_settings(root).unwrap();
        refresh_generated_aibox_toml_comments(root).unwrap();
        std::fs::read_to_string(root.join("aibox.toml")).unwrap()
    }

    /// `apply` edits the file in place and renders it again; the comments must
    /// come through both, and a second `apply` must not change a byte.
    #[test]
    fn second_apply_is_byte_identical_around_extra_mcp_servers() {
        second_applies_around_extra_mcp_servers(false);
    }

    #[test]
    #[ignore = "takes minutes in a debug build"]
    fn second_apply_is_byte_identical_around_extra_mcp_servers_at_every_position() {
        second_applies_around_extra_mcp_servers(true);
    }

    fn second_applies_around_extra_mcp_servers(all: bool) {
        let dir = tempfile::tempdir().unwrap();
        let file = dir.path().join("aibox.toml");
        let harness_only = format!("{HAND_WRITTEN}\n[context]\nmode = \"harness-only\"\n");
        let mut wrong = Vec::new();
        // The shorter run takes the file that omits sections: it is the odd one.
        let sources = [harness_only.as_str(), HAND_WRITTEN];
        for source in sources.into_iter().take(if all { 2 } else { 1 }) {
            let base = render(source);
            std::fs::write(&file, &base).unwrap();
            assert_eq!(apply(dir.path()), base);
            let lines: Vec<&str> = base.lines().collect();
            let first = lines
                .iter()
                .position(|l| *l == "[[ai.mcp.servers]]")
                .unwrap();
            let forms = ["# MARK", "\n# MARK", "# MARK\n"];
            for (at, form) in positions(first - 2..=first + 12, forms.len(), all) {
                let added = forms[form];
                let mut old: Vec<&str> = lines.clone();
                old.insert(at, added);
                std::fs::write(&file, join(old.into_iter().map(str::to_string))).unwrap();
                let once = apply(dir.path());
                let twice = apply(dir.path());
                if once != twice || once.matches("# MARK").count() != 1 {
                    wrong.push((at, added, once, twice));
                }
            }
        }
        let first = wrong.first().map(|(at, added, once, twice)| {
            let diff = once
                .lines()
                .zip(twice.lines())
                .position(|(a, b)| a != b)
                .unwrap_or(0);
            let around = |t: &str| {
                t.lines()
                    .skip(diff.saturating_sub(6))
                    .take(14)
                    .collect::<Vec<_>>()
                    .join("\n")
            };
            (*at, *added, diff, around(once), around(twice))
        });
        assert!(wrong.is_empty(), "{} cases, first: {first:#?}", wrong.len());
    }

    /// A server that the user types into a rendered file moves to its place.
    #[test]
    fn second_apply_is_byte_identical_for_a_hand_added_mcp_server() {
        second_applies_for_hand_added_mcp_servers(false);
    }

    #[test]
    #[ignore = "takes minutes in a debug build"]
    fn second_apply_is_byte_identical_for_a_hand_added_mcp_server_at_every_position() {
        second_applies_for_hand_added_mcp_servers(true);
    }

    /// Without `all`, three forms of the server are tried, each at one position.
    fn second_applies_for_hand_added_mcp_servers(all: bool) {
        let dir = tempfile::tempdir().unwrap();
        let file = dir.path().join("aibox.toml");
        let base = render("[aibox]\nversion = \"latest\"\n[container]\nname = \"demo\"\n");
        let server = "[[ai.mcp.servers]]\nname = \"x\"\ncommand = \"uv\"\n";
        let extras = [
            server.to_string(),
            format!("# MARK\n{server}"),
            format!("{server}# MARK\n"),
            format!("{server}\n# MARK\n\n"),
            format!("{server}\n\n# MARK\n# [[ai.mcp.servers]]\n# name = \"y\"\n\n"),
            server.replace("\"uv\"", "\"uv\" # MARK"),
            server.replace("[[ai.mcp", "[[mcp") + "# MARK\n",
        ];
        let mut wrong = Vec::new();
        let positions = ["[ai.agents]", "# [processkit]", "[customization]\n", ""];
        for (nth, before) in positions.into_iter().enumerate() {
            for (form, extra) in extras.iter().enumerate() {
                let sampled = [1, 4, 6];
                if !all && sampled.get(nth) != Some(&form) {
                    continue;
                }
                let old = if before.is_empty() {
                    format!("{base}\n{extra}")
                } else {
                    insert(&base, before, extra)
                };
                std::fs::write(&file, &old).unwrap();
                let once = apply(dir.path());
                let twice = apply(dir.path());
                let marks = extra.matches("# MARK").count();
                if once != twice || once.matches("# MARK").count() != marks {
                    wrong.push((before, extra.clone(), once, twice));
                }
            }
        }
        let first = wrong.first().map(|(before, extra, once, twice)| {
            let diff = once
                .lines()
                .zip(twice.lines())
                .position(|(a, b)| a != b)
                .unwrap_or(0);
            let around = |t: &str| {
                t.lines()
                    .skip(diff.saturating_sub(6))
                    .take(14)
                    .collect::<Vec<_>>()
                    .join("\n")
            };
            (*before, extra, diff, around(once), around(twice))
        });
        assert!(wrong.is_empty(), "{} cases, first: {first:#?}", wrong.len());
    }

    #[test]
    fn a_comment_stays_with_its_table_when_apply_adds_the_same_key_elsewhere() {
        let old = "[aibox]\nversion = \"latest\"\n\n[container]\nname = \"demo\"\n\
                   # user = \"MARK\"\n\n[ai]\n";
        let edited = old.replace("[container]", "[metadata]\nname = \"demo\"\n\n[container]");
        let edited = edited.replace("# user = \"MARK\"\n", "");
        let new = keep_user_comments(old, edited);
        assert!(
            new.contains("[container]\nname = \"demo\"\n# user = \"MARK\"\n"),
            "{new}"
        );
    }

    #[test]
    fn wording_that_aibox_no_longer_writes_is_not_kept() {
        let base = base();
        let mut old = base.clone();
        for line in [
            "# Theme families (34 total):\n",
            "# user     = \"root\"               # User inside the container. Options: root, aibox, or any username\n",
            "#                                  # Controls mount paths (e.g. /root vs /home/<user>/.vim)\n",
        ] {
            old = insert(&old, "[customization]\n", line);
        }
        assert_eq!(rewrite(&old), base);
    }

    /// A comment in front of and behind every line of a hand-written file that
    /// sets something in every section.
    #[test]
    fn every_comment_of_a_file_with_all_settings_survives_once() {
        let addons = std::path::Path::new(env!("CARGO_MANIFEST_DIR")).join("../addons");
        let _ = crate::addon_loader::init_from_dir(&addons);
        let fixture = include_str!("../tests/fixtures/all-settings.toml");
        let mut old = String::new();
        let mut marks = Vec::new();
        for (n, line) in fixture.lines().enumerate() {
            old.push_str(&format!("# C{n}.\n{line}"));
            marks.push((format!("# C{n}."), line));
            if !line.is_empty() {
                old.push_str(&format!(" # T{n}."));
                marks.push((format!("# T{n}."), line));
            }
            old.push('\n');
        }
        // Without comments of the user nothing is added to the rendered file.
        let plain = render(fixture);
        assert_eq!(rewrite(&plain), plain);
        let new = rewrite(&old);
        let mut wrong = Vec::new();
        for (mark, line) in &marks {
            if new.matches(mark.as_str()).count() != 1 {
                wrong.push((mark, new.matches(mark.as_str()).count(), line));
            }
        }
        // A trailing comment stays behind its setting; behind a list that is
        // now written on several lines that is its closing bracket.
        for (mark, line) in marks.iter().filter(|(mark, _)| mark.starts_with("# T")) {
            let key = line.split([' ', '=', ']']).next().unwrap_or_default();
            let found = new.lines().find(|l| l.contains(mark.as_str())).unwrap();
            assert!(
                found.starts_with(key)
                    || found.starts_with(&format!("] {mark}"))
                    || line.starts_with("[addons.go."),
                "{line:?} {mark} -> {found:?}"
            );
        }
        assert!(wrong.is_empty(), "{wrong:#?}\n{new}");
        assert_eq!(
            toml::from_str::<toml::Value>(&new).unwrap(),
            toml::from_str::<toml::Value>(&render(&old)).unwrap()
        );
        assert_eq!(rewrite(&new), new);
    }

    #[test]
    fn both_model_provider_tables_become_one_with_the_comments() {
        // The generated table, with a value of its own to carry over.
        let generated: String = base()
            .lines()
            .map(|line| match line.starts_with("cache-ttl-seconds = ") {
                true => "cache-ttl-seconds = 90\n".to_string(),
                false => format!("{line}\n"),
            })
            .collect();
        assert!(generated.contains("\n[customization.tmux.status.model-providers]\n"));
        assert!(generated.contains("\nenabled = false\n"));
        let by_hand = "\n# added by hand\n[customization.tmux.status.model_providers]\n\
                       # show the segments\nenabled = true # on since Monday\n";
        let dir = tempfile::tempdir().unwrap();
        let path = dir.path().join("aibox.toml");
        std::fs::write(&path, format!("{generated}{by_hand}")).unwrap();

        crate::migration::standardize_aibox_toml_file(&path).unwrap();
        let once = std::fs::read_to_string(&path).unwrap();

        assert!(!once.contains("status.model_providers]"), "{once}");
        assert_eq!(
            once.matches("\n[customization.tmux.status.model-providers]\n")
                .count(),
            1,
            "{once}"
        );
        for comment in [
            "# added by hand",
            "# show the segments",
            "# on since Monday",
        ] {
            assert_eq!(once.matches(comment).count(), 1, "{comment}:\n{once}");
        }
        let section = AiboxConfig::from_str(&once)
            .unwrap()
            .customization
            .tmux
            .status
            .model_providers;
        assert!(section.enabled);
        assert_eq!(section.cache_ttl_seconds, 90);

        crate::migration::standardize_aibox_toml_file(&path).unwrap();
        assert_eq!(std::fs::read_to_string(&path).unwrap(), once);
    }

    /// A file of each kind, with a server typed at its end: that moves the
    /// server, and with it the rules around the headers, in front of other
    /// items than aibox writes them before.
    fn files_with_a_server_typed_at_the_end() -> Vec<(String, &'static str)> {
        let plain = "[aibox]\nversion = \"latest\"\n[container]\nname = \"demo\"\n\
                     [ai]\nharnesses = [\"claude\", \"codex\"]\n";
        let server = "\n[[ai.mcp.servers]]\nname = \"db\"\ncommand = \"npx\"\n";
        ["", "[context]\nmode = \"harness-only\"\n"]
            .into_iter()
            .map(|mode| (render(&format!("{plain}{mode}")), server))
            .collect()
    }

    #[test]
    fn every_header_looks_as_in_a_fresh_file_with_comments_around_it() {
        let dir = tempfile::tempdir().unwrap();
        let file = dir.path().join("aibox.toml");
        for (base, server) in files_with_a_server_typed_at_the_end() {
            std::fs::write(&file, format!("{base}{server}")).unwrap();
            let expected = apply(dir.path());

            let mut lines: Vec<String> = base.lines().map(str::to_string).collect();
            let rule = |line: &str| line.starts_with("# ==========");
            let headers: Vec<usize> = (0..lines.len().saturating_sub(2))
                .filter(|&i| rule(&lines[i]) && !rule(&lines[i + 1]) && rule(&lines[i + 2]))
                .collect();
            assert!(headers.len() > 5, "{headers:?}");
            for (nth, at) in headers.iter().enumerate().rev() {
                lines.insert(at + 3, format!("# MARK behind {nth}."));
                lines.insert(*at, format!("# MARK before {nth}."));
            }
            let old = join(lines.into_iter()) + server;
            std::fs::write(&file, old).unwrap();
            let once = apply(dir.path());

            for nth in 0..headers.len() {
                assert_once(&once, &format!("# MARK before {nth}."));
                assert_once(&once, &format!("# MARK behind {nth}."));
            }
            let without_marks = join(
                once.lines()
                    .filter(|l| !l.starts_with("# MARK"))
                    .map(str::to_string),
            );
            assert_eq!(without_marks, expected);
            assert_eq!(apply(dir.path()), once);
        }
    }

    #[test]
    fn a_second_apply_is_a_no_op_after_edits_in_several_places() {
        let dir = tempfile::tempdir().unwrap();
        let file = dir.path().join("aibox.toml");
        for (base, _) in files_with_a_server_typed_at_the_end() {
            let mut old = insert(&base, "[container]\n", "# MARK a\n");
            old = old.replacen(
                "mode   = \"auto\"",
                "# MARK c\nmode   = \"auto\" # MARK d",
                1,
            );
            old = old.replacen("port = 8765 ", "# port = 9999\nport = 8765 ", 1);
            old.push_str(
                "\n# MARK e\n[[ai.mcp.servers]]\nname = \"db\" # MARK f\ncommand = \"npx\"\n\
                 args = [\n    \"x\", # MARK g\n    \"y\",\n]\n\n# MARK h\n[agents]\n\n# MARK j\n",
            );
            std::fs::write(&file, old).unwrap();
            let once = apply(dir.path());

            for mark in ["a", "e", "f", "g", "h", "j"] {
                assert_once(&once, &format!("# MARK {mark}\n"));
            }
            let rules = |text: &str| text.lines().filter(|l| l.starts_with("# =====")).count();
            assert_eq!(rules(&once), rules(&base), "{once}");
            assert_eq!(apply(dir.path()), once);
        }
    }

    #[test]
    fn a_multi_line_string_can_end_in_up_to_five_quotes() {
        for quotes in ["\"\"\"", "\"\"\"\"", "\"\"\"\"\""] {
            let text = format!("a = \"\"\"say hi{quotes} # MARK\nb = 1\n");
            toml::from_str::<toml::Table>(&text).unwrap();
            let scan = Scan::new(&text);
            assert_eq!(scan.comments.len(), 1, "{text}");
            assert_eq!(scan.items.len(), 2, "{text}");
        }
    }

    #[test]
    fn a_placement_that_would_change_a_setting_is_not_written() {
        let kept = kept_comments(&Scan::new("# MARK\n"), &[true]);
        let new = "a = 1\n".to_string();
        assert_eq!(
            checked("a = 2 # MARK\n".to_string(), new.clone(), &kept),
            "a = 1\n\n# MARK\n"
        );
        assert_eq!(
            checked("a = 1 # MARK\n".to_string(), new, &kept),
            "a = 1 # MARK\n"
        );
        // Two texts that do not parse are not taken as equal.
        assert_eq!(
            checked("a = \n".to_string(), "b = \n".to_string(), &kept),
            "b = \n\n# MARK\n"
        );
    }

    /// Every possible position of a generated file: a comment in front of
    /// each line, and one behind each line that has none.
    #[test]
    fn comments_at_sampled_positions_leave_the_file_as_it_was() {
        comments_at_positions(101);
    }

    #[test]
    #[ignore = "takes minutes in a debug build"]
    fn comments_at_every_position_leave_the_file_as_it_was() {
        comments_at_positions(1);
    }

    fn comments_at_positions(step: usize) {
        let base = base();
        let lines: Vec<&str> = base.lines().collect();
        let commented = Scan::new(&base).comments;
        // Comments do not change the config, so both are the same every time.
        let rendered = render(&base);
        let generated = generated_comments(&base, &rendered);
        let rewrite = |old: &str| keep(old, rendered.clone(), &generated);
        let mut wrong = Vec::new();
        // Inside a long run of comments every fifth position is enough.
        let prose = |at: usize| {
            lines
                .get(at)
                .is_some_and(|l| l.starts_with("# ") && !l.starts_with("# ="))
        };
        let positions =
            (0..=lines.len()).filter(|&at| at % 5 == 0 || !(prose(at - 1) && prose(at)));
        for at in positions.step_by(step) {
            for trailing in [false, true] {
                let mut old: Vec<String> = lines.iter().map(|l| l.to_string()).collect();
                if trailing {
                    let free = at < lines.len()
                        && !lines[at].is_empty()
                        && !commented.iter().any(|c| c.line == at);
                    if !free {
                        continue;
                    }
                    old[at].push_str(" # MARK");
                } else {
                    old.insert(at, "# MARK".to_string());
                }
                let old = join(old.into_iter());
                let new = rewrite(&old);
                if new != old || rewrite(&new) != new {
                    wrong.push((at, trailing, lines.get(at).copied()));
                }
            }
        }
        assert!(wrong.is_empty(), "{} positions: {wrong:#?}", wrong.len());
    }
}
