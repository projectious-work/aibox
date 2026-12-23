//! The [customization] section and how it resolves to a theme.

use crate::config::theme::Theme;
use crate::config::theme::ThemeEmphasis;
use crate::config::theme::ThemeFamily;
use crate::config::theme::ThemeMode;
use crate::config::theme::default_theme_mode;
use crate::config::theme::detected_host_theme_mode;
use crate::config::theme::family_of;
use crate::config::theme::resolve_theme_from_family;
use crate::config::theme::theme_selection_capabilities;
use crate::config::theme::variant_name_of;
use crate::config::tmux::ConfigLayout;
use crate::config::tmux::TmuxSection;
use crate::config::tmux::default_layout;
use anyhow::Result;
use anyhow::bail;
use serde::Deserialize;
use serde::Serialize;

/// Starship prompt presets.
#[derive(Debug, Clone, Default, Serialize, Deserialize, PartialEq, clap::ValueEnum)]
#[serde(rename_all = "kebab-case")]
#[clap(rename_all = "kebab-case")]
pub enum StarshipPreset {
    #[default]
    Default, // Clean, informative — dir, git, language, duration
    Plain,    // ASCII only — no Nerd Font needed
    Minimal,  // Just directory + git branch
    NerdFont, // Full Nerd Font symbols
    Pastel,   // Soft powerline segments
    #[serde(rename = "powerline-pastel", alias = "pastel-powerline")]
    #[value(name = "powerline-pastel", alias = "pastel-powerline")]
    PastelPowerline, // One-line pastel powerline preset
    Bracketed, // [segments] in brackets
    Arrow,    // Powerline-style chevron/arrow segments (airline-style)
}

impl std::fmt::Display for StarshipPreset {
    fn fmt(&self, f: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        match self {
            StarshipPreset::Default => write!(f, "default"),
            StarshipPreset::Plain => write!(f, "plain"),
            StarshipPreset::Minimal => write!(f, "minimal"),
            StarshipPreset::NerdFont => write!(f, "nerd-font"),
            StarshipPreset::Pastel => write!(f, "pastel"),
            StarshipPreset::PastelPowerline => write!(f, "powerline-pastel"),
            StarshipPreset::Bracketed => write!(f, "bracketed"),
            StarshipPreset::Arrow => write!(f, "arrow"),
        }
    }
}

fn default_prompt() -> StarshipPreset {
    StarshipPreset::default()
}

/// [customization] section — color theme, shell prompt, and tmux layout.
///
/// Deserialization is implemented manually (see `impl<'de> Deserialize`) to
/// support both the new family-form (`theme = "ayu"`) and legacy concrete names
/// (`theme = "ayu-dark"`). When a legacy concrete name is detected the
/// `legacy_theme` sidecar is populated and `resolved_theme()` returns it
/// directly (locked, no auto-flipping).
#[derive(Debug, Clone)]
pub struct CustomizationSection {
    /// Theme family. Set via custom deserializer (see below).
    pub theme: ThemeFamily,
    pub mode: ThemeMode,
    /// Optional alternate variant override (per-family). Validated at resolve
    /// time; unknown values fall through to the family default.
    pub variant: Option<String>,
    pub emphasis: ThemeEmphasis,
    /// Optional semantic-role decoration overrides. Keys use the generated
    /// role spelling (`code_comment`, `status_error`, ...); values are a
    /// whitespace-separated attribute list.
    pub emphasis_overrides: std::collections::BTreeMap<String, String>,
    pub prompt: StarshipPreset,
    pub layout: ConfigLayout,
    pub tmux: TmuxSection,
    /// Populated by the deserializer when the user supplied a legacy concrete
    /// theme name (e.g. `"ayu-dark"`). Forces `resolved_theme()` to return this
    /// locked concrete theme rather than running family/mode/variant resolution.
    /// Skipped during serialization — callers that emit TOML (container.rs)
    /// always use the family form.
    pub legacy_theme: Option<Theme>,
}

impl Serialize for CustomizationSection {
    fn serialize<S: serde::Serializer>(&self, serializer: S) -> Result<S::Ok, S::Error> {
        use serde::ser::SerializeStruct;
        // Always serialize as the family form; legacy_theme is deliberately omitted.
        let field_count = 7 + self.variant.is_some() as usize;
        let mut s = serializer.serialize_struct("CustomizationSection", field_count)?;
        s.serialize_field("theme", &self.theme)?;
        s.serialize_field("mode", &self.mode)?;
        if let Some(ref v) = self.variant {
            s.serialize_field("variant", v)?;
        }
        s.serialize_field("emphasis", &self.emphasis)?;
        s.serialize_field("emphasis_overrides", &self.emphasis_overrides)?;
        s.serialize_field("prompt", &self.prompt)?;
        s.serialize_field("layout", &self.layout)?;
        s.serialize_field("tmux", &self.tmux)?;
        s.end()
    }
}

impl<'de> serde::Deserialize<'de> for CustomizationSection {
    fn deserialize<D: serde::Deserializer<'de>>(deserializer: D) -> Result<Self, D::Error> {
        use serde::de::{MapAccess, Visitor};

        struct CustomizationVisitor;

        impl<'de> Visitor<'de> for CustomizationVisitor {
            type Value = CustomizationSection;

            fn expecting(&self, f: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
                write!(f, "a customization/appearance table")
            }

            fn visit_map<A: MapAccess<'de>>(self, mut map: A) -> Result<Self::Value, A::Error> {
                use serde::de::Error as DeError;

                let mut raw_theme: Option<String> = None;
                let mut mode: Option<ThemeMode> = None;
                let mut variant: Option<String> = None;
                let mut emphasis: Option<ThemeEmphasis> = None;
                let mut emphasis_overrides: Option<std::collections::BTreeMap<String, String>> =
                    None;
                let mut prompt: Option<StarshipPreset> = None;
                let mut layout: Option<ConfigLayout> = None;
                let mut tmux: Option<TmuxSection> = None;

                while let Some(key) = map.next_key::<String>()? {
                    match key.as_str() {
                        "theme" => {
                            raw_theme = Some(map.next_value()?);
                        }
                        "mode" => {
                            mode = Some(map.next_value()?);
                        }
                        "variant" => {
                            variant = Some(map.next_value()?);
                        }
                        "emphasis" => {
                            emphasis = Some(map.next_value()?);
                        }
                        "emphasis_overrides" => {
                            emphasis_overrides = Some(map.next_value()?);
                        }
                        "prompt" => {
                            prompt = Some(map.next_value()?);
                        }
                        "layout" => {
                            layout = Some(map.next_value()?);
                        }
                        "tmux" => {
                            tmux = Some(map.next_value()?);
                        }
                        _ => {
                            // Ignore unknown keys (forward compat).
                            let _ = map.next_value::<serde::de::IgnoredAny>()?;
                        }
                    }
                }

                // Resolve the raw theme string into (family, legacy_theme,
                // overridden mode, overridden variant). When a legacy concrete
                // name is supplied, mode and variant are derived from it so
                // that re-serialisation (e.g. via `--standardize-config`)
                // captures the user's full intent — otherwise alternate
                // variants like "ayu-mirage" or light themes like "ayu-light"
                // would silently degrade to the family default on rewrite.
                let (theme, legacy_theme, derived_mode, derived_variant) = match raw_theme {
                    None => (ThemeFamily::default(), None, None, None),
                    Some(ref s) => {
                        // Try new family form first.
                        use clap::ValueEnum as _;
                        if let Ok(family) = ThemeFamily::from_str(s, true) {
                            (family, None, None, None)
                        } else if let Ok(concrete) = Theme::from_str(s, true) {
                            // Legacy concrete name — lock it and derive the
                            // family + mode + variant so a standardize-config
                            // round-trip preserves the user's exact choice.
                            let family = family_of(&concrete);
                            let mode_for_concrete = match &concrete {
                                Theme::GruvboxLight
                                | Theme::CatppuccinLatte
                                | Theme::TokyoNightDay
                                | Theme::RosePineDawn
                                | Theme::MaterialLighter
                                | Theme::SolarizedLight
                                | Theme::GithubLight
                                | Theme::GithubLightHighContrast
                                | Theme::AyuLight
                                | Theme::NightOwlLight
                                | Theme::OneLight
                                | Theme::VitesseLight
                                | Theme::MinLight
                                | Theme::KanagawaLotus
                                | Theme::EverforestLight
                                | Theme::VsCodeLightPlus
                                | Theme::SlackOchin
                                | Theme::SnazzyLight => ThemeMode::Light,
                                _ => ThemeMode::Dark,
                            };
                            let variant_for_concrete = variant_name_of(&concrete);
                            // Emit the deprecation warning once on first parse.
                            let fam_str = family.to_string();
                            let mode_str = mode_for_concrete.to_string();
                            let mut hint = format!(
                                "theme = \"{s}\" is the legacy concrete form; \
                                 run `aibox apply --standardize-config` to rewrite as \
                                 theme = \"{fam_str}\", mode = \"{mode_str}\""
                            );
                            if let Some(v) = variant_for_concrete {
                                hint.push_str(&format!(", variant = \"{v}\""));
                            }
                            crate::output::warn(&hint);
                            (
                                family,
                                Some(concrete),
                                Some(mode_for_concrete),
                                variant_for_concrete.map(|v| v.to_string()),
                            )
                        } else {
                            return Err(DeError::custom(format!(
                                "unknown theme or theme family: \"{s}\""
                            )));
                        }
                    }
                };

                Ok(CustomizationSection {
                    theme,
                    // Legacy concrete names override the user's `mode` field
                    // so that a re-serialised file (after standardize-config)
                    // resolves to the same concrete theme. Without this
                    // override, a `theme = "ayu-light", mode = "auto"` config
                    // would round-trip to `theme = "ayu", mode = "auto"` and
                    // resolve to AyuDark via the auto fallback.
                    mode: derived_mode.unwrap_or_else(|| mode.unwrap_or_default()),
                    variant: derived_variant.or(variant),
                    emphasis: emphasis.unwrap_or_default(),
                    emphasis_overrides: emphasis_overrides.unwrap_or_default(),
                    prompt: prompt.unwrap_or_default(),
                    layout: layout.unwrap_or_else(default_layout),
                    tmux: tmux.unwrap_or_default(),
                    legacy_theme,
                })
            }
        }

        deserializer.deserialize_map(CustomizationVisitor)
    }
}

impl CustomizationSection {
    /// Resolve the concrete palette rendered into tool config files.
    ///
    /// When a legacy concrete theme name was supplied in aibox.toml, the
    /// `legacy_theme` lock is returned directly (no auto-flipping). Otherwise,
    /// family + mode + variant are resolved via the resolution matrix.
    pub fn resolved_theme(&self) -> Theme {
        self.resolved_theme_for_host_mode(detected_host_theme_mode())
    }

    pub(crate) fn resolved_theme_for_host_mode(&self, host_mode: Option<ThemeMode>) -> Theme {
        // Legacy concrete name: locked, never auto-flipped.
        if let Some(locked) = &self.legacy_theme {
            return locked.clone();
        }
        let effective_mode = match self.mode {
            ThemeMode::Auto => host_mode.unwrap_or(ThemeMode::Dark),
            ThemeMode::Light => ThemeMode::Light,
            ThemeMode::Dark => ThemeMode::Dark,
        };
        resolve_theme_from_family(&self.theme, effective_mode, self.variant.as_deref())
    }

    pub fn tmux_layout(&self) -> ConfigLayout {
        self.tmux
            .layout
            .clone()
            .unwrap_or_else(|| self.layout.clone())
    }
}

pub(super) fn validate_theme_selection(customization: &CustomizationSection) -> Result<()> {
    if customization.legacy_theme.is_some() {
        return Ok(());
    }

    let (modes, dark_variants, light_variants) = theme_selection_capabilities(&customization.theme);
    if customization.mode != ThemeMode::Auto && !modes.contains(&customization.mode) {
        let available = modes
            .iter()
            .map(ToString::to_string)
            .collect::<Vec<_>>()
            .join(", ");
        bail!(
            "theme family \"{}\" does not support mode = \"{}\"; available mode: {}",
            customization.theme,
            customization.mode,
            available
        );
    }

    if let Some(variant) = customization.variant.as_deref() {
        let allowed = match customization.mode {
            ThemeMode::Dark => dark_variants,
            ThemeMode::Light => light_variants,
            ThemeMode::Auto => {
                if dark_variants.contains(&variant) || light_variants.contains(&variant) {
                    return Ok(());
                }
                &[]
            }
        };
        if !allowed.contains(&variant) {
            let mut available = dark_variants
                .iter()
                .chain(light_variants.iter())
                .copied()
                .collect::<Vec<_>>();
            available.sort_unstable();
            available.dedup();
            let available = if available.is_empty() {
                "no named variants".to_string()
            } else {
                format!("variants: {}", available.join(", "))
            };
            bail!(
                "theme family \"{}\" does not support variant = \"{}\" with mode = \"{}\"; available {}",
                customization.theme,
                variant,
                customization.mode,
                available
            );
        }
    }
    Ok(())
}

pub(super) fn validate_emphasis_overrides(customization: &CustomizationSection) -> Result<()> {
    const ROLES: &[&str] = &[
        "code_keyword",
        "code_type",
        "code_function",
        "code_string",
        "code_number",
        "code_operator",
        "code_comment",
        "code_decorator",
        "code_invalid",
        "code_deprecated",
        "diff_add",
        "diff_delete",
        "diff_change",
        "diff_emphasis",
        "diff_header",
        "diff_hunk",
        "status_error",
        "status_warning",
        "status_success",
        "status_info",
        "status_ok",
        "status_disabled",
        "active_foreground",
        "pane_active_foreground",
        "inactive_foreground",
        "pane_inactive_foreground",
        "border_active",
        "border_inactive",
        "search_match",
        "search_current",
        "git_modified",
        "git_staged",
        "git_untracked",
        "git_ignored",
        "git_conflicted",
    ];
    const ATTRIBUTES: &[&str] = &["bold", "italic", "dim", "underline", "strikethrough"];

    for (role, value) in &customization.emphasis_overrides {
        if !ROLES.contains(&role.as_str()) {
            bail!(
                "unknown customization.emphasis_overrides role \"{role}\"; use a documented semantic role"
            );
        }
        for attribute in value.split_whitespace() {
            if !ATTRIBUTES.contains(&attribute) {
                bail!(
                    "unknown decoration \"{attribute}\" for customization.emphasis_overrides.{role}; available: {}",
                    ATTRIBUTES.join(", ")
                );
            }
        }
    }
    Ok(())
}

impl Default for CustomizationSection {
    fn default() -> Self {
        Self {
            theme: ThemeFamily::default(),
            mode: default_theme_mode(),
            variant: None,
            emphasis: ThemeEmphasis::default(),
            emphasis_overrides: std::collections::BTreeMap::new(),
            prompt: default_prompt(),
            layout: default_layout(),
            tmux: TmuxSection::default(),
            legacy_theme: None,
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::config::model::test_config;
    use crate::config::test_support::parse_toml;
    use crate::config::tmux::TmuxStatusMode;

    #[test]
    fn legacy_appearance_alias_works() {
        let toml = r#"
[aibox]
version = "0.9.0"

[container]
name = "test"

[appearance]
theme = "dracula"
mode = "dark"
prompt = "minimal"
"#;
        let config = parse_toml(toml).unwrap();
        // "dracula" is both a family and a concrete name; family takes precedence.
        assert_eq!(config.customization.theme, ThemeFamily::Dracula);
        assert_eq!(config.customization.legacy_theme, None);
        assert_eq!(config.customization.mode, ThemeMode::Dark);
        assert_eq!(config.customization.prompt, StarshipPreset::Minimal);
    }

    #[test]
    fn customization_tmux_fields_parse() {
        let toml = r#"
[aibox]
version = "0.25.0"

[container]
name = "my-project"

[customization]
layout = "focus"

[customization.tmux]
layout = "ai"
prefix = "C-a"
session_name = "work"

[customization.tmux.status]
mode = "plain"
"#;
        let config = parse_toml(toml).unwrap();
        assert_eq!(config.customization.layout, ConfigLayout::Focus);
        assert_eq!(config.customization.tmux_layout(), ConfigLayout::Ai);
        assert_eq!(config.customization.tmux.prefix, "C-a");
        assert_eq!(config.customization.tmux.session_name, "work");
        assert_eq!(config.customization.tmux.status.mode, TmuxStatusMode::Plain);
    }

    // -- Appearance ---------------------------------------------------------

    /// Legacy concrete theme names must parse successfully: the family is
    /// inferred from the concrete name and `legacy_theme` is populated.
    #[test]
    fn appearance_legacy_concrete_names_parse_into_family_and_lock() {
        for (input, expected_family, expected_legacy) in [
            ("gruvbox-dark", ThemeFamily::Gruvbox, Theme::GruvboxDark),
            ("gruvbox-light", ThemeFamily::Gruvbox, Theme::GruvboxLight),
            (
                "catppuccin-mocha",
                ThemeFamily::Catppuccin,
                Theme::CatppuccinMocha,
            ),
            (
                "catppuccin-macchiato",
                ThemeFamily::Catppuccin,
                Theme::CatppuccinMacchiato,
            ),
            (
                "catppuccin-frappe",
                ThemeFamily::Catppuccin,
                Theme::CatppuccinFrappe,
            ),
            (
                "catppuccin-latte",
                ThemeFamily::Catppuccin,
                Theme::CatppuccinLatte,
            ),
            (
                "tokyo-night-storm",
                ThemeFamily::TokyoNight,
                Theme::TokyoNightStorm,
            ),
            (
                "tokyo-night-day",
                ThemeFamily::TokyoNight,
                Theme::TokyoNightDay,
            ),
            ("rose-pine-moon", ThemeFamily::RosePine, Theme::RosePineMoon),
            ("rose-pine-dawn", ThemeFamily::RosePine, Theme::RosePineDawn),
            (
                "material-ocean",
                ThemeFamily::Material,
                Theme::MaterialOcean,
            ),
            (
                "material-palenight",
                ThemeFamily::Material,
                Theme::MaterialPalenight,
            ),
            (
                "material-lighter",
                ThemeFamily::Material,
                Theme::MaterialLighter,
            ),
            (
                "solarized-dark",
                ThemeFamily::Solarized,
                Theme::SolarizedDark,
            ),
            (
                "solarized-light",
                ThemeFamily::Solarized,
                Theme::SolarizedLight,
            ),
            ("github-dark", ThemeFamily::Github, Theme::GithubDark),
            ("github-light", ThemeFamily::Github, Theme::GithubLight),
            ("ayu-dark", ThemeFamily::Ayu, Theme::AyuDark),
            ("ayu-mirage", ThemeFamily::Ayu, Theme::AyuMirage),
            ("ayu-light", ThemeFamily::Ayu, Theme::AyuLight),
            (
                "night-owl-light",
                ThemeFamily::NightOwl,
                Theme::NightOwlLight,
            ),
        ] {
            let toml = format!(
                r#"
[aibox]
version = "0.9.0"

[container]
name = "test"

[appearance]
theme = "{input}"
"#
            );
            let config = parse_toml(&toml).unwrap();
            assert_eq!(
                config.customization.theme, expected_family,
                "family for {input}"
            );
            assert_eq!(
                config.customization.legacy_theme,
                Some(expected_legacy),
                "legacy_theme for {input}"
            );
        }
    }

    /// Family theme names (and solo themes that double as family names) parse
    /// into the family form with no legacy_theme lock.
    #[test]
    fn appearance_family_names_parse_without_legacy_lock() {
        for (input, expected_family) in [
            ("ayu", ThemeFamily::Ayu),
            ("catppuccin", ThemeFamily::Catppuccin),
            ("dracula", ThemeFamily::Dracula),
            ("github", ThemeFamily::Github),
            ("gruvbox", ThemeFamily::Gruvbox),
            // "material" is BOTH a family name and a concrete name
            // (Theme::Material). Family check runs first → no legacy lock.
            ("material", ThemeFamily::Material),
            ("moonlight", ThemeFamily::Moonlight),
            ("night-owl", ThemeFamily::NightOwl),
            ("nord", ThemeFamily::Nord),
            ("vscode", ThemeFamily::VsCode),
            ("projectious", ThemeFamily::Projectious),
            ("rose-pine", ThemeFamily::RosePine),
            ("solarized", ThemeFamily::Solarized),
            ("tokyo-night", ThemeFamily::TokyoNight),
        ] {
            let toml = format!(
                r#"
[aibox]
version = "0.9.0"

[container]
name = "test"

[appearance]
theme = "{input}"
"#
            );
            let config = parse_toml(&toml).unwrap();
            assert_eq!(
                config.customization.theme, expected_family,
                "family for {input}"
            );
            assert_eq!(
                config.customization.legacy_theme, None,
                "no legacy lock for family name {input}"
            );
        }
    }

    #[test]
    fn appearance_mode_resolves_concrete_theme() {
        // Dark-only families reject an explicit incompatible mode.
        let toml = r#"
[aibox]
version = "0.9.0"

[container]
name = "test"

[customization]
theme = "dracula"
mode = "light"
"#;
        let error = parse_toml(toml).unwrap_err().to_string();
        assert!(error.contains("does not support mode = \"light\""));
        assert!(error.contains("available mode: dark"));

        // Legacy concrete name (catppuccin-latte) is locked — mode override does NOT flip it.
        let toml = r#"
[aibox]
version = "0.9.0"

[container]
name = "test"

[customization]
theme = "catppuccin-latte"
mode = "dark"
"#;
        let config = parse_toml(toml).unwrap();
        // Legacy lock: "catppuccin-latte" is preserved, NOT flipped to mocha.
        assert_eq!(
            config.customization.resolved_theme(),
            Theme::CatppuccinLatte
        );

        // New family form with mode = "dark" → canonical dark variant.
        let toml = r#"
[aibox]
version = "0.9.0"

[container]
name = "test"

[customization]
theme = "catppuccin"
mode = "dark"
"#;
        let config = parse_toml(toml).unwrap();
        assert_eq!(
            config.customization.resolved_theme(),
            Theme::CatppuccinMocha
        );
    }

    #[test]
    fn appearance_auto_resolves_from_host_mode_when_theme_has_partner() {
        let mut config = test_config();
        config.customization.theme = ThemeFamily::Gruvbox;
        config.customization.mode = ThemeMode::Auto;
        assert_eq!(
            config
                .customization
                .resolved_theme_for_host_mode(Some(ThemeMode::Light)),
            Theme::GruvboxLight
        );
        assert_eq!(
            config
                .customization
                .resolved_theme_for_host_mode(Some(ThemeMode::Dark)),
            Theme::GruvboxDark
        );
    }

    #[test]
    fn appearance_auto_preserves_dark_only_themes_in_light_host_mode() {
        let mut config = test_config();
        // Nord is a solo family — always Nord regardless of mode.
        config.customization.theme = ThemeFamily::Nord;
        config.customization.mode = ThemeMode::Auto;
        assert_eq!(
            config
                .customization
                .resolved_theme_for_host_mode(Some(ThemeMode::Light)),
            Theme::Nord
        );
    }

    // -- New family-based resolution tests -----------------------------------

    #[test]
    fn resolved_theme_for_ayu_family_with_dark_mode_returns_ayu_dark() {
        let mut config = test_config();
        config.customization.theme = ThemeFamily::Ayu;
        config.customization.mode = ThemeMode::Dark;
        assert_eq!(config.customization.resolved_theme(), Theme::AyuDark);
    }

    #[test]
    fn resolved_theme_for_ayu_family_with_light_mode_returns_ayu_light() {
        let mut config = test_config();
        config.customization.theme = ThemeFamily::Ayu;
        config.customization.mode = ThemeMode::Light;
        assert_eq!(config.customization.resolved_theme(), Theme::AyuLight);
    }

    #[test]
    fn resolved_theme_for_ayu_with_variant_mirage_returns_ayu_mirage() {
        let mut config = test_config();
        config.customization.theme = ThemeFamily::Ayu;
        config.customization.mode = ThemeMode::Dark;
        config.customization.variant = Some("mirage".to_string());
        assert_eq!(config.customization.resolved_theme(), Theme::AyuMirage);
    }

    #[test]
    fn projectious_and_accessibility_families_resolve_all_modes_and_variants() {
        let mut config = test_config();
        config.customization.theme = ThemeFamily::Projectious;
        config.customization.mode = ThemeMode::Dark;
        assert_eq!(
            config.customization.resolved_theme(),
            Theme::ProjectiousNavy
        );
        config.customization.variant = Some("deep".to_string());
        assert_eq!(
            config.customization.resolved_theme(),
            Theme::ProjectiousDeep
        );
        config.customization.mode = ThemeMode::Light;
        config.customization.variant = Some("high-contrast-light".to_string());
        assert_eq!(
            config.customization.resolved_theme(),
            Theme::ProjectiousHCLight
        );

        config.customization.theme = ThemeFamily::ContrastMono;
        config.customization.mode = ThemeMode::Dark;
        config.customization.variant = Some("max".to_string());
        assert_eq!(
            config.customization.resolved_theme(),
            Theme::ContrastMonoDarkMax
        );
    }

    #[test]
    fn period_terminal_families_default_to_optimized_and_accept_classic() {
        for (family, optimized, classic) in [
            (
                ThemeFamily::Borland,
                Theme::BorlandOptimized,
                Theme::BorlandClassic,
            ),
            (
                ThemeFamily::Norton,
                Theme::NortonOptimized,
                Theme::NortonClassic,
            ),
            (
                ThemeFamily::Phosphor,
                Theme::PhosphorOptimized,
                Theme::PhosphorClassic,
            ),
        ] {
            let mut config = test_config();
            config.customization.theme = family;
            config.customization.mode = ThemeMode::Dark;
            assert_eq!(config.customization.resolved_theme(), optimized);
            config.customization.variant = Some("classic".to_string());
            assert_eq!(config.customization.resolved_theme(), classic);
            config.validate().unwrap();

            config.customization.mode = ThemeMode::Light;
            assert!(config.validate().is_err());
        }
    }

    #[test]
    fn emphasis_parses_and_max_contrast_refuses_color_only_mode() {
        let toml = r#"
[aibox]
version = "0.9.0"
[container]
name = "test"
[customization]
theme = "contrast-mono"
mode = "dark"
variant = "max"
emphasis = "none"
"#;
        assert!(
            parse_toml(toml)
                .unwrap_err()
                .to_string()
                .contains("emphasis = \"full\"")
        );

        let high_without_typography = toml
            .replace("variant = \"max\"\n", "")
            .replace("emphasis = \"none\"", "emphasis = \"minimal\"");
        assert!(
            parse_toml(&high_without_typography)
                .unwrap_err()
                .to_string()
                .contains("requires customization.emphasis")
        );
    }

    #[test]
    fn emphasis_overrides_parse_and_reject_unknown_roles_or_attributes() {
        let toml = r#"
[aibox]
version = "0.9.0"
[container]
name = "test"
[customization]
theme = "github"
emphasis = "standard"
[customization.emphasis_overrides]
code_comment = "italic dim"
status_error = "bold underline"
"#;
        let config = parse_toml(toml).unwrap();
        assert_eq!(
            config.customization.emphasis_overrides["code_comment"],
            "italic dim"
        );

        let mut invalid_role = config.clone();
        invalid_role
            .customization
            .emphasis_overrides
            .insert("made_up".to_string(), "bold".to_string());
        assert!(
            invalid_role
                .validate()
                .unwrap_err()
                .to_string()
                .contains("unknown customization.emphasis_overrides role")
        );

        let mut invalid_attribute = config;
        invalid_attribute
            .customization
            .emphasis_overrides
            .insert("code_comment".to_string(), "blink".to_string());
        assert!(
            invalid_attribute
                .validate()
                .unwrap_err()
                .to_string()
                .contains("unknown decoration \"blink\"")
        );
    }

    #[test]
    fn solo_family_rejects_incompatible_mode_and_unknown_variant() {
        let mut config = test_config();
        config.customization.theme = ThemeFamily::Nord;
        config.customization.mode = ThemeMode::Light;
        let error = config.validate().unwrap_err().to_string();
        assert!(error.contains("available mode: dark"));

        config.customization.mode = ThemeMode::Dark;
        config.customization.variant = Some("anything".to_string());
        let error = config.validate().unwrap_err().to_string();
        assert!(error.contains("no named variants"));

        config.customization.theme = ThemeFamily::Dracula;
        config.customization.mode = ThemeMode::Auto;
        config.customization.variant = None;
        config.validate().unwrap();
        assert_eq!(config.customization.resolved_theme(), Theme::Dracula);
    }

    #[test]
    fn family_rejects_variant_from_the_other_mode_or_unknown_variant() {
        let mut config = test_config();
        config.customization.theme = ThemeFamily::Github;
        config.customization.mode = ThemeMode::Light;
        config.customization.variant = Some("dimmed".to_string());
        let error = config.validate().unwrap_err().to_string();
        assert!(error.contains("variant = \"dimmed\""));
        assert!(error.contains("mode = \"light\""));

        config.customization.mode = ThemeMode::Dark;
        config.customization.variant = Some("unknown".to_string());
        let error = config.validate().unwrap_err().to_string();
        assert!(error.contains("high-contrast-dark"));
        assert!(error.contains("high-contrast-light"));
    }

    #[test]
    fn legacy_concrete_theme_locks_resolved_output_against_mode_flip() {
        // theme = "ayu-dark", mode = auto, host = light → MUST resolve AyuDark (locked).
        let toml = r#"
[aibox]
version = "0.9.0"

[container]
name = "test"

[customization]
theme = "ayu-dark"
mode = "auto"
"#;
        let config = parse_toml(toml).unwrap();
        assert_eq!(
            config
                .customization
                .resolved_theme_for_host_mode(Some(ThemeMode::Light)),
            Theme::AyuDark,
            "legacy lock must prevent auto-flip to AyuLight"
        );
    }

    #[test]
    fn legacy_concrete_theme_populates_legacy_theme_field_after_deserialize() {
        let toml = r#"
[aibox]
version = "0.9.0"

[container]
name = "test"

[customization]
theme = "ayu-dark"
"#;
        let config = parse_toml(toml).unwrap();
        assert_eq!(config.customization.theme, ThemeFamily::Ayu);
        assert_eq!(config.customization.legacy_theme, Some(Theme::AyuDark));
    }

    #[test]
    fn new_family_form_does_not_populate_legacy_theme_field() {
        let toml = r#"
[aibox]
version = "0.9.0"

[container]
name = "test"

[customization]
theme = "ayu"
"#;
        let config = parse_toml(toml).unwrap();
        assert_eq!(config.customization.theme, ThemeFamily::Ayu);
        assert_eq!(config.customization.legacy_theme, None);
    }

    #[test]
    fn auto_with_none_host_falls_back_to_dark() {
        let mut config = test_config();
        config.customization.theme = ThemeFamily::Gruvbox;
        config.customization.mode = ThemeMode::Auto;
        // None host mode → dark fallback (new behaviour; old code preserved selected theme as-is)
        assert_eq!(
            config.customization.resolved_theme_for_host_mode(None),
            Theme::GruvboxDark
        );
    }

    #[test]
    fn resolve_theme_from_family_handles_all_new_families() {
        use Theme as T;
        use ThemeFamily as F;
        // OneDark
        assert_eq!(
            resolve_theme_from_family(&F::OneDark, ThemeMode::Dark, None),
            T::OneDarkPro
        );
        assert_eq!(
            resolve_theme_from_family(&F::OneDark, ThemeMode::Light, None),
            T::OneLight
        );
        // Vitesse
        assert_eq!(
            resolve_theme_from_family(&F::Vitesse, ThemeMode::Dark, None),
            T::VitesseDark
        );
        assert_eq!(
            resolve_theme_from_family(&F::Vitesse, ThemeMode::Light, None),
            T::VitesseLight
        );
        assert_eq!(
            resolve_theme_from_family(&F::Vitesse, ThemeMode::Dark, Some("black")),
            T::VitesseBlack
        );
        // Kanagawa
        assert_eq!(
            resolve_theme_from_family(&F::Kanagawa, ThemeMode::Dark, None),
            T::KanagawaWave
        );
        assert_eq!(
            resolve_theme_from_family(&F::Kanagawa, ThemeMode::Dark, Some("dragon")),
            T::KanagawaDragon
        );
        assert_eq!(
            resolve_theme_from_family(&F::Kanagawa, ThemeMode::Light, None),
            T::KanagawaLotus
        );
        // Min
        assert_eq!(
            resolve_theme_from_family(&F::Min, ThemeMode::Dark, None),
            T::MinDark
        );
        assert_eq!(
            resolve_theme_from_family(&F::Min, ThemeMode::Light, None),
            T::MinLight
        );
        // Slack
        assert_eq!(
            resolve_theme_from_family(&F::Slack, ThemeMode::Dark, None),
            T::SlackDark
        );
        assert_eq!(
            resolve_theme_from_family(&F::Slack, ThemeMode::Light, None),
            T::SlackOchin
        );
        // Everforest
        assert_eq!(
            resolve_theme_from_family(&F::Everforest, ThemeMode::Dark, None),
            T::EverforestDark
        );
        assert_eq!(
            resolve_theme_from_family(&F::Everforest, ThemeMode::Light, None),
            T::EverforestLight
        );
        // VsCode
        assert_eq!(
            resolve_theme_from_family(&F::VsCode, ThemeMode::Dark, None),
            T::VsCodeDarkPlus
        );
        assert_eq!(
            resolve_theme_from_family(&F::VsCode, ThemeMode::Light, None),
            T::VsCodeLightPlus
        );
        // Dracula (multi-variant)
        assert_eq!(
            resolve_theme_from_family(&F::Dracula, ThemeMode::Dark, None),
            T::Dracula
        );
        assert_eq!(
            resolve_theme_from_family(&F::Dracula, ThemeMode::Dark, Some("soft")),
            T::DraculaSoft
        );
        // Github new variants
        assert_eq!(
            resolve_theme_from_family(&F::Github, ThemeMode::Dark, Some("dimmed")),
            T::GithubDarkDimmed
        );
        assert_eq!(
            resolve_theme_from_family(&F::Github, ThemeMode::Dark, Some("high-contrast-dark")),
            T::GithubDarkHighContrast
        );
        assert_eq!(
            resolve_theme_from_family(&F::Github, ThemeMode::Light, Some("high-contrast-light")),
            T::GithubLightHighContrast
        );
        // Material new variant
        assert_eq!(
            resolve_theme_from_family(&F::Material, ThemeMode::Dark, Some("darker")),
            T::MaterialDarker
        );
        // Solo new families
        assert_eq!(
            resolve_theme_from_family(&F::Snazzy, ThemeMode::Dark, None),
            T::SnazzyLight
        );
        assert_eq!(
            resolve_theme_from_family(&F::Monokai, ThemeMode::Dark, None),
            T::Monokai
        );
        assert_eq!(
            resolve_theme_from_family(&F::Poimandres, ThemeMode::Dark, None),
            T::Poimandres
        );
        assert_eq!(
            resolve_theme_from_family(&F::Synthwave84, ThemeMode::Dark, None),
            T::Synthwave84
        );
        assert_eq!(
            resolve_theme_from_family(&F::Andromeeda, ThemeMode::Dark, None),
            T::Andromeeda
        );
        assert_eq!(
            resolve_theme_from_family(&F::AuroraX, ThemeMode::Dark, None),
            T::AuroraX
        );
        assert_eq!(
            resolve_theme_from_family(&F::Vesper, ThemeMode::Dark, None),
            T::Vesper
        );
        assert_eq!(
            resolve_theme_from_family(&F::Laserwave, ThemeMode::Dark, None),
            T::Laserwave
        );
        assert_eq!(
            resolve_theme_from_family(&F::Plastic, ThemeMode::Dark, None),
            T::Plastic
        );
        assert_eq!(
            resolve_theme_from_family(&F::Houston, ThemeMode::Dark, None),
            T::Houston
        );
        assert_eq!(
            resolve_theme_from_family(&F::Red, ThemeMode::Dark, None),
            T::Red
        );
    }
}
