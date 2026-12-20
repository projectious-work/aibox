//! Safety settings of the files that aibox writes, tested with the REAL
//! programs (skipped where a program is not installed):
//!
//! * the generated vimrc sets `nomodeline`, so a file cannot set Vim options
//!   through a comment (negative control: the same vimrc with modelines on);
//! * Yazi's SQLite preview runs `sqlite3` with the settings for an untrusted
//!   database and still shows the schema as before. The real-program control
//!   for the settings themselves (a `~/.sqliterc` that runs a shell command)
//!   is in `sqliterc_is_not_read_by_the_preview`.

use std::fs;
use std::path::{Path, PathBuf};
use std::process::Command;
use std::thread::sleep;
use std::time::Duration;

fn repo_root() -> PathBuf {
    PathBuf::from(env!("CARGO_MANIFEST_DIR")).join("..")
}

fn have(tool: &str) -> bool {
    Command::new("sh")
        .args(["-c", &format!("command -v {tool} >/dev/null 2>&1")])
        .status()
        .map(|s| s.success())
        .unwrap_or(false)
}

/// A real sqlite3 (a stub on PATH does not answer `--version` with a number).
fn have_real_sqlite3() -> bool {
    Command::new("sqlite3")
        .arg("--version")
        .output()
        .map(|o| String::from_utf8_lossy(&o.stdout).starts_with("3."))
        .unwrap_or(false)
}

fn generated_vimrc(dir: &Path) -> PathBuf {
    let out = Command::new(env!("CARGO_BIN_EXE_aibox"))
        .args(["init", "vimtest", "--base", "debian", "--harness", "codex"])
        .current_dir(dir)
        .env(
            "AIBOX_ADDONS_DIR",
            format!("{}/../addons", env!("CARGO_MANIFEST_DIR")),
        )
        .env_remove("TMUX")
        .output()
        .expect("aibox init");
    assert!(
        out.status.success(),
        "{}",
        String::from_utf8_lossy(&out.stderr)
    );
    dir.join(".aibox-home/.vim/vimrc")
}

/// The value of shiftwidth that Vim reports after it read `file` with `vimrc`.
fn vim_shiftwidth(dir: &Path, vimrc: &Path, file: &Path) -> (String, String) {
    let out = dir.join("vim.out");
    let status = Command::new("vim")
        .args(["-u"])
        .arg(vimrc)
        .args(["-i", "NONE", "-N", "-es", "-c"])
        .arg(format!(
            "call writefile([&shiftwidth . ' ' . &modeline], '{}')",
            out.display()
        ))
        .arg("-c")
        .arg("qa!")
        .arg(file)
        .env("HOME", dir)
        .env("TERM", "dumb")
        .status()
        .expect("vim");
    assert!(status.success() || out.exists());
    let text = fs::read_to_string(&out).unwrap_or_default();
    let mut parts = text.split_whitespace();
    (
        parts.next().unwrap_or("").to_string(),
        parts.next().unwrap_or("").to_string(),
    )
}

#[test]
fn generated_vimrc_ignores_modelines() {
    if !have("vim") {
        eprintln!("skip: vim not installed");
        return;
    }
    let dir = tempfile::tempdir().unwrap();
    let vimrc = generated_vimrc(dir.path());
    let text = fs::read_to_string(&vimrc).unwrap();
    assert!(text.lines().any(|l| l.trim() == "set nomodeline"), "{text}");

    let file = dir.path().join("hostile.txt");
    fs::write(&file, "text\n\n\n// vim: set shiftwidth=7:\n").unwrap();

    // control: with modelines on, the comment of the file sets the option
    let on = dir.path().join("vimrc-on");
    fs::write(&on, text.replace("set nomodeline", "set modeline")).unwrap();
    assert_eq!(
        vim_shiftwidth(dir.path(), &on, &file),
        ("7".to_string(), "1".to_string()),
        "control: Vim must honour the modeline when it is switched on"
    );
    // generated vimrc: the modeline is ignored
    let (sw, ml) = vim_shiftwidth(dir.path(), &vimrc, &file);
    assert_eq!(ml, "0", "modeline must be off");
    assert_eq!(sw, "4", "the modeline of the file set shiftwidth");

    // `set modeline` below the line turns it on again (the documented way)
    let again = dir.path().join("vimrc-again");
    fs::write(&again, format!("{text}\nset modeline\n")).unwrap();
    assert_eq!(vim_shiftwidth(dir.path(), &again, &file).0, "7");
}

fn plugin_source() -> String {
    fs::read_to_string(
        repo_root().join("images/base-debian/config/yazi/plugins/sqlite-preview.yazi/main.lua"),
    )
    .unwrap()
}

/// Real Yazi hovers a database with an escape sequence in a table name; the
/// text of the preview pane is returned.
fn yazi_preview(plugin: &str) -> String {
    let dir = tempfile::tempdir().unwrap();
    let cfg = dir.path().join("cfg");
    let plug = cfg.join("plugins/sqlite-preview.yazi");
    fs::create_dir_all(&plug).unwrap();
    fs::write(plug.join("main.lua"), plugin).unwrap();
    fs::write(
        cfg.join("yazi.toml"),
        "[plugin]\nprepend_previewers = [{ url = \"*.db\", run = \"sqlite-preview\" }]\n",
    )
    .unwrap();
    let work = dir.path().join("work");
    fs::create_dir_all(&work).unwrap();
    let make = Command::new("sqlite3")
        .args(["-init", "/dev/null"])
        .arg(work.join("h.db"))
        .arg(
            "CREATE TABLE users(id INTEGER PRIMARY KEY, name TEXT);\n\
             CREATE VIEW v_users AS SELECT name FROM users;\n\
             CREATE TABLE \"ev\u{1b}[31mil\"(x);\n",
        )
        .status()
        .unwrap();
    assert!(make.success());
    let sock = dir.path().join("t.sock");
    let started = Command::new("tmux")
        .args(["-S"])
        .arg(&sock)
        .args([
            "-f",
            "/dev/null",
            "new-session",
            "-d",
            "-x",
            "120",
            "-y",
            "40",
            "-s",
            "y",
        ])
        .arg(format!("cd {} && exec yazi", work.display()))
        .env_remove("TMUX")
        .env("YAZI_CONFIG_HOME", &cfg)
        .env("HOME", dir.path())
        .env("TERM", "xterm-256color")
        .status()
        .unwrap();
    assert!(started.success());
    sleep(Duration::from_millis(4000));
    let shown = Command::new("tmux")
        .args(["-S"])
        .arg(&sock)
        .args(["capture-pane", "-p", "-t", "y"])
        .output()
        .unwrap();
    let _ = Command::new("tmux")
        .args(["-S"])
        .arg(&sock)
        .arg("kill-server")
        .status();
    String::from_utf8_lossy(&shown.stdout).to_string()
}

#[test]
fn sqlite_preview_for_untrusted_databases() {
    if !(have("yazi") && have_real_sqlite3() && have("tmux")) {
        eprintln!("skip: yazi, sqlite3 or tmux not installed");
        return;
    }
    let source = plugin_source();
    for flag in [
        "-readonly",
        "-safe",
        "PRAGMA trusted_schema=OFF",
        ".dbconfig load_extension off",
        "-init /dev/null",
    ] {
        assert!(source.contains(flag), "plugin lacks {flag}");
    }
    let shown = yazi_preview(&source);
    // the listing is as before: summary, objects, columns
    for expected in ["SQLite database:", "users", "v_users", "table_name"] {
        assert!(shown.contains(expected), "{expected} missing in:\n{shown}");
    }
    // the escape sequence in a table name is not interpreted as a colour
    assert!(
        shown.contains("[31mil"),
        "name of the table missing:\n{shown}"
    );
}

/// Plants a `~/.sqliterc` (the home that sqlite3 uses is the one of the
/// passwd entry, not $HOME) that runs a shell command. This writes to the real
/// home of the user, so it runs only where AIBOX_TEST_PLANT_SQLITERC=1 is set
/// in a throw-away container, and never over an existing file.
#[test]
fn sqliterc_is_not_read_by_the_preview() {
    if std::env::var("AIBOX_TEST_PLANT_SQLITERC").as_deref() != Ok("1")
        || !(have("yazi") && have_real_sqlite3() && have("tmux"))
    {
        eprintln!("skip: needs AIBOX_TEST_PLANT_SQLITERC=1, yazi, sqlite3, tmux");
        return;
    }
    let passwd = Command::new("sh")
        .args(["-c", "getent passwd $(id -u) | cut -d: -f6"])
        .output()
        .unwrap();
    let home = PathBuf::from(String::from_utf8_lossy(&passwd.stdout).trim());
    let rc = home.join(".sqliterc");
    assert!(!rc.exists(), "refusing to replace {}", rc.display());
    let marker = tempfile::tempdir().unwrap().keep().join("MARK_sqliterc");
    fs::write(&rc, format!(".shell touch {}\n", marker.display())).unwrap();
    let source = plugin_source();
    let fixed_shown = yazi_preview(&source);
    let fixed_ran = marker.exists();
    let _ = fs::remove_file(&marker);
    let old = source.replace("-init /dev/null ", "");
    assert_ne!(old, source);
    let _ = yazi_preview(&old);
    let old_ran = marker.exists();
    let _ = fs::remove_file(&rc);
    assert!(
        old_ran,
        "control: ~/.sqliterc must run without -init /dev/null"
    );
    assert!(!fixed_ran, "the preview read ~/.sqliterc");
    assert!(fixed_shown.contains("SQLite database:"), "{fixed_shown}");
}
