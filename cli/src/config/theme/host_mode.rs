//! How the light or dark mode of the host is detected.

use crate::config::theme::mode::ThemeMode;
#[cfg(all(
    not(test),
    any(target_os = "macos", target_os = "linux", target_os = "windows")
))]
use std::process::Command;
use std::sync::OnceLock;

static DETECTED_HOST_THEME_MODE: OnceLock<Option<ThemeMode>> = OnceLock::new();

/// Detect the host OS light/dark appearance for `mode = "auto"`.
///
/// This runs in the short-lived host-side `aibox` process during `apply`, `up`,
/// and `set theme.*`. Containers do not receive OS appearance change events;
/// rerun one of those commands to regenerate mounted runtime theme files.
pub(crate) fn detected_host_theme_mode() -> Option<ThemeMode> {
    DETECTED_HOST_THEME_MODE
        .get_or_init(detect_host_theme_mode_uncached)
        .clone()
}

fn detect_host_theme_mode_uncached() -> Option<ThemeMode> {
    if let Some(mode) = host_theme_mode_from_env() {
        return Some(mode);
    }

    #[cfg(test)]
    {
        None
    }

    #[cfg(all(not(test), target_os = "macos"))]
    {
        detect_macos_theme_mode()
    }

    #[cfg(all(not(test), target_os = "linux"))]
    {
        detect_linux_theme_mode()
    }

    #[cfg(all(not(test), target_os = "windows"))]
    {
        detect_windows_theme_mode()
    }

    #[cfg(all(
        not(test),
        not(target_os = "macos"),
        not(target_os = "linux"),
        not(target_os = "windows")
    ))]
    {
        None
    }
}

fn host_theme_mode_from_env() -> Option<ThemeMode> {
    let value = std::env::var("AIBOX_HOST_THEME_MODE").ok()?;
    match value.trim().to_ascii_lowercase().as_str() {
        "light" => Some(ThemeMode::Light),
        "dark" => Some(ThemeMode::Dark),
        _ => None,
    }
}

#[cfg(all(not(test), target_os = "macos"))]
fn detect_macos_theme_mode() -> Option<ThemeMode> {
    let output = Command::new("defaults")
        .args(["read", "-g", "AppleInterfaceStyle"])
        .output()
        .ok()?;
    if output.status.success() {
        let value = String::from_utf8_lossy(&output.stdout);
        if value.trim().eq_ignore_ascii_case("dark") {
            return Some(ThemeMode::Dark);
        }
    }
    // On macOS, AppleInterfaceStyle is absent in light mode.
    Some(ThemeMode::Light)
}

#[cfg(all(not(test), target_os = "linux"))]
fn detect_linux_theme_mode() -> Option<ThemeMode> {
    if let Some(mode) = command_stdout_theme_mode(
        "gsettings",
        &["get", "org.gnome.desktop.interface", "color-scheme"],
    ) {
        return Some(mode);
    }
    if let Some(mode) = command_stdout_theme_mode(
        "gsettings",
        &["get", "org.gnome.desktop.interface", "gtk-theme"],
    ) {
        return Some(mode);
    }
    command_stdout_theme_mode(
        "kreadconfig5",
        &["--group", "General", "--key", "ColorScheme"],
    )
    .or_else(|| {
        command_stdout_theme_mode(
            "kreadconfig6",
            &["--group", "General", "--key", "ColorScheme"],
        )
    })
}

#[cfg(all(not(test), target_os = "windows"))]
fn detect_windows_theme_mode() -> Option<ThemeMode> {
    command_stdout_theme_mode(
        "powershell.exe",
        &[
            "-NoProfile",
            "-Command",
            "(Get-ItemProperty HKCU:\\Software\\Microsoft\\Windows\\CurrentVersion\\Themes\\Personalize).AppsUseLightTheme",
        ],
    )
}

#[cfg(any(
    all(not(test), target_os = "linux"),
    all(not(test), target_os = "windows")
))]
fn command_stdout_theme_mode(command: &str, args: &[&str]) -> Option<ThemeMode> {
    let output = Command::new(command).args(args).output().ok()?;
    if !output.status.success() {
        return None;
    }
    parse_host_theme_mode_text(&String::from_utf8_lossy(&output.stdout))
}

#[cfg(any(
    test,
    all(not(test), target_os = "linux"),
    all(not(test), target_os = "windows")
))]
fn parse_host_theme_mode_text(value: &str) -> Option<ThemeMode> {
    let normalized = value.trim().trim_matches('\'').to_ascii_lowercase();
    match normalized.as_str() {
        "0" => Some(ThemeMode::Dark),
        "1" => Some(ThemeMode::Light),
        item if item.contains("prefer-dark") || item.contains("dark") => Some(ThemeMode::Dark),
        item if item.contains("prefer-light")
            || item.contains("light")
            || item == "default"
            || item == "standard" =>
        {
            Some(ThemeMode::Light)
        }
        _ => None,
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn host_theme_mode_parser_handles_common_platform_outputs() {
        assert_eq!(
            parse_host_theme_mode_text("'prefer-dark'"),
            Some(ThemeMode::Dark)
        );
        assert_eq!(
            parse_host_theme_mode_text("'prefer-light'"),
            Some(ThemeMode::Light)
        );
        assert_eq!(
            parse_host_theme_mode_text("default"),
            Some(ThemeMode::Light)
        );
        assert_eq!(parse_host_theme_mode_text("0"), Some(ThemeMode::Dark));
        assert_eq!(parse_host_theme_mode_text("1"), Some(ThemeMode::Light));
    }
}
