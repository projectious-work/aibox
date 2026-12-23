//! The [audio] section.

use serde::Deserialize;
use serde::Serialize;

// ---------------------------------------------------------------------------
// [audio] section
// ---------------------------------------------------------------------------

#[derive(Debug, Clone, Copy, Default, Serialize, Deserialize, PartialEq, Eq)]
#[serde(rename_all = "kebab-case")]
pub enum AudioBackend {
    #[default]
    Pulseaudio,
}

impl std::fmt::Display for AudioBackend {
    fn fmt(&self, f: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        match self {
            AudioBackend::Pulseaudio => write!(f, "pulseaudio"),
        }
    }
}

/// [audio] section.
#[derive(Debug, Clone, Serialize, Deserialize, PartialEq, Eq)]
pub struct AudioSection {
    #[serde(default)]
    pub enabled: bool,
    #[serde(default)]
    pub backend: AudioBackend,
    #[serde(default = "default_audio_install")]
    pub install: bool,
    #[serde(default = "default_pulse_server")]
    pub pulse_server: String,
}

fn default_audio_install() -> bool {
    true
}

fn default_pulse_server() -> String {
    "tcp:host.docker.internal:4714".to_string()
}

impl Default for AudioSection {
    fn default() -> Self {
        Self {
            enabled: false,
            backend: AudioBackend::Pulseaudio,
            install: true,
            pulse_server: default_pulse_server(),
        }
    }
}

pub(super) fn audio_section_is_explicit(audio: &AudioSection) -> bool {
    audio != &AudioSection::default()
}
