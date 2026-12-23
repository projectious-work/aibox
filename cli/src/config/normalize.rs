//! How a parsed file is brought to the current shape and its add-ons derived.

use crate::config::addons::AddonToolsSection;
use crate::config::addons::ToolEntry;
use crate::config::addons::expand_addon_requires;
use crate::config::ai::AgentsSection;
use crate::config::ai::AiHarness;
use crate::config::audio::audio_section_is_explicit;
use crate::config::image::BaseImage;
use crate::config::image::ImageSection;
use crate::config::image::default_image_version;
use crate::config::mcp::mcp_section_is_explicit;
use crate::config::model::AiboxConfig;
use crate::config::processkit::ContextSection;
use crate::config::processkit::default_context_packages;
use crate::config::tmux::resolve_tmux_session_name;
use std::collections::HashMap;

impl AiboxConfig {
    /// Migrate legacy [process] section into [context].packages.
    pub(crate) fn migrate_legacy_sections(&mut self) {
        if let Some(legacy) = self.process.take()
            && !legacy.packages.is_empty()
        {
            // Only override if context.packages is still at the default
            if self.context.packages == default_context_packages() {
                self.context.packages = legacy.packages;
            }
            crate::output::warn(
                "Deprecated: [process] section found in aibox.toml. \
                 Please move 'packages' into the [context] section.",
            );
        }
        // BR-LEGACY-MUX-EXCISE (DEC-20260508_1515-SilentAsh, v0.25.6) hard-cut
        // the legacy multiplexer-status alias. Old configs that still carry
        // it now fail schema validation with a clear error pointing at the
        // [customization.tmux.status] replacement.
        self.sync_grouped_sections();
        self.sync_legacy_aibox_image_fields();
        self.normalize_legacy_cloudstatus_layout_default();
    }

    fn normalize_legacy_cloudstatus_layout_default(&mut self) {
        let layout = &mut self.customization.tmux.status.layout;
        let Some(line2_left) = layout.line2_left.as_mut() else {
            return;
        };
        if self.customization.tmux.status.elements.cloudstatus {
            return;
        }
        let legacy_default = [
            "git",
            "github",
            "kubernetes",
            "terraform",
            "cloud",
            "cloudstatus",
        ];
        if line2_left.iter().map(String::as_str).eq(legacy_default) {
            line2_left.retain(|entry| entry != "cloudstatus");
        }
    }

    /// Keep the new grouped schema and legacy top-level sections in sync.
    pub(in crate::config) fn sync_grouped_sections(&mut self) {
        if self.aibox.project_name.is_empty() {
            self.aibox.project_name = if self.metadata.name.is_empty() {
                self.container.name.clone()
            } else {
                self.metadata.name.clone()
            };
        }
        self.metadata.name = self.aibox.project_name.clone();

        // Resolve tmux session name from project name when not explicitly set.
        if self.customization.tmux.session_name.is_empty() {
            self.customization.tmux.session_name =
                resolve_tmux_session_name(&self.aibox.project_name, None);
        }

        if self.context != ContextSection::default() {
            self.processkit.context = self.context.clone();
        } else {
            self.context = self.processkit.context.clone();
        }
        self.processkit.context = self.context.clone();

        if self.agents != AgentsSection::default() {
            self.ai.agents = self.agents.clone();
        } else {
            self.agents = self.ai.agents.clone();
        }
        self.ai.agents = self.agents.clone();

        if mcp_section_is_explicit(&self.mcp) {
            self.ai.mcp = self.mcp.clone();
        } else {
            self.mcp = self.ai.mcp.clone();
        }
        self.ai.mcp = self.mcp.clone();

        if self.container.post_create_command.is_some() || self.container.keepalive {
            self.container.lifecycle.post_create_command =
                self.container.post_create_command.clone();
            self.container.lifecycle.keepalive = self.container.keepalive;
        } else {
            self.container.post_create_command =
                self.container.lifecycle.post_create_command.clone();
            self.container.keepalive = self.container.lifecycle.keepalive;
        }

        if audio_section_is_explicit(&self.audio) {
            self.container.audio = self.audio.clone();
        } else {
            self.audio = self.container.audio.clone();
        }
        self.container.audio = self.audio.clone();
    }

    /// Keep the new `[container.image]` section plus legacy `[image]` and
    /// `[aibox].version/base` fields in sync. Generation still reads
    /// `config.aibox.*`; this bridge keeps old and new files behaviorally
    /// identical during migration.
    fn sync_legacy_aibox_image_fields(&mut self) {
        if self.container.image == ImageSection::default() {
            if self.image != ImageSection::default() {
                self.container.image = self.image.clone();
            } else if self.aibox.version != default_image_version()
                || self.aibox.base != BaseImage::Debian
            {
                self.container.image.version = self.aibox.version.clone();
                self.container.image.base = self.aibox.base.clone();
            }
        }

        self.image = self.container.image.clone();
        self.aibox.base = self.container.image.base.clone();

        if self.metadata.name.is_empty() {
            self.metadata.name = self.aibox.project_name.clone();
        }
    }

    /// Resolve config sections into implicit addon entries so the addon
    /// pipeline handles tool installation. Called before `validate()` during load.
    /// Idempotent — won't overwrite if the user already configured the addon
    /// explicitly in `[addons]`.
    pub fn resolve_ai_provider_addons(&mut self) {
        // Migrate legacy providers → harnesses if needed.
        self.ai.migrate_legacy();

        // Migrate legacy addon name: ai-openai → ai-codex.
        // Before v0.18.1 the Codex harness addon was named "ai-openai".
        // Users with [addons.ai-openai.tools] in their aibox.toml need the
        // tools carried over to the new name.
        if let Some(legacy) = self.addons.addons.remove("ai-openai") {
            self.addons
                .addons
                .entry("ai-codex".to_string())
                .or_insert(legacy);
        }

        let legacy_ai_harnesses: Vec<AiHarness> = self
            .addons
            .addons
            .keys()
            .filter_map(|name| AiHarness::from_addon_name(name))
            .collect();
        for harness in legacy_ai_harnesses {
            let Some(harness_config) = self.ai.harness.get(&harness) else {
                if !self.ai.harnesses.contains(&harness) {
                    self.ai.harnesses.push(harness);
                }
                continue;
            };
            if harness_config.enabled.unwrap_or(true)
                && harness_config.install.unwrap_or(true)
                && !self.ai.harnesses.contains(&harness)
            {
                self.ai.harnesses.push(harness);
            }
        }
        self.ai.apply_harness_order();

        for harness in &self.ai.harnesses {
            if !harness.is_active() {
                continue;
            }
            if !self.ai.harness_install_enabled(harness) {
                continue;
            }
            let addon_name = harness.addon_name();
            if addon_name.is_empty() {
                continue;
            }
            let addon_tools =
                self.addons
                    .addons
                    .entry(addon_name)
                    .or_insert_with(|| AddonToolsSection {
                        tools: HashMap::new(),
                        groups: HashMap::new(),
                    });
            if let Some(version) = self.ai.harness_version(harness) {
                addon_tools
                    .tools
                    .entry(harness.binary_name().to_string())
                    .or_insert_with(|| ToolEntry {
                        version: Some(version.to_string()),
                        enabled: None,
                    });
            }
        }

        if self.audio.enabled && self.audio.install {
            self.addons
                .addons
                .entry("audio-voice".to_string())
                .or_insert_with(|| AddonToolsSection {
                    tools: HashMap::new(),
                    groups: HashMap::new(),
                });
        }
    }

    /// Expand `[addons.<language>.<group>]` aliases into canonical addons.
    /// Existing flat selections remain authoritative; nested tool entries are
    /// merged without overwriting explicitly configured flat overrides.
    pub fn resolve_addon_groups(&mut self) {
        let selected: Vec<(String, HashMap<String, AddonToolsSection>)> = self
            .addons
            .addons
            .iter()
            .map(|(name, section)| (name.clone(), section.groups.clone()))
            .collect();

        let mut expanded_targets = Vec::new();
        for (parent_name, groups) in selected {
            let Some(parent) = crate::addon_loader::get_addon(&parent_name) else {
                continue;
            };
            for (group_name, group_section) in groups {
                let Some(target_name) = parent.groups.get(&group_name) else {
                    continue;
                };
                let target = self.addons.addons.entry(target_name.clone()).or_default();
                for (tool, entry) in group_section.tools {
                    target.tools.entry(tool).or_insert(entry);
                }
                expanded_targets.push(target_name.clone());
            }
        }

        for addon_name in expand_addon_requires(&expanded_targets) {
            self.addons.addons.entry(addon_name).or_default();
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::config::ai::AiProvider;
    use crate::config::model::test_config;
    use crate::config::test_support::parse_toml;

    #[test]
    fn legacy_process_section_migrated() {
        let toml = r#"
[aibox]
version = "0.9.0"

[container]
name = "test"

[process]
packages = ["managed", "code"]

[context]
schema_version = "2.0.0"
"#;
        let config = parse_toml(toml).unwrap();
        assert_eq!(config.context.packages, vec!["managed", "code"]);
        assert_eq!(config.context.schema_version, "2.0.0");
    }

    #[test]
    fn context_packages_custom_via_legacy_process() {
        let toml = r#"
[aibox]
version = "0.9.0"

[container]
name = "test"

[process]
packages = ["managed", "code", "research"]
"#;
        let config = parse_toml(toml).unwrap();
        assert_eq!(config.context.packages, vec!["managed", "code", "research"]);
    }

    #[test]
    fn audio_enabled_selects_audio_voice_addon() {
        let toml = r#"
[aibox]
version = "0.9.0"

[container]
name = "audio-project"

[audio]
enabled = true
"#;

        let config = AiboxConfig::from_str(toml).unwrap();

        assert!(
            config.addons.addons.contains_key("audio-voice"),
            "audio.enabled should select the audio-voice addon now that audio packages are optional"
        );
    }

    #[test]
    fn audio_install_false_skips_audio_voice_addon() {
        let toml = r#"
[aibox]
version = "0.9.0"

[container]
name = "audio-project"

[audio]
enabled = true
install = false
"#;

        let config = AiboxConfig::from_str(toml).unwrap();

        assert!(config.audio.enabled);
        assert!(!config.audio.install);
        assert!(
            !config.addons.addons.contains_key("audio-voice"),
            "audio.install=false should not select the internal audio-voice addon"
        );
    }

    #[test]
    fn legacy_container_audio_is_accepted_and_promoted() {
        let toml = r#"
[aibox]
version = "0.9.0"

[container]
name = "audio-project"

[container.audio]
enabled = true
pulse_server = "tcp:localhost:4714"
"#;

        let config = AiboxConfig::from_str(toml).unwrap();

        assert!(config.audio.enabled);
        assert_eq!(config.audio.pulse_server, "tcp:localhost:4714");
        assert_eq!(config.container.audio, config.audio);
        assert!(config.addons.addons.contains_key("audio-voice"));
    }

    // -- AI provider → addon resolution ------------------------------------

    #[test]
    fn resolve_ai_providers_creates_addon_entries() {
        let config = test_config(); // default: harnesses = [Claude]
        assert!(
            config.addons.has_addon("ai-claude"),
            "ai-claude addon should be auto-resolved from [ai].harnesses"
        );
    }

    #[test]
    fn resolve_ai_providers_multiple() {
        let toml = r#"
            [aibox]
            version = "0.9.0"
            [container]
            name = "test"
            [ai]
            harnesses = ["claude", "aider", "gemini"]
        "#;
        let config = AiboxConfig::from_str(toml).unwrap();
        assert!(config.addons.has_addon("ai-claude"));
        assert!(config.addons.has_addon("ai-aider"));
        assert!(config.addons.has_addon("ai-gemini"));
    }

    #[test]
    fn resolve_ai_providers_skips_host_only_cursor_addon() {
        let toml = r#"
            [aibox]
            version = "0.9.0"
            [container]
            name = "test"
            [ai]
            harnesses = ["cursor", "codex"]
        "#;
        let config = AiboxConfig::from_str(toml).unwrap();
        assert!(!config.addons.has_addon("ai-cursor"));
        assert!(config.addons.has_addon("ai-codex"));
    }

    #[test]
    fn resolve_ai_providers_empty_creates_no_addons() {
        let toml = r#"
            [aibox]
            version = "0.9.0"
            [container]
            name = "test"
            [ai]
            harnesses = []
        "#;
        let config = AiboxConfig::from_str(toml).unwrap();
        assert!(!config.addons.has_addon("ai-claude"));
        assert!(!config.addons.has_addon("ai-aider"));
    }

    #[test]
    fn ai_harness_table_enables_harness_and_sets_cli_version() {
        let toml = r#"
            [aibox]
            version = "0.9.0"
            [container]
            name = "test"
            [ai.harness.codex]
            enabled = true
            install = true
            version = "1.2.3"
        "#;
        let config = AiboxConfig::from_str(toml).unwrap();
        assert!(config.ai.harnesses.contains(&AiProvider::Codex));
        assert_eq!(
            config.addons.tool_version("ai-codex", "codex"),
            Some("1.2.3")
        );
    }

    #[test]
    fn blank_ai_harness_table_does_not_enable_harness() {
        let toml = r#"
            [aibox]
            version = "0.9.0"
            [container]
            name = "test"
            [ai]
            [ai.harness.claude]
            [ai.harness.codex]
            enabled = true
            install = true
        "#;
        let config = AiboxConfig::from_str(toml).unwrap();
        assert!(!config.ai.harnesses.contains(&AiProvider::Claude));
        assert!(!config.addons.has_addon("ai-claude"));
        assert!(config.ai.harnesses.contains(&AiProvider::Codex));
        assert!(config.addons.has_addon("ai-codex"));
    }

    #[test]
    fn ai_harness_table_can_disable_legacy_array_selection() {
        let toml = r#"
            [aibox]
            version = "0.9.0"
            [container]
            name = "test"
            [ai]
            harnesses = ["claude", "codex"]
            [ai.harness.claude]
            enabled = false
        "#;
        let config = AiboxConfig::from_str(toml).unwrap();
        assert!(!config.ai.harnesses.contains(&AiProvider::Claude));
        assert!(!config.addons.has_addon("ai-claude"));
        assert!(config.ai.harnesses.contains(&AiProvider::Codex));
        assert!(config.addons.has_addon("ai-codex"));
    }

    #[test]
    fn ai_harness_order_controls_effective_layout_order() {
        let toml = r#"
            [aibox]
            version = "0.9.0"
            [container]
            name = "test"
            [ai]
            harness_order = ["codex", "claude"]
            [ai.harness.claude]
            enabled = true
            install = true
            [ai.harness.codex]
            enabled = true
            install = true
        "#;
        let config = AiboxConfig::from_str(toml).unwrap();
        assert_eq!(
            config.ai.harnesses,
            vec![AiProvider::Codex, AiProvider::Claude]
        );
    }

    #[test]
    fn ai_harness_order_appends_enabled_harnesses_not_listed() {
        let toml = r#"
            [aibox]
            version = "0.9.0"
            [container]
            name = "test"
            [ai]
            harness_order = ["codex"]
            [ai.harness.claude]
            enabled = true
            install = true
            [ai.harness.codex]
            enabled = true
            install = true
            [ai.harness.gemini]
            enabled = true
            install = true
        "#;
        let config = AiboxConfig::from_str(toml).unwrap();
        assert_eq!(
            config.ai.harnesses,
            vec![AiProvider::Codex, AiProvider::Claude, AiProvider::Gemini]
        );
    }

    #[test]
    fn ai_harness_entries_are_ordered_and_split_enable_from_install() {
        let toml = r#"
            [aibox]
            version = "0.9.0"
            [container]
            name = "test"
            [ai]
            [[ai.harnesses]]
            harness = "codex"
            enable = true
            install = false
            [[ai.harnesses]]
            harness = "claude"
            enable = false
            install = true
            [[ai.harnesses]]
            harness = "gemini"
            enable = true
            install = true
        "#;
        let config = AiboxConfig::from_str(toml).unwrap();
        assert_eq!(
            config.ai.harnesses,
            vec![AiProvider::Codex, AiProvider::Gemini]
        );
        assert!(!config.addons.has_addon("ai-codex"));
        assert!(!config.addons.has_addon("ai-claude"));
        assert!(config.addons.has_addon("ai-gemini"));
    }

    #[test]
    fn ai_harness_entries_default_enable_and_install_to_false() {
        let toml = r#"
            [aibox]
            version = "0.9.0"
            [container]
            name = "test"
            [ai]
            [[ai.harnesses]]
            harness = "codex"
        "#;
        let config = AiboxConfig::from_str(toml).unwrap();
        assert!(config.ai.harnesses.is_empty());
        assert!(!config.addons.has_addon("ai-codex"));
    }

    #[test]
    fn ai_harness_table_can_enable_without_installing_cli_addon() {
        let toml = r#"
            [aibox]
            version = "0.9.0"
            [container]
            name = "test"
            [ai.harness.gemini]
            enabled = true
            install = false
        "#;
        let config = AiboxConfig::from_str(toml).unwrap();
        assert!(config.ai.harnesses.contains(&AiProvider::Gemini));
        assert!(!config.addons.has_addon("ai-gemini"));
    }
}
