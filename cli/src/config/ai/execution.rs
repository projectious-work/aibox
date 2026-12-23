//! The execution policy of the harnesses.

use crate::config::ai::harness::AiHarness;
use serde::Deserialize;
use serde::Serialize;
use std::collections::HashMap;

#[derive(Debug, Clone, Copy, Default, Serialize, Deserialize, PartialEq, Eq)]
#[serde(rename_all = "kebab-case")]
pub enum AiExecutionFilesystem {
    ReadOnly,
    #[default]
    WorkspaceWrite,
    ContainerFull,
}

impl AiExecutionFilesystem {
    pub fn as_str(self) -> &'static str {
        match self {
            AiExecutionFilesystem::ReadOnly => "read-only",
            AiExecutionFilesystem::WorkspaceWrite => "workspace-write",
            AiExecutionFilesystem::ContainerFull => "container-full",
        }
    }
}

impl std::fmt::Display for AiExecutionFilesystem {
    fn fmt(&self, f: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        f.write_str(self.as_str())
    }
}

#[derive(Debug, Clone, Copy, Default, Serialize, Deserialize, PartialEq, Eq)]
#[serde(rename_all = "kebab-case")]
pub enum AiExecutionApproval {
    Ask,
    #[default]
    OnRequest,
    Never,
}

impl AiExecutionApproval {
    pub fn as_str(self) -> &'static str {
        match self {
            AiExecutionApproval::Ask => "ask",
            AiExecutionApproval::OnRequest => "on-request",
            AiExecutionApproval::Never => "never",
        }
    }
}

impl std::fmt::Display for AiExecutionApproval {
    fn fmt(&self, f: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        f.write_str(self.as_str())
    }
}

#[derive(Debug, Clone, Copy, Default, Serialize, Deserialize, PartialEq, Eq)]
#[serde(rename_all = "kebab-case")]
pub enum AiExecutionNetwork {
    Deny,
    #[default]
    Ask,
    Allow,
}

impl AiExecutionNetwork {
    pub fn as_str(self) -> &'static str {
        match self {
            AiExecutionNetwork::Deny => "deny",
            AiExecutionNetwork::Ask => "ask",
            AiExecutionNetwork::Allow => "allow",
        }
    }
}

impl std::fmt::Display for AiExecutionNetwork {
    fn fmt(&self, f: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        f.write_str(self.as_str())
    }
}

/// Global AI execution policy under `[ai.execution]`.
#[derive(Debug, Clone, Copy, Default, Serialize, Deserialize, PartialEq, Eq)]
pub struct AiExecutionPolicy {
    #[serde(default)]
    pub filesystem: AiExecutionFilesystem,
    #[serde(default)]
    pub approval: AiExecutionApproval,
    #[serde(default)]
    pub network: AiExecutionNetwork,
}

/// Optional per-harness execution policy overrides under
/// `[ai.execution.<name>]` or the legacy `[ai.harness.<name>.execution]`.
#[derive(Debug, Clone, Copy, Default, Serialize, Deserialize, PartialEq, Eq)]
pub struct AiHarnessExecutionOverride {
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub filesystem: Option<AiExecutionFilesystem>,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub approval: Option<AiExecutionApproval>,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub network: Option<AiExecutionNetwork>,
}

impl AiExecutionPolicy {
    pub fn with_harness_override(self, override_policy: AiHarnessExecutionOverride) -> Self {
        Self {
            filesystem: override_policy.filesystem.unwrap_or(self.filesystem),
            approval: override_policy.approval.unwrap_or(self.approval),
            network: override_policy.network.unwrap_or(self.network),
        }
    }
}

/// Raw serde shape for `[ai.execution]`. The scalar fields are the global
/// defaults; nested `[ai.execution.<harness>]` tables are per-harness
/// overrides.
#[derive(Debug, Clone, Deserialize, Default)]
pub(super) struct RawAiExecutionSection {
    #[serde(default)]
    filesystem: AiExecutionFilesystem,
    #[serde(default)]
    approval: AiExecutionApproval,
    #[serde(default)]
    network: AiExecutionNetwork,
    #[serde(default, flatten)]
    pub(super) harness: HashMap<AiHarness, AiHarnessExecutionOverride>,
}

impl RawAiExecutionSection {
    pub(super) fn global_policy(&self) -> AiExecutionPolicy {
        AiExecutionPolicy {
            filesystem: self.filesystem,
            approval: self.approval,
            network: self.network,
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::config::ai::harness::AiProvider;
    use crate::config::test_support::parse_toml;

    #[test]
    fn ai_execution_policy_parses_global_and_harness_overrides() {
        let toml = r#"
[aibox]
version = "0.26.5"

[container]
name = "test"

[ai.execution]
filesystem = "container-full"
approval = "never"
network = "allow"

[ai.harness.codex]
enabled = true
install = true

[ai.execution.codex]
filesystem = "read-only"
network = "deny"

[ai.harness.claude]
enabled = true

[ai.harness.claude.execution]
approval = "ask"
"#;
        let config = parse_toml(toml).unwrap();
        assert_eq!(
            config.ai.execution.filesystem,
            AiExecutionFilesystem::ContainerFull
        );
        assert_eq!(config.ai.execution.approval, AiExecutionApproval::Never);
        assert_eq!(config.ai.execution.network, AiExecutionNetwork::Allow);

        let codex = config.ai.harness.get(&AiProvider::Codex).unwrap();
        let execution = codex.execution.unwrap();
        assert_eq!(execution.filesystem, Some(AiExecutionFilesystem::ReadOnly));
        assert_eq!(execution.approval, None);
        assert_eq!(execution.network, Some(AiExecutionNetwork::Deny));

        let claude = config.ai.harness.get(&AiProvider::Claude).unwrap();
        let execution = claude.execution.unwrap();
        assert_eq!(execution.filesystem, None);
        assert_eq!(execution.approval, Some(AiExecutionApproval::Ask));
        assert_eq!(execution.network, None);
    }

    #[test]
    fn ai_execution_axes_display_as_canonical_config_values() {
        assert_eq!(AiExecutionFilesystem::ReadOnly.to_string(), "read-only");
        assert_eq!(
            AiExecutionFilesystem::WorkspaceWrite.to_string(),
            "workspace-write"
        );
        assert_eq!(
            AiExecutionFilesystem::ContainerFull.to_string(),
            "container-full"
        );
        assert_eq!(AiExecutionApproval::Ask.to_string(), "ask");
        assert_eq!(AiExecutionApproval::OnRequest.to_string(), "on-request");
        assert_eq!(AiExecutionApproval::Never.to_string(), "never");
        assert_eq!(AiExecutionNetwork::Deny.to_string(), "deny");
        assert_eq!(AiExecutionNetwork::Ask.to_string(), "ask");
        assert_eq!(AiExecutionNetwork::Allow.to_string(), "allow");
    }

    #[test]
    fn ai_execution_policy_rejects_unknown_axis_values() {
        let toml = r#"
[aibox]
version = "0.26.5"

[container]
name = "test"

[ai.execution]
filesystem = "host-full"
"#;
        let result = parse_toml(toml);
        assert!(result.is_err(), "unknown filesystem axis value must fail");
    }
}
