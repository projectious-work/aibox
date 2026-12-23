//! The theme families and their variants.

use crate::config::theme::mode::ThemeMode;
use serde::Deserialize;
use serde::Serialize;

// ---------------------------------------------------------------------------
// [appearance] section — UNCHANGED
// ---------------------------------------------------------------------------

/// Color themes available across all tools (tmux, Vim, Yazi, lazygit).
#[derive(Debug, Clone, Default, Serialize, Deserialize, PartialEq, clap::ValueEnum)]
#[serde(rename_all = "kebab-case")]
#[clap(rename_all = "kebab-case")]
pub enum Theme {
    #[default]
    GruvboxDark,
    GruvboxLight,
    CatppuccinMocha,
    CatppuccinMacchiato,
    CatppuccinFrappe,
    CatppuccinLatte,
    Dracula,
    DraculaSoft,
    TokyoNight,
    TokyoNightStorm,
    TokyoNightDay,
    Nord,
    RosePine,
    RosePineMoon,
    RosePineDawn,
    Material,
    MaterialOcean,
    MaterialPalenight,
    MaterialLighter,
    MaterialDarker,
    SolarizedDark,
    SolarizedLight,
    GithubDark,
    GithubLight,
    GithubDarkDimmed,
    GithubDarkHighContrast,
    GithubLightHighContrast,
    AyuDark,
    AyuMirage,
    AyuLight,
    NightOwl,
    NightOwlLight,
    Moonlight,
    Projectious,
    // NEW families
    Andromeeda,
    AuroraX,
    EverforestDark,
    EverforestLight,
    Houston,
    KanagawaWave,
    KanagawaDragon,
    KanagawaLotus,
    Laserwave,
    MinDark,
    MinLight,
    Monokai,
    OneDarkPro,
    OneLight,
    Plastic,
    Poimandres,
    Red,
    SlackDark,
    SlackOchin,
    SnazzyLight,
    Synthwave84,
    Vesper,
    VitesseDark,
    VitesseLight,
    VitesseBlack,
    VsCodeDarkPlus,
    VsCodeLightPlus,
    ProjectiousNavy,
    ProjectiousDeep,
    ProjectiousLight,
    ProjectiousHCDark,
    ProjectiousHCLight,
    MonoDark,
    MonoLight,
    ContrastDark,
    ContrastDarkMax,
    ContrastLight,
    ContrastLightMax,
    ContrastMonoDark,
    ContrastMonoDarkMax,
    ContrastMonoLight,
    ContrastMonoLightMax,
    BorlandClassic,
    BorlandOptimized,
    NortonClassic,
    NortonOptimized,
    PhosphorClassic,
    PhosphorOptimized,
}

/// User-facing theme family selector. Pairs with `ThemeMode` (and optional
/// `variant`) to resolve to a concrete `Theme`. Families without a light/dark
/// partner reject an incompatible explicit mode during config validation.
#[derive(Debug, Clone, Default, Serialize, Deserialize, PartialEq, clap::ValueEnum)]
#[serde(rename_all = "kebab-case")]
#[clap(rename_all = "kebab-case")]
pub enum ThemeFamily {
    Andromeeda,
    AuroraX,
    Ayu,
    Borland,
    Catppuccin,
    Dracula,
    Everforest,
    Github,
    #[default]
    Gruvbox,
    Houston,
    Kanagawa,
    Laserwave,
    Material,
    Min,
    Monokai,
    Mono,
    Moonlight,
    NightOwl,
    Nord,
    Norton,
    OneDark,
    Plastic,
    Poimandres,
    Phosphor,
    Projectious,
    Contrast,
    ContrastMono,
    Red,
    RosePine,
    Slack,
    Snazzy,
    Solarized,
    Synthwave84,
    TokyoNight,
    Vesper,
    Vitesse,
    #[clap(alias = "vscode")]
    #[serde(alias = "vscode")]
    VsCode,
}

impl std::fmt::Display for ThemeFamily {
    fn fmt(&self, f: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        match self {
            ThemeFamily::Andromeeda => write!(f, "andromeeda"),
            ThemeFamily::AuroraX => write!(f, "aurora-x"),
            ThemeFamily::Ayu => write!(f, "ayu"),
            ThemeFamily::Borland => write!(f, "borland"),
            ThemeFamily::Catppuccin => write!(f, "catppuccin"),
            ThemeFamily::Dracula => write!(f, "dracula"),
            ThemeFamily::Everforest => write!(f, "everforest"),
            ThemeFamily::Github => write!(f, "github"),
            ThemeFamily::Gruvbox => write!(f, "gruvbox"),
            ThemeFamily::Houston => write!(f, "houston"),
            ThemeFamily::Kanagawa => write!(f, "kanagawa"),
            ThemeFamily::Laserwave => write!(f, "laserwave"),
            ThemeFamily::Material => write!(f, "material"),
            ThemeFamily::Min => write!(f, "min"),
            ThemeFamily::Monokai => write!(f, "monokai"),
            ThemeFamily::Mono => write!(f, "mono"),
            ThemeFamily::Moonlight => write!(f, "moonlight"),
            ThemeFamily::NightOwl => write!(f, "night-owl"),
            ThemeFamily::Nord => write!(f, "nord"),
            ThemeFamily::Norton => write!(f, "norton"),
            ThemeFamily::OneDark => write!(f, "one-dark"),
            ThemeFamily::Plastic => write!(f, "plastic"),
            ThemeFamily::Poimandres => write!(f, "poimandres"),
            ThemeFamily::Phosphor => write!(f, "phosphor"),
            ThemeFamily::Projectious => write!(f, "projectious"),
            ThemeFamily::Contrast => write!(f, "contrast"),
            ThemeFamily::ContrastMono => write!(f, "contrast-mono"),
            ThemeFamily::Red => write!(f, "red"),
            ThemeFamily::RosePine => write!(f, "rose-pine"),
            ThemeFamily::Slack => write!(f, "slack"),
            ThemeFamily::Snazzy => write!(f, "snazzy"),
            ThemeFamily::Solarized => write!(f, "solarized"),
            ThemeFamily::Synthwave84 => write!(f, "synthwave-84"),
            ThemeFamily::TokyoNight => write!(f, "tokyo-night"),
            ThemeFamily::Vesper => write!(f, "vesper"),
            ThemeFamily::Vitesse => write!(f, "vitesse"),
            ThemeFamily::VsCode => write!(f, "vscode"),
        }
    }
}

/// Family that owns a concrete Theme, for legacy migration and resolution.
pub fn family_of(theme: &Theme) -> ThemeFamily {
    match theme {
        Theme::AyuDark | Theme::AyuMirage | Theme::AyuLight => ThemeFamily::Ayu,
        Theme::CatppuccinMocha
        | Theme::CatppuccinMacchiato
        | Theme::CatppuccinFrappe
        | Theme::CatppuccinLatte => ThemeFamily::Catppuccin,
        Theme::Dracula | Theme::DraculaSoft => ThemeFamily::Dracula,
        Theme::GithubDark
        | Theme::GithubLight
        | Theme::GithubDarkDimmed
        | Theme::GithubDarkHighContrast
        | Theme::GithubLightHighContrast => ThemeFamily::Github,
        Theme::GruvboxDark | Theme::GruvboxLight => ThemeFamily::Gruvbox,
        Theme::Material
        | Theme::MaterialOcean
        | Theme::MaterialPalenight
        | Theme::MaterialLighter
        | Theme::MaterialDarker => ThemeFamily::Material,
        Theme::Moonlight => ThemeFamily::Moonlight,
        Theme::NightOwl | Theme::NightOwlLight => ThemeFamily::NightOwl,
        Theme::Nord => ThemeFamily::Nord,
        Theme::Projectious
        | Theme::ProjectiousNavy
        | Theme::ProjectiousDeep
        | Theme::ProjectiousLight
        | Theme::ProjectiousHCDark
        | Theme::ProjectiousHCLight => ThemeFamily::Projectious,
        Theme::MonoDark | Theme::MonoLight => ThemeFamily::Mono,
        Theme::ContrastDark
        | Theme::ContrastDarkMax
        | Theme::ContrastLight
        | Theme::ContrastLightMax => ThemeFamily::Contrast,
        Theme::ContrastMonoDark
        | Theme::ContrastMonoDarkMax
        | Theme::ContrastMonoLight
        | Theme::ContrastMonoLightMax => ThemeFamily::ContrastMono,
        Theme::BorlandClassic | Theme::BorlandOptimized => ThemeFamily::Borland,
        Theme::NortonClassic | Theme::NortonOptimized => ThemeFamily::Norton,
        Theme::PhosphorClassic | Theme::PhosphorOptimized => ThemeFamily::Phosphor,
        Theme::RosePine | Theme::RosePineMoon | Theme::RosePineDawn => ThemeFamily::RosePine,
        Theme::SolarizedDark | Theme::SolarizedLight => ThemeFamily::Solarized,
        Theme::TokyoNight | Theme::TokyoNightStorm | Theme::TokyoNightDay => {
            ThemeFamily::TokyoNight
        }
        // New families
        Theme::Andromeeda => ThemeFamily::Andromeeda,
        Theme::AuroraX => ThemeFamily::AuroraX,
        Theme::EverforestDark | Theme::EverforestLight => ThemeFamily::Everforest,
        Theme::Houston => ThemeFamily::Houston,
        Theme::KanagawaWave | Theme::KanagawaDragon | Theme::KanagawaLotus => ThemeFamily::Kanagawa,
        Theme::Laserwave => ThemeFamily::Laserwave,
        Theme::MinDark | Theme::MinLight => ThemeFamily::Min,
        Theme::Monokai => ThemeFamily::Monokai,
        Theme::OneDarkPro | Theme::OneLight => ThemeFamily::OneDark,
        Theme::Plastic => ThemeFamily::Plastic,
        Theme::Poimandres => ThemeFamily::Poimandres,
        Theme::Red => ThemeFamily::Red,
        Theme::SlackDark | Theme::SlackOchin => ThemeFamily::Slack,
        Theme::SnazzyLight => ThemeFamily::Snazzy,
        Theme::Synthwave84 => ThemeFamily::Synthwave84,
        Theme::Vesper => ThemeFamily::Vesper,
        Theme::VitesseDark | Theme::VitesseLight | Theme::VitesseBlack => ThemeFamily::Vitesse,
        Theme::VsCodeDarkPlus | Theme::VsCodeLightPlus => ThemeFamily::VsCode,
    }
}

/// The alternate variant name of a concrete Theme, if any.
/// Returns `Some("mirage")` for AyuMirage, `Some("frappe")` for CatppuccinFrappe, etc.
/// Returns `None` for canonical dark/light/solo variants.
pub fn variant_name_of(theme: &Theme) -> Option<&'static str> {
    match theme {
        Theme::AyuMirage => Some("mirage"),
        Theme::CatppuccinMacchiato => Some("macchiato"),
        Theme::CatppuccinFrappe => Some("frappe"),
        Theme::DraculaSoft => Some("soft"),
        Theme::GithubDarkDimmed => Some("dimmed"),
        Theme::GithubDarkHighContrast => Some("high-contrast-dark"),
        Theme::GithubLightHighContrast => Some("high-contrast-light"),
        Theme::KanagawaDragon => Some("dragon"),
        Theme::MaterialOcean => Some("ocean"),
        Theme::MaterialPalenight => Some("palenight"),
        Theme::MaterialDarker => Some("darker"),
        Theme::RosePineMoon => Some("moon"),
        Theme::SlackOchin => Some("ochin"),
        Theme::TokyoNightStorm => Some("storm"),
        Theme::VitesseBlack => Some("black"),
        Theme::ProjectiousDeep => Some("deep"),
        Theme::ProjectiousHCDark => Some("high-contrast-dark"),
        Theme::ProjectiousHCLight => Some("high-contrast-light"),
        Theme::ContrastDarkMax
        | Theme::ContrastLightMax
        | Theme::ContrastMonoDarkMax
        | Theme::ContrastMonoLightMax => Some("max"),
        Theme::BorlandClassic | Theme::NortonClassic | Theme::PhosphorClassic => Some("classic"),
        Theme::BorlandOptimized | Theme::NortonOptimized | Theme::PhosphorOptimized => {
            Some("optimized")
        }
        _ => None,
    }
}

/// Resolve (family, effective_mode, optional variant) → concrete Theme.
///
/// `mode` must already be resolved (not Auto); callers are responsible for
/// collapsing Auto → Light | Dark before calling this.
pub(crate) fn resolve_theme_from_family(
    family: &ThemeFamily,
    mode: ThemeMode,
    variant: Option<&str>,
) -> Theme {
    // Mode and variant compatibility is checked by `AiboxConfig::validate`.
    // These direct returns keep resolution total for programmatic callers.
    match family {
        ThemeFamily::Andromeeda => return Theme::Andromeeda,
        ThemeFamily::AuroraX => return Theme::AuroraX,
        ThemeFamily::Houston => return Theme::Houston,
        ThemeFamily::Laserwave => return Theme::Laserwave,
        ThemeFamily::Monokai => return Theme::Monokai,
        ThemeFamily::Moonlight => return Theme::Moonlight,
        ThemeFamily::Nord => return Theme::Nord,
        ThemeFamily::Plastic => return Theme::Plastic,
        ThemeFamily::Poimandres => return Theme::Poimandres,
        ThemeFamily::Red => return Theme::Red,
        ThemeFamily::Snazzy => return Theme::SnazzyLight,
        ThemeFamily::Synthwave84 => return Theme::Synthwave84,
        ThemeFamily::Vesper => return Theme::Vesper,
        _ => {}
    }

    match mode {
        ThemeMode::Light => match family {
            ThemeFamily::Ayu => Theme::AyuLight,
            ThemeFamily::Borland => match variant {
                Some("classic") => Theme::BorlandClassic,
                _ => Theme::BorlandOptimized,
            },
            ThemeFamily::Catppuccin => Theme::CatppuccinLatte,
            ThemeFamily::Dracula => Theme::Dracula, // no light variant — return dark canonical
            ThemeFamily::Everforest => Theme::EverforestLight,
            ThemeFamily::Github => match variant {
                Some("high-contrast-light") => Theme::GithubLightHighContrast,
                _ => Theme::GithubLight,
            },
            ThemeFamily::Gruvbox => Theme::GruvboxLight,
            ThemeFamily::Kanagawa => Theme::KanagawaLotus,
            ThemeFamily::Material => Theme::MaterialLighter,
            ThemeFamily::Min => Theme::MinLight,
            ThemeFamily::Mono => Theme::MonoLight,
            ThemeFamily::Contrast => match variant {
                Some("max") => Theme::ContrastLightMax,
                _ => Theme::ContrastLight,
            },
            ThemeFamily::ContrastMono => match variant {
                Some("max") => Theme::ContrastMonoLightMax,
                _ => Theme::ContrastMonoLight,
            },
            ThemeFamily::Projectious => match variant {
                Some("high-contrast-light") => Theme::ProjectiousHCLight,
                _ => Theme::ProjectiousLight,
            },
            ThemeFamily::NightOwl => Theme::NightOwlLight,
            ThemeFamily::Norton => match variant {
                Some("classic") => Theme::NortonClassic,
                _ => Theme::NortonOptimized,
            },
            ThemeFamily::OneDark => Theme::OneLight,
            ThemeFamily::Phosphor => match variant {
                Some("classic") => Theme::PhosphorClassic,
                _ => Theme::PhosphorOptimized,
            },
            ThemeFamily::RosePine => Theme::RosePineDawn,
            ThemeFamily::Slack => Theme::SlackOchin,
            ThemeFamily::Solarized => Theme::SolarizedLight,
            ThemeFamily::TokyoNight => Theme::TokyoNightDay,
            ThemeFamily::Vitesse => Theme::VitesseLight,
            ThemeFamily::VsCode => Theme::VsCodeLightPlus,
            // Solo families already returned above.
            ThemeFamily::Andromeeda
            | ThemeFamily::AuroraX
            | ThemeFamily::Houston
            | ThemeFamily::Laserwave
            | ThemeFamily::Monokai
            | ThemeFamily::Moonlight
            | ThemeFamily::Nord
            | ThemeFamily::Plastic
            | ThemeFamily::Poimandres
            | ThemeFamily::Red
            | ThemeFamily::Snazzy
            | ThemeFamily::Synthwave84
            | ThemeFamily::Vesper => {
                unreachable!("solo families handled above")
            }
        },
        ThemeMode::Dark | ThemeMode::Auto => match family {
            ThemeFamily::Ayu => match variant {
                Some("mirage") => Theme::AyuMirage,
                _ => Theme::AyuDark,
            },
            ThemeFamily::Borland => match variant {
                Some("classic") => Theme::BorlandClassic,
                _ => Theme::BorlandOptimized,
            },
            ThemeFamily::Catppuccin => match variant {
                Some("macchiato") => Theme::CatppuccinMacchiato,
                Some("frappe") => Theme::CatppuccinFrappe,
                _ => Theme::CatppuccinMocha,
            },
            ThemeFamily::Dracula => match variant {
                Some("soft") => Theme::DraculaSoft,
                _ => Theme::Dracula,
            },
            ThemeFamily::Everforest => Theme::EverforestDark,
            ThemeFamily::Github => match variant {
                Some("dimmed") => Theme::GithubDarkDimmed,
                Some("high-contrast-dark") => Theme::GithubDarkHighContrast,
                _ => Theme::GithubDark,
            },
            ThemeFamily::Gruvbox => Theme::GruvboxDark,
            ThemeFamily::Kanagawa => match variant {
                Some("dragon") => Theme::KanagawaDragon,
                _ => Theme::KanagawaWave,
            },
            ThemeFamily::Material => match variant {
                Some("ocean") => Theme::MaterialOcean,
                Some("palenight") => Theme::MaterialPalenight,
                Some("darker") => Theme::MaterialDarker,
                _ => Theme::Material,
            },
            ThemeFamily::Min => Theme::MinDark,
            ThemeFamily::Mono => Theme::MonoDark,
            ThemeFamily::Contrast => match variant {
                Some("max") => Theme::ContrastDarkMax,
                _ => Theme::ContrastDark,
            },
            ThemeFamily::ContrastMono => match variant {
                Some("max") => Theme::ContrastMonoDarkMax,
                _ => Theme::ContrastMonoDark,
            },
            ThemeFamily::Projectious => match variant {
                Some("deep") => Theme::ProjectiousDeep,
                Some("high-contrast-dark") => Theme::ProjectiousHCDark,
                _ => Theme::ProjectiousNavy,
            },
            ThemeFamily::NightOwl => Theme::NightOwl,
            ThemeFamily::Norton => match variant {
                Some("classic") => Theme::NortonClassic,
                _ => Theme::NortonOptimized,
            },
            ThemeFamily::OneDark => Theme::OneDarkPro,
            ThemeFamily::Phosphor => match variant {
                Some("classic") => Theme::PhosphorClassic,
                _ => Theme::PhosphorOptimized,
            },
            ThemeFamily::RosePine => match variant {
                Some("moon") => Theme::RosePineMoon,
                _ => Theme::RosePine,
            },
            ThemeFamily::Slack => Theme::SlackDark,
            ThemeFamily::Solarized => Theme::SolarizedDark,
            ThemeFamily::TokyoNight => match variant {
                Some("storm") => Theme::TokyoNightStorm,
                _ => Theme::TokyoNight,
            },
            ThemeFamily::Vitesse => match variant {
                Some("black") => Theme::VitesseBlack,
                _ => Theme::VitesseDark,
            },
            ThemeFamily::VsCode => Theme::VsCodeDarkPlus,
            // Solo families already returned above.
            ThemeFamily::Andromeeda
            | ThemeFamily::AuroraX
            | ThemeFamily::Houston
            | ThemeFamily::Laserwave
            | ThemeFamily::Monokai
            | ThemeFamily::Moonlight
            | ThemeFamily::Nord
            | ThemeFamily::Plastic
            | ThemeFamily::Poimandres
            | ThemeFamily::Red
            | ThemeFamily::Snazzy
            | ThemeFamily::Synthwave84
            | ThemeFamily::Vesper => {
                unreachable!("solo families handled above")
            }
        },
    }
}

impl std::fmt::Display for Theme {
    fn fmt(&self, f: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        match self {
            Theme::GruvboxDark => write!(f, "gruvbox-dark"),
            Theme::GruvboxLight => write!(f, "gruvbox-light"),
            Theme::CatppuccinMocha => write!(f, "catppuccin-mocha"),
            Theme::CatppuccinMacchiato => write!(f, "catppuccin-macchiato"),
            Theme::CatppuccinFrappe => write!(f, "catppuccin-frappe"),
            Theme::CatppuccinLatte => write!(f, "catppuccin-latte"),
            Theme::Dracula => write!(f, "dracula"),
            Theme::DraculaSoft => write!(f, "dracula-soft"),
            Theme::TokyoNight => write!(f, "tokyo-night"),
            Theme::TokyoNightStorm => write!(f, "tokyo-night-storm"),
            Theme::TokyoNightDay => write!(f, "tokyo-night-day"),
            Theme::Nord => write!(f, "nord"),
            Theme::RosePine => write!(f, "rose-pine"),
            Theme::RosePineMoon => write!(f, "rose-pine-moon"),
            Theme::RosePineDawn => write!(f, "rose-pine-dawn"),
            Theme::Material => write!(f, "material"),
            Theme::MaterialOcean => write!(f, "material-ocean"),
            Theme::MaterialPalenight => write!(f, "material-palenight"),
            Theme::MaterialLighter => write!(f, "material-lighter"),
            Theme::MaterialDarker => write!(f, "material-darker"),
            Theme::SolarizedDark => write!(f, "solarized-dark"),
            Theme::SolarizedLight => write!(f, "solarized-light"),
            Theme::GithubDark => write!(f, "github-dark"),
            Theme::GithubLight => write!(f, "github-light"),
            Theme::GithubDarkDimmed => write!(f, "github-dark-dimmed"),
            Theme::GithubDarkHighContrast => write!(f, "github-dark-high-contrast"),
            Theme::GithubLightHighContrast => write!(f, "github-light-high-contrast"),
            Theme::AyuDark => write!(f, "ayu-dark"),
            Theme::AyuMirage => write!(f, "ayu-mirage"),
            Theme::AyuLight => write!(f, "ayu-light"),
            Theme::NightOwl => write!(f, "night-owl"),
            Theme::NightOwlLight => write!(f, "night-owl-light"),
            Theme::Moonlight => write!(f, "moonlight"),
            Theme::Projectious => write!(f, "projectious"),
            // New themes
            Theme::Andromeeda => write!(f, "andromeeda"),
            Theme::AuroraX => write!(f, "aurora-x"),
            Theme::EverforestDark => write!(f, "everforest-dark"),
            Theme::EverforestLight => write!(f, "everforest-light"),
            Theme::Houston => write!(f, "houston"),
            Theme::KanagawaWave => write!(f, "kanagawa-wave"),
            Theme::KanagawaDragon => write!(f, "kanagawa-dragon"),
            Theme::KanagawaLotus => write!(f, "kanagawa-lotus"),
            Theme::Laserwave => write!(f, "laserwave"),
            Theme::MinDark => write!(f, "min-dark"),
            Theme::MinLight => write!(f, "min-light"),
            Theme::Monokai => write!(f, "monokai"),
            Theme::OneDarkPro => write!(f, "one-dark-pro"),
            Theme::OneLight => write!(f, "one-light"),
            Theme::Plastic => write!(f, "plastic"),
            Theme::Poimandres => write!(f, "poimandres"),
            Theme::Red => write!(f, "red"),
            Theme::SlackDark => write!(f, "slack-dark"),
            Theme::SlackOchin => write!(f, "slack-ochin"),
            Theme::SnazzyLight => write!(f, "snazzy-light"),
            Theme::Synthwave84 => write!(f, "synthwave-84"),
            Theme::Vesper => write!(f, "vesper"),
            Theme::VitesseDark => write!(f, "vitesse-dark"),
            Theme::VitesseLight => write!(f, "vitesse-light"),
            Theme::VitesseBlack => write!(f, "vitesse-black"),
            Theme::VsCodeDarkPlus => write!(f, "vscode-dark-plus"),
            Theme::VsCodeLightPlus => write!(f, "vscode-light-plus"),
            Theme::ProjectiousNavy => write!(f, "projectious-navy"),
            Theme::ProjectiousDeep => write!(f, "projectious-deep"),
            Theme::ProjectiousLight => write!(f, "projectious-light"),
            Theme::ProjectiousHCDark => write!(f, "projectious-hc-dark"),
            Theme::ProjectiousHCLight => write!(f, "projectious-hc-light"),
            Theme::MonoDark => write!(f, "mono-dark"),
            Theme::MonoLight => write!(f, "mono-light"),
            Theme::ContrastDark => write!(f, "contrast-dark"),
            Theme::ContrastDarkMax => write!(f, "contrast-dark-max"),
            Theme::ContrastLight => write!(f, "contrast-light"),
            Theme::ContrastLightMax => write!(f, "contrast-light-max"),
            Theme::ContrastMonoDark => write!(f, "contrast-mono-dark"),
            Theme::ContrastMonoDarkMax => write!(f, "contrast-mono-dark-max"),
            Theme::ContrastMonoLight => write!(f, "contrast-mono-light"),
            Theme::ContrastMonoLightMax => write!(f, "contrast-mono-light-max"),
            Theme::BorlandClassic => write!(f, "borland-classic"),
            Theme::BorlandOptimized => write!(f, "borland-optimized"),
            Theme::NortonClassic => write!(f, "norton-classic"),
            Theme::NortonOptimized => write!(f, "norton-optimized"),
            Theme::PhosphorClassic => write!(f, "phosphor-classic"),
            Theme::PhosphorOptimized => write!(f, "phosphor-optimized"),
        }
    }
}

pub(in crate::config) fn theme_selection_capabilities(
    family: &ThemeFamily,
) -> (
    &'static [ThemeMode],
    &'static [&'static str],
    &'static [&'static str],
) {
    use ThemeFamily::*;
    use ThemeMode::{Dark, Light};

    const DARK: &[ThemeMode] = &[Dark];
    const LIGHT: &[ThemeMode] = &[Light];
    const BOTH: &[ThemeMode] = &[Dark, Light];
    const NONE: &[&str] = &[];

    match family {
        Andromeeda | AuroraX | Houston | Laserwave | Monokai | Moonlight | Nord | Plastic
        | Poimandres | Red | Synthwave84 | Vesper => (DARK, NONE, NONE),
        Snazzy => (LIGHT, NONE, NONE),
        Ayu => (BOTH, &["mirage"], NONE),
        Catppuccin => (BOTH, &["macchiato", "frappe"], NONE),
        Dracula => (DARK, &["soft"], NONE),
        Everforest | Gruvbox | Min | Mono | NightOwl | OneDark | Solarized | VsCode => {
            (BOTH, NONE, NONE)
        }
        Github => (
            BOTH,
            &["dimmed", "high-contrast-dark"],
            &["high-contrast-light"],
        ),
        Kanagawa => (BOTH, &["dragon"], NONE),
        Material => (BOTH, &["ocean", "palenight", "darker"], NONE),
        Projectious => (
            BOTH,
            &["deep", "high-contrast-dark"],
            &["high-contrast-light"],
        ),
        Contrast | ContrastMono => (BOTH, &["high", "max"], &["high", "max"]),
        Borland | Norton | Phosphor => (DARK, &["classic", "optimized"], NONE),
        RosePine => (BOTH, &["moon"], NONE),
        Slack => (BOTH, NONE, &["ochin"]),
        TokyoNight => (BOTH, &["storm"], NONE),
        Vitesse => (BOTH, &["black"], NONE),
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn family_of_round_trips_for_new_themes() {
        use Theme as T;
        use ThemeFamily as F;
        assert_eq!(family_of(&T::OneDarkPro), F::OneDark);
        assert_eq!(family_of(&T::OneLight), F::OneDark);
        assert_eq!(family_of(&T::VitesseDark), F::Vitesse);
        assert_eq!(family_of(&T::VitesseLight), F::Vitesse);
        assert_eq!(family_of(&T::VitesseBlack), F::Vitesse);
        assert_eq!(family_of(&T::KanagawaWave), F::Kanagawa);
        assert_eq!(family_of(&T::KanagawaDragon), F::Kanagawa);
        assert_eq!(family_of(&T::KanagawaLotus), F::Kanagawa);
        assert_eq!(family_of(&T::MinDark), F::Min);
        assert_eq!(family_of(&T::MinLight), F::Min);
        assert_eq!(family_of(&T::SlackDark), F::Slack);
        assert_eq!(family_of(&T::SlackOchin), F::Slack);
        assert_eq!(family_of(&T::EverforestDark), F::Everforest);
        assert_eq!(family_of(&T::EverforestLight), F::Everforest);
        assert_eq!(family_of(&T::VsCodeDarkPlus), F::VsCode);
        assert_eq!(family_of(&T::VsCodeLightPlus), F::VsCode);
        assert_eq!(family_of(&T::DraculaSoft), F::Dracula);
        assert_eq!(family_of(&T::GithubDarkDimmed), F::Github);
        assert_eq!(family_of(&T::GithubDarkHighContrast), F::Github);
        assert_eq!(family_of(&T::GithubLightHighContrast), F::Github);
        assert_eq!(family_of(&T::MaterialDarker), F::Material);
        assert_eq!(family_of(&T::SnazzyLight), F::Snazzy);
        assert_eq!(family_of(&T::Monokai), F::Monokai);
        assert_eq!(family_of(&T::Poimandres), F::Poimandres);
        assert_eq!(family_of(&T::Synthwave84), F::Synthwave84);
        assert_eq!(family_of(&T::Andromeeda), F::Andromeeda);
        assert_eq!(family_of(&T::AuroraX), F::AuroraX);
        assert_eq!(family_of(&T::Vesper), F::Vesper);
        assert_eq!(family_of(&T::Laserwave), F::Laserwave);
        assert_eq!(family_of(&T::Plastic), F::Plastic);
        assert_eq!(family_of(&T::Houston), F::Houston);
        assert_eq!(family_of(&T::Red), F::Red);
    }
}
