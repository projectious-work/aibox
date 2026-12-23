//! The tmux customization schema.

mod flags;
mod model_provider_status;
mod session;
mod status;
mod title;

pub use model_provider_status::default_agent_binaries_for;
pub use session::ConfigLayout;
pub use session::TmuxSection;
pub(super) use session::default_layout;
pub use session::resolve_tmux_session_name;
#[cfg(test)]
pub use status::TmuxStatusElementsSection;
#[cfg(test)]
pub use status::TmuxStatusElementsSpacing;
pub use status::TmuxStatusMode;
pub use status::TmuxStatusSection;
#[cfg(test)]
pub use status::TmuxStatusSeparatorStyle;
