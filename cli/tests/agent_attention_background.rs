//! Replays the hook-input cases of the v1 terminal-workspace spec (TW-141,
//! TW-300 to TW-302) against the generated `aibox-agent-signal` helper in a
//! private tmux server: a Claude `done` that lists running background work is
//! stored as `working`, and the idle reminder does not replace it.

use serde_json::Value;
use std::fs;
use std::io::Write;
use std::path::{Path, PathBuf};
use std::process::{Command, Stdio};

const OPT: &str = "@aibox_attention_state";
const BG: &str = "@aibox_attention_background";
const UPDATED: &str = "@aibox_attention_updated";

fn tmux_available() -> bool {
    Command::new("tmux")
        .arg("-V")
        .output()
        .map(|o| o.status.success())
        .unwrap_or(false)
}

struct Server {
    dir: tempfile::TempDir,
    socket: PathBuf,
    pane: String,
    env_tmux: String,
    script: PathBuf,
}

impl Server {
    fn start() -> Server {
        let dir = tempfile::tempdir().unwrap();
        let socket = dir.path().join("sock");
        let script = dir.path().join("aibox-agent-signal");
        fs::copy(
            format!(
                "{}/src/templates/aibox-agent-signal.sh",
                env!("CARGO_MANIFEST_DIR")
            ),
            &script,
        )
        .unwrap();
        let mut s = Server {
            dir,
            socket,
            pane: String::new(),
            env_tmux: String::new(),
            script,
        };
        let ok = s
            .tmux(&["new-session", "-d", "-x", "80", "-y", "24", "sleep 600"])
            .status
            .success();
        assert!(ok, "cannot start a private tmux server");
        s.pane = s.out(&["display-message", "-p", "#{pane_id}"]);
        let pid = s.out(&["display-message", "-p", "#{pid}"]);
        s.env_tmux = format!("{},{},0", s.socket.display(), pid);
        s
    }
    fn tmux(&self, args: &[&str]) -> std::process::Output {
        Command::new("tmux")
            .arg("-S")
            .arg(&self.socket)
            .args(args)
            .env_remove("TMUX")
            .output()
            .unwrap()
    }
    fn out(&self, args: &[&str]) -> String {
        String::from_utf8_lossy(&self.tmux(args).stdout)
            .trim()
            .to_string()
    }
    fn opt(&self, name: &str) -> String {
        self.out(&["show-option", "-pqv", "-t", &self.pane, name])
    }
    fn signal(&self, harness: &str, state: &str, stdin: &[u8]) -> i32 {
        let mut child = Command::new("bash")
            .arg(&self.script)
            .args([state, "--harness", harness, "--hook-input"])
            .env("TMUX", &self.env_tmux)
            .env("TMUX_PANE", &self.pane)
            .env("HOME", self.dir.path())
            .stdin(Stdio::piped())
            .stdout(Stdio::null())
            .stderr(Stdio::null())
            .spawn()
            .unwrap();
        // The helper may stop reading early; a broken pipe is fine.
        let _ = child.stdin.take().unwrap().write_all(stdin);
        child.wait().unwrap().code().unwrap_or(-1)
    }
}

impl Drop for Server {
    fn drop(&mut self) {
        let _ = self.tmux(&["kill-server"]);
    }
}

fn cases() -> Vec<Value> {
    let path = Path::new(env!("CARGO_MANIFEST_DIR"))
        .join("tests/fixtures/attention/hook-input-cases.json");
    serde_json::from_str(&fs::read_to_string(path).unwrap()).unwrap()
}

/// Replays every case. `mutate` lets the negative control corrupt the input.
fn replay(mutate: impl Fn(&str) -> String) -> Vec<String> {
    let mut failures = Vec::new();
    for case in cases() {
        let id = case["id"].as_str().unwrap().to_string();
        let harness = case["harness"].as_str().unwrap().to_string();
        let server = Server::start();
        for (i, step) in case["steps"].as_array().unwrap().iter().enumerate() {
            let state = step["state"].as_str().unwrap();
            let stdin = mutate(step["stdin"].as_str().unwrap());
            let exp = &step["expected"];
            // A marker timestamp shows whether the signal stored anything.
            server.tmux(&["set-option", "-p", "-t", &server.pane, UPDATED, "1"]);
            let code = server.signal(&harness, state, stdin.as_bytes());
            let got_state = server.opt(OPT);
            let got_bg = server.opt(BG) == "1";
            let stored = server.opt(UPDATED) != "1";
            let want_state = exp["state"].as_str().unwrap();
            if code != 0
                || got_state != want_state
                || got_bg != exp["background"].as_bool().unwrap()
                || stored != exp["stored"].as_bool().unwrap()
            {
                failures.push(format!(
                    "{id} step {i}: exit {code}, state {got_state:?} (want {want_state}), background {got_bg}, stored {stored}"
                ));
            }
        }
    }
    failures
}

#[test]
fn v1_hook_input_cases_replay() {
    if !tmux_available() {
        eprintln!("tmux is not installed; skipped");
        return;
    }
    let failures = replay(|s| s.to_string());
    assert!(failures.is_empty(), "{}", failures.join("\n"));
}

#[test]
fn negative_control_without_background_tasks_the_cases_fail() {
    if !tmux_available() {
        return;
    }
    // Hiding the member must make the cases that expect `working` fail; if
    // this passed, the replay above would prove nothing.
    let failures = replay(|s| s.replace("background_tasks", "other_tasks"));
    assert!(
        failures.iter().any(|f| f.contains("shell-then-finished"))
            && failures.iter().any(|f| f.contains("idle-reminder-ignored")),
        "negative control did not fail: {failures:?}"
    );
}

#[test]
fn huge_and_empty_payloads_behave_as_before() {
    if !tmux_available() {
        return;
    }
    let server = Server::start();
    // A running shell hidden behind more than 1 MiB of padding is not read.
    let mut huge = String::from("{\"pad\": \"");
    huge.push_str(&"x".repeat(1 << 21));
    huge.push_str("\", \"background_tasks\": [{\"type\": \"shell\", \"status\": \"running\"}]}");
    assert_eq!(server.signal("claude", "done", huge.as_bytes()), 0);
    assert_eq!(server.opt(OPT), "done");
    assert_eq!(server.opt(BG), "");
    // Empty input and a non-object payload.
    for input in ["", "[]", "null", "\u{0}\u{1}", "{\"background_tasks\": 1}"] {
        assert_eq!(server.signal("claude", "done", input.as_bytes()), 0);
        assert_eq!(server.opt(OPT), "done", "input {input:?}");
    }
}

#[test]
fn without_a_tmux_server_the_hook_still_exits_zero() {
    let dir = tempfile::tempdir().unwrap();
    let script = dir.path().join("sig");
    fs::copy(
        format!(
            "{}/src/templates/aibox-agent-signal.sh",
            env!("CARGO_MANIFEST_DIR")
        ),
        &script,
    )
    .unwrap();
    let status = Command::new("bash")
        .arg(&script)
        .args(["done", "--harness", "claude", "--hook-input"])
        .env_remove("TMUX")
        .stdin(Stdio::null())
        .status()
        .unwrap();
    assert_eq!(status.code(), Some(0));
}
