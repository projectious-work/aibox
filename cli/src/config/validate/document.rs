//! The order of the checks and the rules for everything but tmux.

use crate::config::customization::validate_emphasis_overrides;
use crate::config::customization::validate_theme_selection;
use crate::config::image::default_api_version;
use crate::config::image::default_kind;
use crate::config::model::AiboxConfig;
use crate::config::processkit::PROCESSKIT_VERSION_LATEST;
use crate::config::processkit::PROCESSKIT_VERSION_UNSET;
use crate::config::theme::Theme;
use crate::config::theme::ThemeEmphasis;
use anyhow::Context;
use anyhow::Result;
use anyhow::bail;
use std::collections::BTreeSet;
use std::path::Path;

// ---------------------------------------------------------------------------
// Validation helpers
// ---------------------------------------------------------------------------

/// Check that a string is a safe container/hostname identifier.
/// Must start with alphanumeric and contain only [a-zA-Z0-9._-].
fn is_safe_identifier(s: &str) -> bool {
    let mut chars = s.chars();
    match chars.next() {
        Some(c) if c.is_ascii_alphanumeric() => {}
        _ => return false,
    }
    chars.all(|c| c.is_ascii_alphanumeric() || c == '.' || c == '_' || c == '-')
}

/// Check that an addon/tool/skill name uses only safe characters: [a-zA-Z0-9_-].
fn is_safe_name(s: &str) -> bool {
    if s.is_empty() {
        return false;
    }
    s.chars()
        .all(|c| c.is_ascii_alphanumeric() || c == '-' || c == '_')
}

/// Check that a tool version string is safe: non-empty and contains only
/// alphanumeric characters or [.-_+].
fn is_safe_version(s: &str) -> bool {
    !s.is_empty()
        && s.chars()
            .all(|c| c.is_alphanumeric() || matches!(c, '.' | '-' | '_' | '+'))
}

fn addon_tool_owner_hint(tool_name: &str, configured_addon_name: &str) -> Option<String> {
    crate::addon_loader::all_addons()
        .iter()
        .find(|addon| {
            addon.name != configured_addon_name
                && addon.tools.iter().any(|tool| tool.name == tool_name)
        })
        .map(|addon| {
            format!(
                "'{}' is provided by [addons.{}.tools]",
                tool_name, addon.name
            )
        })
}

impl AiboxConfig {
    /// Validate all `[[container.extra_volumes]]` entries for path safety.
    /// Called after merging `.aibox-local.toml` so both sources are covered.
    pub(in crate::config) fn validate_extra_volumes(&self) -> Result<()> {
        for vol in &self.container.extra_volumes {
            if vol.source.is_empty() {
                bail!("container.extra_volumes entry has an empty 'source'");
            }
            if vol.target.is_empty() {
                bail!("container.extra_volumes entry has an empty 'target'");
            }
            if vol.source.contains("..") {
                bail!(
                    "container.extra_volumes source '{}' must not contain '..'",
                    vol.source
                );
            }
            if vol.target.contains("..") {
                bail!(
                    "container.extra_volumes target '{}' must not contain '..'",
                    vol.target
                );
            }
            if !vol.target.starts_with('/') {
                bail!(
                    "container.extra_volumes target '{}' must be an absolute path (start with '/')",
                    vol.target
                );
            }
            if let Some(managed) = crate::runtime_home::extra_volume_conflict(self, &vol.target) {
                bail!(
                    "container.extra_volumes target '{}' overlaps aibox-managed runtime home path '{}'. \
                     Use the generated .aibox-home tree for Yazi, tmux, shell, cache, and AI harness config instead of shadowing it with an extra volume.",
                    vol.target,
                    managed
                );
            }
        }
        Ok(())
    }

    /// Validate the config values. Called internally by `load`, but also
    /// available for validating programmatically-constructed configs.
    pub fn validate(&self) -> Result<()> {
        if self.api_version != default_api_version() {
            bail!(
                "apiVersion '{}' is not supported by this aibox version; expected '{}'",
                self.api_version,
                default_api_version()
            );
        }
        if self.kind != default_kind() {
            bail!(
                "kind '{}' is not supported by this aibox version; expected '{}'",
                self.kind,
                default_kind()
            );
        }
        semver::Version::parse(&self.aibox.config_schema).with_context(|| {
            format!(
                "Invalid aibox.config_schema '{}': must be valid semver",
                self.aibox.config_schema
            )
        })?;

        validate_theme_selection(&self.customization)?;
        validate_emphasis_overrides(&self.customization)?;
        let resolved_theme = self.customization.resolved_theme();
        if matches!(
            resolved_theme,
            Theme::ContrastDarkMax
                | Theme::ContrastLightMax
                | Theme::ContrastMonoDarkMax
                | Theme::ContrastMonoLightMax
        ) && self.customization.emphasis != ThemeEmphasis::Full
        {
            bail!(
                "max-contrast variants require customization.emphasis = \"full\"; typography is the primary channel for roles that share a color"
            );
        }
        if matches!(
            resolved_theme,
            Theme::MonoDark
                | Theme::MonoLight
                | Theme::ContrastDark
                | Theme::ContrastLight
                | Theme::ContrastMonoDark
                | Theme::ContrastMonoLight
        ) && matches!(
            self.customization.emphasis,
            ThemeEmphasis::Minimal | ThemeEmphasis::None
        ) {
            bail!(
                "theme family \"{}\" requires customization.emphasis = \"auto\", \"standard\", or \"full\"; typography distinguishes roles that share a color",
                self.customization.theme
            );
        }

        // Validate published image version is valid semver (allow "latest" sentinel)
        if self.container.image.version != "latest" {
            semver::Version::parse(&self.container.image.version).with_context(|| {
                format!(
                    "Invalid container.image.release_version '{}': must be valid semver",
                    self.container.image.version
                )
            })?;
        }

        // Validate schema_version is valid semver
        semver::Version::parse(&self.context.schema_version).with_context(|| {
            format!(
                "Invalid schema_version '{}': must be valid semver",
                self.context.schema_version
            )
        })?;

        // Validate container name is non-empty and safe
        if self.container.name.is_empty() {
            bail!("container.name must not be empty");
        }
        if !is_safe_identifier(&self.container.name) {
            bail!(
                "container.name '{}' contains invalid characters. \
                 Must start with alphanumeric and contain only [a-zA-Z0-9._-]",
                self.container.name
            );
        }
        if !self.container.hostname.is_empty() && !is_safe_identifier(&self.container.hostname) {
            bail!(
                "container.hostname '{}' contains invalid characters. \
                 Must start with alphanumeric and contain only [a-zA-Z0-9._-]",
                self.container.hostname
            );
        }

        // Validate context packages have safe names
        if self.processkit_enabled() && self.context.packages.is_empty() {
            bail!("context.packages must not be empty (at minimum ['core'] is required)");
        }
        for pkg in &self.context.packages {
            if !is_safe_name(pkg) {
                bail!(
                    "context.packages entry '{}' contains invalid characters. \
                     Must contain only [a-zA-Z0-9_-]",
                    pkg
                );
            }
        }

        // Validate addon names and tool names are safe identifiers
        for (addon_name, addon_tools) in &self.addons.addons {
            if !is_safe_name(addon_name) {
                bail!(
                    "addon name '{}' contains invalid characters. \
                     Must contain only [a-zA-Z0-9_-]",
                    addon_name
                );
            }
            for (tool_name, tool_entry) in &addon_tools.tools {
                if !is_safe_name(tool_name) {
                    bail!(
                        "tool name '{}' in addon '{}' contains invalid characters. \
                         Must contain only [a-zA-Z0-9_-]",
                        tool_name,
                        addon_name
                    );
                }
                if let Some(version) = &tool_entry.version
                    && !version.is_empty() // empty string means "use addon default" — valid
                    && !is_safe_version(version)
                {
                    bail!(
                        "tool version '{}' for '{}' in addon '{}' contains invalid characters. \
                         Must contain only [a-zA-Z0-9._\\-+]",
                        version,
                        tool_name,
                        addon_name
                    );
                }
            }
        }
        self.validate_known_addon_tools()?;

        // Validate skill names are safe
        for skill in &self.skills.include {
            if !is_safe_name(skill) {
                bail!(
                    "skills.include entry '{}' contains invalid characters. \
                     Must contain only [a-zA-Z0-9_-]",
                    skill
                );
            }
        }
        for skill in &self.skills.exclude {
            if !is_safe_name(skill) {
                bail!(
                    "skills.exclude entry '{}' contains invalid characters. \
                     Must contain only [a-zA-Z0-9_-]",
                    skill
                );
            }
        }

        // Validate [processkit]
        self.validate_processkit()?;

        // Validate processkit gateway runtime exposure stays local. The
        // daemon is a developer-workstation helper, not a network service.
        self.validate_mcp_gateway()?;

        // Validate extra volumes path safety
        self.validate_extra_volumes()?;
        self.validate_container_paths()?;
        self.validate_latex()?;
        self.validate_tmux_status_layout()?;
        self.validate_tmux_status_labels()?;
        self.validate_tmux_status_refresh()?;
        self.validate_tmux_status_forge()?;
        self.validate_tmux_model_provider_status()?;
        self.validate_tmux_title()?;
        self.validate_tmux_notifications()?;

        Ok(())
    }

    fn validate_latex(&self) -> Result<()> {
        use std::net::IpAddr;

        fn safe_relative(field: &str, value: &str) -> Result<()> {
            let path = Path::new(value);
            if value.trim().is_empty() || path.is_absolute() {
                bail!("{field} must be a non-empty project-relative path");
            }
            if path
                .components()
                .any(|part| matches!(part, std::path::Component::ParentDir))
            {
                bail!("{field} must not contain '..'");
            }
            Ok(())
        }

        safe_relative("latex.cache_dir", &self.latex.cache_dir)?;
        let mut names = BTreeSet::new();
        for document in &self.latex.documents {
            if !is_safe_name(&document.name) {
                bail!(
                    "latex document name '{}' must contain only [a-zA-Z0-9_-]",
                    document.name
                );
            }
            if !names.insert(document.name.as_str()) {
                bail!("latex document name '{}' is duplicated", document.name);
            }
            safe_relative("latex.documents.source", &document.source)?;
            safe_relative("latex.documents.output_dir", &document.output_dir)?;
        }
        for option in &self.latex.options {
            if option.contains('\0') || option.contains('\n') || option.contains('\r') {
                bail!("latex.options entries must be single-line arguments");
            }
        }
        if self.latex.preview.engine != "embedpdf" {
            bail!(
                "latex.preview.engine '{}' is unsupported; expected 'embedpdf'",
                self.latex.preview.engine
            );
        }
        if self.latex.preview.port == 0 {
            bail!("latex.preview.port must be between 1 and 65535");
        }
        if let Some(name) = &self.latex.preview.document
            && !self
                .latex
                .documents
                .iter()
                .any(|document| document.name == *name)
        {
            bail!("latex.preview.document '{}' is not configured", name);
        }
        let bind: IpAddr = self.latex.preview.bind.parse().with_context(|| {
            format!(
                "latex.preview.bind '{}' must be an IP address",
                self.latex.preview.bind
            )
        })?;
        if !bind.is_loopback() && !self.latex.preview.allow_public {
            bail!(
                "latex.preview.bind must publish on host loopback unless latex.preview.allow_public = true"
            );
        }
        Ok(())
    }

    fn validate_known_addon_tools(&self) -> Result<()> {
        if crate::addon_loader::all_addons().is_empty() {
            return Ok(());
        }

        for (addon_name, addon_tools) in &self.addons.addons {
            let Some(addon) = crate::addon_loader::get_addon(addon_name) else {
                continue;
            };
            let known_tools: BTreeSet<&str> =
                addon.tools.iter().map(|tool| tool.name.as_str()).collect();
            for tool_name in addon_tools.tools.keys() {
                if known_tools.contains(tool_name.as_str()) {
                    continue;
                }

                let mut message = format!(
                    "unknown tool '{}' in [addons.{}.tools]; '{}' supports: {}",
                    tool_name,
                    addon_name,
                    addon_name,
                    known_tools.iter().copied().collect::<Vec<_>>().join(", ")
                );
                if let Some(suggestion) = addon_tool_owner_hint(tool_name, addon_name) {
                    message.push_str(&format!(". {suggestion}"));
                }
                bail!(message);
            }
            for (group_name, group_tools) in &addon_tools.groups {
                let Some(target_name) = addon.groups.get(group_name) else {
                    bail!(
                        "unknown group '{}' in [addons.{}]; '{}' supports: {}",
                        group_name,
                        addon_name,
                        addon_name,
                        addon
                            .groups
                            .keys()
                            .cloned()
                            .collect::<BTreeSet<_>>()
                            .into_iter()
                            .collect::<Vec<_>>()
                            .join(", ")
                    );
                };
                let target = crate::addon_loader::get_addon(target_name).ok_or_else(|| {
                    anyhow::anyhow!(
                        "addon '{}' group '{}' references unknown addon '{}'",
                        addon_name,
                        group_name,
                        target_name
                    )
                })?;
                let target_tools: BTreeSet<&str> =
                    target.tools.iter().map(|tool| tool.name.as_str()).collect();
                for tool_name in group_tools.tools.keys() {
                    if !target_tools.contains(tool_name.as_str()) {
                        bail!(
                            "unknown tool '{}' in [addons.{}.{}.tools]; '{}' supports: {}",
                            tool_name,
                            addon_name,
                            group_name,
                            target_name,
                            target_tools.iter().copied().collect::<Vec<_>>().join(", ")
                        );
                    }
                }
            }
        }

        Ok(())
    }

    fn validate_container_paths(&self) -> Result<()> {
        let paths = [
            (
                "container.paths.devcontainer_json",
                &self.container.paths.devcontainer_json,
            ),
            (
                "container.paths.docker_compose",
                &self.container.paths.docker_compose,
            ),
            (
                "container.paths.docker_compose_override",
                &self.container.paths.docker_compose_override,
            ),
            (
                "container.paths.dockerfile",
                &self.container.paths.dockerfile,
            ),
            (
                "container.paths.dockerfile_local",
                &self.container.paths.dockerfile_local,
            ),
            ("container.paths.local_env", &self.container.paths.local_env),
        ];
        for (name, value) in paths {
            if value.trim().is_empty() {
                bail!("{name} must not be empty");
            }
            let path = std::path::Path::new(value);
            if path.is_absolute() || value.contains("..") {
                bail!("{name} must be a project-relative path without '..'");
            }
        }
        Ok(())
    }

    /// Validate the [processkit] section. Split out for testability.
    fn validate_processkit(&self) -> Result<()> {
        let pk = &self.processkit;

        // source must be a non-empty URL-ish string
        if pk.source.trim().is_empty() {
            bail!("processkit.source must not be empty");
        }
        if !(pk.source.starts_with("http://")
            || pk.source.starts_with("https://")
            || pk.source.starts_with("git@")
            || pk.source.starts_with("file://")
            || pk.source.starts_with("ssh://"))
        {
            bail!(
                "processkit.source '{}' does not look like a URL. \
                 Expected one of: http://, https://, git@, ssh://, file://",
                pk.source
            );
        }

        // version: allow the "unset" sentinel, OR a leading-`v` semver-ish
        // tag, OR a bare semver string. We don't pin to strict semver because
        // git tags vary; just sanity check.
        if pk.version != PROCESSKIT_VERSION_UNSET && pk.version != PROCESSKIT_VERSION_LATEST {
            let stripped = pk.version.strip_prefix('v').unwrap_or(&pk.version);
            // Either parses as semver, or matches a relaxed `numbers + dots`
            // shape (e.g. "0.4", "1.0.0-rc1").
            let semver_ok = semver::Version::parse(stripped).is_ok();
            let relaxed_ok = !stripped.is_empty()
                && stripped
                    .chars()
                    .all(|c| c.is_ascii_alphanumeric() || matches!(c, '.' | '-' | '_' | '+'))
                && stripped.chars().any(|c| c.is_ascii_digit());
            if !semver_ok && !relaxed_ok {
                bail!(
                    "processkit.version '{}' is not a valid version tag. \
                     Use the sentinel \"unset\", \"latest\", a semver string like \"0.4.0\", \
                     or a tag like \"v0.4.0\".",
                    pk.version
                );
            }
        }

        // src_path: no traversal, no absolute paths
        if pk.src_path.contains("..") {
            bail!(
                "processkit.src_path '{}' must not contain '..'",
                pk.src_path
            );
        }
        if pk.src_path.starts_with('/') {
            bail!(
                "processkit.src_path '{}' must not be an absolute path",
                pk.src_path
            );
        }

        // branch: if set, must not be empty
        if let Some(branch) = &pk.branch
            && branch.trim().is_empty()
        {
            bail!("processkit.branch is set but empty; remove it or provide a name");
        }

        Ok(())
    }

    fn validate_mcp_gateway(&self) -> Result<()> {
        let gateway = &self.mcp.gateway;
        if gateway.host != "127.0.0.1" && gateway.host != "localhost" {
            bail!(
                "mcp.gateway.host must be localhost or 127.0.0.1; got '{}'",
                gateway.host
            );
        }
        if gateway.path.is_empty() || !gateway.path.starts_with('/') {
            bail!(
                "mcp.gateway.path must be an absolute HTTP path starting with '/'; got '{}'",
                gateway.path
            );
        }
        Ok(())
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::config::model::test_config;
    use crate::config::test_support::parse_toml;
    use serial_test::serial;

    fn init_repo_addons_for_validation() {
        let addons_dir = Path::new(env!("CARGO_MANIFEST_DIR"))
            .parent()
            .unwrap()
            .join("addons");
        let _ = crate::addon_loader::init_from_dir(&addons_dir);
    }

    // -- Validation errors --------------------------------------------------

    #[test]
    fn parse_invalid_semver_version() {
        let toml = r#"
[aibox]
version = "not-a-version"

[container]
name = "test"
"#;
        let result = parse_toml(toml);
        assert!(result.is_err(), "should reject invalid semver");
    }

    #[test]
    fn parse_aibox_version_latest_sentinel() {
        let toml = r#"
[aibox]
version = "latest"

[container]
name = "test"
"#;
        let result = parse_toml(toml);
        assert!(result.is_ok(), "should accept 'latest' as aibox version");
        assert_eq!(result.unwrap().aibox.version, "latest");
    }

    #[test]
    fn parse_empty_container_name() {
        let toml = r#"
[aibox]
version = "0.9.0"

[container]
name = ""
"#;
        let result = parse_toml(toml);
        assert!(result.is_err(), "should reject empty container name");
    }

    #[test]
    fn invalid_schema_version_semver() {
        let toml = r#"
[aibox]
version = "0.9.0"

[container]
name = "test"

[context]
schema_version = "bad"
"#;
        let result = parse_toml(toml);
        assert!(
            result.is_err(),
            "should reject invalid schema_version semver"
        );
    }

    #[test]
    fn invalid_container_name_chars() {
        let toml = r#"
[aibox]
version = "0.9.0"

[container]
name = "my project!"
"#;
        let result = parse_toml(toml);
        assert!(result.is_err(), "should reject invalid container name");
    }

    #[test]
    fn empty_context_packages_rejected() {
        let toml = r#"
[aibox]
version = "0.9.0"

[container]
name = "test"

[context]
packages = []
"#;
        let result = parse_toml(toml);
        assert!(result.is_err(), "should reject empty context packages");
    }

    #[test]
    fn invalid_skill_name_rejected() {
        let toml = r#"
[aibox]
version = "0.9.0"

[container]
name = "test"

[skills]
include = ["valid-skill", "bad skill!"]
"#;
        let result = parse_toml(toml);
        assert!(result.is_err(), "should reject invalid skill name");
    }

    #[test]
    fn invalid_addon_name_rejected() {
        let toml = r#"
[aibox]
version = "0.9.0"

[container]
name = "test"

[addons."bad addon!".tools]
tool = {}
"#;
        let result = parse_toml(toml);
        assert!(result.is_err(), "should reject invalid addon name");
    }

    #[test]
    #[serial]
    fn unknown_tool_under_known_addon_is_rejected_with_owner_hint() {
        init_repo_addons_for_validation();
        let toml = r#"
[aibox]
version = "0.9.0"

[container]
name = "test"

[addons.python.tools]
gh = { enabled = true }
"#;
        let err = parse_toml(toml).unwrap_err().to_string();
        assert!(err.contains("unknown tool 'gh' in [addons.python.tools]"));
        assert!(err.contains("[addons.git-ui.tools]"));
    }

    #[test]
    fn mcp_gateway_rejects_non_localhost_host() {
        let toml = r#"
[aibox]
version = "0.9.0"

[container]
name = "my-project"

[mcp.gateway]
host = "0.0.0.0"
"#;
        let err = AiboxConfig::from_str(toml).unwrap_err();
        assert!(err.to_string().contains("mcp.gateway.host"));
    }

    #[test]
    fn extra_volumes_rejects_dotdot_in_source() {
        let toml = r#"
[aibox]
version = "0.9.0"
[container]
name = "test"
[[container.extra_volumes]]
source = "../../../etc/passwd"
target = "/home/aibox/passwd"
"#;
        let result = AiboxConfig::from_str(toml);
        // from_str calls validate() which calls validate_extra_volumes()
        assert!(result.is_err(), "should reject .. in source");
    }

    #[test]
    fn extra_volumes_rejects_relative_target() {
        let toml = r#"
[aibox]
version = "0.9.0"
[container]
name = "test"
[[container.extra_volumes]]
source = "~/.config/gh"
target = "home/aibox/.config/gh"
"#;
        let result = AiboxConfig::from_str(toml);
        assert!(result.is_err(), "should reject non-absolute target");
    }

    #[test]
    fn extra_volumes_reject_managed_runtime_home_shadowing() {
        let toml = r#"
[aibox]
version = "0.9.0"
[container]
name = "test"
[[container.extra_volumes]]
source = "~/.config/yazi"
target = "/home/aibox/.config/yazi"
"#;
        let err = AiboxConfig::from_str(toml).unwrap_err().to_string();
        assert!(
            err.contains("overlaps aibox-managed runtime home path"),
            "should reject extra volume shadowing managed runtime config: {err}"
        );
    }

    #[test]
    fn latex_config_parses_and_validates() {
        let toml = r#"
[container]
name = "latex-project"

[latex]
engine = "lualatex"
cache_dir = ".latex-cache"
options = ["-shell-escape"]

[[latex.documents]]
name = "overview"
source = "docs/overview.tex"
output_dir = ".latex-cache/overview"

[latex.preview]
enabled = true
engine = "embedpdf"
bind = "127.0.0.1"
port = 8765
"#;
        let config = AiboxConfig::from_str(toml).unwrap();
        assert_eq!(config.latex.documents[0].name, "overview");
        assert!(AiboxConfig::schema_mismatches(toml).unwrap().is_empty());
    }

    #[test]
    fn latex_preview_requires_explicit_public_consent() {
        let mut config = test_config();
        config.latex.preview.bind = "0.0.0.0".to_string();
        let error = config.validate().unwrap_err().to_string();
        assert!(error.contains("allow_public"));
    }
}
