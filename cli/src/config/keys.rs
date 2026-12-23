//! Which keys aibox.toml may contain.

use crate::config::ai::AiHarness;
use crate::config::model::AiboxConfig;
use anyhow::Context;
use anyhow::Result;
use std::collections::BTreeSet;

impl AiboxConfig {
    /// Report unknown `aibox.toml` keys that serde would otherwise ignore.
    ///
    /// Normal loading remains backward-compatible; `aibox doctor` uses this
    /// stricter pass to catch misspelled sections such as `[customisation]` or
    /// `container.nmae` before they silently fall back to defaults.
    pub fn schema_mismatches(toml_str: &str) -> Result<Vec<String>> {
        let value: toml::Value = toml::from_str(toml_str).context("Failed to parse TOML config")?;
        let Some(root) = value.as_table() else {
            return Ok(vec!["aibox.toml root must be a TOML table".to_string()]);
        };

        let mut mismatches = Vec::new();
        check_unknown_keys(
            "aibox.toml",
            root,
            &[
                "apiVersion",
                "kind",
                "metadata",
                "aibox",
                "image",
                "container",
                "context",
                "process",
                "ai",
                "addons",
                "skills",
                "processkit",
                "agents",
                "appearance",
                "customization",
                "audio",
                "latex",
                "integrations",
                "apply",
                "mcp",
                "security",
            ],
            &mut mismatches,
        );

        check_child_table(
            root,
            "apply",
            &[
                "purge_disabled_harness_state",
                "preserve_disabled_harness_state",
            ],
            &mut mismatches,
        );

        check_child_table(root, "integrations", &["github"], &mut mismatches);
        if let Some(integrations) = table_child(root, "integrations") {
            check_child_table(
                integrations,
                "github",
                &["credential_helper"],
                &mut mismatches,
            );
        }

        check_child_table(
            root,
            "security",
            &["acknowledge_seccomp_unconfined"],
            &mut mismatches,
        );

        check_child_table(root, "metadata", &["name", "project_name"], &mut mismatches);
        check_child_table(
            root,
            "aibox",
            &[
                "config_schema",
                "project_name",
                "name",
                "version",
                "base",
                "profile",
            ],
            &mut mismatches,
        );
        check_child_table(
            root,
            "image",
            &["version", "release_version", "base"],
            &mut mismatches,
        );
        check_child_table(
            root,
            "container",
            &[
                "name",
                "hostname",
                "user",
                "post_create_command",
                "keepalive",
                "lifecycle",
                "environment",
                "extra_volumes",
                "resource_thresholds",
                "image",
                "paths",
                "audio",
            ],
            &mut mismatches,
        );
        if let Some(container) = table_child(root, "container") {
            check_child_table(
                container,
                "lifecycle",
                &["post_create_command", "keepalive"],
                &mut mismatches,
            );
            check_child_table(
                container,
                "image",
                &["version", "release_version", "base"],
                &mut mismatches,
            );
            check_child_table(
                container,
                "paths",
                &[
                    "devcontainer_json",
                    "docker_compose",
                    "docker_compose_override",
                    "dockerfile",
                    "dockerfile_local",
                    "local_env",
                ],
                &mut mismatches,
            );
            check_child_table(
                container,
                "audio",
                &["enabled", "backend", "install", "pulse_server"],
                &mut mismatches,
            );
            check_child_table(
                container,
                "resource_thresholds",
                &[
                    "memory_mib_warn",
                    "process_count_warn",
                    "processkit_mcp_python_warn",
                    "oom_kill_warn",
                ],
                &mut mismatches,
            );
            check_extra_volume_entries(container, &mut mismatches);
        }
        check_child_table(
            root,
            "context",
            &["schema_version", "mode", "packages"],
            &mut mismatches,
        );
        check_child_table(root, "process", &["packages"], &mut mismatches);
        check_child_table(
            root,
            "ai",
            &[
                "harnesses",
                "harness_order",
                "model_providers",
                "execution",
                "harness",
                "providers",
                "agents",
                "mcp",
            ],
            &mut mismatches,
        );
        if let Some(ai) = table_child(root, "ai") {
            check_child_table(
                ai,
                "execution",
                &[
                    "filesystem",
                    "approval",
                    "network",
                    "claude",
                    "codex",
                    "gemini",
                    "aider",
                    "continue",
                    "cursor",
                    "copilot",
                    "opencode",
                    "hermes",
                    "mistral",
                ],
                &mut mismatches,
            );
            if let Some(execution) = table_child(ai, "execution") {
                for harness in AiHarness::all() {
                    check_child_table(
                        execution,
                        &harness.to_string(),
                        &["filesystem", "approval", "network"],
                        &mut mismatches,
                    );
                }
            }
            if let Some(harnesses) = table_child(ai, "harness") {
                for (harness, value) in harnesses {
                    if let Some(table) = value.as_table() {
                        check_unknown_keys(
                            &format!("[ai.harness.{harness}]"),
                            table,
                            &["enabled", "install", "version", "execution"],
                            &mut mismatches,
                        );
                        check_child_table(
                            table,
                            "execution",
                            &["filesystem", "approval", "network"],
                            &mut mismatches,
                        );
                    }
                }
            }
            check_child_table(
                ai,
                "agents",
                &["canonical", "provider_mode"],
                &mut mismatches,
            );
            check_mcp_table(ai, &mut mismatches);
        }
        check_child_table(
            root,
            "skills",
            &["include", "exclude", "enabled", "disabled"],
            &mut mismatches,
        );
        check_child_table(
            root,
            "processkit",
            &[
                "source",
                "version",
                "src_path",
                "branch",
                "release_asset_url_template",
                "context",
            ],
            &mut mismatches,
        );
        if let Some(processkit) = table_child(root, "processkit") {
            check_child_table(
                processkit,
                "context",
                &["schema_version", "packages"],
                &mut mismatches,
            );
        }
        check_child_table(
            root,
            "agents",
            &["canonical", "provider_mode"],
            &mut mismatches,
        );
        check_customization_table(root, "appearance", &mut mismatches);
        check_customization_table(root, "customization", &mut mismatches);
        check_child_table(
            root,
            "audio",
            &["enabled", "backend", "install", "pulse_server"],
            &mut mismatches,
        );
        check_child_table(
            root,
            "latex",
            &["engine", "cache_dir", "options", "documents", "preview"],
            &mut mismatches,
        );
        if let Some(latex) = table_child(root, "latex") {
            check_child_table(
                latex,
                "preview",
                &[
                    "enabled",
                    "engine",
                    "bind",
                    "port",
                    "document",
                    "allow_public",
                ],
                &mut mismatches,
            );
            if let Some(documents) = latex.get("documents").and_then(toml::Value::as_array) {
                for (index, document) in documents.iter().enumerate() {
                    if let Some(table) = document.as_table() {
                        check_unknown_keys(
                            &format!("[[latex.documents]][{index}]"),
                            table,
                            &["name", "source", "output_dir"],
                            &mut mismatches,
                        );
                    }
                }
            }
        }
        check_mcp_table(root, &mut mismatches);
        check_addons_table(root, &mut mismatches);

        Ok(mismatches)
    }
}

fn allowed_set(keys: &[&str]) -> BTreeSet<String> {
    keys.iter().map(|key| (*key).to_string()).collect()
}

fn check_unknown_keys(
    label: &str,
    table: &toml::map::Map<String, toml::Value>,
    allowed: &[&str],
    mismatches: &mut Vec<String>,
) {
    let allowed = allowed_set(allowed);
    for key in table.keys() {
        if !allowed.contains(key) {
            mismatches.push(format!("{label}: unknown key `{key}`"));
        }
    }
}

fn table_child<'a>(
    table: &'a toml::map::Map<String, toml::Value>,
    key: &str,
) -> Option<&'a toml::map::Map<String, toml::Value>> {
    table.get(key).and_then(toml::Value::as_table)
}

fn check_child_table(
    parent: &toml::map::Map<String, toml::Value>,
    key: &str,
    allowed: &[&str],
    mismatches: &mut Vec<String>,
) {
    if let Some(table) = table_child(parent, key) {
        check_unknown_keys(&format!("[{key}]"), table, allowed, mismatches);
    }
}

fn check_customization_table(
    root: &toml::map::Map<String, toml::Value>,
    key: &str,
    mismatches: &mut Vec<String>,
) {
    check_child_table(
        root,
        key,
        &[
            "theme",
            "mode",
            "variant",
            "emphasis",
            "emphasis_overrides",
            "prompt",
            "layout",
            "tmux",
        ],
        mismatches,
    );
    if let Some(customization) = table_child(root, key) {
        check_child_table(
            customization,
            "tmux",
            &[
                "layout",
                "prefix",
                "session_name",
                "status",
                "title",
                "notifications",
            ],
            mismatches,
        );
        if let Some(tmux) = table_child(customization, "tmux") {
            check_child_table(
                tmux,
                "title",
                &[
                    "enabled",
                    "format",
                    "max-length",
                    "directory-style",
                    "repository-style",
                    "agent-style",
                    "done-ttl-seconds",
                    "message-max-length",
                    "states",
                ],
                mismatches,
            );
            if let Some(title) = table_child(tmux, "title") {
                check_child_table(
                    title,
                    "states",
                    &["working", "question", "done", "error", "idle"],
                    mismatches,
                );
            }
            check_child_table(
                tmux,
                "notifications",
                &["enabled", "protocol", "states", "include-message"],
                mismatches,
            );
            check_child_table(
                tmux,
                "status",
                &[
                    "mode",
                    "elements",
                    "layout",
                    "labels",
                    "separators",
                    "refresh",
                    "forge",
                    "model-providers",
                ],
                mismatches,
            );
            if let Some(status) = table_child(tmux, "status") {
                check_child_table(
                    status,
                    "labels",
                    &[
                        "aibox-log",
                        "aibox-oom",
                        "aibox-proc",
                        "aibox-ai",
                        "aibox-mcp",
                        "aibox-mig",
                        "kubernetes",
                        "cloud",
                        "cloud-aws",
                        "cloud-gcp",
                        "cloud-azure",
                        "cloud-multi",
                        "uptime",
                        "netspeed",
                        "netspeed-download",
                        "netspeed-upload",
                    ],
                    mismatches,
                );
                check_child_table(
                    status,
                    "separators",
                    &["style", "edge-style", "elements-spacing"],
                    mismatches,
                );
                check_child_table(
                    status,
                    "refresh",
                    &[
                        "interval-seconds",
                        "aibox-metrics-cache-ttl-seconds",
                        "netspeed-cache-ttl-seconds",
                        "kubernetes-cache-ttl-seconds",
                        "cloud-cache-ttl-seconds",
                        "github-cache-ttl-seconds",
                    ],
                    mismatches,
                );
                check_child_table(status, "forge", &["github-hosts"], mismatches);
                check_child_table(
                    status,
                    "model-providers",
                    &[
                        "enabled",
                        "cache-ttl-seconds",
                        "timeout-seconds",
                        "show-ok",
                        "providers",
                    ],
                    mismatches,
                );
                if let Some(model_providers) = table_child(status, "model-providers")
                    && let Some(entries) = model_providers
                        .get("providers")
                        .and_then(toml::Value::as_array)
                {
                    for (index, entry) in entries.iter().enumerate() {
                        if let Some(table) = entry.as_table() {
                            check_unknown_keys(
                                &format!(
                                    "[[customization.tmux.status.model-providers.providers]][{index}]"
                                ),
                                table,
                                &[
                                    "provider",
                                    "label",
                                    "checks",
                                    "status-url",
                                    "overall-components",
                                    "model-components",
                                    "harness-components",
                                ],
                                mismatches,
                            );
                        }
                    }
                }
                check_child_table(
                    status,
                    "layout",
                    &["line1-left", "line1-right", "line2-left", "line2-right"],
                    mismatches,
                );
                check_child_table(
                    status,
                    "elements",
                    &[
                        "hostname",
                        "external-ip",
                        "ssh",
                        "uptime",
                        "weather",
                        "datetime",
                        "git",
                        "github",
                        "kubernetes",
                        "terraform",
                        "cloud",
                        "cloudstatus",
                        "cpu",
                        "loadavg",
                        "mem",
                        "swap",
                        "disk",
                        "gpu",
                        "netspeed",
                        "ping",
                        "aibox",
                        "aibox-metrics",
                    ],
                    mismatches,
                );
                if let Some(elements) = table_child(status, "elements") {
                    check_child_table(
                        elements,
                        "aibox-metrics",
                        &["log", "oom", "proc", "ai", "mcp", "mig"],
                        mismatches,
                    );
                }
            }
        }
    }
}

fn check_extra_volume_entries(
    container: &toml::map::Map<String, toml::Value>,
    mismatches: &mut Vec<String>,
) {
    let Some(extra_volumes) = container.get("extra_volumes") else {
        return;
    };
    let Some(entries) = extra_volumes.as_array() else {
        return;
    };
    for (index, entry) in entries.iter().enumerate() {
        if let Some(table) = entry.as_table() {
            check_unknown_keys(
                &format!("[[container.extra_volumes]][{index}]"),
                table,
                &["source", "target", "read_only"],
                mismatches,
            );
        }
    }
}

fn check_addons_table(root: &toml::map::Map<String, toml::Value>, mismatches: &mut Vec<String>) {
    let Some(addons) = table_child(root, "addons") else {
        return;
    };
    for (addon_name, addon_value) in addons {
        let Some(addon_table) = addon_value.as_table() else {
            continue;
        };
        let known_groups = crate::addon_loader::get_addon(addon_name)
            .map(|addon| addon.groups.keys().cloned().collect::<BTreeSet<_>>())
            .unwrap_or_default();
        for key in addon_table.keys() {
            if key != "tools" && !known_groups.contains(key) {
                mismatches.push(format!("[addons.{addon_name}]: unknown key `{key}`"));
            }
        }
        let Some(tools) = table_child(addon_table, "tools") else {
            continue;
        };
        for (tool_name, tool_value) in tools {
            let Some(tool_table) = tool_value.as_table() else {
                continue;
            };
            check_unknown_keys(
                &format!("[addons.{addon_name}.tools.{tool_name}]"),
                tool_table,
                &["version", "enabled"],
                mismatches,
            );
        }
        for group_name in known_groups {
            let Some(group) = table_child(addon_table, &group_name) else {
                continue;
            };
            check_unknown_keys(
                &format!("[addons.{addon_name}.{group_name}]"),
                group,
                &["tools"],
                mismatches,
            );
            let Some(group_tools) = table_child(group, "tools") else {
                continue;
            };
            for (tool_name, tool_value) in group_tools {
                if let Some(tool_table) = tool_value.as_table() {
                    check_unknown_keys(
                        &format!("[addons.{addon_name}.{group_name}.tools.{tool_name}]"),
                        tool_table,
                        &["version", "enabled"],
                        mismatches,
                    );
                }
            }
        }
    }
}

fn check_mcp_table(root: &toml::map::Map<String, toml::Value>, mismatches: &mut Vec<String>) {
    check_child_table(
        root,
        "mcp",
        &["servers", "gateway", "permissions"],
        mismatches,
    );
    let Some(mcp) = table_child(root, "mcp") else {
        return;
    };
    check_child_table(
        mcp,
        "gateway",
        &["mode", "lazy_catalog", "host", "port", "path"],
        mismatches,
    );
    check_child_table(
        mcp,
        "permissions",
        &["default_mode", "allow_patterns", "deny_patterns", "harness"],
        mismatches,
    );
    if let Some(permissions) = table_child(mcp, "permissions")
        && let Some(harnesses) = table_child(permissions, "harness")
    {
        for (harness, value) in harnesses {
            if let Some(table) = value.as_table() {
                check_unknown_keys(
                    &format!("[mcp.permissions.harness.{harness}]"),
                    table,
                    &[
                        "enabled",
                        "default_mode",
                        "mode",
                        "allow_patterns",
                        "extra_patterns",
                        "deny_patterns",
                    ],
                    mismatches,
                );
            }
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::config::test_support::full_toml;

    #[test]
    fn schema_mismatches_accepts_known_full_config_shape() {
        let mismatches = AiboxConfig::schema_mismatches(full_toml()).unwrap();
        assert!(
            mismatches.is_empty(),
            "full known config shape should not report unknown keys: {mismatches:?}"
        );
    }

    #[test]
    fn schema_mismatches_accepts_ai_execution_policy_tables() {
        let toml = r#"
[aibox]
version = "0.26.5"

[container]
name = "test"

[ai.execution]
filesystem = "workspace-write"
approval = "on-request"
network = "ask"

[ai.harness.claude]
enabled = true

[ai.execution.claude]
approval = "ask"
network = "deny"
"#;
        let mismatches = AiboxConfig::schema_mismatches(toml).unwrap();
        assert!(
            mismatches.is_empty(),
            "ai execution policy tables should be schema-valid: {mismatches:?}"
        );
    }

    #[test]
    fn schema_mismatches_accepts_customization_variant_key() {
        let toml = r#"
[aibox]
version = "0.26.5"

[container]
name = "test"

[customization]
theme = "ayu"
mode = "dark"
variant = "mirage"
"#;
        let mismatches = AiboxConfig::schema_mismatches(toml).unwrap();
        assert!(
            mismatches.is_empty(),
            "customization.variant should be schema-valid: {mismatches:?}"
        );
    }

    #[test]
    fn schema_mismatches_rejects_legacy_multiplexer_status_table() {
        // BR-LEGACY-MUX-EXCISE (DEC-20260508_1515-SilentAsh, v0.25.6):
        // the legacy multiplexer status alias was hard-cut. Old configs
        // that still carry it must surface a schema error pointing at
        // [customization.tmux.status].
        let toml = r#"
[aibox]
version = "0.25.6"

[container]
name = "my-project"

[customization.legacy_mux_status]
mode = "hidden"
"#;
        let mismatches = AiboxConfig::schema_mismatches(toml).unwrap();
        assert!(
            !mismatches.is_empty(),
            "legacy multiplexer status table must be rejected after the v0.25.6 hard-cut"
        );
    }

    #[test]
    fn schema_mismatches_reports_unknown_nested_keys() {
        let toml = r#"
[aibox]
version = "0.23.5"

[container]
name = "test"
nmae = "typo"

[customization.tmux.status]
mod = "typo"

[customization.tmux]
prefx = "typo"

[addons.git-ui.tools.lazygit]
enabled = false
enabld = true
"#;
        let mismatches = AiboxConfig::schema_mismatches(toml).unwrap();

        assert!(mismatches.contains(&"[container]: unknown key `nmae`".to_string()));
        assert!(mismatches.contains(&"[status]: unknown key `mod`".to_string()));
        assert!(mismatches.contains(&"[tmux]: unknown key `prefx`".to_string()));
        assert!(
            mismatches.contains(&"[addons.git-ui.tools.lazygit]: unknown key `enabld`".to_string())
        );
    }

    #[test]
    fn schema_mismatches_accepts_tmux_status_element_toggles() {
        let toml = r#"
[aibox]
version = "0.25.2"

[container]
name = "my-project"

[customization.tmux.status]
mode = "extended"

[customization.tmux.status.elements]
external-ip = false
mem = true
aibox = true

[customization.tmux.status.elements.aibox-metrics]
log = true
mig = false
"#;
        let mismatches = AiboxConfig::schema_mismatches(toml).unwrap();
        assert!(
            mismatches.is_empty(),
            "tmux status element toggles should be schema-clean: {mismatches:?}"
        );
    }

    #[test]
    fn schema_mismatches_accepts_tmux_status_separators() {
        let toml = r#"
[aibox]
version = "0.25.14"

[container]
name = "my-project"

[customization.tmux.status.separators]
style = "flame"
edge-style = "honeycomb"
elements-spacing = "plugins"
"#;
        let mismatches = AiboxConfig::schema_mismatches(toml).unwrap();
        assert!(
            mismatches.is_empty(),
            "tmux status separator options should be schema-clean: {mismatches:?}"
        );
    }

    #[test]
    fn schema_mismatches_accepts_context_mode() {
        let toml = r#"
[aibox]
version = "0.9.0"

[container]
name = "test"

[context]
mode = "harness-only"
packages = []
"#;
        let mismatches = AiboxConfig::schema_mismatches(toml).unwrap();
        assert!(
            mismatches.is_empty(),
            "context.mode should be schema-valid: {mismatches:?}"
        );
    }
}
