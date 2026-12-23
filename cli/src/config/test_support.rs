//! Shared TOML fixtures of the tests.

use crate::config::model::AiboxConfig;
use anyhow::Context;
use anyhow::Result;

// -- TOML fixtures ------------------------------------------------------

pub(in crate::config) fn full_toml() -> &'static str {
    r#"
[aibox]
version = "0.9.0"
base = "debian"
profile = "headless-runner"

[container]
name = "my-project"
hostname = "my-project"
user = "root"
keepalive = false
post_create_command = "npm install"

[container.resource_thresholds]
memory_mib_warn = 4096
process_count_warn = 375
processkit_mcp_python_warn = 45
oom_kill_warn = 0

[context]
schema_version = "2.0.0"

[ai]
harnesses = ["claude", "aider", "mistral"]

[process]
packages = ["managed", "code", "documentation"]

[addons.python.tools]
python = { version = "3.14" }
uv = { version = "0.7" }

[addons.node.tools]
node = { version = "26" }
pnpm = { version = "11.18.0" }

[addons.rust.tools]
rustc = { version = "1.97.1" }
clippy = {}
rustfmt = {}

[addons.latex.tools]
texlive-core = {}
texlive-recommended = {}

[addons.infrastructure.tools]
opentofu = {}
ansible = {}

[addons.kubernetes.tools]
kubectl = {}
helm = {}

[addons.cloud-aws.tools]
aws-cli = {}

[addons.docs-docusaurus.tools]
docusaurus = { version = "3" }

[skills]
exclude = ["standup-context"]
include = ["flutter-development"]

[appearance]
theme = "gruvbox-dark"
mode = "auto"
prompt = "default"

[audio]
enabled = false

[mcp.gateway]
mode = "daemon"
lazy_catalog = true
host = "127.0.0.1"
port = 8765
path = "/mcp"

[security]
acknowledge_seccomp_unconfined = true
"#
}

pub(in crate::config) fn minimal_toml() -> &'static str {
    r#"
[aibox]
version = "0.9.0"

[container]
name = "my-project"
"#
}

pub(in crate::config) fn parse_toml(s: &str) -> Result<AiboxConfig> {
    let mut config: AiboxConfig = toml::from_str(s).context("Failed to parse TOML")?;
    config.migrate_legacy_sections();
    config.validate()?;
    Ok(config)
}
