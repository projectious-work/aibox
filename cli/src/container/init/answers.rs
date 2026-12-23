//! Which values init takes from flags, prompts and defaults.

use crate::config::AiProvider;
use crate::config::AiboxProfile;
use crate::config::BaseImage;
use crate::config::ContextMode;
use crate::config::StarshipPreset;
use crate::config::ThemeFamily;
use crate::config::TmuxStatusMode;
use anyhow::Result;

/// Parameters for the init command, grouping all optional CLI arguments.
pub struct InitParams {
    pub name: Option<String>,
    pub base: Option<BaseImage>,
    pub profile: Option<AiboxProfile>,
    pub process: Option<Vec<String>>,
    pub context_mode: Option<ContextMode>,
    pub ai: Option<Vec<AiProvider>>,
    pub user: Option<String>,
    pub theme: Option<ThemeFamily>,
    pub prompt: Option<StarshipPreset>,
    pub tmux_status: Option<TmuxStatusMode>,
    pub addons: Option<Vec<String>>,
    /// Repeated `addon:tool=version` overrides for individual tools
    /// inside selected addons. See [`parse_addon_tool_override`] for
    /// the syntax. Each override skips the interactive version picker
    /// for that tool and pins the version into `aibox.toml`.
    pub addon_tool: Vec<String>,
    /// Override the processkit source URL. `None` → use the default
    /// upstream from `ProcessKitSection::default()`.
    pub processkit_source: Option<String>,
    /// Pin a specific processkit tag. `None` → list versions at the
    /// configured source and pick interactively (or pick latest in
    /// non-interactive mode; fall back to "unset" if listing fails).
    pub processkit_version: Option<String>,
    /// Include prerelease processkit tags in automatic and interactive
    /// selection. Explicit prerelease pins do not require this opt-in.
    pub include_prerelease: bool,
    /// Track a moving processkit branch. Wins over `processkit_version`
    /// at fetch time per the existing fetcher contract.
    pub processkit_branch: Option<String>,
    /// Skip any container-runtime interaction during init.
    ///
    /// `cmd_init` is currently container-free in practice, so this field
    /// is unused at the moment. It is plumbed through for symmetry with
    /// `cmd_sync` and to future-proof against later additions to init
    /// that touch the runtime. Mirrors `Commands::Init { no_container }`
    /// and the `AIBOX_NO_CONTAINER` env var.
    #[allow(dead_code)]
    pub no_container: bool,
}

pub struct ResolvedInitValues {
    pub project_name: String,
    pub base_image: BaseImage,
    pub profile: AiboxProfile,
    pub process_packages: Vec<String>,
    pub addon_names: Vec<String>,
}

/// Build processkit-package selection items for the interactive prompt.
///
/// processkit ships five tiers under `src/packages/`. They are listed
/// here as static presets so `aibox init` can offer them without yet
/// having a fetched processkit cache to read from.
#[allow(dead_code)]
fn process_selection_items() -> (Vec<String>, Vec<String>) {
    const PRESETS: &[(&str, &str)] = &[
        ("minimal", "solo developers and small side projects"),
        ("managed", "small teams with a shared backlog (recommended)"),
        (
            "software",
            "software engineering teams building production systems",
        ),
        ("research", "research, data science, and ML projects"),
        (
            "product",
            "full product development (engineering + design + ops)",
        ),
    ];
    let labels = PRESETS
        .iter()
        .map(|(n, d)| format!("{} — {}", n, d))
        .collect();
    let values = PRESETS.iter().map(|(n, _)| n.to_string()).collect();
    (labels, values)
}

/// Determine the default project name from the current directory.
fn default_project_name() -> String {
    std::env::current_dir()
        .ok()
        .and_then(|p| p.file_name().map(|n| n.to_string_lossy().to_string()))
        .unwrap_or_else(|| "my-project".to_string())
}

/// Build the list of addon names available for interactive selection,
/// excluding AI harness addons (those are handled via `[ai]`).
fn selectable_addon_names() -> Vec<String> {
    crate::addon_loader::all_addons()
        .iter()
        .filter(|a| !a.name.starts_with("ai-"))
        .map(|a| a.name.clone())
        .collect()
}

/// Resolve init values, prompting interactively when `interactive` is true and
/// the corresponding argument is `None`.
pub fn resolve_init_values(
    name: Option<String>,
    base: Option<BaseImage>,
    profile: Option<AiboxProfile>,
    process: Option<Vec<String>>,
    addons: Option<Vec<String>>,
    interactive: bool,
) -> Result<ResolvedInitValues> {
    // --- project name ---
    let project_name = match name {
        Some(n) => n,
        None if interactive => {
            let default = default_project_name();
            dialoguer::Input::<String>::new()
                .with_prompt("Project name")
                .default(default)
                .interact_text()?
        }
        None => default_project_name(),
    };

    // --- base image (only debian for now, skip prompt) ---
    let base_image = base.unwrap_or(BaseImage::Debian);

    // --- usage profile ---
    let profile = match profile {
        Some(profile) => profile,
        None if interactive => {
            let labels = [
                "human-dev — interactive development with local provider CLIs",
                "headless-runner — automation-safe runner profile",
            ];
            let profiles = [AiboxProfile::HumanDev, AiboxProfile::HeadlessRunner];
            let idx = dialoguer::Select::new()
                .with_prompt("Usage profile")
                .items(labels)
                .default(0)
                .interact()?;
            profiles[idx]
        }
        None => AiboxProfile::HumanDev,
    };

    // --- processkit skill set ---
    // Package tiers are deprecated; new projects use the full product set.
    let process_packages = process.unwrap_or_else(|| vec!["product".to_string()]);

    // --- addons ---
    let addon_names = match addons {
        Some(a) => a,
        None if interactive => {
            let available = selectable_addon_names();
            if available.is_empty() {
                vec![]
            } else {
                let selections = dialoguer::MultiSelect::new()
                    .with_prompt("Addons (space to select, enter to confirm)")
                    .items(&available)
                    .interact()?;
                selections
                    .into_iter()
                    .map(|i| available[i].clone())
                    .collect()
            }
        }
        None => vec![],
    };

    Ok(ResolvedInitValues {
        project_name,
        base_image,
        profile,
        process_packages,
        addon_names,
    })
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn resolve_init_values_non_interactive_defaults() {
        let resolved =
            resolve_init_values(None, None, None, None, None, false).expect("should succeed");

        // Name defaults to current directory name (or "my-project" fallback)
        assert!(
            !resolved.project_name.is_empty(),
            "name should not be empty"
        );

        assert_eq!(resolved.base_image, BaseImage::Debian);
        assert_eq!(resolved.profile, AiboxProfile::HumanDev);
        assert_eq!(resolved.process_packages, vec!["product".to_string()]);
        assert!(resolved.addon_names.is_empty());
    }

    #[test]
    fn resolve_init_values_explicit_args_override() {
        // Even with interactive=true, explicit values should be used without prompting
        let resolved = resolve_init_values(
            Some("my-app".to_string()),
            Some(BaseImage::Debian),
            Some(AiboxProfile::HeadlessRunner),
            Some(vec!["research".to_string()]),
            Some(vec!["latex".to_string()]),
            true,
        )
        .expect("should succeed with explicit args");

        assert_eq!(resolved.project_name, "my-app");
        assert_eq!(resolved.base_image, BaseImage::Debian);
        assert_eq!(resolved.profile, AiboxProfile::HeadlessRunner);
        assert_eq!(resolved.process_packages, vec!["research".to_string()]);
        assert_eq!(resolved.addon_names, vec!["latex".to_string()]);
    }

    #[test]
    fn resolve_init_values_explicit_args_non_interactive() {
        let resolved = resolve_init_values(
            Some("test-proj".to_string()),
            Some(BaseImage::Debian),
            Some(AiboxProfile::HeadlessRunner),
            Some(vec!["minimal".to_string()]),
            Some(vec!["python".to_string(), "latex".to_string()]),
            false,
        )
        .expect("should succeed");

        assert_eq!(resolved.project_name, "test-proj");
        assert_eq!(resolved.base_image, BaseImage::Debian);
        assert_eq!(resolved.profile, AiboxProfile::HeadlessRunner);
        assert_eq!(resolved.process_packages, vec!["minimal".to_string()]);
        assert_eq!(
            resolved.addon_names,
            vec!["python".to_string(), "latex".to_string()]
        );
    }
}
