//! When the installed processkit content counts as changed.

use sha2::Digest;
use sha2::Sha256;
use std::fs;
use std::path::Path;

/// Tag the install-hash output format. Bump whenever the set of files we
/// fingerprint changes, so legacy hashes computed under a prior rule set
/// can be detected and silently re-stamped instead of surfacing as drift.
///
/// v1 (legacy, no prefix): hashed every file under the install roots.
/// v2: same roots, but skips per-skill `config/` subdirectories because
///     `settings.toml` files under those are explicitly agent-mutable
///     per `AGENTS.md`. Including them turned every legitimate setting
///     edit into a "Stale install_hash_mismatch" warning on next
///     `aibox apply`.
const INSTALL_HASH_FORMAT_TAG: &str = "v2";

/// True for files that live under a per-skill `config/` subdirectory —
/// e.g. `context/skills/processkit/<skill>/config/settings.toml`. These
/// hold runtime configuration the agent is explicitly allowed (and
/// expected) to edit, so they must not feed into the install fingerprint.
fn is_user_mutable_skill_config(rel_path: &Path) -> bool {
    let mut iter = rel_path.components().peekable();
    let mut saw_skills = false;
    while let Some(comp) = iter.next() {
        let segment = match comp.as_os_str().to_str() {
            Some(s) => s,
            None => continue,
        };
        if segment == "skills" {
            saw_skills = true;
            continue;
        }
        if saw_skills && segment == "config" {
            // Only treat `config` as user-mutable when it appears as a
            // directory segment with something nested under it — the
            // top-level path passes through here too.
            return iter.peek().is_some();
        }
    }
    false
}

/// Compute a SHA256 fingerprint over the broad processkit-shipped
/// install payload.
///
/// Walks (in sorted-path order) every regular file under any of:
///
/// 1. `context/skills/processkit/<skill>/**` — every file under the
///    processkit-owned subtree of live skills (server.py, SKILL.md,
///    mcp-config.json, prompt fragments, etc.). **Only the
///    `processkit/` category** is in scope; user-authored skills under
///    other categories are deliberately excluded. Files inside any
///    `<skill>/config/` subdirectory are also skipped — those hold
///    `settings.toml` files that AGENTS.md designates as agent-editable.
/// 2. `context/skills/_lib/**` — the shared Python lib used by every
///    processkit MCP server.
/// 3. `context/schemas/**` — entity-layer schemas.
/// 4. `context/state-machines/**` — entity-layer state machines.
/// 5. `context/processes/**` — agent-readable process docs.
///
/// `context/templates/**` is **not** included — that's the upstream
/// reference mirror, owned by a separate concern (the 3-way diff).
///
/// For every visited file we feed `(rel_path_bytes, b"\0",
/// file_content_bytes, b"\0")` into a single `Sha256` hasher. The
/// path is relative to `project_root` and the directory walk is
/// deterministic because we sort the collected file list before
/// hashing. The hex digest is prefixed with `INSTALL_HASH_FORMAT_TAG`
/// (`"v2:<hex>"`) so format upgrades can be detected on read; see
/// [`legacy_install_hash`] for the inverse predicate. Returns
/// `Some(prefixed_digest)` when at least one file was hashed, otherwise
/// `None` (no processkit content installed yet).
///
/// Renames, content edits, additions, and removals all invalidate the
/// fingerprint — which is the WS-7 contract: any change to a
/// processkit-shipped file under the live tree will be detected on the
/// next sync, regardless of whether `mcp-config.json` itself changed.
/// Edits to agent-mutable `<skill>/config/settings.toml` files are the
/// one documented exception.
pub fn compute_processkit_install_fingerprint(project_root: &Path) -> Option<String> {
    // Roots we care about, project-root-relative. Order is purely
    // documentation — we sort the merged file list before hashing, so
    // these roots can be added/reordered without changing any hash.
    let roots: [std::path::PathBuf; 5] = [
        project_root
            .join("context")
            .join("skills")
            .join("processkit"),
        project_root.join("context").join("skills").join("_lib"),
        project_root.join("context").join("schemas"),
        project_root.join("context").join("state-machines"),
        project_root.join("context").join("processes"),
    ];

    let mut paths: Vec<std::path::PathBuf> = Vec::new();
    for root in &roots {
        collect_files_recursive(root, &mut paths);
    }

    // Drop agent-mutable per-skill config files before sorting, so the
    // hash is invariant under `settings.toml` edits.
    paths.retain(|p| match p.strip_prefix(project_root) {
        Ok(rel) => !is_user_mutable_skill_config(rel),
        Err(_) => true,
    });

    if paths.is_empty() {
        return None;
    }

    // Sort for deterministic order across hosts and walk strategies.
    paths.sort();

    let mut hasher = Sha256::new();
    for path in &paths {
        // Feed relative path (so renames are detected).
        if let Ok(rel) = path.strip_prefix(project_root) {
            // Use forward-slash form so the hash is stable across
            // Windows and Unix hosts.
            let rel_str = crate::lock::path_to_forward_slash(rel);
            hasher.update(rel_str.as_bytes());
            hasher.update(b"\0");
        }
        // Feed file content (so edits are detected).
        if let Ok(content) = fs::read(path) {
            hasher.update(&content);
            hasher.update(b"\0");
        }
    }

    Some(format!(
        "{}:{}",
        INSTALL_HASH_FORMAT_TAG,
        crate::lock::hex_lower(hasher.finalize())
    ))
}

/// Return true when `stored` is a hash that was computed under the v1
/// (untagged, pre–per-skill-config-exclusion) format. Used by the
/// integrity check to recognise legacy values and silently re-stamp
/// them on the first `aibox apply` after upgrade, instead of surfacing
/// as `install_hash_mismatch` drift.
pub fn is_legacy_install_hash(stored: &str) -> bool {
    // A v2+ hash is `"vN:<hex>"`; a legacy hash is bare hex. We accept
    // any future `vN:` prefix as "non-legacy" so a later format bump
    // doesn't accidentally treat its own output as legacy.
    !stored
        .split_once(':')
        .map(|(prefix, rest)| {
            prefix.starts_with('v')
                && prefix[1..].chars().all(|c| c.is_ascii_digit())
                && !rest.is_empty()
        })
        .unwrap_or(false)
}

/// Recursive directory walk — appends every regular file found under
/// `dir` (skipping the standard ignore set: `.git`, `__pycache__`,
/// `.fetch-complete`, dotfiles, `*.pyc`) into `out`. Silent on I/O
/// errors so an unreadable corner of the tree degrades gracefully
/// rather than aborting the whole fingerprint.
fn collect_files_recursive(dir: &Path, out: &mut Vec<std::path::PathBuf>) {
    if !dir.is_dir() {
        return;
    }
    let entries = match fs::read_dir(dir) {
        Ok(rd) => rd,
        Err(_) => return,
    };
    for entry in entries.flatten() {
        let name = entry.file_name();
        let name_str = name.to_string_lossy();
        if crate::lock::should_skip_entry(&name_str) {
            continue;
        }
        let path = entry.path();
        match entry.file_type() {
            Ok(ft) if ft.is_dir() => collect_files_recursive(&path, out),
            Ok(ft) if ft.is_file() => out.push(path),
            // Symlinks and other entry kinds: skip — the install path
            // never produces them under processkit-owned subtrees.
            _ => {}
        }
    }
}

/// Back-compat shim for the pre-WS-7 `compute_mcp_configs_fingerprint`
/// name. Forwards to [`compute_processkit_install_fingerprint`]. Kept
/// for one version so any external caller that still imports the old
/// name catches the rename via the deprecation warning.
#[deprecated(
    since = "0.19.3",
    note = "renamed to compute_processkit_install_fingerprint; the new function covers a broader file set"
)]
#[allow(dead_code)]
pub fn compute_mcp_configs_fingerprint(project_root: &Path) -> Option<String> {
    compute_processkit_install_fingerprint(project_root)
}

/// Read the expected MCP config hash from
/// `context/.processkit-mcp-manifest.json`, if it exists.
/// Returns `None` when the manifest is absent or unparseable.
pub fn read_processkit_mcp_manifest_hash(project_root: &Path) -> Option<String> {
    let path = project_root.join(crate::processkit_vocab::PROCESSKIT_MCP_MANIFEST);
    let body = fs::read_to_string(&path).ok()?;
    let v: serde_json::Value = serde_json::from_str(&body).ok()?;
    v.get("mcp_config_hash")?.as_str().map(String::from)
}

#[cfg(test)]
mod tests {
    use super::*;
    use tempfile::TempDir;

    #[test]
    fn compute_fingerprint_returns_none_when_no_processkit_content() {
        let dir = TempDir::new().unwrap();
        let result = compute_processkit_install_fingerprint(dir.path());
        assert!(result.is_none());
    }

    #[test]
    fn compute_fingerprint_carries_format_tag() {
        let dir = TempDir::new().unwrap();
        let path = dir
            .path()
            .join("context/skills/processkit/my-skill/mcp/mcp-config.json");
        fs::create_dir_all(path.parent().unwrap()).unwrap();
        fs::write(&path, r#"{"mcpServers":{}}"#).unwrap();
        let h = compute_processkit_install_fingerprint(dir.path()).unwrap();
        assert!(
            h.starts_with("v2:"),
            "fingerprint must be tagged with the install-hash format version (got {h})"
        );
        assert!(
            !is_legacy_install_hash(&h),
            "tagged hash {h} must not be detected as legacy"
        );
    }

    #[test]
    fn is_legacy_install_hash_recognises_pre_v2_strings() {
        // v1 (pre-WS-7-config-exclusion) hashes were bare hex, no prefix.
        assert!(is_legacy_install_hash(
            "a292fab4999922930a06c83f0976067dc6c017d1debf83163d3e2129d7fb0440"
        ));
        // v2 hashes carry the prefix.
        assert!(!is_legacy_install_hash("v2:abcdef0123"));
        // Future-proofing: any `vN:` prefix is treated as non-legacy.
        assert!(!is_legacy_install_hash("v3:abc"));
        // Malformed value: no prefix, treat as legacy (safe re-stamp).
        assert!(is_legacy_install_hash(""));
    }

    #[test]
    fn compute_fingerprint_ignores_per_skill_config_edits() {
        // Reproduces the bug behind "Repairing processkit template mirror
        // ... install_hash_mismatch" appearing on every aibox apply: the
        // agent legitimately edits `<skill>/config/settings.toml` per
        // AGENTS.md, and the fingerprint used to flip on every such edit.
        let dir = TempDir::new().unwrap();
        let skill_root = dir.path().join("context/skills/processkit/my-skill");
        fs::create_dir_all(skill_root.join("mcp")).unwrap();
        fs::create_dir_all(skill_root.join("config")).unwrap();
        fs::write(
            skill_root.join("mcp/mcp-config.json"),
            r#"{"mcpServers":{}}"#,
        )
        .unwrap();
        fs::write(skill_root.join("config/settings.toml"), "key = \"a\"\n").unwrap();

        let h1 = compute_processkit_install_fingerprint(dir.path()).unwrap();

        // Edit the user-mutable settings.toml: hash must stay constant.
        fs::write(skill_root.join("config/settings.toml"), "key = \"b\"\n").unwrap();
        let h2 = compute_processkit_install_fingerprint(dir.path()).unwrap();
        assert_eq!(
            h1, h2,
            "edits to per-skill config/settings.toml must not change the install fingerprint"
        );

        // Edit a non-config file under the same skill: hash must change.
        fs::write(
            skill_root.join("mcp/mcp-config.json"),
            r#"{"mcpServers":{"x":{"command":"true","args":[]}}}"#,
        )
        .unwrap();
        let h3 = compute_processkit_install_fingerprint(dir.path()).unwrap();
        assert_ne!(
            h1, h3,
            "edits to non-config files must still invalidate the install fingerprint"
        );
    }

    #[test]
    fn is_user_mutable_skill_config_classifies_correctly() {
        use std::path::Path;
        assert!(is_user_mutable_skill_config(Path::new(
            "context/skills/processkit/my-skill/config/settings.toml"
        )));
        assert!(is_user_mutable_skill_config(Path::new(
            "context/skills/_lib/foo/config/nested/value.toml"
        )));
        // Files immediately named `config` (not inside a `config/` dir)
        // must not be skipped — e.g. `_lib/processkit/config.py`.
        assert!(!is_user_mutable_skill_config(Path::new(
            "context/skills/_lib/processkit/config.py"
        )));
        // Files outside `skills/` are out of scope for the exclusion.
        assert!(!is_user_mutable_skill_config(Path::new(
            "context/schemas/config/foo.yaml"
        )));
        // SKILL.md must stay in the hash.
        assert!(!is_user_mutable_skill_config(Path::new(
            "context/skills/processkit/my-skill/SKILL.md"
        )));
    }

    #[test]
    fn compute_fingerprint_changes_when_config_content_changes() {
        let dir = TempDir::new().unwrap();
        // Create a processkit skill with an mcp-config.json (note: the
        // category is now `processkit`, not arbitrary — only that
        // subtree is in WS-7's scope).
        let path = dir
            .path()
            .join("context/skills/processkit/my-skill/mcp/mcp-config.json");
        fs::create_dir_all(path.parent().unwrap()).unwrap();
        fs::write(
            &path,
            r#"{"mcpServers":{"my-skill":{"command":"uv","args":[],"env":{}}}}"#,
        )
        .unwrap();

        let h1 = compute_processkit_install_fingerprint(dir.path()).unwrap();
        fs::write(
            &path,
            r#"{"mcpServers":{"my-skill":{"command":"python","args":[],"env":{}}}}"#,
        )
        .unwrap();
        let h2 = compute_processkit_install_fingerprint(dir.path()).unwrap();
        assert_ne!(h1, h2);
    }

    #[test]
    fn compute_fingerprint_changes_when_new_skill_added() {
        let dir = TempDir::new().unwrap();
        let path1 = dir
            .path()
            .join("context/skills/processkit/skill-a/mcp/mcp-config.json");
        fs::create_dir_all(path1.parent().unwrap()).unwrap();
        fs::write(
            &path1,
            r#"{"mcpServers":{"skill-a":{"command":"uv","args":[],"env":{}}}}"#,
        )
        .unwrap();

        let h1 = compute_processkit_install_fingerprint(dir.path()).unwrap();

        let path2 = dir
            .path()
            .join("context/skills/processkit/skill-b/mcp/mcp-config.json");
        fs::create_dir_all(path2.parent().unwrap()).unwrap();
        fs::write(
            &path2,
            r#"{"mcpServers":{"skill-b":{"command":"uv","args":[],"env":{}}}}"#,
        )
        .unwrap();

        let h2 = compute_processkit_install_fingerprint(dir.path()).unwrap();
        assert_ne!(h1, h2);
    }

    /// WS-7 broadening: editing a non-mcp-config file under a
    /// processkit skill (e.g. SKILL.md or server.py) must invalidate
    /// the hash. This is the case the old narrow fingerprint missed —
    /// e.g. the v0.21.0 `reload_schemas` tool added to four `server.py`
    /// files without touching any `mcp-config.json`.
    #[test]
    fn compute_fingerprint_changes_when_skill_md_edited() {
        let dir = TempDir::new().unwrap();
        let skill_md = dir.path().join("context/skills/processkit/foo/SKILL.md");
        fs::create_dir_all(skill_md.parent().unwrap()).unwrap();
        fs::write(&skill_md, "---\nname: foo\n---\nv1\n").unwrap();
        let h1 = compute_processkit_install_fingerprint(dir.path()).unwrap();

        fs::write(&skill_md, "---\nname: foo\n---\nv2 changed\n").unwrap();
        let h2 = compute_processkit_install_fingerprint(dir.path()).unwrap();
        assert_ne!(
            h1, h2,
            "editing SKILL.md under processkit/ must invalidate the fingerprint"
        );
    }

    /// WS-7 broadening: editing a schema YAML must invalidate the
    /// hash. The narrow pre-WS-7 fingerprint didn't cover schemas at
    /// all, so a workitem.yaml change went undetected.
    #[test]
    fn compute_fingerprint_changes_when_schema_yaml_edited() {
        let dir = TempDir::new().unwrap();
        let schema = dir.path().join("context/schemas/workitem.yaml");
        fs::create_dir_all(schema.parent().unwrap()).unwrap();
        fs::write(&schema, "name: workitem\nfields: []\n").unwrap();
        let h1 = compute_processkit_install_fingerprint(dir.path()).unwrap();

        fs::write(&schema, "name: workitem\nfields:\n  - id\n").unwrap();
        let h2 = compute_processkit_install_fingerprint(dir.path()).unwrap();
        assert_ne!(
            h1, h2,
            "editing context/schemas/*.yaml must invalidate the fingerprint"
        );
    }

    /// WS-7 explicitly excludes user-authored skills outside the
    /// `processkit/` category. Adding a file under
    /// `context/skills/<other>/...` must NOT change the hash.
    #[test]
    fn compute_fingerprint_ignores_non_processkit_skills() {
        let dir = TempDir::new().unwrap();
        // Seed at least one processkit file so the hash is Some(..).
        let pk_skill = dir.path().join("context/skills/processkit/foo/SKILL.md");
        fs::create_dir_all(pk_skill.parent().unwrap()).unwrap();
        fs::write(&pk_skill, "v1\n").unwrap();
        let h1 = compute_processkit_install_fingerprint(dir.path()).unwrap();

        // Add a user-authored skill under a different category.
        let user_skill = dir.path().join("context/skills/user-pack/bar/SKILL.md");
        fs::create_dir_all(user_skill.parent().unwrap()).unwrap();
        fs::write(&user_skill, "user-owned\n").unwrap();
        let h2 = compute_processkit_install_fingerprint(dir.path()).unwrap();
        assert_eq!(
            h1, h2,
            "user-authored skills outside processkit/ must not affect the fingerprint"
        );
    }

    #[test]
    fn read_manifest_hash_returns_none_when_absent() {
        let dir = TempDir::new().unwrap();
        let result = read_processkit_mcp_manifest_hash(dir.path());
        assert!(result.is_none());
    }

    #[test]
    fn read_manifest_hash_extracts_value() {
        let dir = TempDir::new().unwrap();
        let path = dir.path().join("context/.processkit-mcp-manifest.json");
        fs::create_dir_all(path.parent().unwrap()).unwrap();
        fs::write(
            &path,
            r#"{"mcp_config_hash":"abc123def456","other_field":"value"}"#,
        )
        .unwrap();

        let result = read_processkit_mcp_manifest_hash(dir.path());
        assert_eq!(result, Some("abc123def456".to_string()));
    }
}
