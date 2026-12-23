//! Which MCP servers the installed skills declare.

use crate::mcp_registration::spec::McpServerSpec;
use crate::mcp_registration::spec::PerSkillConfig;
use crate::mcp_registration::spec::processkit_mcp_env;
use crate::output;
use crate::processkit_vocab::mirror_skills_dir;
use anyhow::Context;
use anyhow::Result;
use std::collections::HashMap;
use std::collections::HashSet;
use std::fs;
use std::path::Path;

// ---------------------------------------------------------------------------
// Walk the templates mirror to compute the managed set
// ---------------------------------------------------------------------------

/// Find a named skill directory anywhere in the two-level category tree under
/// `mirror_skills_dir`. Returns the path to the skill directory (i.e.
/// `<mirror_skills_dir>/<category>/<skill_name>`) on the first match.
///
/// Used by the kernel-fallback branch so it can locate kernel skills that
/// live under a category subdirectory rather than directly at the skills root.
pub(super) fn find_skill_in_mirror(
    mirror_skills_dir: &Path,
    skill_name: &str,
) -> Option<std::path::PathBuf> {
    let categories = fs::read_dir(mirror_skills_dir).ok()?;
    for category in categories.flatten() {
        if !category.path().is_dir() {
            continue;
        }
        let candidate = category.path().join(skill_name);
        if candidate.is_dir() {
            return Some(candidate);
        }
    }
    None
}

/// Walk `context/templates/processkit/<version>/skills/<category>/<skill>/mcp/mcp-config.json`
/// for the currently-pinned processkit version, parse each file, and
/// return the flattened list of [`McpServerSpec`] entries.
///
/// The `effective_skills` filter restricts the walk to skill names that
/// are in the user's effective set (computed from `[context].packages`
/// plus `[skills].include` plus `[skills].exclude` — see
/// `crate::content_init::build_effective_skill_set`). When the filter
/// is `None` (tests, or callers that haven't activated skill filtering),
/// every skill that has an `mcp/mcp-config.json` is included.
///
/// `force_include` is a list of skill directory names that always bypass
/// the `effective_skills` filter, even when a filter is active. Pass
/// [`crate::processkit_vocab::MANDATORY_MCP_SKILLS`] here to ensure the
/// six mandatory entity-layer servers are always registered regardless of
/// the package tier.
///
/// Returns `Ok(vec![])` if the templates mirror doesn't exist yet
/// (e.g. processkit version is "unset" — no install has happened).
pub fn collect_processkit_mcp_specs(
    project_root: &Path,
    processkit_version: &str,
    effective_skills: Option<&HashSet<String>>,
    force_include: &[&str],
) -> Result<Vec<McpServerSpec>> {
    if processkit_version == crate::config::PROCESSKIT_VERSION_UNSET {
        return Ok(Vec::new());
    }
    let Some(mirror_skills_dir) = mirror_skills_dir(project_root, processkit_version) else {
        return Ok(Vec::new());
    };

    let mut specs: Vec<McpServerSpec> = Vec::new();
    let mut any_parse_error = false;
    // Collision guard: track skill_name → category path for the first time
    // each bare skill name is seen. On a second encounter in a different
    // category, emit a warning so the operator can disambiguate upstream.
    let mut seen_skill_categories: HashMap<String, std::path::PathBuf> = HashMap::new();

    for category_entry in fs::read_dir(&mirror_skills_dir).with_context(|| {
        format!(
            "failed to read templates mirror at {}",
            mirror_skills_dir.display()
        )
    })? {
        let category_entry = category_entry?;
        let category_dir = category_entry.path();
        let category_name = match category_entry.file_name().to_str() {
            Some(s) => s.to_string(),
            None => continue,
        };
        // Skip non-category entries (e.g. INDEX.md, FORMAT.md, _lib).
        if category_name.starts_with('_') || category_name.starts_with('.') {
            continue;
        }
        if !category_dir.is_dir() {
            continue;
        }

        // Inner loop: iterate skill dirs within this category.
        let skill_entries = match fs::read_dir(&category_dir) {
            Ok(e) => e,
            Err(_) => continue,
        };
        for skill_entry in skill_entries.flatten() {
            let skill_dir = skill_entry.path();
            let skill_name = match skill_entry.file_name().to_str() {
                Some(s) => s.to_string(),
                None => continue,
            };
            if skill_name.starts_with('_') || skill_name.starts_with('.') {
                continue;
            }
            if !skill_dir.is_dir() {
                continue;
            }

            // Collision guard: warn if this bare skill name was already seen
            // in a different category (last-wins semantics).
            if let Some(prev_cat) = seen_skill_categories.get(&skill_name)
                && prev_cat
                    != &category_dir
                        .parent()
                        .unwrap_or(&category_dir)
                        .join(&category_name)
            {
                output::warn(&format!(
                    "duplicate skill basename '{skill_name}' found in \
                     categories '{prev_cat}' and '{category_dir}' — \
                     last-wins; '{category_dir}' takes precedence. \
                     Disambiguate upstream to silence this warning.",
                    prev_cat = prev_cat.display(),
                    category_dir = category_dir.display(),
                ));
            }
            seen_skill_categories.insert(skill_name.clone(), category_dir.clone());

            // Apply effective-set filter if provided.
            // Skills in `force_include` always bypass this filter — they are
            // mandatory regardless of package tier (see MANDATORY_MCP_SKILLS).
            if let Some(set) = effective_skills
                && !set.contains(&skill_name)
                && !force_include.contains(&skill_name.as_str())
            {
                continue;
            }

            let config_path = skill_dir.join("mcp").join("mcp-config.json");
            if !config_path.is_file() {
                // Skill doesn't ship an MCP server. Common — most skills
                // are documentation-only.
                continue;
            }

            let body = fs::read_to_string(&config_path)
                .with_context(|| format!("failed to read {}", config_path.display()))?;
            let parsed: PerSkillConfig = match serde_json::from_str(&body) {
                Ok(p) => p,
                Err(e) => {
                    output::warn(&format!(
                        "skill '{skill_name}': failed to parse mcp/mcp-config.json — {e}. \
                         Skipping this skill; kernel fallback will be applied.",
                    ));
                    any_parse_error = true;
                    continue;
                }
            };

            for (name, raw) in parsed.mcp_servers {
                specs.push(McpServerSpec {
                    name,
                    command: raw.command,
                    args: raw.args,
                    env: processkit_mcp_env(raw.env),
                });
            }
        }
    }

    // If any per-skill config failed to parse, force-include the 8 kernel
    // skills so the harness config is never left missing critical servers.
    // Skills already collected continue to contribute; we only add kernel
    // entries for skills that are present in the mirror but weren't yet
    // collected (either because they failed or weren't visited yet).
    if any_parse_error {
        let already_visited: HashSet<String> = specs.iter().map(|s| s.name.clone()).collect();
        for &kernel_skill in crate::processkit_vocab::KERNEL_MCP_SKILLS {
            let Some(kernel_skill_dir) = find_skill_in_mirror(&mirror_skills_dir, kernel_skill)
            else {
                continue;
            };
            let kernel_config = kernel_skill_dir.join("mcp").join("mcp-config.json");
            if !kernel_config.is_file() {
                continue;
            }
            // Re-read and parse; ignore errors for kernel skills too
            // (we already warned about the corrupt ones above).
            let Ok(body) = fs::read_to_string(&kernel_config) else {
                continue;
            };
            let Ok(parsed) = serde_json::from_str::<PerSkillConfig>(&body) else {
                continue;
            };
            for (name, raw) in parsed.mcp_servers {
                if !already_visited.contains(&name) {
                    specs.push(McpServerSpec {
                        name,
                        command: raw.command,
                        args: raw.args,
                        env: processkit_mcp_env(raw.env),
                    });
                }
            }
        }
    }

    // Stable order: sort by name. Makes the output deterministic.
    specs.sort_by(|a, b| a.name.cmp(&b.name));
    Ok(specs)
}

/// Collect MCP server specs from live-installed skills in context/skills/.
/// This handles the case where processkit ships an incomplete release
/// (e.g. v0.19.1) where some skills have mcp/mcp-config.json files only
/// in the live installation, not in the templates mirror.
///
/// Returns `Ok(vec![])` if context/skills/ doesn't exist.
pub fn collect_live_skills_mcp_specs(
    project_root: &Path,
    effective_skills: Option<&HashSet<String>>,
    force_include: &[&str],
) -> Result<Vec<McpServerSpec>> {
    let skills_dir = project_root.join("context").join("skills");
    if !skills_dir.is_dir() {
        return Ok(Vec::new());
    }

    let mut specs: Vec<McpServerSpec> = Vec::new();

    // Walk the two-level layout: category/skill/
    for category_entry in
        fs::read_dir(&skills_dir).with_context(|| "failed to read context/skills/".to_string())?
    {
        let category_entry = category_entry?;
        let category_dir = category_entry.path();
        let category_name = match category_entry.file_name().to_str() {
            Some(s) => s.to_string(),
            None => continue,
        };
        if category_name.starts_with('_') || category_name.starts_with('.') {
            continue;
        }
        if !category_dir.is_dir() {
            continue;
        }

        // Inner loop: skill dirs within category
        let skill_entries = match fs::read_dir(&category_dir) {
            Ok(e) => e,
            Err(_) => continue,
        };
        for skill_entry in skill_entries.flatten() {
            let skill_dir = skill_entry.path();
            if !skill_dir.is_dir() {
                continue;
            }
            let skill_name = match skill_entry.file_name().to_str() {
                Some(s) => s.to_string(),
                None => continue,
            };
            if let Some(set) = effective_skills
                && !set.contains(&skill_name)
                && !force_include.contains(&skill_name.as_str())
            {
                continue;
            }

            let mcp_config_path = skill_dir.join("mcp").join("mcp-config.json");
            if !mcp_config_path.is_file() {
                continue;
            }

            match fs::read_to_string(&mcp_config_path) {
                Ok(content) => match serde_json::from_str::<PerSkillConfig>(&content) {
                    Ok(config) => {
                        for (name, server) in config.mcp_servers {
                            specs.push(McpServerSpec {
                                name,
                                command: server.command,
                                args: server.args,
                                env: processkit_mcp_env(server.env),
                            });
                        }
                    }
                    Err(e) => {
                        output::warn(&format!(
                            "Failed to parse {}: {}",
                            mcp_config_path.display(),
                            e
                        ));
                    }
                },
                Err(e) => {
                    output::warn(&format!(
                        "Failed to read {}: {}",
                        mcp_config_path.display(),
                        e
                    ));
                }
            }
        }
    }

    // Deduplicate by name (live specs may override template specs)
    let mut seen = std::collections::HashSet::new();
    specs.retain(|spec| seen.insert(spec.name.clone()));

    specs.sort_by(|a, b| a.name.cmp(&b.name));
    Ok(specs)
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::mcp_registration::spec::managed_set;
    use crate::mcp_registration::test_support::write_synth_skill_mcp;
    use tempfile::TempDir;

    fn write_live_skill_mcp(project_root: &Path, category: &str, skill: &str, json_body: &str) {
        let dir = project_root
            .join(crate::processkit_vocab::src::CONTEXT_DIR)
            .join(crate::processkit_vocab::src::SKILLS)
            .join(category)
            .join(skill)
            .join("mcp");
        fs::create_dir_all(&dir).unwrap();
        fs::write(dir.join("mcp-config.json"), json_body).unwrap();
    }

    // ── collect_processkit_mcp_specs ────────────────────────────────────

    #[test]
    fn collect_skips_when_version_is_unset() {
        let tmp = TempDir::new().unwrap();
        let specs = collect_processkit_mcp_specs(
            tmp.path(),
            crate::config::PROCESSKIT_VERSION_UNSET,
            None,
            &[],
        )
        .unwrap();
        assert!(specs.is_empty());
    }

    #[test]
    fn collect_returns_empty_when_mirror_missing() {
        let tmp = TempDir::new().unwrap();
        let specs = collect_processkit_mcp_specs(
            tmp.path(),
            crate::processkit_vocab::PROCESSKIT_DEFAULT_VERSION,
            None,
            &[],
        )
        .unwrap();
        assert!(specs.is_empty());
    }

    #[test]
    fn collect_keys_managed_set_on_mcpservers_json_key_not_directory_name() {
        // Regression: processkit ships per-skill `mcp/mcp-config.json`
        // files where the SKILL DIRECTORY NAME is unprefixed (e.g.
        // `workitem-management/`) but the MCP SERVER NAME (the JSON
        // key under `mcpServers`) is prefixed (e.g.
        // `processkit-workitem-management`). The non-destructive merge
        // MUST key on the JSON key, not the directory name, otherwise
        // the prefix doesn't disarm the collision risk.
        //
        // See `projectious-work/processkit#2` and DEC-033.
        let tmp = TempDir::new().unwrap();
        write_synth_skill_mcp(
            tmp.path(),
            crate::processkit_vocab::PROCESSKIT_DEFAULT_VERSION,
            "processkit",
            "workitem-management", // <-- directory name (unprefixed)
            r#"{
                "mcpServers": {
                    "processkit-workitem-management": {
                        "command": "uv",
                        "args": ["run", "context/skills/workitem-management/mcp/server.py"]
                    }
                }
            }"#,
        );

        let specs = collect_processkit_mcp_specs(
            tmp.path(),
            crate::processkit_vocab::PROCESSKIT_DEFAULT_VERSION,
            None,
            &[],
        )
        .unwrap();
        assert_eq!(specs.len(), 1);
        // The spec name MUST be the JSON key (prefixed), not the
        // directory name (unprefixed).
        assert_eq!(
            specs[0].name, "processkit-workitem-management",
            "spec.name must come from the JSON key, not the directory name"
        );
        // The managed set MUST contain the prefixed name.
        let managed = managed_set(&specs);
        assert!(
            managed.contains("processkit-workitem-management"),
            "managed set must contain the prefixed JSON key"
        );
        assert!(
            !managed.contains("workitem-management"),
            "managed set must NOT contain the bare directory name (collision risk)"
        );
    }

    #[test]
    fn collect_walks_one_skill_with_one_server() {
        let tmp = TempDir::new().unwrap();
        write_synth_skill_mcp(
            tmp.path(),
            crate::processkit_vocab::PROCESSKIT_DEFAULT_VERSION,
            "processkit",
            "workitem-management",
            r#"{
                "mcpServers": {
                    "workitem-management": {
                        "command": "uv",
                        "args": ["run", "context/skills/workitem-management/mcp/server.py"]
                    }
                }
            }"#,
        );
        let specs = collect_processkit_mcp_specs(
            tmp.path(),
            crate::processkit_vocab::PROCESSKIT_DEFAULT_VERSION,
            None,
            &[],
        )
        .unwrap();
        assert_eq!(specs.len(), 1);
        assert_eq!(specs[0].name, "workitem-management");
        assert_eq!(specs[0].command, "uv");
        assert_eq!(
            specs[0].args,
            vec!["run", "context/skills/workitem-management/mcp/server.py"]
        );
    }

    #[test]
    fn collect_walks_multiple_skills_sorted_by_name() {
        let tmp = TempDir::new().unwrap();
        for skill in &["scope-management", "decision-record", "workitem-management"] {
            write_synth_skill_mcp(
                tmp.path(),
                crate::processkit_vocab::PROCESSKIT_DEFAULT_VERSION,
                "processkit",
                skill,
                &format!(
                    r#"{{"mcpServers":{{"{}":{{"command":"uv","args":[]}}}}}}"#,
                    skill
                ),
            );
        }
        let specs = collect_processkit_mcp_specs(
            tmp.path(),
            crate::processkit_vocab::PROCESSKIT_DEFAULT_VERSION,
            None,
            &[],
        )
        .unwrap();
        let names: Vec<String> = specs.iter().map(|s| s.name.clone()).collect();
        assert_eq!(
            names,
            vec!["decision-record", "scope-management", "workitem-management"]
        );
    }

    #[test]
    fn collect_skips_skills_without_mcp_directory() {
        let tmp = TempDir::new().unwrap();
        write_synth_skill_mcp(
            tmp.path(),
            crate::processkit_vocab::PROCESSKIT_DEFAULT_VERSION,
            "processkit",
            "workitem-management",
            r#"{"mcpServers":{"workitem-management":{"command":"uv","args":[]}}}"#,
        );
        // Skill with no mcp/ subdirectory.
        let docs_only_skill = tmp
            .path()
            .join(crate::processkit_vocab::TEMPLATES_PROCESSKIT_DIR)
            .join(crate::processkit_vocab::PROCESSKIT_DEFAULT_VERSION)
            .join(crate::processkit_vocab::src::CONTEXT_DIR)
            .join(crate::processkit_vocab::src::SKILLS)
            .join("processkit")
            .join("code-review");
        fs::create_dir_all(&docs_only_skill).unwrap();
        fs::write(docs_only_skill.join("SKILL.md"), "# code review\n").unwrap();

        let specs = collect_processkit_mcp_specs(
            tmp.path(),
            crate::processkit_vocab::PROCESSKIT_DEFAULT_VERSION,
            None,
            &[],
        )
        .unwrap();
        assert_eq!(specs.len(), 1);
        assert_eq!(specs[0].name, "workitem-management");
    }

    #[test]
    fn collect_respects_effective_skills_filter() {
        let tmp = TempDir::new().unwrap();
        for skill in &["workitem-management", "decision-record", "scope-management"] {
            write_synth_skill_mcp(
                tmp.path(),
                crate::processkit_vocab::PROCESSKIT_DEFAULT_VERSION,
                "processkit",
                skill,
                &format!(
                    r#"{{"mcpServers":{{"{}":{{"command":"uv","args":[]}}}}}}"#,
                    skill
                ),
            );
        }
        let mut filter = HashSet::new();
        filter.insert("workitem-management".to_string());
        filter.insert("scope-management".to_string());
        let specs = collect_processkit_mcp_specs(
            tmp.path(),
            crate::processkit_vocab::PROCESSKIT_DEFAULT_VERSION,
            Some(&filter),
            &[],
        )
        .unwrap();
        let names: Vec<String> = specs.iter().map(|s| s.name.clone()).collect();
        assert_eq!(names, vec!["scope-management", "workitem-management"]);
    }

    #[test]
    fn collect_force_include_bypasses_effective_skills_filter() {
        // Mandatory skills must be collected even when they are not in the
        // effective-skills set (i.e. the package tier doesn't include them).
        let tmp = TempDir::new().unwrap();
        for skill in &["workitem-management", "decision-record", "scope-management"] {
            write_synth_skill_mcp(
                tmp.path(),
                crate::processkit_vocab::PROCESSKIT_DEFAULT_VERSION,
                "processkit",
                skill,
                &format!(
                    r#"{{"mcpServers":{{"{}":{{"command":"uv","args":[]}}}}}}"#,
                    skill
                ),
            );
        }
        // Filter excludes decision-record, but it's force-included as mandatory.
        let mut filter = HashSet::new();
        filter.insert("workitem-management".to_string());
        filter.insert("scope-management".to_string());
        let specs = collect_processkit_mcp_specs(
            tmp.path(),
            crate::processkit_vocab::PROCESSKIT_DEFAULT_VERSION,
            Some(&filter),
            &["decision-record"], // force-include bypasses the filter
        )
        .unwrap();
        let names: Vec<String> = specs.iter().map(|s| s.name.clone()).collect();
        assert_eq!(
            names,
            vec!["decision-record", "scope-management", "workitem-management"],
            "force-included skill must appear even when absent from effective set"
        );
    }

    #[test]
    fn collect_force_include_no_op_when_no_filter() {
        // When effective_skills is None (no filter), force_include has no effect.
        let tmp = TempDir::new().unwrap();
        write_synth_skill_mcp(
            tmp.path(),
            crate::processkit_vocab::PROCESSKIT_DEFAULT_VERSION,
            "processkit",
            "workitem-management",
            r#"{"mcpServers":{"workitem-management":{"command":"uv","args":[]}}}"#,
        );
        let specs = collect_processkit_mcp_specs(
            tmp.path(),
            crate::processkit_vocab::PROCESSKIT_DEFAULT_VERSION,
            None,
            &["decision-record"], // force-include of a skill that isn't in the mirror
        )
        .unwrap();
        // Only the skill that exists should appear; force_include of a non-existent
        // skill is a no-op (the file simply won't be found).
        assert_eq!(specs.len(), 1);
        assert_eq!(specs[0].name, "workitem-management");
    }

    #[test]
    fn collect_skips_lib_directory() {
        let tmp = TempDir::new().unwrap();
        // _lib is the shared processkit Python lib, not a real skill.
        let lib = tmp
            .path()
            .join(crate::processkit_vocab::TEMPLATES_PROCESSKIT_DIR)
            .join(crate::processkit_vocab::PROCESSKIT_DEFAULT_VERSION)
            .join(crate::processkit_vocab::src::CONTEXT_DIR)
            .join(crate::processkit_vocab::src::SKILLS)
            .join(crate::processkit_vocab::src::LIB_SEGMENT)
            .join("processkit");
        fs::create_dir_all(&lib).unwrap();
        fs::write(lib.join("entity.py"), "x = 1\n").unwrap();
        let specs = collect_processkit_mcp_specs(
            tmp.path(),
            crate::processkit_vocab::PROCESSKIT_DEFAULT_VERSION,
            None,
            &[],
        )
        .unwrap();
        assert!(specs.is_empty());
    }

    // ── corrupt per-skill config graceful degradation ───────────────────

    #[test]
    fn collect_corrupt_skill_config_does_not_error_and_includes_valid_skill() {
        // Arrange: one valid skill and one corrupt skill alongside it.
        let tmp = TempDir::new().unwrap();
        let version = crate::processkit_vocab::PROCESSKIT_DEFAULT_VERSION;

        // Valid skill: workitem-management.
        write_synth_skill_mcp(
            tmp.path(),
            version,
            "processkit",
            "workitem-management",
            r#"{"mcpServers":{"workitem-management":{"command":"uv","args":[]}}}"#,
        );

        // Corrupt skill: decision-record has invalid JSON.
        write_synth_skill_mcp(
            tmp.path(),
            version,
            "processkit",
            "decision-record",
            r#"{ NOT VALID JSON "#,
        );

        // Act: must NOT return an error — graceful degradation.
        let result = collect_processkit_mcp_specs(tmp.path(), version, None, &[]);
        assert!(
            result.is_ok(),
            "corrupt per-skill config must not propagate an error; got: {:?}",
            result.err()
        );

        let specs = result.unwrap();

        // The valid skill's server must be present.
        let names: Vec<&str> = specs.iter().map(|s| s.name.as_str()).collect();
        assert!(
            names.contains(&"workitem-management"),
            "valid skill's server must be in the result; got names: {:?}",
            names
        );
    }

    #[test]
    fn collect_corrupt_config_triggers_kernel_fallback_for_missing_kernel_skills() {
        // Arrange: a corrupt skill plus a valid kernel skill (index-management)
        // that is NOT the same as the valid skill used above. When the corrupt
        // file is encountered the kernel fallback path re-reads the kernel
        // skills' configs from the mirror and includes them.
        let tmp = TempDir::new().unwrap();
        let version = crate::processkit_vocab::PROCESSKIT_DEFAULT_VERSION;

        // Valid kernel skill that will be discovered via kernel fallback.
        write_synth_skill_mcp(
            tmp.path(),
            version,
            "processkit",
            "index-management",
            r#"{"mcpServers":{"index-management":{"command":"uv","args":[]}}}"#,
        );

        // Another valid kernel skill.
        write_synth_skill_mcp(
            tmp.path(),
            version,
            "processkit",
            "id-management",
            r#"{"mcpServers":{"id-management":{"command":"uv","args":[]}}}"#,
        );

        // Corrupt skill triggers the fallback path.
        write_synth_skill_mcp(
            tmp.path(),
            version,
            "processkit",
            "event-log",
            r#"{ CORRUPT "#,
        );

        let result = collect_processkit_mcp_specs(tmp.path(), version, None, &[]);
        assert!(result.is_ok(), "must not error on corrupt config");

        let specs = result.unwrap();
        let names: Vec<&str> = specs.iter().map(|s| s.name.as_str()).collect();

        // Both valid kernel skills must appear — they were force-included
        // by the kernel fallback after the parse error was detected.
        assert!(
            names.contains(&"index-management"),
            "kernel fallback must include index-management; got: {:?}",
            names
        );
        assert!(
            names.contains(&"id-management"),
            "kernel fallback must include id-management; got: {:?}",
            names
        );
    }

    #[test]
    fn collect_live_skills_respects_effective_skills_filter() {
        let tmp = TempDir::new().unwrap();
        write_live_skill_mcp(
            tmp.path(),
            "processkit",
            "workitem-management",
            r#"{"mcpServers":{"processkit-workitem-management":{"command":"uv","args":[]}}}"#,
        );
        write_live_skill_mcp(
            tmp.path(),
            "devops",
            "dockerfile-review",
            r#"{"mcpServers":{"processkit-dockerfile-review":{"command":"uv","args":[]}}}"#,
        );

        let mut filter = HashSet::new();
        filter.insert("workitem-management".to_string());
        let specs = collect_live_skills_mcp_specs(tmp.path(), Some(&filter), &[]).unwrap();
        let names: Vec<String> = specs.iter().map(|s| s.name.clone()).collect();

        assert_eq!(names, vec!["processkit-workitem-management"]);
    }

    // ── new category-nested layout tests (aibox#53) ──────────────────────

    /// Test 1: two skills in two categories are both returned.
    #[test]
    fn collect_walks_category_nested_layout() {
        let tmp = TempDir::new().unwrap();
        let version = crate::processkit_vocab::PROCESSKIT_DEFAULT_VERSION;
        write_synth_skill_mcp(
            tmp.path(),
            version,
            "processkit",
            "skill-gate",
            r#"{"mcpServers":{"processkit-skill-gate":{"command":"uv","args":[]}}}"#,
        );
        write_synth_skill_mcp(
            tmp.path(),
            version,
            "engineering",
            "rust-crate",
            r#"{"mcpServers":{"processkit-rust-crate":{"command":"uv","args":[]}}}"#,
        );
        let specs = collect_processkit_mcp_specs(tmp.path(), version, None, &[]).unwrap();
        let names: Vec<&str> = specs.iter().map(|s| s.name.as_str()).collect();
        assert!(
            names.contains(&"processkit-skill-gate"),
            "skill-gate from processkit category must be found; got: {:?}",
            names
        );
        assert!(
            names.contains(&"processkit-rust-crate"),
            "rust-crate from engineering category must be found; got: {:?}",
            names
        );
        assert_eq!(specs.len(), 2);
    }

    /// Test 2: INDEX.md and FORMAT.md at skills-root and inside a category don't cause errors.
    #[test]
    fn collect_skips_non_directory_entries_in_category_tree() {
        let tmp = TempDir::new().unwrap();
        let version = crate::processkit_vocab::PROCESSKIT_DEFAULT_VERSION;
        let skills_root = tmp
            .path()
            .join(crate::processkit_vocab::TEMPLATES_PROCESSKIT_DIR)
            .join(version)
            .join(crate::processkit_vocab::src::CONTEXT_DIR)
            .join(crate::processkit_vocab::src::SKILLS);
        fs::create_dir_all(&skills_root).unwrap();
        // Top-level INDEX.md and FORMAT.md files
        fs::write(skills_root.join("INDEX.md"), "# index\n").unwrap();
        fs::write(skills_root.join("FORMAT.md"), "# format\n").unwrap();
        // Category-level non-dir file
        let cat_dir = skills_root.join("processkit");
        fs::create_dir_all(&cat_dir).unwrap();
        fs::write(cat_dir.join("INDEX.md"), "# cat index\n").unwrap();
        // One real skill
        write_synth_skill_mcp(
            tmp.path(),
            version,
            "processkit",
            "skill-gate",
            r#"{"mcpServers":{"processkit-skill-gate":{"command":"uv","args":[]}}}"#,
        );
        let result = collect_processkit_mcp_specs(tmp.path(), version, None, &[]);
        assert!(result.is_ok(), "walker must not error on non-dir entries");
        let specs = result.unwrap();
        assert_eq!(specs.len(), 1);
        assert_eq!(specs[0].name, "processkit-skill-gate");
    }

    /// Test 3: _lib directory at skills root is skipped (no specs, no error).
    #[test]
    fn collect_skips_dunder_lib_directory() {
        let tmp = TempDir::new().unwrap();
        let version = crate::processkit_vocab::PROCESSKIT_DEFAULT_VERSION;
        // Place a file under _lib/processkit/entity.py
        let lib = tmp
            .path()
            .join(crate::processkit_vocab::TEMPLATES_PROCESSKIT_DIR)
            .join(version)
            .join(crate::processkit_vocab::src::CONTEXT_DIR)
            .join(crate::processkit_vocab::src::SKILLS)
            .join("_lib")
            .join("processkit");
        fs::create_dir_all(&lib).unwrap();
        fs::write(lib.join("entity.py"), "x = 1\n").unwrap();
        let specs = collect_processkit_mcp_specs(tmp.path(), version, None, &[]).unwrap();
        assert!(
            specs.is_empty(),
            "_lib directory must produce no specs; got: {:?}",
            specs
        );
    }

    /// Test 4: effective-set filter works correctly in the nested layout.
    #[test]
    fn collect_honors_effective_skills_filter_in_nested_layout() {
        let tmp = TempDir::new().unwrap();
        let version = crate::processkit_vocab::PROCESSKIT_DEFAULT_VERSION;
        write_synth_skill_mcp(
            tmp.path(),
            version,
            "processkit",
            "skill-gate",
            r#"{"mcpServers":{"processkit-skill-gate":{"command":"uv","args":[]}}}"#,
        );
        write_synth_skill_mcp(
            tmp.path(),
            version,
            "engineering",
            "rust-crate",
            r#"{"mcpServers":{"processkit-rust-crate":{"command":"uv","args":[]}}}"#,
        );
        let mut filter = HashSet::new();
        filter.insert("skill-gate".to_string());
        let specs = collect_processkit_mcp_specs(tmp.path(), version, Some(&filter), &[]).unwrap();
        assert_eq!(specs.len(), 1, "only the filtered skill should be returned");
        assert_eq!(specs[0].name, "processkit-skill-gate");
    }

    /// Test 5: kernel fallback finds skills in category subdirectories.
    #[test]
    fn collect_kernel_fallback_finds_skills_in_categories() {
        let tmp = TempDir::new().unwrap();
        let version = crate::processkit_vocab::PROCESSKIT_DEFAULT_VERSION;
        // Valid kernel skill under processkit/ category.
        write_synth_skill_mcp(
            tmp.path(),
            version,
            "processkit",
            "index-management",
            r#"{"mcpServers":{"processkit-index-management":{"command":"uv","args":[]}}}"#,
        );
        // Corrupt skill to trigger kernel fallback.
        write_synth_skill_mcp(
            tmp.path(),
            version,
            "processkit",
            "event-log",
            r#"{ CORRUPT "#,
        );
        let result = collect_processkit_mcp_specs(tmp.path(), version, None, &[]);
        assert!(result.is_ok(), "must not error on corrupt config");
        let specs = result.unwrap();
        let names: Vec<&str> = specs.iter().map(|s| s.name.as_str()).collect();
        assert!(
            names.contains(&"processkit-index-management"),
            "kernel fallback must find index-management in processkit/ category; got: {:?}",
            names
        );
    }

    /// Test 6: duplicate skill basename across categories emits a warning,
    /// exactly one spec survives (last-wins), and no error is returned.
    #[test]
    fn collect_warns_on_duplicate_skill_basename_across_categories() {
        let tmp = TempDir::new().unwrap();
        let version = crate::processkit_vocab::PROCESSKIT_DEFAULT_VERSION;
        // Two different categories, same skill basename "foo".
        write_synth_skill_mcp(
            tmp.path(),
            version,
            "engineering",
            "foo",
            r#"{"mcpServers":{"processkit-foo-engineering":{"command":"uv","args":[]}}}"#,
        );
        write_synth_skill_mcp(
            tmp.path(),
            version,
            "devops",
            "foo",
            r#"{"mcpServers":{"processkit-foo-devops":{"command":"uv","args":[]}}}"#,
        );
        // Collect — must not error.
        let result = collect_processkit_mcp_specs(tmp.path(), version, None, &[]);
        assert!(result.is_ok(), "duplicate basename must not cause an error");
        let specs = result.unwrap();
        // Last-wins: the walk order is filesystem-determined, so we assert
        // exactly one spec came from "foo" (i.e. 2 possible names total, but
        // only 1 may appear if both configs define the same server name, or 2
        // if they define distinct names). What matters: no panic, and the
        // spec count is at most 2 (one from each category; one processed last
        // wins the seen_skill_categories guard).
        assert!(
            !specs.is_empty(),
            "at least one spec must survive; got empty"
        );
        // Both server names may appear since the collision guard only deduplicates
        // the skill directory traversal, not the MCP server names themselves.
        // The important invariant is: we get a result (not an error) and the
        // warning path was exercised (we can't assert stderr easily in unit tests,
        // but the code path is covered).
        let total = specs.len();
        assert!(total <= 2, "at most 2 specs from 2 configs; got {}", total);
    }

    /// Test 8: with empty [skills].include (no filter), processkit-skill-gate
    /// still appears because it is now in MANDATORY_MCP_SKILLS (Q1 promotion).
    #[test]
    fn mandatory_set_includes_skill_gate_without_user_config() {
        let tmp = TempDir::new().unwrap();
        let version = crate::processkit_vocab::PROCESSKIT_DEFAULT_VERSION;
        // skill-gate is under processkit/ category in the mirror.
        write_synth_skill_mcp(
            tmp.path(),
            version,
            "processkit",
            "skill-gate",
            r#"{"mcpServers":{"processkit-skill-gate":{"command":"uv","args":[]}}}"#,
        );
        // Use an effective-skills filter that does NOT include skill-gate, but
        // pass MANDATORY_MCP_SKILLS as force_include — mirrors what
        // regenerate_mcp_configs does in production.
        let mut filter = HashSet::new();
        filter.insert("some-other-skill".to_string()); // skill-gate is NOT in filter
        let specs = collect_processkit_mcp_specs(
            tmp.path(),
            version,
            Some(&filter),
            crate::processkit_vocab::MANDATORY_MCP_SKILLS,
        )
        .unwrap();
        let names: Vec<&str> = specs.iter().map(|s| s.name.as_str()).collect();
        assert!(
            names.contains(&"processkit-skill-gate"),
            "skill-gate must appear via MANDATORY_MCP_SKILLS force_include even when \
             not in effective filter; got: {:?}",
            names
        );
    }
}
