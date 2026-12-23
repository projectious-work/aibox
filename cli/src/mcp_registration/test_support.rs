//! Shared fixtures of the tests.

use crate::mcp_registration::spec::McpServerSpec;
use std::collections::BTreeMap;
use std::fs;
use std::path::Path;
use std::path::PathBuf;

pub(in crate::mcp_registration) fn spec(name: &str, command: &str, args: &[&str]) -> McpServerSpec {
    McpServerSpec {
        name: name.to_string(),
        command: command.to_string(),
        args: args.iter().map(|s| s.to_string()).collect(),
        env: BTreeMap::new(),
    }
}

pub(in crate::mcp_registration) fn write_synth_skill_mcp(
    mirror_root: &Path,
    version: &str,
    category: &str,
    skill: &str,
    json_body: &str,
) -> PathBuf {
    // Use v0.17+ two-level layout: context/skills/<category>/<skill>/mcp/mcp-config.json
    let dir = mirror_root
        .join(crate::processkit_vocab::TEMPLATES_PROCESSKIT_DIR)
        .join(version)
        .join(crate::processkit_vocab::src::CONTEXT_DIR)
        .join(crate::processkit_vocab::src::SKILLS)
        .join(category)
        .join(skill);
    fs::create_dir_all(&dir).unwrap();
    fs::write(
        dir.join(crate::processkit_vocab::SKILL_FILENAME),
        format!("---\nname: {skill}\n---\n"),
    )
    .unwrap();

    let dir = dir.join("mcp");
    fs::create_dir_all(&dir).unwrap();
    let path = dir.join("mcp-config.json");
    fs::write(&path, json_body).unwrap();

    // v0.18.7 safety rail: regenerate_mcp_configs validates that every
    // script path referenced by a merged spec exists under the project
    // root. In production both the templates mirror and the live skills
    // tree are populated by sync; in tests we only build the mirror, so
    // also touch a stub at the conventional project-root-relative path
    // so regenerate_mcp_configs doesn't reject the test fixture as
    // "stale path."
    let live_skill_dir = mirror_root
        .join(crate::processkit_vocab::src::CONTEXT_DIR)
        .join(crate::processkit_vocab::src::SKILLS)
        .join(category)
        .join(skill)
        .join("mcp");
    fs::create_dir_all(&live_skill_dir).unwrap();
    fs::write(live_skill_dir.join("server.py"), "# test stub\n").unwrap();

    path
}
