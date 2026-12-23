//! Names and directories a configuration resolves to on host and container.

use crate::config::model::AiboxConfig;
use crate::config::processkit::ContextMode;
use crate::config::tmux::resolve_tmux_session_name;
use std::path::PathBuf;

#[cfg(test)]
thread_local! {
    static TEST_HOST_ROOT: std::cell::RefCell<Option<PathBuf>> = const { std::cell::RefCell::new(None) };
}

#[cfg(test)]
pub(crate) fn set_test_host_root(path: Option<PathBuf>) {
    TEST_HOST_ROOT.with(|cell| {
        *cell.borrow_mut() = path;
    });
}

impl AiboxConfig {
    /// Whether processkit-backed project context should be installed and wired.
    pub fn processkit_enabled(&self) -> bool {
        self.context.mode == ContextMode::Processkit
    }

    /// Return the tmux session name used by generated runtime files.
    ///
    /// The configured `[customization.tmux].session_name` wins. When it is not
    /// set yet, use the project identity so freshly scaffolded configs get a
    /// stable, project-specific default.
    pub fn tmux_session_name(&self) -> String {
        if !self.customization.tmux.session_name.trim().is_empty() {
            return resolve_tmux_session_name(&self.customization.tmux.session_name, None);
        }

        let fallback = if !self.aibox.project_name.trim().is_empty() {
            &self.aibox.project_name
        } else if !self.metadata.name.trim().is_empty() {
            &self.metadata.name
        } else {
            &self.container.name
        };
        resolve_tmux_session_name(fallback, None)
    }

    /// Get the host root path (.aibox-home/ directory), respecting env override.
    /// Falls back to `.root/` if that directory exists (backward compatibility).
    pub fn host_root_dir(&self) -> PathBuf {
        #[cfg(test)]
        if let Some(path) = TEST_HOST_ROOT.with(|cell| cell.borrow().clone()) {
            return path;
        }

        if let Ok(val) = std::env::var("AIBOX_HOST_ROOT") {
            return PathBuf::from(val);
        }
        // Backward compat: use .root/ if it exists and .aibox-home/ doesn't
        let new_path = PathBuf::from(".aibox-home");
        let old_path = PathBuf::from(".root");
        if old_path.exists() && !new_path.exists() {
            old_path
        } else {
            new_path
        }
    }

    /// Get the container-side home directory based on the configured user.
    pub fn container_home(&self) -> String {
        if self.container.user == "root" {
            "/root".to_string()
        } else {
            format!("/home/{}", self.container.user)
        }
    }

    /// Get the workspace directory, respecting env override.
    pub fn workspace_dir(&self) -> String {
        std::env::var("AIBOX_WORKSPACE_DIR").unwrap_or_else(|_| "..".to_string())
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::config::test_support::minimal_toml;
    use crate::config::test_support::parse_toml;
    use serial_test::serial;

    // -- Host/container path helpers ----------------------------------------

    #[test]
    #[serial]
    fn host_root_dir_default() {
        unsafe {
            std::env::remove_var("AIBOX_HOST_ROOT");
        }
        let config = parse_toml(minimal_toml()).unwrap();
        assert_eq!(config.host_root_dir(), PathBuf::from(".aibox-home"));
    }

    #[test]
    #[serial]
    fn host_root_dir_env_override() {
        unsafe {
            std::env::set_var("AIBOX_HOST_ROOT", "/custom/root");
        }
        let config = parse_toml(minimal_toml()).unwrap();
        assert_eq!(config.host_root_dir(), PathBuf::from("/custom/root"));
        unsafe {
            std::env::remove_var("AIBOX_HOST_ROOT");
        }
    }

    #[test]
    #[serial]
    fn workspace_dir_default() {
        unsafe {
            std::env::remove_var("AIBOX_WORKSPACE_DIR");
        }
        let config = parse_toml(minimal_toml()).unwrap();
        assert_eq!(config.workspace_dir(), "..");
    }

    #[test]
    #[serial]
    fn workspace_dir_env_override() {
        unsafe {
            std::env::set_var("AIBOX_WORKSPACE_DIR", "/my/workspace");
        }
        let config = parse_toml(minimal_toml()).unwrap();
        assert_eq!(config.workspace_dir(), "/my/workspace");
        unsafe {
            std::env::remove_var("AIBOX_WORKSPACE_DIR");
        }
    }
}
