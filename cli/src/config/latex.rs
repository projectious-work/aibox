//! The [latex] section.

use serde::Deserialize;
use serde::Serialize;

// ---------------------------------------------------------------------------
// [latex] section
// ---------------------------------------------------------------------------

#[derive(Debug, Clone, Copy, Default, Serialize, Deserialize, PartialEq, Eq)]
#[serde(rename_all = "kebab-case")]
pub enum LatexEngine {
    #[default]
    Lualatex,
    Pdflatex,
    Xelatex,
    Tectonic,
}

impl std::fmt::Display for LatexEngine {
    fn fmt(&self, f: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        f.write_str(match self {
            Self::Lualatex => "lualatex",
            Self::Pdflatex => "pdflatex",
            Self::Xelatex => "xelatex",
            Self::Tectonic => "tectonic",
        })
    }
}

#[derive(Debug, Clone, Serialize, Deserialize, PartialEq, Eq)]
pub struct LatexDocument {
    pub name: String,
    pub source: String,
    #[serde(default = "default_latex_output_dir")]
    pub output_dir: String,
}

fn default_latex_output_dir() -> String {
    ".latex-cache/output".to_string()
}

#[derive(Debug, Clone, Serialize, Deserialize, PartialEq, Eq)]
pub struct LatexPreviewSection {
    #[serde(default)]
    pub enabled: bool,
    #[serde(default = "default_latex_preview_engine")]
    pub engine: String,
    #[serde(default = "default_latex_preview_bind")]
    pub bind: String,
    #[serde(default = "default_latex_preview_port")]
    pub port: u16,
    #[serde(default)]
    pub document: Option<String>,
    #[serde(default)]
    pub allow_public: bool,
}

fn default_latex_preview_engine() -> String {
    "embedpdf".to_string()
}

fn default_latex_preview_bind() -> String {
    "127.0.0.1".to_string()
}

fn default_latex_preview_port() -> u16 {
    8765
}

impl Default for LatexPreviewSection {
    fn default() -> Self {
        Self {
            enabled: false,
            engine: default_latex_preview_engine(),
            bind: default_latex_preview_bind(),
            port: default_latex_preview_port(),
            document: None,
            allow_public: false,
        }
    }
}

#[derive(Debug, Clone, Serialize, Deserialize, PartialEq, Eq)]
pub struct LatexSection {
    #[serde(default)]
    pub engine: LatexEngine,
    #[serde(default = "default_latex_cache_dir")]
    pub cache_dir: String,
    #[serde(default)]
    pub options: Vec<String>,
    #[serde(default)]
    pub documents: Vec<LatexDocument>,
    #[serde(default)]
    pub preview: LatexPreviewSection,
}

fn default_latex_cache_dir() -> String {
    ".latex-cache".to_string()
}

impl Default for LatexSection {
    fn default() -> Self {
        Self {
            engine: LatexEngine::default(),
            cache_dir: default_latex_cache_dir(),
            options: Vec::new(),
            documents: Vec::new(),
            preview: LatexPreviewSection::default(),
        }
    }
}
