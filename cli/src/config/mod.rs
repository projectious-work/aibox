//! The schema of aibox.toml: what it may say, how it is loaded, and when it is valid.

mod addons;
mod ai;
mod audio;
mod consent;
mod container;
mod customization;
mod generated_files;
mod host_paths;
mod image;
mod integrations;
mod keys;
mod latex;
mod load;
mod mcp;
mod model;
mod normalize;
mod processkit;
#[cfg(test)]
mod test_support;
mod theme;
mod tmux;
mod validate;

pub use addons::AddonToolsSection;
pub use addons::AddonsSection;
pub use addons::SkillsSection;
pub use addons::ToolEntry;
pub(crate) use addons::expand_addon_requires;
pub use ai::AgentsProviderMode;
pub use ai::AgentsSection;
pub use ai::AiExecutionApproval;
pub use ai::AiExecutionFilesystem;
pub use ai::AiExecutionPolicy;
pub use ai::AiHarness;
#[cfg(test)]
pub use ai::AiHarnessConfig;
#[cfg(test)]
pub use ai::AiHarnessExecutionOverride;
pub use ai::AiModelProvider;
pub use ai::AiProvider;
pub use ai::AiSection;
pub use audio::AudioSection;
pub use consent::ApplySection;
pub use consent::SecuritySection;
pub use container::ContainerLifecycleSection;
pub use container::ContainerPathsSection;
pub use container::ContainerSection;
pub use container::ResourceThresholdsSection;
pub use customization::CustomizationSection;
pub use customization::StarshipPreset;
pub use generated_files::COMPOSE_FILE;
pub use generated_files::CONTAINER_WORKSPACE_DIR;
pub use generated_files::DEVCONTAINER_DIR;
pub use generated_files::DEVCONTAINER_JSON;
pub use generated_files::DOCKERFILE;
pub use generated_files::IMAGE_REGISTRY;
#[cfg(test)]
pub(crate) use host_paths::set_test_host_root;
pub use image::AiboxProfile;
pub use image::AiboxSection;
pub use image::BaseImage;
pub use image::ImageSection;
pub use image::MetadataSection;
pub use integrations::GithubCredentialHelper;
pub use integrations::IntegrationsSection;
pub use latex::LatexDocument;
pub use latex::LatexEngine;
pub use latex::LatexSection;
pub use mcp::ExtraMcpServer;
pub use mcp::McpConfig;
pub use mcp::McpGatewayMode;
#[cfg(test)]
pub use mcp::McpGatewaySection;
pub use mcp::McpSection;
pub use model::AiboxConfig;
#[cfg(test)]
pub use model::test_config;
pub use processkit::ContextMode;
pub use processkit::ContextSection;
pub use processkit::PROCESSKIT_VERSION_LATEST;
pub use processkit::PROCESSKIT_VERSION_UNSET;
pub use processkit::ProcessKitSection;
pub use theme::Theme;
pub use theme::ThemeEmphasis;
pub use theme::ThemeFamily;
pub use theme::ThemeMode;
pub(crate) use theme::detected_host_theme_mode;
pub use theme::family_of;
pub use theme::variant_name_of;
pub use tmux::ConfigLayout;
pub use tmux::TmuxSection;
#[cfg(test)]
pub use tmux::TmuxStatusElementsSection;
#[cfg(test)]
pub use tmux::TmuxStatusElementsSpacing;
pub use tmux::TmuxStatusMode;
pub use tmux::TmuxStatusSection;
#[cfg(test)]
pub use tmux::TmuxStatusSeparatorStyle;
pub use tmux::default_agent_binaries_for;
