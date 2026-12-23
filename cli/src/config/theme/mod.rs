//! Colour themes.

mod catalog;
mod host_mode;
mod mode;

pub use catalog::Theme;
pub use catalog::ThemeFamily;
pub use catalog::family_of;
pub(crate) use catalog::resolve_theme_from_family;
pub(super) use catalog::theme_selection_capabilities;
pub use catalog::variant_name_of;
pub(crate) use host_mode::detected_host_theme_mode;
pub use mode::ThemeEmphasis;
pub use mode::ThemeMode;
pub(super) use mode::default_theme_mode;
