//! What the container itself is given.

use crate::config::audio::AudioSection;
use crate::config::image::ImageSection;
use serde::Deserialize;
use serde::Serialize;
use std::collections::HashMap;

// ---------------------------------------------------------------------------
// ExtraVolume — user-defined bind mount
// ---------------------------------------------------------------------------

/// A user-defined bind mount entry, from `[[container.extra_volumes]]` in
/// `aibox.toml` or `.aibox-local.toml`.
///
/// In TOML:
/// ```toml
/// [[container.extra_volumes]]
/// source = "~/.config/gh"
/// target = "/home/aibox/.config/gh"
///
/// [[container.extra_volumes]]
/// source = "~/.aws"
/// target = "/home/aibox/.aws"
/// read_only = true
/// ```
#[derive(Debug, Clone, Serialize, Deserialize, PartialEq)]
pub struct ExtraVolume {
    /// Host-side path. Supports `~` expansion by Docker Compose. No `..` allowed.
    pub source: String,
    /// Container-side absolute path. Must start with `/`. No `..` allowed.
    pub target: String,
    /// Mount read-only. Defaults to false.
    #[serde(default)]
    pub read_only: bool,
}

// ---------------------------------------------------------------------------
// [container] section — UNCHANGED
// ---------------------------------------------------------------------------

/// [container] section.
#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct ContainerSection {
    pub name: String,
    #[serde(default = "default_hostname")]
    pub hostname: String,
    /// Container user (default: "aibox"). Determines mount paths inside container.
    #[serde(default = "default_user")]
    pub user: String,
    #[serde(default)]
    pub post_create_command: Option<String>,
    /// Network keepalive — prevents OrbStack/VM NAT from dropping idle connections.
    #[serde(default)]
    pub keepalive: bool,
    /// Lifecycle commands. New configs use `[container.lifecycle]`; legacy
    /// root-level `post_create_command` and `keepalive` are migrated in.
    #[serde(default)]
    pub lifecycle: ContainerLifecycleSection,
    /// Extra environment variables injected into the container.
    /// Committed entries go in `aibox.toml`; secrets go in `.aibox-local.toml`.
    ///
    /// ```toml
    /// [container.environment]
    /// AWS_DEFAULT_REGION = "eu-west-1"
    /// ```
    #[serde(default)]
    pub environment: HashMap<String, String>,
    /// Additional bind mounts beyond the aibox defaults.
    /// Committed entries (shared caches) go in `aibox.toml`; personal credential
    /// directories go in `.aibox-local.toml` (gitignored).
    ///
    /// ```toml
    /// [[container.extra_volumes]]
    /// source = "~/.config/gh"
    /// target = "/home/aibox/.config/gh"
    /// ```
    #[serde(default)]
    pub extra_volumes: Vec<ExtraVolume>,
    /// Runtime resource warning thresholds used by `aibox doctor`.
    #[serde(default)]
    pub resource_thresholds: ResourceThresholdsSection,
    /// Published image selector. New configs use `[container.image]`; legacy
    /// `[image]` and `[aibox].version/base` are migrated into this section.
    #[serde(default)]
    pub image: ImageSection,
    /// Generated/input file paths used by the devcontainer generator.
    #[serde(default)]
    pub paths: ContainerPathsSection,
    /// Legacy audio bridge settings. New configs use top-level `[audio]`.
    #[serde(default)]
    pub audio: AudioSection,
}

fn default_user() -> String {
    "aibox".to_string()
}

fn default_hostname() -> String {
    "aibox".to_string()
}

#[derive(Debug, Clone, Serialize, Deserialize, Default, PartialEq, Eq)]
pub struct ContainerLifecycleSection {
    #[serde(default)]
    pub post_create_command: Option<String>,
    #[serde(default)]
    pub keepalive: bool,
}

#[derive(Debug, Clone, Serialize, Deserialize, PartialEq, Eq)]
pub struct ContainerPathsSection {
    #[serde(default = "default_devcontainer_json_path")]
    pub devcontainer_json: String,
    #[serde(default = "default_docker_compose_path")]
    pub docker_compose: String,
    #[serde(default = "default_docker_compose_override_path")]
    pub docker_compose_override: String,
    #[serde(default = "default_dockerfile_path")]
    pub dockerfile: String,
    #[serde(default = "default_dockerfile_local_path")]
    pub dockerfile_local: String,
    #[serde(default = "default_local_env_path")]
    pub local_env: String,
}

impl Default for ContainerPathsSection {
    fn default() -> Self {
        Self {
            devcontainer_json: default_devcontainer_json_path(),
            docker_compose: default_docker_compose_path(),
            docker_compose_override: default_docker_compose_override_path(),
            dockerfile: default_dockerfile_path(),
            dockerfile_local: default_dockerfile_local_path(),
            local_env: default_local_env_path(),
        }
    }
}

fn default_devcontainer_json_path() -> String {
    ".devcontainer/devcontainer.json".to_string()
}

fn default_docker_compose_path() -> String {
    ".devcontainer/docker-compose.yml".to_string()
}

fn default_docker_compose_override_path() -> String {
    ".devcontainer/docker-compose.override.yml".to_string()
}

fn default_dockerfile_path() -> String {
    ".devcontainer/Dockerfile".to_string()
}

fn default_dockerfile_local_path() -> String {
    ".devcontainer/Dockerfile.local".to_string()
}

fn default_local_env_path() -> String {
    ".aibox-local.env".to_string()
}

/// Runtime resource pressure warning thresholds.
///
/// These are intentionally warnings only. They help surface pressure before the
/// operating system kills processes, but they must not block normal workflows.
#[derive(Debug, Clone, Serialize, Deserialize, PartialEq, Eq)]
pub struct ResourceThresholdsSection {
    /// Warn when current cgroup memory usage exceeds this many MiB.
    #[serde(default)]
    pub memory_mib_warn: Option<u64>,
    /// Warn when total process count exceeds this number.
    #[serde(default = "default_process_count_warn")]
    pub process_count_warn: Option<usize>,
    /// Warn when processkit MCP Python process count exceeds this number.
    #[serde(default = "default_processkit_mcp_python_warn")]
    pub processkit_mcp_python_warn: Option<usize>,
    /// Warn when cgroup `oom_kill` exceeds this count.
    #[serde(default = "default_oom_kill_warn")]
    pub oom_kill_warn: Option<u64>,
}

impl Default for ResourceThresholdsSection {
    fn default() -> Self {
        Self {
            memory_mib_warn: None,
            process_count_warn: default_process_count_warn(),
            processkit_mcp_python_warn: default_processkit_mcp_python_warn(),
            oom_kill_warn: default_oom_kill_warn(),
        }
    }
}

fn default_process_count_warn() -> Option<usize> {
    Some(400)
}

fn default_processkit_mcp_python_warn() -> Option<usize> {
    Some(50)
}

fn default_oom_kill_warn() -> Option<u64> {
    Some(0)
}

/// The `[container]` sub-section of `.aibox-local.toml`.
#[derive(Debug, Clone, Deserialize, Default)]
pub struct LocalContainerSection {
    /// Environment variables to inject — merged with (and override) `aibox.toml` entries.
    #[serde(default)]
    pub environment: HashMap<String, String>,
    /// Additional bind mounts — appended after `aibox.toml` extra_volumes.
    #[serde(default)]
    pub extra_volumes: Vec<ExtraVolume>,
}
