//! Which add-ons and skills a selection requires.

use crate::config::AiboxConfig;
use crate::container::project_file::persist_skill_includes;
use crate::output;
use anyhow::Result;

pub(super) fn complete_missing_required_addons(config: &mut AiboxConfig) -> Vec<(String, String)> {
    use std::collections::{HashSet, VecDeque};

    let mut seen: HashSet<String> = config.addons.addons.keys().cloned().collect();
    let mut queue: VecDeque<String> = seen.iter().cloned().collect();
    let mut added = Vec::new();

    while let Some(addon_name) = queue.pop_front() {
        let Some(addon) = crate::addon_loader::get_addon(&addon_name) else {
            continue;
        };
        for required in &addon.requires {
            if seen.insert(required.clone()) {
                config.addons.addons.insert(
                    required.clone(),
                    crate::config::AddonToolsSection::default(),
                );
                added.push((addon_name.clone(), required.clone()));
                queue.push_back(required.clone());
            }
        }
    }

    added
}

/// Add the baseline processkit operating surface to an existing project.
/// Explicit exclusions remain an opt-out, so an apply never silently reverses
/// a user's deliberate choice.
pub(super) fn add_missing_standard_processkit_skills(config: &mut AiboxConfig) -> Vec<String> {
    if !config.processkit_enabled() {
        return Vec::new();
    }
    let mut added = Vec::new();
    for skill in crate::processkit_vocab::STANDARD_PROCESSKIT_SKILLS {
        let skill = (*skill).to_string();
        if !config.skills.exclude.contains(&skill) && !config.skills.include.contains(&skill) {
            config.skills.include.push(skill.clone());
            added.push(skill);
        }
    }
    config.skills.include.sort();
    added
}

/// Recommendations remain opt-in because they follow a project's selected
/// tooling rather than its universal processkit baseline.
fn recommended_skills_for_tooling(config: &AiboxConfig) -> Vec<String> {
    if !config.processkit_enabled() {
        return Vec::new();
    }
    let mut recommended = Vec::new();
    if config.addons.has_latex() {
        recommended.push("latex-authoring".to_string());
    }
    recommended
        .into_iter()
        .filter(|skill| {
            !config.skills.exclude.contains(skill) && !config.skills.include.contains(skill)
        })
        .collect()
}

pub(super) fn reconcile_tooling_skill_recommendations(
    config: &mut AiboxConfig,
    config_path: &Option<String>,
) -> Result<()> {
    let recommended = recommended_skills_for_tooling(config);
    if recommended.is_empty() {
        return Ok(());
    }
    if !std::io::IsTerminal::is_terminal(&std::io::stdin()) {
        output::info(&format!(
            "Selected tooling recommends processkit skill(s): {}. Re-run `aibox apply` interactively to enable them.",
            recommended.join(", ")
        ));
        return Ok(());
    }
    let accepted = dialoguer::Confirm::new()
        .with_prompt(format!(
            "Selected tooling recommends enabling processkit skill(s): {}. Enable them?",
            recommended.join(", ")
        ))
        .default(true)
        .interact()?;
    if accepted {
        config.skills.include.extend(recommended.iter().cloned());
        config.skills.include.sort();
        persist_skill_includes(config_path, &recommended)?;
        output::ok(&format!(
            "Enabled tooling-recommended processkit skill(s): {}",
            recommended.join(", ")
        ));
    }
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn standard_processkit_skill_reconciliation_respects_exclusions() {
        let mut config = crate::config::test_config();
        config.skills.include = vec!["pk-doctor".to_string()];
        config.skills.exclude = vec!["legal-review".to_string()];
        let added = add_missing_standard_processkit_skills(&mut config);
        assert!(added.contains(&"changelog".to_string()));
        assert!(added.contains(&"project-reconciliation".to_string()));
        assert!(added.contains(&"repo-management".to_string()));
        assert!(!config.skills.include.contains(&"legal-review".to_string()));
        assert!(config.skills.include.contains(&"logo-design".to_string()));
    }

    #[test]
    fn latex_tooling_recommends_latex_authoring_only_when_not_enabled() {
        let mut config = crate::config::test_config();
        config.addons.addons.insert(
            "latex".to_string(),
            crate::config::AddonToolsSection::default(),
        );
        assert_eq!(
            recommended_skills_for_tooling(&config),
            vec!["latex-authoring"]
        );
        config.skills.include.push("latex-authoring".to_string());
        assert!(recommended_skills_for_tooling(&config).is_empty());
    }
}
