//! Light, dark and emphasis choices.

use serde::Deserialize;
use serde::Serialize;

/// Global light/dark preference applied on top of the selected theme.
#[derive(Debug, Clone, Default, Serialize, Deserialize, PartialEq, clap::ValueEnum)]
#[serde(rename_all = "kebab-case")]
#[clap(rename_all = "kebab-case")]
pub enum ThemeMode {
    /// Follow the host OS appearance when detectable; otherwise preserve the
    /// selected concrete theme.
    #[default]
    Auto,
    /// Prefer a light concrete palette when the selected theme family provides
    /// a light variant.
    Light,
    /// Prefer a dark concrete palette. Keeps dark themes unchanged and maps
    /// known light variants to their dark counterpart.
    Dark,
}

/// Font-decoration policy used as a second semantic channel alongside color.
#[derive(Debug, Clone, Copy, Default, Serialize, Deserialize, PartialEq, clap::ValueEnum)]
#[serde(rename_all = "kebab-case")]
#[clap(rename_all = "kebab-case")]
pub enum ThemeEmphasis {
    /// Detect terminal capabilities; defaults to standard when detection is inconclusive.
    #[default]
    Auto,
    /// Bold, italic, dim, underline, and strikethrough where supported.
    Full,
    /// Bold, italic, and dim.
    Standard,
    /// Bold and dim; suitable for fonts without a true italic face.
    Minimal,
    /// Color only.
    None,
}

impl std::fmt::Display for ThemeEmphasis {
    fn fmt(&self, f: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        write!(
            f,
            "{}",
            match self {
                Self::Auto => "auto",
                Self::Full => "full",
                Self::Standard => "standard",
                Self::Minimal => "minimal",
                Self::None => "none",
            }
        )
    }
}

impl std::fmt::Display for ThemeMode {
    fn fmt(&self, f: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        match self {
            ThemeMode::Auto => write!(f, "auto"),
            ThemeMode::Light => write!(f, "light"),
            ThemeMode::Dark => write!(f, "dark"),
        }
    }
}

pub(in crate::config) fn default_theme_mode() -> ThemeMode {
    ThemeMode::default()
}
