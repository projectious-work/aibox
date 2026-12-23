//! Migration system for aibox version changes.
//!
//! On `aibox apply`, compares `aibox.lock [aibox].cli_version` against the
//! running CLI version. If they differ, generates a migration document at
//! `context/migrations/{from}-to-{to}.md`. Also handles the one-time hard-cut
//! migration that absorbs the legacy `.aibox-version` file into `aibox.lock`.

use anyhow::{Context, Result};
use clap::ValueEnum as _;
use std::collections::{BTreeMap, BTreeSet};
use std::fs;
use std::path::Path;

use crate::output;
use crate::toml_comments::keep_user_comments;

/// Check for version mismatch and generate migration document if needed.
/// Called during `aibox apply`. Operates in the current working directory.
pub fn check_and_generate_migration() -> Result<()> {
    // Hard-cut: absorb legacy .aibox-version into aibox.lock (one-time, idempotent).
    migrate_legacy_lock_files(Path::new("."))?;
    migrate_aibox_toml_structure(Path::new("."))?;
    migrate_retired_addons(Path::new("."))?;
    migrate_retired_addon_tools(Path::new("."))?;
    migrate_misplaced_addon_tools(Path::new("."))?;
    check_and_generate_migration_in(Path::new("."))?;
    ensure_processkit_section_in(Path::new("."))?;
    // Migrate old processkit runtime settings out of [context] (processkit v0.8.0+).
    migrate_processkit_context_settings(Path::new("."))?;
    refresh_generated_aibox_toml_comments(Path::new("."))?;
    Ok(())
}

/// Remove addon sections that were intentionally retired from the aibox
/// catalog. This runs before strict config loading and standardization so old
/// derived projects keep applying instead of carrying inert addon selections.
pub fn migrate_retired_addons(root: &Path) -> Result<()> {
    let path = root.join("aibox.toml");
    if !path.is_file() {
        return Ok(());
    }

    let raw =
        fs::read_to_string(&path).with_context(|| format!("Failed to read {}", path.display()))?;
    let mut doc: toml_edit::DocumentMut = raw
        .parse()
        .with_context(|| format!("Failed to parse {} with toml_edit", path.display()))?;

    let retired_addons = ["yazi-omp"];
    let mut removed = Vec::new();

    for addon_name in retired_addons {
        let removed_addon = doc
            .get_mut("addons")
            .and_then(|item| item.as_table_mut())
            .and_then(|addons| addons.remove(addon_name));

        if removed_addon.is_some() {
            removed.push(addon_name);
        }
    }

    if removed.is_empty() {
        return Ok(());
    }

    fs::write(&path, keep_user_comments(&raw, doc.to_string()))
        .with_context(|| format!("Failed to write {}", path.display()))?;
    output::ok(&format!(
        "Removed retired addon section(s) ({})",
        removed.join(", ")
    ));

    Ok(())
}

/// Remove tool entries that belonged to older addon catalogs but no longer map
/// to an installable switch.
///
/// This runs before strict config loading. Without it, generated-comment refresh
/// can fail after a version bump before `--standardize-config` has a chance to
/// rewrite the file. Keep this list intentionally narrow: genuinely unknown
/// user-defined tool keys should still fail validation.
pub fn migrate_retired_addon_tools(root: &Path) -> Result<()> {
    let path = root.join("aibox.toml");
    if !path.is_file() {
        return Ok(());
    }

    let raw =
        fs::read_to_string(&path).with_context(|| format!("Failed to read {}", path.display()))?;
    let mut doc: toml_edit::DocumentMut = raw
        .parse()
        .with_context(|| format!("Failed to parse {} with toml_edit", path.display()))?;

    let retired_tools = [("preview-enhanced", "imagemagick")];
    let mut removed = Vec::new();

    for (addon_name, tool_name) in retired_tools {
        let removed_tool = doc
            .get_mut("addons")
            .and_then(|item| item.get_mut(addon_name))
            .and_then(|item| item.get_mut("tools"))
            .and_then(|item| item.as_table_mut())
            .and_then(|tools| tools.remove(tool_name));

        if removed_tool.is_some() {
            removed.push(format!("{addon_name}.{tool_name}"));
        }
    }

    if removed.is_empty() {
        return Ok(());
    }

    fs::write(&path, keep_user_comments(&raw, doc.to_string()))
        .with_context(|| format!("Failed to write {}", path.display()))?;
    output::ok(&format!(
        "Removed retired addon tool entries ({})",
        removed.join(", ")
    ));

    Ok(())
}

/// Move tool entries that older generated configs placed under the wrong
/// addon section into the addon that owns the tool in the current catalog.
///
/// This runs before comment refresh and strict config loading. Without it,
/// moved tool entries fail validation before aibox can re-render generated
/// configs into the current addon-owner shape. A tool is moved only when the
/// current addon catalog has exactly one other owner for that tool name.
pub fn migrate_misplaced_addon_tools(root: &Path) -> Result<()> {
    let path = root.join("aibox.toml");
    if !path.is_file() {
        return Ok(());
    }
    if crate::addon_loader::all_addons().is_empty() {
        return Ok(());
    }

    let raw =
        fs::read_to_string(&path).with_context(|| format!("Failed to read {}", path.display()))?;
    let mut doc: toml_edit::DocumentMut = raw
        .parse()
        .with_context(|| format!("Failed to parse {} with toml_edit", path.display()))?;

    let known_tools_by_addon: BTreeMap<String, BTreeSet<String>> =
        crate::addon_loader::all_addons()
            .iter()
            .map(|addon| {
                (
                    addon.name.clone(),
                    addon
                        .tools
                        .iter()
                        .map(|tool| tool.name.clone())
                        .collect::<BTreeSet<_>>(),
                )
            })
            .collect();

    let Some(addons) = doc.get("addons").and_then(|item| item.as_table()) else {
        return Ok(());
    };

    let mut moves = Vec::new();
    for (addon_name, addon_item) in addons.iter() {
        let Some(current_tools) = known_tools_by_addon.get(addon_name) else {
            continue;
        };
        let Some(tools) = addon_item.get("tools").and_then(|item| item.as_table()) else {
            continue;
        };

        for (tool_name, tool_item) in tools.iter() {
            if current_tools.contains(tool_name) {
                continue;
            }

            let owners: Vec<&str> = known_tools_by_addon
                .iter()
                .filter_map(|(candidate_addon, candidate_tools)| {
                    (candidate_addon != addon_name && candidate_tools.contains(tool_name))
                        .then_some(candidate_addon.as_str())
                })
                .collect();
            if let [owner] = owners.as_slice() {
                moves.push((
                    addon_name.to_string(),
                    (*owner).to_string(),
                    tool_name.to_string(),
                    tool_item.clone(),
                ));
            }
        }
    }

    if moves.is_empty() {
        return Ok(());
    }

    let mut moved = Vec::new();
    for (from_addon, to_addon, tool_name, tool_item) in moves {
        let target_has_tool = doc
            .get("addons")
            .and_then(|item| item.get(&to_addon))
            .and_then(|item| item.get("tools"))
            .and_then(|item| item.as_table())
            .is_some_and(|tools| tools.contains_key(&tool_name));

        if !target_has_tool {
            if !doc["addons"]
                .as_table()
                .is_some_and(|table| table.contains_key(&to_addon))
            {
                doc["addons"][&to_addon] = toml_edit::table();
            }
            if !doc["addons"][&to_addon]
                .as_table()
                .is_some_and(|table| table.contains_key("tools"))
            {
                doc["addons"][&to_addon]["tools"] = toml_edit::table();
            }
            doc["addons"][&to_addon]["tools"][&tool_name] = tool_item;
        }

        if let Some(source_tools) = doc
            .get_mut("addons")
            .and_then(|item| item.get_mut(&from_addon))
            .and_then(|item| item.get_mut("tools"))
            .and_then(|item| item.as_table_mut())
        {
            source_tools.remove(&tool_name);
        }
        moved.push(format!("{}: {} -> {}", tool_name, from_addon, to_addon));
    }

    fs::write(&path, keep_user_comments(&raw, doc.to_string()))
        .with_context(|| format!("Failed to write {}", path.display()))?;
    output::ok(&format!(
        "Migrated addon tool ownership ({})",
        moved.join(", ")
    ));

    Ok(())
}

/// Safely upgrade `aibox.toml` from the legacy `[aibox].version/base` shape to
/// the current Kubernetes-like object header plus `[image]` section. The merge
/// uses `toml_edit` so comments and unrelated formatting survive.
pub fn migrate_aibox_toml_structure(root: &Path) -> Result<()> {
    let path = root.join("aibox.toml");
    if !path.is_file() {
        return Ok(());
    }

    let raw =
        fs::read_to_string(&path).with_context(|| format!("Failed to read {}", path.display()))?;
    // BACK-20260514-CrispCedar (v0.26.2 hotfix): tolerate duplicate single-
    // bracket table headers. A common user workflow is to append an override
    // block like `[customization.tmux.status.labels]\naibox_log = "X"` to a
    // canonical aibox.toml that already declares the same section — TOML's
    // strict spec rejects that, breaking `aibox apply`. Pre-normalize the raw
    // text so duplicates merge (last-write-wins on colliding keys) before
    // handing it to toml_edit's strict parser. Array-of-tables (`[[…]]`) are
    // left alone since they are legitimately repeatable.
    let original = raw;
    let (raw, merged_table_headers) = merge_duplicate_table_blocks(&original);
    if !merged_table_headers.is_empty() {
        let preview: Vec<String> = merged_table_headers.iter().take(3).cloned().collect();
        let suffix = if merged_table_headers.len() > 3 {
            format!(", … {} more", merged_table_headers.len() - 3)
        } else {
            String::new()
        };
        output::warn(&format!(
            "aibox.toml had {} duplicate table header(s); merged in-place (last-write-wins): {}{}",
            merged_table_headers.len(),
            preview.join(", "),
            suffix,
        ));
    }
    let mut doc: toml_edit::DocumentMut = raw
        .parse()
        .with_context(|| format!("Failed to parse {} with toml_edit", path.display()))?;

    let mut changed = false;
    if !doc.contains_key("apiVersion") {
        doc["apiVersion"] = toml_edit::value("aibox.projectious.work/v1");
        changed = true;
    }
    if !doc.contains_key("kind") {
        doc["kind"] = toml_edit::value("Workspace");
        changed = true;
    }
    if !doc.contains_key("metadata") || !doc["metadata"].is_table() {
        doc["metadata"] = toml_edit::table();
        changed = true;
    }
    let metadata_name_missing = doc["metadata"]
        .as_table()
        .map(|table| !table.contains_key("name"))
        .unwrap_or(true);
    if metadata_name_missing {
        let name = doc
            .get("container")
            .and_then(|item| item.get("name"))
            .and_then(|item| item.as_str())
            .filter(|s| !s.is_empty())
            .unwrap_or("aibox");
        doc["metadata"]["name"] = toml_edit::value(name);
        changed = true;
    }

    if !doc.contains_key("aibox") || !doc["aibox"].is_table() {
        doc["aibox"] = toml_edit::table();
        changed = true;
    }
    let aibox_profile_missing = doc["aibox"]
        .as_table()
        .map(|table| !table.contains_key("profile"))
        .unwrap_or(true);
    if aibox_profile_missing {
        doc["aibox"]["profile"] = toml_edit::value("human-dev");
        changed = true;
    }

    if !doc.contains_key("image") || !doc["image"].is_table() {
        doc["image"] = toml_edit::table();
        changed = true;
    }

    let legacy_version = doc["aibox"]
        .get("version")
        .and_then(|item| item.as_str())
        .map(str::to_string);
    let legacy_base = doc["aibox"]
        .get("base")
        .and_then(|item| item.as_str())
        .map(str::to_string);

    let image_version_was_missing = doc["image"]
        .as_table()
        .map(|table| !table.contains_key("version"))
        .unwrap_or(true);
    if image_version_was_missing {
        doc["image"]["version"] = toml_edit::value(legacy_version.as_deref().unwrap_or("latest"));
        changed = true;
    }
    let image_base_was_missing = doc["image"]
        .as_table()
        .map(|table| !table.contains_key("base"))
        .unwrap_or(true);
    if image_base_was_missing {
        doc["image"]["base"] = toml_edit::value(legacy_base.as_deref().unwrap_or("debian"));
        changed = true;
    }

    let image_version_after = doc["image"]
        .get("version")
        .and_then(|item| item.as_str())
        .unwrap_or("")
        .to_string();
    let image_base_after = doc["image"]
        .get("base")
        .and_then(|item| item.as_str())
        .unwrap_or("")
        .to_string();

    if let Some(aibox) = doc["aibox"].as_table_mut() {
        if let Some(version) = legacy_version {
            if image_version_was_missing || version == image_version_after {
                aibox.remove("version");
                changed = true;
            } else {
                output::warn(
                    "aibox.toml has both [aibox].version and [image].version with different values; leaving legacy key in place",
                );
            }
        }
        if let Some(base) = legacy_base {
            if image_base_was_missing || base == image_base_after {
                aibox.remove("base");
                changed = true;
            } else {
                output::warn(
                    "aibox.toml has both [aibox].base and [image].base with different values; leaving legacy key in place",
                );
            }
        }
    }

    if changed {
        let rendered = hoist_aibox_object_tables(doc.to_string(), &doc);
        let rendered = keep_user_comments(&original, rendered);
        fs::write(&path, rendered)
            .with_context(|| format!("Failed to write {}", path.display()))?;
        output::ok("Merged aibox.toml into current config structure");
    }

    Ok(())
}

/// Pre-normalize duplicate single-bracket table headers in raw TOML text so
/// `toml_edit::DocumentMut::parse()` can ingest the file without throwing
/// "invalid table header / duplicate key". For each `[a.b.c]` header that
/// appears more than once at top level this:
///
/// 1. Keeps the first occurrence's position, header line, and body lines.
/// 2. For every later duplicate, parses simple `key = …` lines and either
///    replaces a matching key in the first block (last-write-wins) or
///    appends a new key. Comments and blank lines from later duplicates are
///    discarded — comments live with the canonical first occurrence.
/// 3. Drops the duplicate header and its body from the output.
///
/// Returns `(normalized_text, deduplicated_headers)`. Array-of-tables
/// (`[[…]]`) headers are deliberately untouched — TOML allows them to repeat.
/// Clean files with no duplicates pass through byte-identical.
///
/// Real-world driver: a user appending `[customization.tmux.status.labels]`
/// to a canonical `aibox.toml` (which already declares the same section)
/// previously broke `aibox apply` with a parse error. This is the BACK-
/// 20260514-CrispCedar (v0.26.2 hotfix) tolerance step.
fn merge_duplicate_table_blocks(raw: &str) -> (String, Vec<String>) {
    use std::collections::BTreeMap;

    struct Block {
        // Header line WITH its trailing newline; empty for the prelude block.
        header_line: String,
        // Empty when this block is the prelude or an array-of-tables header.
        header_norm: String,
        // Body lines, each WITHOUT the trailing newline (we re-add on emit).
        body: Vec<String>,
    }

    let mut blocks: Vec<Block> = vec![Block {
        header_line: String::new(),
        header_norm: String::new(),
        body: Vec::new(),
    }];

    for line in raw.split_inclusive('\n') {
        // Strip the trailing newline for header/key detection only.
        let stripped = line.strip_suffix('\n').unwrap_or(line);
        if let Some(header) = parse_table_header_line(stripped) {
            blocks.push(Block {
                header_line: line.to_string(),
                header_norm: header,
                body: Vec::new(),
            });
        } else {
            blocks.last_mut().unwrap().body.push(stripped.to_string());
        }
    }

    // Pass 2: collect duplicate (first_idx, dup_idx, header) triples.
    let mut first_idx: BTreeMap<String, usize> = BTreeMap::new();
    let mut duplicates: Vec<(String, usize, usize)> = Vec::new();
    for (i, block) in blocks.iter().enumerate() {
        if block.header_norm.is_empty() {
            continue;
        }
        match first_idx.get(&block.header_norm) {
            None => {
                first_idx.insert(block.header_norm.clone(), i);
            }
            Some(&first) => duplicates.push((block.header_norm.clone(), first, i)),
        }
    }

    if duplicates.is_empty() {
        return (raw.to_string(), Vec::new());
    }

    // Pass 3: merge each duplicate's simple key=value lines into the first
    // occurrence's body. Discard comments and blank lines from duplicates.
    let mut deduped_headers: Vec<String> = Vec::new();
    let mut dropped: std::collections::BTreeSet<usize> = std::collections::BTreeSet::new();
    for (header, first, dup) in duplicates {
        if !deduped_headers.contains(&header) {
            deduped_headers.push(header);
        }
        let dup_body = std::mem::take(&mut blocks[dup].body);
        for line in dup_body {
            let Some(key) = parse_simple_key(&line) else {
                continue;
            };
            let first_body = &mut blocks[first].body;
            let mut replaced = false;
            for existing in first_body.iter_mut() {
                if parse_simple_key(existing).as_deref() == Some(&key) {
                    *existing = line.clone();
                    replaced = true;
                    break;
                }
            }
            if !replaced {
                first_body.push(line);
            }
        }
        dropped.insert(dup);
    }

    // Pass 4: emit. Drop the merged-away blocks entirely.
    let mut out = String::new();
    for (i, block) in blocks.iter().enumerate() {
        if dropped.contains(&i) {
            continue;
        }
        out.push_str(&block.header_line);
        for line in &block.body {
            out.push_str(line);
            out.push('\n');
        }
    }
    // Preserve input's trailing-newline policy: if input had none, drop ours.
    if !raw.ends_with('\n') && out.ends_with('\n') {
        out.pop();
    }
    (out, deduped_headers)
}

/// Recognise a single-bracket TOML table header (`[a.b.c]`). Returns the
/// normalized inner path. Ignores array-of-tables (`[[…]]`) and anything
/// inside a quoted string or with trailing junk other than a comment.
fn parse_table_header_line(line: &str) -> Option<String> {
    let trimmed = line.trim();
    // Strip a trailing comment ONLY when it sits after a bracket-closer; the
    // simple `find('#')` approach is fine here because legitimate aibox.toml
    // headers never embed `#` in the path.
    let without_comment = match trimmed.find('#') {
        Some(idx) => trimmed[..idx].trim_end(),
        None => trimmed,
    };
    if !without_comment.starts_with('[') || !without_comment.ends_with(']') {
        return None;
    }
    // Array-of-tables: legitimately repeatable. Skip.
    if without_comment.starts_with("[[") {
        return None;
    }
    let inner = &without_comment[1..without_comment.len() - 1];
    // A real single-bracket header never contains `[` or `]`; reject anything
    // that does to avoid mis-classifying inline arrays or malformed input.
    if inner.contains('[') || inner.contains(']') {
        return None;
    }
    Some(inner.trim().to_string())
}

/// Extract the bare key from a `key = value` line. Returns None for comments,
/// blank lines, multi-line continuations, or anything that doesn't look like
/// a bare-identifier assignment. Conservative on purpose: when in doubt the
/// merger leaves the line attached to its original block.
fn parse_simple_key(line: &str) -> Option<String> {
    let trimmed = line.trim();
    if trimmed.is_empty() || trimmed.starts_with('#') {
        return None;
    }
    let eq_idx = trimmed.find('=')?;
    let lhs = trimmed[..eq_idx].trim();
    if lhs.is_empty()
        || !lhs
            .chars()
            .all(|c| c.is_ascii_alphanumeric() || c == '_' || c == '-' || c == '.')
    {
        return None;
    }
    Some(lhs.to_string())
}

fn hoist_aibox_object_tables(rendered: String, doc: &toml_edit::DocumentMut) -> String {
    let metadata_name = doc["metadata"]
        .get("name")
        .and_then(|item| item.as_str())
        .unwrap_or("aibox");
    let image_version = doc["image"]
        .get("version")
        .and_then(|item| item.as_str())
        .unwrap_or("latest");
    let image_base = doc["image"]
        .get("base")
        .and_then(|item| item.as_str())
        .unwrap_or("debian");

    let without_metadata = remove_known_table_block(&rendered, "metadata", &["name"]);
    let without_image = remove_known_table_block(&without_metadata, "image", &["version", "base"]);
    let insert = format!(
        "[metadata]\nname = \"{}\"\n\n[image]\nversion = \"{}\"\nbase = \"{}\"\n\n",
        metadata_name, image_version, image_base
    );

    insert_after_table(&without_image, "aibox", &insert)
}

fn remove_known_table_block(input: &str, table: &str, keys: &[&str]) -> String {
    let mut out = Vec::new();
    let mut skipping = false;
    // Comments inside the block go with it: `keep_user_comments` puts them
    // back. Comments behind its last key stay, with the blank lines around
    // them.
    let mut pending: Vec<&str> = Vec::new();

    for line in input.lines() {
        let trimmed = line.trim();
        if parse_table_header_line(line).as_deref() == Some(table) {
            skipping = true;
            continue;
        }

        if skipping {
            if trimmed.is_empty() || trimmed.starts_with('#') {
                pending.push(line);
                continue;
            }
            if trimmed.starts_with('[') {
                skipping = false;
                keep_commented(&mut pending, &mut out);
                out.push(line);
                continue;
            }
            let is_known_key = keys.iter().any(|key| {
                trimmed.starts_with(&format!("{key} "))
                    || trimmed.starts_with(&format!("{key}="))
                    || trimmed.starts_with(&format!("{key}\t"))
            });
            if is_known_key {
                pending.clear();
                continue;
            }
            skipping = false;
            keep_commented(&mut pending, &mut out);
        }

        out.push(line);
    }
    keep_commented(&mut pending, &mut out);

    let mut rendered = out.join("\n");
    if input.ends_with('\n') {
        rendered.push('\n');
    }
    rendered
}

/// Move the held-back lines to `out` if they hold more than blank lines.
fn keep_commented<'a>(pending: &mut Vec<&'a str>, out: &mut Vec<&'a str>) {
    if pending.iter().any(|line| !line.trim().is_empty()) {
        out.append(pending);
    }
    pending.clear();
}

fn insert_after_table(input: &str, table: &str, insert: &str) -> String {
    let lines: Vec<&str> = input.lines().collect();
    let Some(start) = lines
        .iter()
        .position(|line| parse_table_header_line(line).as_deref() == Some(table))
    else {
        let mut rendered = String::new();
        rendered.push_str(insert);
        rendered.push_str(input);
        return rendered;
    };

    let mut end = lines.len();
    for (idx, line) in lines.iter().enumerate().skip(start + 1) {
        if line.trim().starts_with('[') {
            end = idx;
            break;
        }
    }

    let mut out = Vec::new();
    out.extend_from_slice(&lines[..end]);
    while out.last().is_some_and(|line| line.trim().is_empty()) {
        out.pop();
    }
    out.push("");
    out.extend(insert.trim_end().lines());
    out.push("");
    out.extend_from_slice(&lines[end..]);

    let mut rendered = out.join("\n");
    if input.ends_with('\n') {
        rendered.push('\n');
    }
    rendered
}

/// Refresh older generated `aibox.toml` files into the current commented
/// template. This deliberately only rewrites files that look aibox-generated
/// and schema-clean so user-authored unknown keys are not discarded by serde.
pub fn refresh_generated_aibox_toml_comments(root: &Path) -> Result<()> {
    let path = root.join("aibox.toml");
    if !path.is_file() {
        return Ok(());
    }

    let raw =
        fs::read_to_string(&path).with_context(|| format!("Failed to read {}", path.display()))?;
    if !should_refresh_generated_aibox_toml_comments(&raw) {
        return Ok(());
    }

    let mismatches = crate::config::AiboxConfig::schema_mismatches(&raw).with_context(|| {
        format!(
            "Failed to validate {} before comment refresh",
            path.display()
        )
    })?;
    if !mismatches.is_empty() {
        output::warn(
            "Skipped aibox.toml comment refresh because schema has unknown keys; run `aibox doctor` for details",
        );
        return Ok(());
    }

    let config = crate::config::AiboxConfig::load(&path)
        .with_context(|| format!("Failed to load {} for comment refresh", path.display()))?;
    let mut config = config;
    preserve_explicit_customization_theme(&raw, &mut config).with_context(|| {
        format!(
            "Failed to preserve explicit theme from {} before comment refresh",
            path.display()
        )
    })?;
    let rendered = crate::container::serialize_config_with_comments(&config);
    let rendered = keep_user_comments(&raw, rendered);
    if rendered != raw {
        fs::write(&path, rendered)
            .with_context(|| format!("Failed to write {}", path.display()))?;
        output::ok("Refreshed aibox.toml comments and option catalog");
    }

    Ok(())
}

/// Force-render `aibox.toml` through the current canonical commented config
/// template. This is intentionally opt-in: unlike the generated-comment
/// refresh above, it rewrites any schema-clean config into the current grouped
/// structure and drops stale generated comments/ordering.
pub fn standardize_aibox_toml(root: &Path) -> Result<()> {
    standardize_aibox_toml_file(&root.join("aibox.toml"))
}

pub fn standardize_aibox_toml_file(path: &Path) -> Result<()> {
    if !path.is_file() {
        return Ok(());
    }

    let raw =
        fs::read_to_string(path).with_context(|| format!("Failed to read {}", path.display()))?;
    let mismatches = crate::config::AiboxConfig::schema_mismatches(&raw).with_context(|| {
        format!(
            "Failed to validate {} before config standardization",
            path.display()
        )
    })?;
    if !mismatches.is_empty() {
        anyhow::bail!(
            "Cannot standardize {} because it contains unknown schema keys:\n  - {}",
            path.display(),
            mismatches.join("\n  - ")
        );
    }

    let mut config = crate::config::AiboxConfig::load(path).with_context(|| {
        format!(
            "Failed to load {} for config standardization",
            path.display()
        )
    })?;
    preserve_explicit_customization_theme(&raw, &mut config).with_context(|| {
        format!(
            "Failed to preserve explicit theme from {} before config standardization",
            path.display()
        )
    })?;
    if config.processkit_enabled() && config.skills.include.is_empty() {
        config.skills.include = crate::processkit_vocab::STANDARD_PROCESSKIT_SKILLS
            .iter()
            .map(|skill| (*skill).to_string())
            .collect();
    }
    let rendered = crate::container::serialize_config_with_comments(&config);
    let rendered = keep_user_comments(&raw, rendered);
    if rendered != raw {
        fs::write(path, rendered).with_context(|| format!("Failed to write {}", path.display()))?;
        output::ok("Standardized aibox.toml into the current config structure");
    } else {
        output::ok("aibox.toml already matches the current config structure");
    }

    Ok(())
}

/// Preserve the theme family (and variant) from the raw TOML string into the
/// loaded config, overriding what serde deserialized. This guards against any
/// edge case where the full AiboxConfig deserialization path might drop the
/// explicit user choice (e.g. when only one of [appearance]/[customization] is
/// present and serde aliases behave unexpectedly).
///
/// With the custom `CustomizationSection` deserializer this function is mostly
/// redundant, but it is kept as a belt-and-suspenders guard.
fn preserve_explicit_customization_theme(
    raw: &str,
    config: &mut crate::config::AiboxConfig,
) -> Result<()> {
    if let Some((family, legacy, variant)) = explicit_customization_theme_parts(raw)? {
        config.customization.theme = family;
        config.customization.legacy_theme = legacy;
        if variant.is_some() {
            config.customization.variant = variant;
        }
    }
    Ok(())
}

/// Resolved customization theme parts: (family, legacy_concrete, variant_string).
type ThemeParts = (
    crate::config::ThemeFamily,
    Option<crate::config::Theme>,
    Option<String>,
);

/// Parse the raw theme string from `[customization]` or `[appearance]` in the
/// TOML document and return `(ThemeFamily, Option<Theme>, Option<String>)`.
///
/// Returns `None` if neither table has a `theme` key.
fn explicit_customization_theme_parts(raw: &str) -> Result<Option<ThemeParts>> {
    let doc: toml_edit::DocumentMut = raw
        .parse()
        .with_context(|| "Failed to parse aibox.toml with toml_edit")?;

    for table in ["customization", "appearance"] {
        let Some(theme_str) = doc
            .get(table)
            .and_then(|item| item.get("theme"))
            .and_then(|item| item.as_str())
        else {
            continue;
        };

        // Parse explicit variant field, if present.
        let explicit_variant = doc
            .get(table)
            .and_then(|item| item.get("variant"))
            .and_then(|item| item.as_str())
            .map(|s| s.to_string());

        if let Ok(family) = crate::config::ThemeFamily::from_str(theme_str, true) {
            return Ok(Some((family, None, explicit_variant)));
        } else if let Ok(concrete) = crate::config::Theme::from_str(theme_str, true) {
            let family = crate::config::family_of(&concrete);
            let variant = crate::config::variant_name_of(&concrete).map(|s| s.to_string());
            return Ok(Some((family, Some(concrete), variant.or(explicit_variant))));
        } else {
            return Err(anyhow::anyhow!(
                "invalid theme in [{table}].theme: \"{}\"",
                theme_str
            ));
        }
    }

    Ok(None)
}

fn should_refresh_generated_aibox_toml_comments(raw: &str) -> bool {
    should_refresh_generated_aibox_toml_comments_for_catalog(
        raw,
        &crate::addon_loader::catalog_fingerprint(),
    )
}

fn should_refresh_generated_aibox_toml_comments_for_catalog(
    raw: &str,
    expected_catalog_fingerprint: &str,
) -> bool {
    let expected_catalog_marker =
        format!("# Addon catalog fingerprint: {expected_catalog_fingerprint}");
    let generated_header = raw.contains("# aibox.toml — single source of truth")
        || raw.contains("# [addons] — language runtimes and tool bundles");
    generated_header
        && (!raw.contains("# Addon catalog — uncomment/comment one block header")
            || !raw.contains(&expected_catalog_marker)
            || !raw.contains("# Skill catalog — uncomment/comment one line")
            || !raw.contains("[customization.tmux.title]")
            || !raw.contains("disable a default-on tool")
            || raw.contains("config_schema =")
            || raw.contains("[metadata]")
            || raw.contains("[image]")
            || raw.contains("[context]")
            || raw.contains("[agents]")
            || raw.contains("[audio]")
            || raw.contains("[mcp.gateway]")
            || raw.contains("include = [")
            || raw.contains("exclude = [")
            || raw.contains("# Complete addon catalog")
            || raw.contains("aibox addon list")
            || raw.contains("aibox addon info")
            || raw.contains("aibox addon add")
            || raw.contains("run `aibox sync`")
            || raw.contains("`aibox sync`"))
}

/// One-time hard-cut migration: if a legacy `.aibox-version` file still exists,
/// read `aibox.lock` (which upgrades the flat shape automatically), write back
/// the sectioned format, and delete `.aibox-version`. Idempotent once the file
/// is gone.
pub fn migrate_legacy_lock_files(root: &Path) -> Result<()> {
    let version_file = root.join(".aibox-version");
    if !version_file.exists() {
        return Ok(());
    }

    // read_lock already upgrades the legacy flat shape in memory, recovering
    // cli_version from the sibling .aibox-version.
    match crate::lock::read_lock(root)? {
        Some(lock) => {
            // Write back the sectioned shape to persist the upgrade.
            crate::lock::write_lock(root, &lock)
                .context("Failed to write upgraded aibox.lock during legacy migration")?;
        }
        None => {
            // Lock is absent — nothing to upgrade; just drop the orphan file.
        }
    }

    fs::remove_file(&version_file).context("Failed to remove legacy .aibox-version")?;
    output::ok("Migrated: .aibox-version absorbed into aibox.lock");

    Ok(())
}

/// Check for version mismatch and generate migration document if needed.
/// Operates relative to the given `root` directory.
fn check_and_generate_migration_in(root: &Path) -> Result<()> {
    // Read aibox.lock — if absent this is a fresh project, no migration needed.
    let lock = match crate::lock::read_lock(root)? {
        Some(l) => l,
        None => return Ok(()),
    };

    let stored_version = lock.aibox.cli_version.clone();

    // Load aibox.toml once; extract both the target CLI version and the
    // processkit version. Falls back gracefully if the file is absent.
    let config = crate::config::AiboxConfig::load(&root.join("aibox.toml")).ok();

    // Prefer the version declared in aibox.toml when it is a concrete semver
    // (not "latest", "unset", or empty). This handles repos where maintain.sh
    // release skipped the Cargo.toml bump.
    let current_version: String = {
        let toml_ver = config
            .as_ref()
            .map(|c| c.aibox.version.as_str())
            .unwrap_or("");
        if toml_ver.is_empty() || toml_ver == "latest" || toml_ver == "unset" {
            env!("CARGO_PKG_VERSION").to_string()
        } else {
            toml_ver.to_string()
        }
    };

    // Empty means the lock was just promoted from legacy without a recoverable
    // cli_version — treat as "no known version", skip migration this cycle.
    if stored_version.is_empty() || stored_version == current_version {
        return Ok(());
    }

    if config.as_ref().is_some_and(|c| !c.processkit_enabled()) {
        let mut updated_lock = lock;
        updated_lock.aibox.cli_version = current_version;
        crate::lock::write_lock(root, &updated_lock)
            .context("Failed to update aibox.lock after migration check")?;
        return Ok(());
    }

    output::info(&format!(
        "Version change detected: {} \u{2192} {}",
        stored_version, current_version
    ));

    // Read the desired processkit version from aibox.toml (what sync will install).
    // The lock holds the old installed version; the config holds the target.
    let config_pk_version: Option<String> = config.and_then(|c| {
        let v = c.processkit.version;
        if v.is_empty() || v == "unset" {
            None
        } else {
            Some(v)
        }
    });

    // Generate migration document, passing processkit info for context.
    generate_migration_doc(
        root,
        &stored_version,
        &current_version,
        lock.processkit.as_ref(),
        config_pk_version.as_deref(),
    )?;

    // Update lock with new cli_version. synced_at is left unchanged here;
    // cmd_sync updates it when it writes the full lock after install.
    let mut updated_lock = lock;
    updated_lock.aibox.cli_version = current_version;
    crate::lock::write_lock(root, &updated_lock)
        .context("Failed to update aibox.lock after migration check")?;

    Ok(())
}

/// Generate a migration document at
/// `{root}/context/migrations/YYYYMMDD_HHMM_{from}-to-{to}.md`.
fn generate_migration_doc(
    root: &Path,
    from: &str,
    to: &str,
    pk: Option<&crate::lock::ProcessKitLockSection>,
    config_pk_version: Option<&str>,
) -> Result<()> {
    let migrations_dir = root.join("context").join("migrations");
    fs::create_dir_all(&migrations_dir).context("Failed to create context/migrations/")?;

    let datetime_slug = chrono_free_datetime_slug();
    let filename = format!("{}_{}-to-{}.md", datetime_slug, from, to);
    let filepath = migrations_dir.join(&filename);

    // Don't overwrite existing migration docs (user may have edited status)
    if filepath.exists() {
        output::info(&format!(
            "Migration document {} already exists, skipping",
            filename
        ));
        return Ok(());
    }

    let date = chrono_free_date();
    let content = format_migration_doc(from, to, &date, pk, config_pk_version);

    fs::write(&filepath, content)
        .with_context(|| format!("Failed to write migration document {}", filename))?;

    output::ok(&format!(
        "Generated migration document: context/migrations/{}",
        filename
    ));
    output::warn("Review the migration document with your AI agent before proceeding");

    Ok(())
}

/// Get the current date for display in document bodies (`YYYY-MM-DD`).
fn chrono_free_date() -> String {
    std::process::Command::new("date")
        .arg("+%Y-%m-%d")
        .output()
        .ok()
        .and_then(|o| String::from_utf8(o.stdout).ok())
        .map(|s| s.trim().to_string())
        .unwrap_or_else(|| "unknown".to_string())
}

/// Get a sortable datetime slug for migration filenames (`YYYYMMDD_HHMM`).
fn chrono_free_datetime_slug() -> String {
    std::process::Command::new("date")
        .arg("+%Y%m%d_%H%M")
        .output()
        .ok()
        .and_then(|o| String::from_utf8(o.stdout).ok())
        .map(|s| s.trim().to_string())
        .unwrap_or_else(|| "00000000_0000".to_string())
}

// ---------------------------------------------------------------------------
// Migration registry — version-specific migration knowledge
// ---------------------------------------------------------------------------

/// A known migration entry with specific breaking changes and action items.
struct MigrationEntry {
    from: &'static str,
    to: &'static str,
    breaking_changes: &'static [&'static str],
    action_items: &'static [&'static str],
}

/// Registry of known migrations with version-specific details.
static KNOWN_MIGRATIONS: &[MigrationEntry] = &[MigrationEntry {
    from: "0.17.4",
    to: "0.17.5",
    breaking_changes: &[
        "processkit v0.8.0 restructured its `src/` directory (GrandLily layout). \
             The live install destinations are unchanged — existing project `context/` \
             directories are unaffected. Only the aibox installer needed updating.",
    ],
    action_items: &[
        "No `aibox.toml` changes required — the installer handles both v0.7.0 and v0.8.0 layouts transparently",
        "If pinning processkit in `[processkit].version`, update to `v0.8.0` for the latest content",
    ],
}];

/// Find a known migration entry for the given version pair.
fn find_known_migration(from: &str, to: &str) -> Option<&'static MigrationEntry> {
    KNOWN_MIGRATIONS
        .iter()
        .find(|m| m.from == from && m.to == to)
}

// ---------------------------------------------------------------------------
// Document formatting
// ---------------------------------------------------------------------------

/// Enumerate every semver version strictly between `from` (exclusive) and
/// `to` (inclusive), in ascending order. Parses `major.minor.patch` integers.
/// If parsing fails or `from >= to`, returns `vec![to.to_string()]`.
fn intermediate_versions(from: &str, to: &str) -> Vec<String> {
    fn parse_semver(s: &str) -> Option<(u64, u64, u64)> {
        let s = s.strip_prefix('v').unwrap_or(s);
        let mut parts = s.splitn(3, '.');
        let major = parts.next()?.parse::<u64>().ok()?;
        let minor = parts.next()?.parse::<u64>().ok()?;
        let patch = parts.next()?.parse::<u64>().ok()?;
        Some((major, minor, patch))
    }

    let (Some(from_v), Some(to_v)) = (parse_semver(from), parse_semver(to)) else {
        return vec![to.to_string()];
    };

    if from_v >= to_v {
        return vec![to.to_string()];
    }

    let (fmaj, fmin, fpatch) = from_v;
    let (tmaj, tmin, tpatch) = to_v;

    // Only enumerate patch-level increments within the same major.minor range.
    // For cross-minor or cross-major jumps, just return the target version to
    // keep the list manageable.
    if fmaj == tmaj && fmin == tmin {
        ((fpatch + 1)..=tpatch)
            .map(|patch| format!("{}.{}.{}", fmaj, fmin, patch))
            .collect()
    } else {
        vec![to.to_string()]
    }
}

/// Format the full migration document content.
fn format_migration_doc(
    from: &str,
    to: &str,
    date: &str,
    pk: Option<&crate::lock::ProcessKitLockSection>,
    config_pk_version: Option<&str>,
) -> String {
    let known = find_known_migration(from, to);

    // Build breaking changes block.
    let breaking_changes = if let Some(entry) = known {
        let mut lines: Vec<String> = entry
            .breaking_changes
            .iter()
            .map(|c| format!("- {}", c))
            .collect();
        // Append version-specific action items into the breaking changes section.
        if !entry.action_items.is_empty() {
            lines.push(String::new());
            lines.push("**Required actions for this upgrade:**".to_string());
            for item in entry.action_items {
                lines.push(format!("- {}", item));
            }
        }
        lines.join("\n")
    } else {
        // Prefer the compat table: every released intermediate gets a bullet
        // with its processkit pairing and release note. This is what makes
        // cross-version jumps visible — instead of one link to the target
        // release, the agent and owner see per-version breaking changes.
        let entries = crate::compat::entries_in_range(from, to);
        if !entries.is_empty() {
            let bullets: Vec<String> = entries
                .iter()
                .map(|e| {
                    format!(
                        "- **v{v}** (processkit {pk}): {note}\n  <https://github.com/projectious-work/aibox/releases/tag/v{v}>",
                        v = e.aibox_version,
                        pk = e.processkit_version,
                        note = e.note,
                    )
                })
                .collect();
            format!(
                "Every release between v{from} and v{to} is listed below.                  Review each; treat entries tagged as breaking as action items.\n\n{list}",
                from = from,
                to = to,
                list = bullets.join("\n")
            )
        } else {
            // Fallback: arithmetic enumeration (same-major.minor patch jumps)
            // when the compat table is silent on this range — e.g. local
            // pre-release builds or a version older than the table starts at.
            let versions = intermediate_versions(from, to);
            let links: Vec<String> = versions
                .iter()
                .map(|v| {
                    let tag = if v.starts_with('v') {
                        v.clone()
                    } else {
                        format!("v{}", v)
                    };
                    format!(
                        "- https://github.com/projectious-work/aibox/releases/tag/{}",
                        tag
                    )
                })
                .collect();
            format!(
                "Review the release notes for each version in this upgrade:\n{}",
                links.join("\n")
            )
        }
    };

    // Determine the effective processkit version to display.
    // When aibox.toml says "latest", show the actually installed version from the
    // lock (the concrete tag that was last synced) rather than the sentinel string.
    let config_is_latest = config_pk_version
        .map(|v| v == crate::config::PROCESSKIT_VERSION_LATEST)
        .unwrap_or(false);
    let effective_pk_version = if config_is_latest {
        // Show the installed (concrete) version from the lock when config uses "latest".
        pk.map(|p| p.version.as_str())
            .unwrap_or("not yet installed")
    } else {
        config_pk_version
            .or_else(|| pk.map(|p| p.version.as_str()))
            .unwrap_or("not configured")
    };
    let effective_pk_version = effective_pk_version.trim_start_matches('v');

    // Previous processkit version (from lock) — used to guide template diffing.
    let prev_pk_version = pk
        .map(|p| p.version.trim_start_matches('v').to_string())
        .unwrap_or_default();

    // Build processkit header line.
    let pk_line = if effective_pk_version == "not configured" {
        "not configured".to_string()
    } else {
        format!("v{}", effective_pk_version)
    };

    // Note if lock and config versions differ (user upgraded processkit alongside aibox).
    let pk_version_note = match (pk, config_pk_version) {
        (Some(p), Some(cfg))
            if p.version.trim_start_matches('v') != cfg.trim_start_matches('v') =>
        {
            format!(
                " (upgraded from `v{}` — aibox.toml now targets `v{}`)",
                p.version.trim_start_matches('v'),
                cfg.trim_start_matches('v')
            )
        }
        _ => String::new(),
    };

    // Build processkit state section.
    let processkit_state_section = match pk {
        Some(p) => {
            let source = &p.source;
            let version_line = if config_is_latest {
                format!(
                    "processkit is tracking `version = \"latest\"` — installed: \
                     `v{effective_pk_version}`{pk_version_note} (source: `{source}`).\n\
                     \n\
                     **Upgrade policy for `version = \"latest\"`:**\n\
                     `aibox apply` resolves `latest` at run time using a semver-aware policy:\n\
                     - **Patch / minor upgrades** (same major): applied automatically.\n\
                     - **Major upgrades**: blocked — a warning is shown and sync stays on the\n\
                       latest release within the current major. To cross a major boundary, pin\n\
                       an explicit version in `aibox.toml` (e.g. `version = \"v2.0.0\"`)."
                )
            } else {
                format!(
                    "processkit is pinned to `v{effective_pk_version}`{pk_version_note} \
                     (source: `{source}`)."
                )
            };
            format!(
                "{version_line}\n\
                 \n\
                 **Check for pending processkit content migrations:**\n\
                 Look in `/workspace/context/migrations/pending/` — `aibox apply` deposits\n\
                 content migration documents there during the 3-way diff. Do NOT skip this step.\n\
                 \n\
                 If files exist, do NOT handle them manually. Instead:\n\
                 \n\
                 1. Use `skill-finder` to locate the processkit migration management skill\n\
                    (search for \"migration\" or \"content update\").\n\
                 2. Invoke that skill — it knows the correct workflow, state machine, and document\n\
                    format for reviewing and applying processkit content migrations.\n\
                 3. Work through each pending migration with the owner before marking it applied.\n\
                 \n\
                 processkit owns the migration format and workflow; defer entirely to its skill."
            )
        }
        None => {
            // No processkit info from lock, but we may have it from config.
            if config_is_latest {
                "processkit is set to `version = \"latest\"` in aibox.toml \
                 (lock not yet written — fresh install).\n\
                 `aibox apply` will resolve `latest` to the newest available release \
                 and install it.\n\
                 Check `/workspace/context/migrations/pending/` after sync for any \
                 content migration files."
                    .to_string()
            } else if let Some(cfg_v) = config_pk_version {
                let v = cfg_v.trim_start_matches('v');
                format!(
                    "processkit is pinned to `v{v}` (source: aibox.toml; lock not yet written).\n\
                     Check `/workspace/context/migrations/pending/` for any pending content migrations\n\
                     and use `skill-finder` to locate the processkit migration skill if any exist."
                )
            } else {
                "processkit is not yet configured in this project. Run `aibox apply` on the host\n\
                 to initialize processkit content."
                    .to_string()
            }
        }
    };

    // Snapshot dir label for template diffs: "v0.8.0" if previous version known,
    // otherwise a generic placeholder.
    let prev_pk_snapshot_dir = if prev_pk_version.is_empty() {
        "v<previous-version>".to_string()
    } else {
        format!("v{}", prev_pk_version)
    };

    format!(
        "\
# Migration: v{from} \u{2192} v{to}

> **SAFETY: Do not execute any actions automatically.**
> **Discuss each item with the project owner before proceeding.**
> **Do not modify aibox.toml without explicit user confirmation.**
> **`aibox` commands run on the HOST, outside the container — you cannot run them.**

**Generated:** {date}
**Status:** pending
**aibox CLI:** v{from} \u{2192} v{to}
**processkit:** {pk_line}

## Summary

aibox has been updated from v{from} to v{to}. Review each section below
and discuss action items with the project owner.

## Breaking Changes

{breaking_changes}

## Action Items

### Host actions (owner runs these outside the container)

- [ ] Owner: verify `aibox apply` was run for v{to} — check `aibox.lock` at
      `/workspace/aibox.lock`: `[aibox].cli_version` should equal `{to}` and
      `synced_at` should be a recent timestamp
- [ ] Owner: if sync has NOT been run, run `aibox apply` on the host, then `aibox build`
- [ ] Owner: if the container was not rebuilt after sync, run `aibox build` then `aibox up`

### Agent verification (you can do these now)

- [ ] Read `/workspace/aibox.lock` — confirm `[aibox].cli_version = \"{to}\"`
- [ ] Read `/workspace/aibox.lock` — confirm `[processkit].version` matches
      `/workspace/aibox.toml [processkit].version`
- [ ] Verify `/workspace/AGENTS.md` exists and is non-empty
- [ ] Verify `/workspace/context/skills/` directory exists
- [ ] Verify `/workspace/context/skills/skill-finder/` exists (core skill)
- [ ] Verify `/workspace/context/processes/` directory exists
- [ ] Verify `/workspace/context/schemas/` directory exists
- [ ] Verify `/workspace/context/templates/processkit/v{effective_pk_version}/` snapshot directory exists
- [ ] Check `/workspace/context/migrations/` (this directory) for **other unreviewed CLI migration
      documents** (files named `YYYYMMDD_HHMM_X.Y.Z-to-A.B.C.md`):
      - Files with the **same** `from→to` range as this one (e.g. two `0.17.5-to-0.17.6.md`
        files) are retries — the most recent is authoritative; mark older ones as cancelled
      - Files with a **different** range (e.g. `0.17.5-to-0.17.6.md` alongside this
        `0.17.6-to-0.17.7.md`) are **sequential migrations** — both must be reviewed in
        chronological order; do NOT discard them
- [ ] Check `/workspace/context/migrations/pending/` for processkit content migration files:
      - Use `skill-finder` to locate the processkit migration skill, then work through each
        file with the owner in chronological order — do NOT handle migrations manually
      - **When reviewing template files like `AGENTS.md`:** do NOT diff the installed
        (customized) file against the new template — that creates noise from project
        customizations, hiding real upstream changes. Instead, diff the two template
        snapshots to see only what changed in the upstream:
        `diff context/templates/processkit/{prev_pk_snapshot_dir}/AGENTS.md \
context/templates/processkit/v{effective_pk_version}/AGENTS.md`
        Then apply only those delta changes on top of the customized installed file.
- [ ] Mark this migration as completed (change Status to \"completed\")

## processkit State

{processkit_state_section}

## AGENTS.md Review

After the upgrade, verify `AGENTS.md` is current:
- [ ] processkit version reference matches `aibox.lock` (`v{effective_pk_version}`)
- [ ] Configured AI harnesses/providers match the `[ai]` section in `aibox.toml`
- [ ] Build / test / lint commands are still accurate
- [ ] Project-specific notes and operational gotchas are up to date

## Verification Summary

After all host actions are confirmed and agent verifications pass, mark Status as \"completed\".

## Rollback

To revert this migration (owner runs on host):
```
git checkout HEAD~1 -- aibox.lock context/ .devcontainer/
aibox apply
```

## Known Issues

Check https://github.com/projectious-work/aibox/issues for known issues with v{to}.
"
    )
}

// ---------------------------------------------------------------------------
// One-shot migration: auto-insert [processkit] section into legacy aibox.toml
// ---------------------------------------------------------------------------

/// Default `[processkit]` block written into legacy aibox.toml files that
/// don't yet have one. The content is intentionally a string literal (not
/// generated from `ProcessKitSection::default()`) so this migration is stable
/// and reviewable as a fixture.
///
/// NOTE: the source URL here must match `crate::processkit_vocab::PROCESSKIT_GIT_SOURCE`.
/// Rust's `concat!` macro does not accept non-literal `const` values, so we
/// cannot embed the constant directly. Update both places together.
pub(crate) const DEFAULT_PROCESSKIT_BLOCK: &str = "\
# =============================================================================
# [processkit] — content layer source (skills, primitives, processes)
# =============================================================================
# processkit ships the skills and primitives that aibox installs into the
# project. The default upstream is the canonical projectious-work/processkit
# repo. Companies can fork processkit and have their projects consume the fork
# by changing `source` to point at their fork.
#
# `version` is the git tag of the processkit source to consume. The sentinel
# value \"unset\" means \"no version pinned yet\" — the project doesn't yet
# consume processkit content. Edit this once a real version is available.
[processkit]
source   = \"https://github.com/projectious-work/processkit.git\"
version  = \"unset\"
src_path = \"src\"
# branch = \"main\"   # optional — for tracking a moving branch (discouraged)
";

/// If `aibox.toml` exists in `root` and lacks a `[processkit]` section,
/// surgically insert the default block and write a migration note. This
/// runs at most once per project — once the section is present, this is a
/// no-op.
fn ensure_processkit_section_in(root: &Path) -> Result<()> {
    let toml_path = root.join("aibox.toml");
    if !toml_path.exists() {
        return Ok(());
    }

    let original = fs::read_to_string(&toml_path)
        .with_context(|| format!("Failed to read {}", toml_path.display()))?;

    if has_processkit_section(&original) {
        return Ok(());
    }

    if context_mode_is_harness_only(&original) {
        return Ok(());
    }

    let updated = insert_processkit_section(&original);
    fs::write(&toml_path, &updated)
        .with_context(|| format!("Failed to write {}", toml_path.display()))?;

    output::ok("Added [processkit] section to aibox.toml (one-time migration)");

    // Write a migration note describing what was done.
    let note_path = root
        .join("context")
        .join("migrations")
        .join("aibox-processkit-section-added.md");
    write_processkit_migration_note(&note_path)?;

    Ok(())
}

fn context_mode_is_harness_only(toml_src: &str) -> bool {
    let mut in_context = false;
    for line in toml_src.lines() {
        let without_comment = line.split_once('#').map_or(line, |(head, _)| head);
        let trimmed = without_comment.trim();
        if trimmed.is_empty() {
            continue;
        }
        if trimmed.starts_with('[') && trimmed.ends_with(']') {
            in_context = trimmed == "[context]";
            continue;
        }
        if in_context {
            let Some((key, value)) = trimmed.split_once('=') else {
                continue;
            };
            if key.trim() == "mode" && value.trim().trim_matches('"') == "harness-only" {
                return true;
            }
        }
    }
    false
}

/// Detect whether the TOML source already contains a `[processkit]` section
/// header. Looks for a line that, after trimming whitespace, equals the
/// literal `[processkit]`. This avoids matching e.g. `[processkit.foo]` or
/// commented-out lines.
fn has_processkit_section(toml_src: &str) -> bool {
    for line in toml_src.lines() {
        let trimmed = line.trim_start();
        if parse_table_header_line(trimmed).as_deref() == Some("processkit") {
            return true;
        }
    }
    false
}

/// Insert the default `[processkit]` block into `toml_src`. Insertion point:
///
/// 1. If a `[customization]` (or legacy `[appearance]`) section exists,
///    insert directly above its header (and any comments preceding the
///    header). This puts processkit in a sensible place: after content
///    (`[ai]`, `[skills]`, `[addons]`) and before presentation.
/// 2. Otherwise, append the block to the end of the file with a leading
///    blank line so it's visually separated from whatever section came last.
fn insert_processkit_section(toml_src: &str) -> String {
    let lines: Vec<&str> = toml_src.lines().collect();

    // Locate the [customization] / [appearance] header line, if present.
    let mut header_idx: Option<usize> = None;
    for (i, line) in lines.iter().enumerate() {
        if matches!(
            parse_table_header_line(line).as_deref(),
            Some("customization" | "appearance")
        ) {
            header_idx = Some(i);
            break;
        }
    }

    let block = format!("{}\n", DEFAULT_PROCESSKIT_BLOCK);

    match header_idx {
        Some(idx) => {
            // Walk backwards over the comment-band immediately preceding the
            // header so we insert above the comments that belong to it (e.g.
            // the `# =====` separator and the `# [customization] — ...` line).
            let mut insert_at = idx;
            while insert_at > 0 {
                let prev = lines[insert_at - 1];
                let trimmed = prev.trim_start();
                if trimmed.starts_with('#') || trimmed.is_empty() {
                    insert_at -= 1;
                } else {
                    break;
                }
            }

            let mut out = String::with_capacity(toml_src.len() + block.len() + 2);
            for (i, line) in lines.iter().enumerate() {
                if i == insert_at {
                    out.push_str(&block);
                    out.push('\n');
                }
                out.push_str(line);
                out.push('\n');
            }
            // If the original file did not end with a newline, the loop above
            // still added one. Trim it to preserve original trailing-newline
            // semantics: if the original ended without a newline, drop ours.
            if !toml_src.ends_with('\n') {
                out.pop();
            }
            out
        }
        None => {
            // Append to end. Ensure we have a clean blank-line separator.
            let mut out = String::with_capacity(toml_src.len() + block.len() + 2);
            out.push_str(toml_src);
            if !toml_src.ends_with('\n') {
                out.push('\n');
            }
            if !toml_src.ends_with("\n\n") {
                out.push('\n');
            }
            out.push_str(&block);
            out
        }
    }
}

/// Write the migration note for the processkit-section addition. Idempotent:
/// does not overwrite an existing note.
fn write_processkit_migration_note(path: &Path) -> Result<()> {
    if path.exists() {
        return Ok(());
    }
    if let Some(parent) = path.parent() {
        fs::create_dir_all(parent).with_context(|| {
            format!("Failed to create migration directory {}", parent.display())
        })?;
    }
    let date = chrono_free_date();
    let body = format!(
        "\
# Migration: [processkit] section added to aibox.toml

> **SAFETY: Do not execute any actions in this document automatically.**
> **Discuss each item with the project owner before proceeding.**

**Generated:** {date}
**Status:** pending
**Type:** schema migration (additive, one-time)

## Summary

aibox now reads a `[processkit]` section from `aibox.toml` to determine where
project content (skills, primitives, processes) should come from. Existing
projects pre-date this section, so on the first `aibox apply` after upgrading,
aibox surgically inserts a default `[processkit]` block into your
`aibox.toml`:

```toml
[processkit]
source   = \"https://github.com/projectious-work/processkit.git\"
version  = \"unset\"
src_path = \"src\"
# branch = \"main\"
```

The sentinel `version = \"unset\"` means \"no processkit version pinned yet\".
Until you set a real version, no processkit content will be fetched. This
migration is purely plumbing — your existing project files are untouched.

## What you should do

- [ ] Decide whether you want to consume processkit content for this project.
- [ ] If yes: replace `\"unset\"` with a real released version of processkit
      (e.g. `\"v0.4.0\"`). Run `aibox apply` again to pull content.
- [ ] If you maintain a fork of processkit, change `source` to point at it.
- [ ] If you want to track a moving branch instead of a tag, set `branch`
      and leave `version` as the empty sentinel — discouraged but supported.
- [ ] After running `aibox apply`, check `context/migrations/pending/` for any
      processkit content migration documents — these describe content-level
      changes that may require your review.
- [ ] Mark this migration as completed (change Status above to \"completed\").

## Rollback

To revert: `git checkout HEAD -- aibox.toml` and delete this file. The
migration will re-run on the next `aibox apply`.
"
    );
    fs::write(path, body)
        .with_context(|| format!("Failed to write migration note {}", path.display()))?;
    Ok(())
}

// ---------------------------------------------------------------------------
// processkit v0.8.0 context settings migration
// ---------------------------------------------------------------------------

/// The aibox-owned keys that belong permanently in `[context]`.
/// Everything else in `[context]` is a processkit runtime setting that
/// should live in per-skill `config/settings.toml` files.
const AIBOX_CONTEXT_KEYS: &[&str] = &["mode", "schema_version", "packages"];

/// Migrate old processkit runtime settings out of `aibox.toml [context]`.
///
/// processkit v0.8.0 moved runtime configuration from `aibox.toml [context]`
/// to per-skill config files (`context/skills/<name>/config/settings.toml`).
/// This migration detects any old keys still present in `[context]` and moves
/// them to the correct location, then removes them from `aibox.toml`.
///
/// **Mappings:**
/// - `id_format`, `id_slug` → `context/skills/id-management/config/settings.toml` under `[ids]`
/// - `directories`, `sharding`, `index` → `context/skills/index-management/config/settings.toml`
/// - `budget`, `grooming`, and any other unrecognised keys → warning, left in place
///
/// **Idempotent:** if the target skill config file already exists (the agent
/// already set it up), the old keys are removed from `aibox.toml` without
/// overwriting the skill config.
pub fn migrate_processkit_context_settings(root: &Path) -> Result<()> {
    let aibox_toml_path = root.join("aibox.toml");
    if !aibox_toml_path.exists() {
        return Ok(());
    }

    // Phase 1 — read raw TOML to extract values (owned data, no borrow conflicts).
    let raw = fs::read_to_string(&aibox_toml_path)
        .with_context(|| format!("Failed to read {}", aibox_toml_path.display()))?;
    let raw_value: toml::Value =
        toml::from_str(&raw).with_context(|| "Failed to parse aibox.toml as TOML")?;

    let context_table = match raw_value.get("context").and_then(|v| v.as_table()) {
        Some(t) => t,
        None => return Ok(()),
    };

    // Collect keys that don't belong to aibox.
    let old_keys: Vec<&str> = context_table
        .keys()
        .filter(|k| !AIBOX_CONTEXT_KEYS.contains(&k.as_str()))
        .map(|k| k.as_str())
        .collect();

    if old_keys.is_empty() {
        return Ok(());
    }

    output::info(&format!(
        "Found old processkit settings in aibox.toml [context]: {}",
        old_keys.join(", ")
    ));

    let date = chrono_free_date();

    // Phase 2 — migrate known keys to per-skill config files.
    // Keys successfully migrated (to be removed from aibox.toml).
    let mut remove_keys: Vec<&str> = Vec::new();

    // --- id-management: id_format, id_slug → [ids] -------------------------
    let id_format = context_table
        .get("id_format")
        .and_then(|v| v.as_str())
        .map(|s| s.to_string());
    let id_slug = context_table.get("id_slug").and_then(|v| v.as_bool());

    if id_format.is_some() || id_slug.is_some() {
        let skill_dir = root.join("context").join("skills").join("id-management");
        let config_dir = skill_dir.join("config");
        let settings_path = config_dir.join("settings.toml");

        if settings_path.exists() {
            output::info(
                "context/skills/id-management/config/settings.toml already exists \
                 — removing old keys from aibox.toml without overwriting",
            );
        } else if skill_dir.is_dir() {
            fs::create_dir_all(&config_dir)
                .with_context(|| format!("Failed to create {}", config_dir.display()))?;
            let content = build_id_management_settings(id_format.as_deref(), id_slug, &date);
            fs::write(&settings_path, &content)
                .with_context(|| format!("Failed to write {}", settings_path.display()))?;
            output::ok("Migrated id settings → context/skills/id-management/config/settings.toml");
        } else {
            output::warn(
                "id-management skill is not installed — id_format/id_slug will be \
                 removed from aibox.toml. Re-run `aibox apply` after installing the skill.",
            );
        }
        if id_format.is_some() {
            remove_keys.push("id_format");
        }
        if id_slug.is_some() {
            remove_keys.push("id_slug");
        }
    }

    // --- index-management: directories, sharding, index → settings.toml ----
    let has_index_keys = ["directories", "sharding", "index"]
        .iter()
        .any(|k| context_table.contains_key(*k));

    if has_index_keys {
        let skill_dir = root.join("context").join("skills").join("index-management");
        let config_dir = skill_dir.join("config");
        let settings_path = config_dir.join("settings.toml");

        if settings_path.exists() {
            output::info(
                "context/skills/index-management/config/settings.toml already exists \
                 — removing old keys from aibox.toml without overwriting",
            );
        } else if skill_dir.is_dir() {
            fs::create_dir_all(&config_dir)
                .with_context(|| format!("Failed to create {}", config_dir.display()))?;
            let content = build_index_management_settings(context_table, &date)?;
            fs::write(&settings_path, &content)
                .with_context(|| format!("Failed to write {}", settings_path.display()))?;
            output::ok(
                "Migrated index settings → context/skills/index-management/config/settings.toml",
            );
        } else {
            output::warn(
                "index-management skill is not installed — directories/sharding/index will be \
                 removed from aibox.toml. Re-run `aibox apply` after installing the skill.",
            );
        }
        for key in &["directories", "sharding", "index"] {
            if context_table.contains_key(*key) {
                remove_keys.push(key);
            }
        }
    }

    // --- Unknown keys -------------------------------------------------------
    let known_old_keys = ["id_format", "id_slug", "directories", "sharding", "index"];
    for key in &old_keys {
        if !known_old_keys.contains(key) {
            output::warn(&format!(
                "aibox.toml [context] has unrecognised processkit key '{}' — \
                 cannot determine migration target, leaving in place",
                key
            ));
        }
    }

    // Phase 3 — remove migrated keys from aibox.toml using toml_edit
    // (preserves comments and formatting of the rest of the file).
    if remove_keys.is_empty() {
        return Ok(());
    }

    let mut doc: toml_edit::DocumentMut = raw
        .parse()
        .with_context(|| "Failed to parse aibox.toml with toml_edit")?;

    if let Some(context) = doc["context"].as_table_mut() {
        for key in &remove_keys {
            context.remove(key);
        }
    }

    fs::write(&aibox_toml_path, keep_user_comments(&raw, doc.to_string()))
        .with_context(|| format!("Failed to write {}", aibox_toml_path.display()))?;

    output::ok(&format!(
        "Removed {} old processkit key(s) from aibox.toml [context]: {}",
        remove_keys.len(),
        remove_keys.join(", ")
    ));

    Ok(())
}

/// Build `settings.toml` content for the `id-management` skill.
fn build_id_management_settings(
    id_format: Option<&str>,
    id_slug: Option<bool>,
    date: &str,
) -> String {
    let format_line = id_format
        .map(|f| format!("format = {:?}  # word | uuid", f))
        .unwrap_or_else(|| "# format = \"word\"  # word | uuid".to_string());
    let slug_line = id_slug
        .map(|s| format!("slug   = {}", s))
        .unwrap_or_else(|| "# slug = false".to_string());

    format!(
        "# processkit — id-management settings\n\
         # Migrated from aibox.toml [context] by aibox apply on {date}\n\
         \n\
         [ids]\n\
         {format_line}\n\
         {slug_line}\n"
    )
}

/// Build `settings.toml` content for the `index-management` skill.
/// Serialises `directories`, `sharding`, and `index` sub-tables from the
/// old `[context]` table into the new flat format.
fn build_index_management_settings(
    context: &toml::map::Map<String, toml::Value>,
    date: &str,
) -> Result<String> {
    let mut out = format!(
        "# processkit — index-management settings\n\
         # Migrated from aibox.toml [context] by aibox apply on {date}\n"
    );

    for section in &["directories", "index", "sharding"] {
        let Some(value) = context.get(*section) else {
            continue;
        };
        // Wrap the value under the section key and serialize.
        let mut wrapper = toml::map::Map::new();
        wrapper.insert((*section).to_string(), value.clone());
        let serialized = toml::to_string(&toml::Value::Table(wrapper))
            .with_context(|| format!("Failed to serialize context.{} to TOML", section))?;
        out.push('\n');
        out.push_str(&serialized);
    }

    Ok(out)
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::fs;
    use tempfile::TempDir;

    #[test]
    fn merge_duplicate_table_blocks_passes_clean_toml_through_untouched() {
        let raw = "[a]\nx = 1\n\n[b]\ny = 2\n";
        let (out, dedup) = merge_duplicate_table_blocks(raw);
        assert_eq!(out, raw);
        assert!(dedup.is_empty());
    }

    #[test]
    fn merge_duplicate_table_blocks_merges_user_appended_labels_override() {
        // Exactly the user-impacting scenario the Tier 3 rendered tmux test
        // exercises: a canonical [customization.tmux.status.labels] block
        // followed by a user-appended override block with the same header.
        let raw = "\
[customization.tmux.status.labels]
# canonical comment
aibox-log = \"L\"
uptime = \"UP\"

[other]
keep = true

[customization.tmux.status.labels]
aibox-log = \"T1LOG\"
uptime = \"T1UP\"
kubernetes = \"T2K8S\"
";
        let (out, dedup) = merge_duplicate_table_blocks(raw);
        assert_eq!(
            dedup,
            vec!["customization.tmux.status.labels".to_string()],
            "expected single deduplicated header reported"
        );
        // Only one occurrence of the header remains.
        assert_eq!(
            out.matches("[customization.tmux.status.labels]").count(),
            1,
            "expected exactly one labels header, got:\n{out}"
        );
        // Existing keys overridden (last wins).
        assert!(out.contains("aibox-log = \"T1LOG\""));
        assert!(out.contains("uptime = \"T1UP\""));
        // New key appended.
        assert!(out.contains("kubernetes = \"T2K8S\""));
        // Canonical comment preserved.
        assert!(out.contains("# canonical comment"));
        // [other] block untouched.
        assert!(out.contains("[other]"));
        assert!(out.contains("keep = true"));
        // The merged text must round-trip cleanly through toml_edit's strict
        // parser — that's the whole point of the merge step.
        let _doc: toml_edit::DocumentMut = out.parse().expect("merged text must parse strictly");
    }

    #[test]
    fn merge_duplicate_table_blocks_leaves_array_of_tables_alone() {
        let raw = "[[harness]]\nname = \"a\"\n\n[[harness]]\nname = \"b\"\n";
        let (out, dedup) = merge_duplicate_table_blocks(raw);
        assert_eq!(out, raw, "array-of-tables must not be merged");
        assert!(dedup.is_empty());
    }

    #[test]
    fn merge_duplicate_table_blocks_handles_three_or_more_occurrences() {
        let raw = "\
[t]
a = 1

[t]
a = 2
b = 2

[t]
b = 3
c = 3
";
        let (out, dedup) = merge_duplicate_table_blocks(raw);
        assert_eq!(dedup, vec!["t".to_string()]);
        // First-wins for layout; last-wins for value of each key.
        assert_eq!(out.matches("[t]").count(), 1);
        assert!(out.contains("a = 2"), "got:\n{out}");
        assert!(out.contains("b = 3"), "got:\n{out}");
        assert!(out.contains("c = 3"), "got:\n{out}");
        let _doc: toml_edit::DocumentMut = out.parse().expect("merged text must parse strictly");
    }

    fn write_sample_lock(root: &std::path::Path, cli_version: &str) {
        let lock = crate::lock::AiboxLock {
            aibox: crate::lock::AiboxLockSection {
                cli_version: cli_version.to_string(),
                synced_at: "2026-04-01T00:00:00Z".to_string(),
            },
            processkit: None,
            addons: None,
            runtime_home: None,
            harnesses: None,
        };
        crate::lock::write_lock(root, &lock).unwrap();
    }

    fn init_repo_addons_for_migration_tests() {
        let addons_dir = Path::new(env!("CARGO_MANIFEST_DIR"))
            .parent()
            .unwrap()
            .join("addons");
        let _ = crate::addon_loader::init_from_dir(&addons_dir);
    }

    #[test]
    fn test_no_migration_when_versions_match() {
        let tmp = TempDir::new().unwrap();
        let current = env!("CARGO_PKG_VERSION");
        write_sample_lock(tmp.path(), current);
        fs::create_dir_all(tmp.path().join("context/migrations")).unwrap();

        check_and_generate_migration_in(tmp.path()).unwrap();

        // No migration document should be created
        let entries: Vec<_> = fs::read_dir(tmp.path().join("context/migrations"))
            .unwrap()
            .collect::<Result<Vec<_>, _>>()
            .unwrap();
        assert!(entries.is_empty(), "no migration doc when versions match");
    }

    #[test]
    fn test_no_migration_when_no_lock() {
        let tmp = TempDir::new().unwrap();

        // No aibox.lock — fresh project
        check_and_generate_migration_in(tmp.path()).unwrap();

        // context/migrations/ should not even be created
        assert!(
            !tmp.path().join("context/migrations").exists(),
            "no migrations dir for fresh project"
        );
    }

    #[test]
    fn test_migration_doc_generated_on_version_change() {
        let tmp = TempDir::new().unwrap();
        let current = env!("CARGO_PKG_VERSION");
        write_sample_lock(tmp.path(), "0.0.1");

        check_and_generate_migration_in(tmp.path()).unwrap();

        // File now has a datetime prefix — find it by scanning the directory.
        let migrations_dir = tmp.path().join("context/migrations");
        let suffix = format!("0.0.1-to-{}.md", current);
        let entries: Vec<_> = fs::read_dir(&migrations_dir)
            .unwrap()
            .filter_map(|e| e.ok())
            .collect();
        let migration_file = entries
            .iter()
            .find(|e| e.file_name().to_string_lossy().ends_with(&suffix))
            .expect("migration doc should be created");

        let content = fs::read_to_string(migration_file.path()).unwrap();
        assert!(content.contains(&format!("v0.0.1 \u{2192} v{}", current)));
        assert!(content.contains("**Status:** pending"));

        // aibox.lock cli_version should be updated
        let updated_lock = crate::lock::read_lock(tmp.path()).unwrap().unwrap();
        assert_eq!(updated_lock.aibox.cli_version, current);
    }

    #[test]
    fn test_migration_doc_not_overwritten() {
        let tmp = TempDir::new().unwrap();
        let current = env!("CARGO_PKG_VERSION");
        let migrations_dir = tmp.path().join("context/migrations");
        fs::create_dir_all(&migrations_dir).unwrap();

        // Use a datetime-prefixed filename matching what the generator produces.
        let filename = format!("20260101_0000_0.0.1-to-{}.md", current);
        let filepath = migrations_dir.join(&filename);
        let existing_content = "# User-edited migration doc\nStatus: in-progress\n";
        fs::write(&filepath, existing_content).unwrap();

        write_sample_lock(tmp.path(), "0.0.1");

        check_and_generate_migration_in(tmp.path()).unwrap();

        // The pre-existing file must not be overwritten (only one file in dir).
        let entries: Vec<_> = fs::read_dir(&migrations_dir)
            .unwrap()
            .filter_map(|e| e.ok())
            .collect();
        // There may now be a second file with the real datetime slug — the old
        // file should be unchanged regardless.
        let old_content = fs::read_to_string(&filepath).unwrap();
        assert_eq!(
            old_content, existing_content,
            "pre-existing migration doc should not be overwritten"
        );
        // Either only the original file exists (if datetime slug matched), or a
        // second file was created — both are acceptable since the guard only
        // checks the exact filename.
        let _ = entries;
    }

    #[test]
    fn migrate_legacy_lock_files_absorbs_aibox_version() {
        let tmp = TempDir::new().unwrap();
        // Write a legacy flat aibox.lock (no sections).
        let flat_lock = "\
source = \"https://github.com/example/processkit.git\"
version = \"v0.4.0\"
src_path = \"src\"
installed_at = \"2026-04-01T00:00:00Z\"
";
        fs::write(tmp.path().join("aibox.lock"), flat_lock).unwrap();
        fs::write(tmp.path().join(".aibox-version"), "0.16.5").unwrap();

        migrate_legacy_lock_files(tmp.path()).unwrap();

        // .aibox-version must be deleted.
        assert!(
            !tmp.path().join(".aibox-version").exists(),
            ".aibox-version should be deleted"
        );
        // aibox.lock must now be in sectioned shape.
        let lock = crate::lock::read_lock(tmp.path()).unwrap().unwrap();
        assert_eq!(lock.aibox.cli_version, "0.16.5");
        assert!(lock.processkit.is_some());
    }

    #[test]
    fn migrate_legacy_lock_files_noop_when_no_aibox_version() {
        let tmp = TempDir::new().unwrap();
        // No .aibox-version, no lock — nothing to do.
        migrate_legacy_lock_files(tmp.path()).unwrap();
        assert!(!tmp.path().join(".aibox-version").exists());
    }

    #[test]
    fn test_migration_doc_contains_required_sections() {
        let doc = format_migration_doc("0.7.0", "0.8.0", "2026-03-23", None, None);

        // Safety header
        assert!(doc.contains("SAFETY: Do not execute any actions automatically."));
        assert!(doc.contains("Discuss each item with the project owner before proceeding."));
        assert!(doc.contains("Do not modify aibox.toml without explicit user confirmation."));
        assert!(doc.contains("aibox` commands run on the HOST, outside the container"));

        // Status and CLI header
        assert!(doc.contains("**Status:** pending"));
        assert!(doc.contains("**aibox CLI:** v0.7.0"));
        assert!(doc.contains("**processkit:** not configured"));

        // Action items — host section
        assert!(doc.contains("### Host actions (owner runs these outside the container)"));
        assert!(doc.contains("- [ ] Owner: verify `aibox apply` was run for v0.8.0"));

        // Action items — agent verification
        assert!(doc.contains("### Agent verification (you can do these now)"));
        assert!(doc.contains("- [ ] Read `/workspace/aibox.lock`"));
        assert!(doc.contains("- [ ] Verify `/workspace/AGENTS.md` exists"));
        assert!(doc.contains("- [ ] Verify `/workspace/context/skills/skill-finder/`"));
        assert!(doc.contains("- [ ] Check `/workspace/context/migrations/pending/`"));
        assert!(doc.contains("- [ ] Mark this migration as completed"));

        // processkit state section
        assert!(doc.contains("## processkit State"));
        assert!(doc.contains("processkit is not yet configured in this project"));

        // Verification summary
        assert!(doc.contains("## Verification Summary"));

        // Rollback section
        assert!(doc.contains("## Rollback"));
        assert!(doc.contains("git checkout HEAD~1 -- aibox.lock context/ .devcontainer/"));

        // Other required sections
        assert!(doc.contains("## Breaking Changes"));
        assert!(doc.contains("## Known Issues"));
    }

    #[test]
    fn test_format_migration_doc_versions_and_date() {
        let doc = format_migration_doc("1.2.3", "2.0.0", "2026-01-15", None, None);

        assert!(doc.contains("# Migration: v1.2.3 \u{2192} v2.0.0"));
        assert!(doc.contains("**Generated:** 2026-01-15"));
        assert!(doc.contains("**aibox CLI:** v1.2.3 \u{2192} v2.0.0"));
        assert!(doc.contains("from v1.2.3 to v2.0.0"));
    }

    #[test]
    #[allow(deprecated)]
    fn test_format_migration_doc_with_processkit() {
        let pk = crate::lock::ProcessKitLockSection {
            source: "https://github.com/projectious-work/processkit.git".to_string(),
            version: "v0.8.0".to_string(),
            src_path: "src".to_string(),
            branch: None,
            resolved_commit: None,
            release_asset_sha256: None,
            installed_at: "2026-04-01T00:00:00Z".to_string(),
            processkit_install_hash: None,
            mcp_config_hash: None,
        };
        let doc = format_migration_doc("0.17.4", "0.17.5", "2026-04-10", Some(&pk), None);

        assert!(doc.contains("**processkit:** v0.8.0"));
        assert!(doc.contains("processkit is pinned to `v0.8.0`"));
        assert!(doc.contains("context/migrations/pending/"));
    }

    #[test]
    fn test_intermediate_versions_basic() {
        let v = intermediate_versions("0.17.3", "0.17.5");
        assert_eq!(v, vec!["0.17.4", "0.17.5"]);
    }

    #[test]
    fn test_intermediate_versions_single_step() {
        let v = intermediate_versions("0.17.4", "0.17.5");
        assert_eq!(v, vec!["0.17.5"]);
    }

    #[test]
    fn test_intermediate_versions_same() {
        let v = intermediate_versions("0.17.5", "0.17.5");
        assert_eq!(v, vec!["0.17.5"]);
    }

    #[test]
    fn test_intermediate_versions_cross_minor() {
        // Cross-minor: just return the target.
        let v = intermediate_versions("0.16.9", "0.17.5");
        assert_eq!(v, vec!["0.17.5"]);
    }

    #[test]
    fn test_intermediate_versions_bad_input() {
        let v = intermediate_versions("bad", "0.17.5");
        assert_eq!(v, vec!["0.17.5"]);
    }

    #[test]
    fn migration_doc_cross_minor_lists_all_compat_intermediates() {
        // 0.17.20 -> 0.18.2 crosses a minor boundary; the migration doc
        // must enumerate every released intermediate from the compat table.
        let doc = format_migration_doc("0.17.20", "0.18.2", "2026-04-17", None, None);

        for v in ["0.18.0", "0.18.1", "0.18.2"] {
            assert!(
                doc.contains(&format!("**v{}**", v)),
                "migration doc should list intermediate v{}:\n{}",
                v,
                doc
            );
            assert!(
                doc.contains(&format!("/releases/tag/v{}", v)),
                "migration doc should link release notes for v{}",
                v
            );
        }
    }

    #[test]
    fn migration_doc_falls_back_when_compat_table_silent() {
        // 0.0.1 -> CARGO_PKG_VERSION crosses into a range the table does not
        // cover at its lower bound, so the fallback arithmetic list kicks in.
        let current = env!("CARGO_PKG_VERSION");
        let doc = format_migration_doc("0.0.1", current, "2026-04-17", None, None);
        // Either path is fine — just assert we didn't panic and the target is present.
        assert!(
            doc.contains(current),
            "migration doc should mention the target version"
        );
    }

    #[test]
    fn test_known_migration_0_17_4_to_0_17_5() {
        let doc = format_migration_doc("0.17.4", "0.17.5", "2026-04-10", None, None);
        assert!(doc.contains("processkit v0.8.0 restructured its `src/` directory"));
        assert!(doc.contains("No `aibox.toml` changes required"));
    }

    // -- ProcessKit section auto-migration ----------------------------------

    const SAMPLE_LEGACY_TOML: &str = r#"[aibox]
version = "0.14.4"
base = "debian"

[container]
name = "demo"
hostname = "demo"
user = "aibox"

[context]
schema_version = "1.0.0"
packages = ["core"]

# =============================================================================
# [ai] — AI coding assistant providers
# =============================================================================
[ai]
providers = ["claude"]

# =============================================================================
# [customization] — color theme, shell prompt, and tmux layout
# =============================================================================
[customization]
theme  = "gruvbox-dark"
prompt = "default"
layout = "dev"

[audio]
enabled = false
"#;

    #[test]
    fn migration_adds_processkit_section_when_missing() {
        let updated = insert_processkit_section(SAMPLE_LEGACY_TOML);
        assert!(
            has_processkit_section(&updated),
            "after insertion, [processkit] should be present"
        );
        assert!(
            updated.contains("https://github.com/projectious-work/processkit.git"),
            "default source should be present"
        );
        assert!(
            updated.contains("version  = \"unset\""),
            "default version sentinel should be present"
        );
        assert!(
            updated.contains("src_path = \"src\""),
            "default src_path should be present"
        );
    }

    #[test]
    fn migration_preserves_existing_processkit_section() {
        let already_has = format!(
            "{}\n[processkit]\nsource = \"https://forks.example/pk.git\"\nversion = \"v0.5.0\"\n",
            SAMPLE_LEGACY_TOML
        );
        assert!(has_processkit_section(&already_has));

        // The ensure helper would no-op; verify the detector itself is correct.
        let tmp = TempDir::new().unwrap();
        let toml_path = tmp.path().join("aibox.toml");
        fs::write(&toml_path, &already_has).unwrap();

        ensure_processkit_section_in(tmp.path()).unwrap();

        let after = fs::read_to_string(&toml_path).unwrap();
        assert_eq!(after, already_has, "file should be unchanged");
        assert!(
            !tmp.path()
                .join("context/migrations/aibox-processkit-section-added.md")
                .exists(),
            "no migration note should be written when section already exists"
        );
    }

    #[test]
    fn migration_preserves_comments_and_ordering_in_other_sections() {
        let updated = insert_processkit_section(SAMPLE_LEGACY_TOML);

        // [aibox], [container], [context], [ai], [audio] are all still present
        // and in the original order.
        let aibox_pos = updated.find("[aibox]").unwrap();
        let container_pos = updated.find("[container]").unwrap();
        let context_pos = updated.find("[context]").unwrap();
        let ai_pos = updated.find("[ai]").unwrap();
        let processkit_pos = updated.find("[processkit]").unwrap();
        let custom_pos = updated.find("[customization]").unwrap();
        let audio_pos = updated.find("[audio]").unwrap();

        assert!(aibox_pos < container_pos);
        assert!(container_pos < context_pos);
        assert!(context_pos < ai_pos);
        assert!(ai_pos < processkit_pos);
        assert!(processkit_pos < custom_pos);
        assert!(custom_pos < audio_pos);

        // The original [ai] header comment band is intact.
        assert!(updated.contains("# [ai] — AI coding assistant providers"));
        assert!(updated.contains("# [customization] — color theme, shell prompt, and tmux layout"));
        // Original concrete values are intact.
        assert!(updated.contains("name = \"demo\""));
        assert!(updated.contains("theme  = \"gruvbox-dark\""));
        assert!(updated.contains("layout = \"dev\""));
    }

    #[test]
    fn migration_inserts_above_customization_when_present() {
        let updated = insert_processkit_section(SAMPLE_LEGACY_TOML);
        let processkit_pos = updated.find("[processkit]").unwrap();
        let custom_pos = updated.find("[customization]").unwrap();
        assert!(
            processkit_pos < custom_pos,
            "[processkit] must appear above [customization]"
        );

        // The customization comment band must follow processkit, not precede it.
        let custom_comment_pos = updated
            .find("# [customization] — color theme")
            .expect("customization comment should exist");
        assert!(
            processkit_pos < custom_comment_pos,
            "processkit block should be inserted ABOVE the [customization] comment band"
        );
    }

    #[test]
    fn migration_appends_to_end_when_no_customization() {
        let no_custom = r#"[aibox]
version = "0.14.4"
base = "debian"

[container]
name = "demo"

[ai]
providers = ["claude"]
"#;
        let updated = insert_processkit_section(no_custom);
        assert!(has_processkit_section(&updated));
        // Processkit block should come after [ai].
        let ai_pos = updated.find("[ai]").unwrap();
        let processkit_pos = updated.find("[processkit]").unwrap();
        assert!(processkit_pos > ai_pos);
    }

    #[test]
    fn migration_appends_when_legacy_appearance_section_present() {
        // [appearance] is the legacy alias for [customization]; insertion
        // should still target it.
        let with_appearance = r#"[aibox]
version = "0.14.4"

[container]
name = "demo"

[appearance]
theme = "dracula"
"#;
        let updated = insert_processkit_section(with_appearance);
        let processkit_pos = updated.find("[processkit]").unwrap();
        let appearance_pos = updated.find("[appearance]").unwrap();
        assert!(
            processkit_pos < appearance_pos,
            "processkit must precede legacy [appearance]"
        );
    }

    #[test]
    fn migration_end_to_end_writes_file_and_note() {
        let tmp = TempDir::new().unwrap();
        let toml_path = tmp.path().join("aibox.toml");
        fs::write(&toml_path, SAMPLE_LEGACY_TOML).unwrap();

        ensure_processkit_section_in(tmp.path()).unwrap();

        let after = fs::read_to_string(&toml_path).unwrap();
        assert!(has_processkit_section(&after));

        // The result must still be a parseable AiboxConfig.
        crate::config::AiboxConfig::from_str(&after)
            .expect("post-migration aibox.toml must remain valid");

        let note = tmp
            .path()
            .join("context/migrations/aibox-processkit-section-added.md");
        assert!(note.exists(), "migration note should be created");
        let body = fs::read_to_string(&note).unwrap();
        assert!(body.contains("[processkit]"));
        assert!(body.contains("**Status:** pending"));
    }

    #[test]
    fn migration_end_to_end_is_idempotent() {
        let tmp = TempDir::new().unwrap();
        let toml_path = tmp.path().join("aibox.toml");
        fs::write(&toml_path, SAMPLE_LEGACY_TOML).unwrap();

        ensure_processkit_section_in(tmp.path()).unwrap();
        let first = fs::read_to_string(&toml_path).unwrap();

        ensure_processkit_section_in(tmp.path()).unwrap();
        let second = fs::read_to_string(&toml_path).unwrap();

        assert_eq!(first, second, "second run must be a no-op");
    }

    #[test]
    fn migration_no_op_when_no_aibox_toml() {
        let tmp = TempDir::new().unwrap();
        // No aibox.toml at all
        ensure_processkit_section_in(tmp.path()).unwrap();
        assert!(
            !tmp.path()
                .join("context/migrations/aibox-processkit-section-added.md")
                .exists()
        );
    }

    #[test]
    fn has_processkit_section_ignores_commented_lines() {
        let src = "# [processkit] this is just a comment\n[ai]\n";
        assert!(!has_processkit_section(src));
    }

    #[test]
    fn has_processkit_section_ignores_subsection_keys() {
        let src = "[processkit.tools]\nfoo = 1\n";
        assert!(!has_processkit_section(src));
    }

    // -- processkit context settings migration --------------------------------

    fn write_aibox_toml(dir: &std::path::Path, context_extra: &str) {
        let content = format!(
            r#"[aibox]
version = "0.17.3"
[container]
name = "test"
[context]
schema_version = "1.0.0"
packages = ["managed"]
{context_extra}
"#
        );
        fs::write(dir.join("aibox.toml"), content).unwrap();
    }

    #[test]
    fn a_removed_table_keeps_the_blank_line_before_a_later_comment() {
        assert_eq!(
            remove_known_table_block("[a]\n\n[image]\nbase = 1\n\n# MARK\n", "image", &["base"]),
            "[a]\n\n\n# MARK\n"
        );
    }

    #[test]
    fn migrations_accept_comments_on_and_inside_tables() {
        let tmp = TempDir::new().unwrap();
        let path = tmp.path().join("aibox.toml");
        fs::write(
            &path,
            "[aibox] # MARK a\nversion = \"latest\"\n\n[image] # MARK i\n# MARK pin\n\
             version = \"latest\"\n\n[container]\nname = \"x\"\n\n\
             [processkit] # MARK p\nversion = \"unset\"\n",
        )
        .unwrap();

        migrate_aibox_toml_structure(tmp.path()).unwrap();
        ensure_processkit_section_in(tmp.path()).unwrap();

        let after = fs::read_to_string(&path).unwrap();
        let parsed: toml::Table = toml::from_str(&after).unwrap_or_else(|e| panic!("{e}\n{after}"));
        assert_eq!(parsed["kind"].as_str(), Some("Workspace"), "{after}");
        assert_eq!(parsed["image"]["version"].as_str(), Some("latest"));
        for mark in ["# MARK a", "# MARK i", "# MARK pin", "# MARK p\n"] {
            assert_eq!(after.matches(mark).count(), 1, "{mark:?} in:\n{after}");
        }
    }

    #[test]
    fn aibox_toml_structure_migration_moves_legacy_image_fields() {
        let tmp = TempDir::new().unwrap();
        fs::write(
            tmp.path().join("aibox.toml"),
            r#"# keep my comment
[aibox]
version = "0.23.8"
base = "debian"
profile = "headless-runner"

[container]
name = "project-x"
"#,
        )
        .unwrap();

        migrate_aibox_toml_structure(tmp.path()).unwrap();

        let after = fs::read_to_string(tmp.path().join("aibox.toml")).unwrap();
        assert!(after.contains("# keep my comment"));
        assert!(after.contains("apiVersion = \"aibox.projectious.work/v1\""));
        assert!(after.contains("kind = \"Workspace\""));
        assert!(after.contains("[metadata]"));
        assert!(after.contains("name = \"project-x\""));
        assert!(after.contains("[image]"));
        assert!(after.contains("version = \"0.23.8\""));
        assert!(!after.contains("base = \"debian\"\nprofile"));

        let parsed = crate::config::AiboxConfig::from_str(&after).unwrap();
        assert_eq!(parsed.container.image.version, "0.23.8");
        assert_eq!(
            parsed.aibox.profile,
            crate::config::AiboxProfile::HeadlessRunner
        );
    }

    #[test]
    fn aibox_toml_structure_migration_preserves_conflicting_legacy_version() {
        let tmp = TempDir::new().unwrap();
        fs::write(
            tmp.path().join("aibox.toml"),
            r#"[aibox]
version = "0.23.7"

[image]
version = "0.23.8"
base = "debian"

[container]
name = "project-x"
"#,
        )
        .unwrap();

        migrate_aibox_toml_structure(tmp.path()).unwrap();

        let after = fs::read_to_string(tmp.path().join("aibox.toml")).unwrap();
        assert!(
            after.contains("[aibox]\nversion = \"0.23.7\""),
            "conflicting legacy version must remain for manual review: {after}"
        );
        assert!(after.contains("[image]\nversion = \"0.23.8\""));
    }

    #[test]
    fn misplaced_addon_tool_migration_uses_current_catalog_owner() {
        init_repo_addons_for_migration_tests();
        let tmp = TempDir::new().unwrap();
        fs::write(
            tmp.path().join("aibox.toml"),
            r#"# aibox.toml — single source of truth for your aibox project.
apiVersion = "aibox.projectious.work/v1"
kind = "Workspace"

[aibox]
profile = "human-dev"

[metadata]
name = "demo"

[image]
version = "latest"
base = "debian"

[container]
name = "demo"

[context]
schema_version = "1.0.0"
packages = ["product"]

[addons.python.tools]
uv = {}
gh = { enabled = true }
"#,
        )
        .unwrap();

        migrate_misplaced_addon_tools(tmp.path()).unwrap();

        let after = fs::read_to_string(tmp.path().join("aibox.toml")).unwrap();
        let parsed: toml_edit::DocumentMut = after.parse().unwrap();
        assert!(
            parsed["addons"]["python"]["tools"]
                .as_table()
                .unwrap()
                .contains_key("uv")
        );
        assert!(
            !parsed["addons"]["python"]["tools"]
                .as_table()
                .unwrap()
                .contains_key("gh")
        );
        assert!(
            parsed["addons"]["git-ui"]["tools"]
                .as_table()
                .unwrap()
                .contains_key("gh")
        );
        crate::config::AiboxConfig::load(&tmp.path().join("aibox.toml")).unwrap();
    }

    #[test]
    fn retired_addon_tool_migration_removes_legacy_imagemagick_switch() {
        let tmp = TempDir::new().unwrap();
        fs::write(
            tmp.path().join("aibox.toml"),
            r#"# aibox.toml — single source of truth for your aibox project.
apiVersion = "aibox.projectious.work/v1"
kind = "Workspace"

[metadata]
name = "demo"

[aibox]
profile = "human-dev"

[image]
version = "0.25.8"
base = "debian"

[container]
name = "demo"

[addons.preview-enhanced.tools]
rich = {}
imagemagick = { enabled = true }
ghostscript = {}
"#,
        )
        .unwrap();

        migrate_retired_addon_tools(tmp.path()).unwrap();

        let after = fs::read_to_string(tmp.path().join("aibox.toml")).unwrap();
        let parsed: toml_edit::DocumentMut = after.parse().unwrap();
        let tools = parsed["addons"]["preview-enhanced"]["tools"]
            .as_table()
            .unwrap();
        assert!(tools.contains_key("rich"));
        assert!(tools.contains_key("ghostscript"));
        assert!(!tools.contains_key("imagemagick"));
    }

    #[test]
    fn retired_addon_migration_removes_yazi_omp_section() {
        let tmp = TempDir::new().unwrap();
        fs::write(
            tmp.path().join("aibox.toml"),
            r#"[container]
name = "demo"

[addons.yazi-omp.tools]
oh-my-posh = {}

[addons.python.tools]
python = {}
"#,
        )
        .unwrap();

        migrate_retired_addons(tmp.path()).unwrap();

        let after = fs::read_to_string(tmp.path().join("aibox.toml")).unwrap();
        let parsed: toml_edit::DocumentMut = after.parse().unwrap();
        assert!(
            !parsed["addons"]
                .as_table()
                .unwrap()
                .contains_key("yazi-omp")
        );
        assert!(parsed["addons"].as_table().unwrap().contains_key("python"));
    }

    #[test]
    fn refresh_generated_aibox_toml_comments_updates_catalog_and_preserves_mcp_gateway() {
        let tmp = TempDir::new().unwrap();
        fs::write(
            tmp.path().join("aibox.toml"),
            r#"apiVersion = "aibox.projectious.work/v1"
kind = "Workspace"
# =============================================================================
# aibox.toml — single source of truth for your aibox project.
# All .devcontainer/ files are generated from this. Edit here, run `aibox sync`.
# =============================================================================

[aibox]
config_schema = "1.0.0"
profile = "human-dev"

[metadata]
name = "demo"

[image]
version = "0.23.10"
base = "debian"

[container]
name = "demo"

[context]
schema_version = "1.0.0"
packages = ["product"]

# Run `aibox addon list` to see all available addons.
# Run `aibox addon info <name>` to see every supported tool/version per addon.
[addons.rust.tools]
rustc = { version = "1.94" }
cargo-audit = {}

[ai]
harnesses = ["codex"]

[processkit]
source = "https://github.com/projectious-work/processkit.git"
version = "v0.25.7"
src_path = "src"

[mcp.gateway]
mode = "daemon"
lazy_catalog = true
host = "127.0.0.1"
port = 8765
path = "/mcp"

[customization]
theme = "nord"
prompt = "arrow"
layout = "ai"

[audio]
enabled = false
"#,
        )
        .unwrap();

        refresh_generated_aibox_toml_comments(tmp.path()).unwrap();

        let after = fs::read_to_string(tmp.path().join("aibox.toml")).unwrap();
        assert!(after.contains("# Addon catalog — uncomment/comment one block header"));
        assert!(after.contains("# [skills] — processkit skill catalog"));
        assert!(after.contains("Run `aibox get addon`"));
        assert!(after.contains("Run `aibox describe addon <name>`"));
        assert!(!after.contains("aibox addon list"));
        assert!(after.contains("cargo-audit = {}"));
        assert!(after.contains("version = \"x.y.z\" or \"latest\""));
        assert!(after.contains("[ai.mcp.gateway]"));
        assert!(after.contains("mode = \"daemon\""));
        assert!(after.contains("lazy_catalog = true"));
        assert!(after.contains("theme  = \"nord\""));
    }

    #[test]
    fn refresh_generated_aibox_toml_comments_preserves_harness_order() {
        let tmp = TempDir::new().unwrap();
        fs::write(
            tmp.path().join("aibox.toml"),
            r#"apiVersion = "aibox.projectious.work/v1"
kind = "Workspace"
# =============================================================================
# aibox.toml — single source of truth for your aibox project.
# All .devcontainer/ files are generated from this. Edit here, run `aibox sync`.
# =============================================================================

[aibox]
config_schema = "1.0.0"
profile = "human-dev"

[metadata]
name = "demo"

[image]
version = "0.23.10"
base = "debian"

[container]
name = "demo"

[context]
schema_version = "1.0.0"
packages = ["product"]

[ai]
harnesses = ["codex", "claude", "gemini"]

[processkit]
source = "https://github.com/projectious-work/processkit.git"
version = "v0.25.7"
src_path = "src"

[customization]
theme = "nord"
prompt = "arrow"
layout = "ai"

[audio]
enabled = false
"#,
        )
        .unwrap();

        refresh_generated_aibox_toml_comments(tmp.path()).unwrap();

        let after = fs::read_to_string(tmp.path().join("aibox.toml")).unwrap();
        let codex = after.find(r#"harness = "codex", enable = true"#).unwrap();
        let claude = after.find(r#"harness = "claude", enable = true"#).unwrap();
        let gemini = after.find(r#"harness = "gemini", enable = true"#).unwrap();
        assert!(
            codex < claude && claude < gemini,
            "comment refresh must keep original harness order:\n{after}"
        );
    }

    #[test]
    fn generated_comment_refresh_detects_addon_catalog_changes() {
        let base = "# aibox.toml — single source of truth\n\
# Addon catalog — uncomment/comment one block header\n\
# Skill catalog — uncomment/comment one line\n\
# [customization.tmux.title]\n\
# Inside an enabled addon, omitted default-enabled tools stay enabled. Uncomment\n\
# a tool line to pin a version, enable an off-by-default tool, or disable a default-on tool.\n";
        let current = format!("{base}# Addon catalog fingerprint: new-catalog\n");
        let stale = format!("{base}# Addon catalog fingerprint: old-catalog\n");

        assert!(!should_refresh_generated_aibox_toml_comments_for_catalog(
            &current,
            "new-catalog"
        ));
        assert!(should_refresh_generated_aibox_toml_comments_for_catalog(
            &stale,
            "new-catalog"
        ));
        assert!(should_refresh_generated_aibox_toml_comments_for_catalog(
            base,
            "new-catalog"
        ));
    }

    #[test]
    fn refresh_generated_aibox_toml_comments_skips_unknown_schema_keys() {
        let tmp = TempDir::new().unwrap();
        let before = r#"# aibox.toml — single source of truth for your aibox project.
[aibox]
config_schema = "1.0.0"

[container]
name = "demo"

[unknown]
value = true

# Run `aibox addon list` to see all available addons.
"#;
        fs::write(tmp.path().join("aibox.toml"), before).unwrap();

        refresh_generated_aibox_toml_comments(tmp.path()).unwrap();

        let after = fs::read_to_string(tmp.path().join("aibox.toml")).unwrap();
        assert_eq!(after, before);
    }

    #[test]
    fn standardize_aibox_toml_rewrites_schema_clean_config_to_canonical_shape() {
        let tmp = TempDir::new().unwrap();
        fs::write(
            tmp.path().join("aibox.toml"),
            r#"[container]
name = "demo"

[ai]
model_providers = ["openai"]

# User left the table header active while commenting its controls.
[ai.harness.claude]

[ai.harness.codex]
enabled = true
install = true

[processkit]
version = "unset"

[customization]
theme = "nord"
layout = "ai"
"#,
        )
        .unwrap();

        standardize_aibox_toml(tmp.path()).unwrap();

        let after = fs::read_to_string(tmp.path().join("aibox.toml")).unwrap();
        assert!(after.contains("# aibox.toml — single source of truth"));
        assert!(after.contains("theme  = \"nord\""));
        assert!(!after.contains("theme  = \"dracula\""));
        assert!(after.contains("#   { harness = \"claude\", enable = true, install = true },"));
        assert!(!after.contains("\n[ai.harness.claude]\n"));
        assert!(after.contains("harnesses = ["));
        assert!(after.contains("{ harness = \"codex\", enable = true, install = true }"));
        assert!(!after.contains("[[ai.harnesses]]"));
        assert!(after.contains("[context]\nmode = \"processkit\"\npackages = [\"product\"]"));
        assert!(!after.to_ascii_lowercase().contains("deprecated"));
        assert!(after.contains("    \"actor-profile\", #"));
        assert!(!after.contains("    # \"actor-profile\", # explicitly enable;"));
        assert!(after.contains("[ai.execution]"));
        assert!(after.contains("# [ai.execution.claude]"));
        assert!(after.contains("# [ai.execution.codex]"));
        let ai = after.find("[ai]").unwrap();
        let ai_mcp = after.find("[ai.mcp.gateway]").unwrap();
        let processkit = after.find("[processkit]").unwrap();
        assert!(ai < ai_mcp && ai_mcp < processkit);
    }

    #[test]
    fn standardize_aibox_toml_preserves_legacy_alternate_variant() {
        // theme = "ayu-mirage" is a legacy concrete alternate variant.
        // Standardize must rewrite it as theme = "ayu", mode = "dark",
        // variant = "mirage" so the family-form round-trip preserves
        // the user's original choice. Without the deserializer's
        // mode/variant override, this would silently degrade to AyuDark.
        let tmp = TempDir::new().unwrap();
        fs::write(
            tmp.path().join("aibox.toml"),
            r#"[container]
name = "demo"

[ai]
model_providers = ["openai"]

[ai.harness.codex]
enabled = true
install = true

[processkit]
version = "unset"

[customization]
theme = "ayu-mirage"
mode = "auto"
layout = "ai"
"#,
        )
        .unwrap();

        standardize_aibox_toml(tmp.path()).unwrap();

        let after = fs::read_to_string(tmp.path().join("aibox.toml")).unwrap();
        assert!(
            after.contains("theme  = \"ayu\""),
            "family form expected:\n{after}"
        );
        assert!(
            after.contains("mode   = \"dark\""),
            "mode locked to dark expected:\n{after}"
        );
        assert!(
            after.contains("variant = \"mirage\""),
            "alternate variant expected:\n{after}"
        );

        // Round-trip: re-parse should resolve to the original concrete theme.
        let config = crate::config::AiboxConfig::load(&tmp.path().join("aibox.toml")).unwrap();
        assert_eq!(config.customization.theme, crate::config::ThemeFamily::Ayu);
        assert_eq!(
            config.customization.variant.as_deref(),
            Some("mirage"),
            "variant should round-trip"
        );
        // host_mode = None to make the test deterministic.
        let resolved = config.customization.resolved_theme_for_host_mode(None);
        assert_eq!(resolved, crate::config::Theme::AyuMirage);
    }

    #[test]
    fn standardize_aibox_toml_preserves_legacy_light_theme_under_auto_mode() {
        // theme = "ayu-light" with mode = "auto" must lock to mode = "light"
        // on standardize. Otherwise the family-form round-trip would resolve
        // via the auto fallback (None -> Dark) and give AyuDark instead.
        let tmp = TempDir::new().unwrap();
        fs::write(
            tmp.path().join("aibox.toml"),
            r#"[container]
name = "demo"

[ai]
model_providers = ["openai"]

[ai.harness.codex]
enabled = true
install = true

[processkit]
version = "unset"

[customization]
theme = "ayu-light"
mode = "auto"
layout = "ai"
"#,
        )
        .unwrap();

        standardize_aibox_toml(tmp.path()).unwrap();

        let after = fs::read_to_string(tmp.path().join("aibox.toml")).unwrap();
        assert!(
            after.contains("theme  = \"ayu\""),
            "expected family form:\n{after}"
        );
        assert!(
            after.contains("mode   = \"light\""),
            "mode locked to light expected:\n{after}"
        );
        // The scaffold prints a commented "# variant = <name>" hint; assert no
        // active (uncommented) variant line was emitted for the canonical light.
        assert!(
            !after.lines().any(|l| {
                let trimmed = l.trim_start();
                !trimmed.starts_with('#') && trimmed.starts_with("variant")
            }),
            "no active variant line should be emitted for canonical light:\n{after}"
        );

        let config = crate::config::AiboxConfig::load(&tmp.path().join("aibox.toml")).unwrap();
        let resolved = config.customization.resolved_theme_for_host_mode(None);
        assert_eq!(resolved, crate::config::Theme::AyuLight);
    }

    #[test]
    fn standardize_aibox_toml_rejects_legacy_multiplexer_status_table() {
        // BR-LEGACY-MUX-EXCISE (DEC-20260508_1515-SilentAsh, v0.25.6):
        // legacy multiplexer aliases were hard-cut. standardize_aibox_toml
        // now refuses to rewrite a config that still carries them.
        let tmp = TempDir::new().unwrap();
        fs::write(
            tmp.path().join("aibox.toml"),
            r#"[container]
name = "demo"

[customization]
layout = "ai"

[customization.legacy_mux_status]
mode = "hidden"
"#,
        )
        .unwrap();

        let err = standardize_aibox_toml(tmp.path()).unwrap_err();
        assert!(err.to_string().contains("Cannot standardize"));
    }

    #[test]
    fn standardize_adds_no_skills_to_a_harness_only_file() {
        let dir = tempfile::tempdir().unwrap();
        let path = dir.path().join("aibox.toml");
        for (mode, expected) in [("harness-only", false), ("processkit", true)] {
            fs::write(
                &path,
                format!(
                    "[aibox]\nversion = \"0.35.9\"\n\n[container]\nname = \"x\"\n\n\
                     [context]\nmode = \"{mode}\"\n"
                ),
            )
            .unwrap();
            standardize_aibox_toml(dir.path()).unwrap();
            let text = fs::read_to_string(&path).unwrap();
            assert_eq!(text.contains("\n[skills]\n"), expected, "{mode}\n{text}");
        }
    }

    #[test]
    fn standardize_aibox_toml_rejects_unknown_schema_keys() {
        let tmp = TempDir::new().unwrap();
        fs::write(
            tmp.path().join("aibox.toml"),
            r#"[container]
name = "demo"

[unknown]
value = true
"#,
        )
        .unwrap();

        let err = standardize_aibox_toml(tmp.path()).unwrap_err();
        assert!(err.to_string().contains("Cannot standardize"));
        let after = fs::read_to_string(tmp.path().join("aibox.toml")).unwrap();
        assert!(after.contains("[unknown]"));
    }

    #[test]
    fn context_migration_noop_when_no_old_keys() {
        let tmp = TempDir::new().unwrap();
        write_aibox_toml(tmp.path(), "");
        let before = fs::read_to_string(tmp.path().join("aibox.toml")).unwrap();
        migrate_processkit_context_settings(tmp.path()).unwrap();
        let after = fs::read_to_string(tmp.path().join("aibox.toml")).unwrap();
        assert_eq!(before, after, "file should be unchanged when no old keys");
    }

    #[test]
    fn context_migration_noop_when_no_aibox_toml() {
        let tmp = TempDir::new().unwrap();
        // No aibox.toml — should be a silent no-op.
        migrate_processkit_context_settings(tmp.path()).unwrap();
    }

    #[test]
    fn context_migration_removes_id_keys_from_aibox_toml() {
        let tmp = TempDir::new().unwrap();
        write_aibox_toml(tmp.path(), "id_format = \"word\"\nid_slug = false\n");

        // Create the skill directory (but not settings.toml).
        let skill_config = tmp.path().join("context/skills/id-management/config");
        fs::create_dir_all(&skill_config).unwrap();

        migrate_processkit_context_settings(tmp.path()).unwrap();

        let after = fs::read_to_string(tmp.path().join("aibox.toml")).unwrap();
        assert!(!after.contains("id_format"), "id_format should be removed");
        assert!(!after.contains("id_slug"), "id_slug should be removed");
        assert!(
            after.contains("schema_version"),
            "schema_version should remain"
        );
        assert!(after.contains("packages"), "packages should remain");

        // settings.toml should have been written.
        let settings = fs::read_to_string(skill_config.join("settings.toml")).unwrap();
        assert!(settings.contains("[ids]"));
        assert!(settings.contains("format = \"word\""));
        assert!(settings.contains("slug   = false"));
    }

    #[test]
    fn context_migration_skips_write_if_settings_toml_exists() {
        let tmp = TempDir::new().unwrap();
        write_aibox_toml(tmp.path(), "id_format = \"uuid\"\n");

        let skill_config = tmp.path().join("context/skills/id-management/config");
        fs::create_dir_all(&skill_config).unwrap();
        let existing = "# already set up by agent\n[ids]\nformat = \"word\"\n";
        fs::write(skill_config.join("settings.toml"), existing).unwrap();

        migrate_processkit_context_settings(tmp.path()).unwrap();

        // Old key removed from aibox.toml.
        let after = fs::read_to_string(tmp.path().join("aibox.toml")).unwrap();
        assert!(!after.contains("id_format"));

        // settings.toml NOT overwritten.
        let settings = fs::read_to_string(skill_config.join("settings.toml")).unwrap();
        assert_eq!(
            settings, existing,
            "existing settings.toml should not be overwritten"
        );
    }

    #[test]
    fn context_migration_handles_directories_sub_table() {
        let tmp = TempDir::new().unwrap();
        let extra = "[context.directories]\nWorkItem = \"workitems\"\nLogEntry = \"logs\"\n";
        // Write as raw file since write_aibox_toml uses format! which won't nest tables cleanly.
        let content = format!(
            "[aibox]\nversion = \"0.17.3\"\n[container]\nname = \"t\"\n\
             [context]\nschema_version = \"1.0.0\"\npackages = [\"managed\"]\n\n{extra}"
        );
        fs::write(tmp.path().join("aibox.toml"), content).unwrap();

        let skill_config = tmp.path().join("context/skills/index-management/config");
        fs::create_dir_all(&skill_config).unwrap();

        migrate_processkit_context_settings(tmp.path()).unwrap();

        let after = fs::read_to_string(tmp.path().join("aibox.toml")).unwrap();
        assert!(
            !after.contains("[context.directories]"),
            "directories sub-table should be removed"
        );

        let settings = fs::read_to_string(skill_config.join("settings.toml")).unwrap();
        assert!(settings.contains("[directories]"));
        assert!(settings.contains("WorkItem"));
    }

    #[test]
    fn context_migration_is_idempotent() {
        let tmp = TempDir::new().unwrap();
        write_aibox_toml(tmp.path(), "id_format = \"word\"\n");

        let skill_config = tmp.path().join("context/skills/id-management/config");
        fs::create_dir_all(&skill_config).unwrap();

        migrate_processkit_context_settings(tmp.path()).unwrap();
        let after_first = fs::read_to_string(tmp.path().join("aibox.toml")).unwrap();

        migrate_processkit_context_settings(tmp.path()).unwrap();
        let after_second = fs::read_to_string(tmp.path().join("aibox.toml")).unwrap();

        assert_eq!(after_first, after_second, "second run must be a no-op");
    }

    #[test]
    fn context_migration_removed_aibox_toml_remains_valid() {
        let tmp = TempDir::new().unwrap();
        write_aibox_toml(tmp.path(), "id_format = \"word\"\nid_slug = true\n");

        let skill_config = tmp.path().join("context/skills/id-management/config");
        fs::create_dir_all(&skill_config).unwrap();

        migrate_processkit_context_settings(tmp.path()).unwrap();

        let after = fs::read_to_string(tmp.path().join("aibox.toml")).unwrap();
        crate::config::AiboxConfig::from_str(&after)
            .expect("aibox.toml must remain valid after migration");
    }

    #[test]
    fn test_chrono_free_date_returns_valid_format() {
        let date = chrono_free_date();
        // Should be YYYY-MM-DD or "unknown"
        if date != "unknown" {
            assert_eq!(date.len(), 10, "date should be 10 chars: {}", date);
            assert_eq!(&date[4..5], "-", "should have dash at pos 4");
            assert_eq!(&date[7..8], "-", "should have dash at pos 7");
        }
    }

    // -- FIX 1: aibox.toml version takes precedence over CARGO_PKG_VERSION ---

    fn write_aibox_toml_with_version(dir: &std::path::Path, version: &str) {
        let content = format!(
            "[aibox]\nversion = \"{}\"\n[container]\nname = \"test\"\n",
            version
        );
        fs::write(dir.join("aibox.toml"), content).unwrap();
    }

    #[test]
    fn migration_uses_aibox_toml_version_when_concrete() {
        let tmp = TempDir::new().unwrap();
        // Lock records an old version different from both CARGO_PKG_VERSION and
        // the aibox.toml version so we can observe which one becomes `to`.
        write_sample_lock(tmp.path(), "0.0.1");
        write_aibox_toml_with_version(tmp.path(), "99.99.99");

        check_and_generate_migration_in(tmp.path()).unwrap();

        let migrations_dir = tmp.path().join("context/migrations");
        let entries: Vec<_> = fs::read_dir(&migrations_dir)
            .unwrap()
            .filter_map(|e| e.ok())
            .collect();
        // The migration filename must use the aibox.toml version as the `to` version.
        let found = entries.iter().any(|e| {
            e.file_name()
                .to_string_lossy()
                .ends_with("0.0.1-to-99.99.99.md")
        });
        assert!(
            found,
            "migration doc should use aibox.toml version (99.99.99) as to_version, not CARGO_PKG_VERSION"
        );
    }

    #[test]
    fn migration_falls_back_to_cargo_version_when_aibox_toml_says_latest() {
        let tmp = TempDir::new().unwrap();
        write_sample_lock(tmp.path(), "0.0.1");
        write_aibox_toml_with_version(tmp.path(), "latest");

        check_and_generate_migration_in(tmp.path()).unwrap();

        let migrations_dir = tmp.path().join("context/migrations");
        let cargo_ver = env!("CARGO_PKG_VERSION");
        let suffix = format!("0.0.1-to-{}.md", cargo_ver);
        let entries: Vec<_> = fs::read_dir(&migrations_dir)
            .unwrap()
            .filter_map(|e| e.ok())
            .collect();
        let found = entries
            .iter()
            .any(|e| e.file_name().to_string_lossy().ends_with(&suffix));
        assert!(
            found,
            "when aibox.toml says 'latest', should fall back to CARGO_PKG_VERSION ({})",
            cargo_ver
        );
    }

    #[test]
    fn migration_falls_back_to_cargo_version_when_no_aibox_toml() {
        let tmp = TempDir::new().unwrap();
        write_sample_lock(tmp.path(), "0.0.1");
        // No aibox.toml at all.

        check_and_generate_migration_in(tmp.path()).unwrap();

        let migrations_dir = tmp.path().join("context/migrations");
        let cargo_ver = env!("CARGO_PKG_VERSION");
        let suffix = format!("0.0.1-to-{}.md", cargo_ver);
        let entries: Vec<_> = fs::read_dir(&migrations_dir)
            .unwrap()
            .filter_map(|e| e.ok())
            .collect();
        let found = entries
            .iter()
            .any(|e| e.file_name().to_string_lossy().ends_with(&suffix));
        assert!(
            found,
            "without aibox.toml should fall back to CARGO_PKG_VERSION ({})",
            cargo_ver
        );
    }
}
