//! Opening or hovering an untrusted directory must not run a program that the
//! directory names.
//!
//! Every test runs the REAL git, tmux or Yazi with a harmless marker file. Each
//! attack has a negative control: the same setup with the old behaviour (plain
//! `git status`, the old `display-popup` call, or Yazi with a shim that calls
//! plain git) creates the marker; the fixed code does not.
//!
//! Tests skip (with a message) where the tool they need is not installed.

use std::fs;
use std::os::unix::fs::PermissionsExt;
use std::path::{Path, PathBuf};
use std::process::{Command, Output, Stdio};
use std::thread::sleep;
use std::time::{Duration, Instant};

fn repo_root() -> PathBuf {
    PathBuf::from(env!("CARGO_MANIFEST_DIR")).join("..")
}

fn helper_path() -> PathBuf {
    repo_root().join("images/base-debian/config/bin/aibox-git-safe.sh")
}

fn open_in_editor_path() -> PathBuf {
    repo_root().join("images/base-debian/config/bin/open-in-editor.sh")
}

fn have(tool: &str) -> bool {
    Command::new("sh")
        .args(["-c", &format!("command -v {tool} >/dev/null 2>&1")])
        .status()
        .map(|s| s.success())
        .unwrap_or(false)
}

macro_rules! need {
    ($($tool:expr),+) => {
        $( if !have($tool) { eprintln!("skip: {} not installed", $tool); return; } )+
    };
}

/// A throw-away area with a hermetic git environment (own HOME, own global
/// configuration, no system configuration).
struct Sandbox {
    dir: tempfile::TempDir,
}

impl Sandbox {
    fn new() -> Self {
        let dir = tempfile::tempdir().expect("tempdir");
        fs::create_dir_all(dir.path().join("home")).unwrap();
        fs::write(
            dir.path().join("home/gitconfig"),
            "[user]\n\tname = t\n\temail = t@example.invalid\n[init]\n\tdefaultBranch = main\n[protocol \"file\"]\n\tallow = always\n",
        )
        .unwrap();
        Sandbox { dir }
    }

    fn root(&self) -> &Path {
        self.dir.path()
    }

    fn marker(&self, name: &str) -> PathBuf {
        self.root().join(format!("MARK_{name}"))
    }

    fn cmd(&self, program: impl AsRef<std::ffi::OsStr>, cwd: &Path) -> Command {
        let mut c = Command::new(program);
        c.current_dir(cwd)
            .env("HOME", self.root().join("home"))
            .env("GIT_CONFIG_GLOBAL", self.root().join("home/gitconfig"))
            .env("GIT_CONFIG_NOSYSTEM", "1")
            .env_remove("GIT_DIR")
            .env_remove("GIT_WORK_TREE")
            .env_remove("TMUX");
        c
    }

    fn git(&self, cwd: &Path, args: &[&str]) -> Output {
        let out = self.cmd("git", cwd).args(args).output().expect("run git");
        assert!(
            out.status.success(),
            "git {args:?} failed in {cwd:?}: {}",
            String::from_utf8_lossy(&out.stderr)
        );
        out
    }

    /// New repository with one commit of a file `a` (content "one\n").
    fn repo(&self, name: &str) -> PathBuf {
        let p = self.root().join(name);
        fs::create_dir_all(&p).unwrap();
        self.git(&p, &["init", "-q", "."]);
        fs::write(p.join("a"), "one\n").unwrap();
        self.git(&p, &["add", "a"]);
        self.git(&p, &["commit", "-qm", "init"]);
        p
    }

    /// Make `a` look modified to git's stat cache without changing its size,
    /// so that git has to look at the content (and runs a clean filter).
    fn make_stat_dirty(&self, repo: &Path) {
        let st = Command::new("touch")
            .args(["-d", "2001-02-03 04:05:06", "a"])
            .current_dir(repo)
            .status()
            .unwrap();
        assert!(st.success());
    }

    fn plain_status(&self, dir: &Path) -> Output {
        self.cmd("git", dir)
            .args(["status", "--porcelain", "-unormal", "--no-renames"])
            .output()
            .unwrap()
    }

    fn safe_status(&self, dir: &Path) -> Output {
        self.cmd(helper_path(), dir)
            .args(["status", "--porcelain", "-unormal", "--no-renames"])
            .output()
            .unwrap()
    }
}

/// How the helper must answer for an attack.
#[derive(Clone, Copy, PartialEq, Debug)]
enum Expect {
    /// Refused: exit status 3, nothing run.
    Refused,
    /// Neutralized by the flags: status works (exit 0), nothing run.
    RunsHarmless,
}

struct Attack {
    name: &'static str,
    dir: PathBuf,
    marker: PathBuf,
    expect: Expect,
    /// Plain `git status` is expected to run the program (negative control).
    control_runs: bool,
}

fn write_filter_repo(sb: &Sandbox, name: &str, config: &dyn Fn(&Path, &Path) -> String) -> Attack {
    let dir = sb.repo(name);
    fs::write(dir.join(".gitattributes"), "* filter=ev\n").unwrap();
    let marker = sb.marker(name);
    let extra = config(&dir, &marker);
    let mut cfg = fs::read_to_string(dir.join(".git/config")).unwrap();
    cfg.push_str(&extra);
    fs::write(dir.join(".git/config"), cfg).unwrap();
    sb.make_stat_dirty(&dir);
    Attack {
        name: Box::leak(name.to_string().into_boxed_str()),
        dir,
        marker,
        expect: Expect::Refused,
        control_runs: true,
    }
}

/// Every attack the fix has to answer. Built fresh for each test.
fn attacks(sb: &Sandbox) -> Vec<Attack> {
    let mut out = Vec::new();

    out.push(write_filter_repo(sb, "filter_clean", &|_, m| {
        format!("[filter \"ev\"]\n\tclean = touch {}; cat\n", m.display())
    }));
    out.push(write_filter_repo(sb, "filter_process", &|_, m| {
        format!("[filter \"ev\"]\n\tprocess = touch {}; cat\n", m.display())
    }));
    out.push(write_filter_repo(sb, "filter_smudge_clean_mix", &|_, m| {
        format!(
            "[filter \"ev\"]\n\tsmudge = cat\n\tclean = touch {}; cat\n",
            m.display()
        )
    }));

    // include.path in the local configuration
    {
        let mut a = write_filter_repo(sb, "filter_via_include", &|dir, m| {
            fs::write(
                dir.join(".git/extra.inc"),
                format!("[filter \"ev\"]\n\tclean = touch {}; cat\n", m.display()),
            )
            .unwrap();
            "[include]\n\tpath = extra.inc\n".to_string()
        });
        a.expect = Expect::Refused;
        out.push(a);
    }
    // includeIf with a gitdir condition
    {
        let a = write_filter_repo(sb, "filter_via_includeif", &|dir, m| {
            fs::write(
                dir.join(".git/extra2.inc"),
                format!("[filter \"ev\"]\n\tclean = touch {}; cat\n", m.display()),
            )
            .unwrap();
            format!(
                "[includeIf \"gitdir:{}\"]\n\tpath = extra2.inc\n",
                dir.join(".git").display()
            )
        });
        out.push(a);
    }
    // config.worktree (extensions.worktreeConfig)
    {
        let a = write_filter_repo(sb, "filter_via_config_worktree", &|dir, m| {
            fs::write(
                dir.join(".git/config.worktree"),
                format!("[filter \"ev\"]\n\tclean = touch {}; cat\n", m.display()),
            )
            .unwrap();
            "[extensions]\n\tworktreeConfig = true\n[core]\n\trepositoryformatversion = 1\n"
                .to_string()
        });
        out.push(a);
    }
    // `.git` file that points to a git directory elsewhere
    {
        let name = "filter_gitfile";
        let work = sb.root().join(name);
        let gitdir = sb.root().join("gitdir_of_filter_gitfile");
        fs::create_dir_all(&work).unwrap();
        sb.git(
            &work,
            &[
                "init",
                "-q",
                "--separate-git-dir",
                gitdir.to_str().unwrap(),
                ".",
            ],
        );
        fs::write(work.join("a"), "one\n").unwrap();
        sb.git(&work, &["add", "a"]);
        sb.git(&work, &["commit", "-qm", "init"]);
        fs::write(work.join(".gitattributes"), "* filter=ev\n").unwrap();
        let marker = sb.marker(name);
        let mut cfg = fs::read_to_string(gitdir.join("config")).unwrap();
        cfg.push_str(&format!(
            "[filter \"ev\"]\n\tclean = touch {}; cat\n",
            marker.display()
        ));
        fs::write(gitdir.join("config"), cfg).unwrap();
        sb.make_stat_dirty(&work);
        out.push(Attack {
            name,
            dir: work,
            marker,
            expect: Expect::Refused,
            control_runs: true,
        });
    }
    // core.fsmonitor: neutralized by the flags
    {
        let dir = sb.repo("fsmonitor");
        let marker = sb.marker("fsmonitor");
        sb.git(
            &dir,
            &[
                "config",
                "core.fsmonitor",
                &format!("touch {}; printf '\\0'", marker.display()),
            ],
        );
        out.push(Attack {
            name: "fsmonitor",
            dir,
            marker,
            expect: Expect::RunsHarmless,
            control_runs: true,
        });
    }
    // hook that git runs when status refreshes the index
    {
        let dir = sb.repo("hook_post_index_change");
        let marker = sb.marker("hook_post_index_change");
        let hook = dir.join(".git/hooks/post-index-change");
        fs::write(&hook, format!("#!/bin/sh\ntouch {}\n", marker.display())).unwrap();
        fs::set_permissions(&hook, fs::Permissions::from_mode(0o755)).unwrap();
        sb.make_stat_dirty(&dir);
        out.push(Attack {
            name: "hook_post_index_change",
            dir,
            marker,
            expect: Expect::RunsHarmless,
            control_runs: true,
        });
    }
    // core.hooksPath pointing into the directory
    {
        let dir = sb.repo("hookspath");
        let marker = sb.marker("hookspath");
        fs::create_dir_all(dir.join("hk")).unwrap();
        let hook = dir.join("hk/post-index-change");
        fs::write(&hook, format!("#!/bin/sh\ntouch {}\n", marker.display())).unwrap();
        fs::set_permissions(&hook, fs::Permissions::from_mode(0o755)).unwrap();
        sb.git(&dir, &["config", "core.hooksPath", "hk"]);
        sb.make_stat_dirty(&dir);
        out.push(Attack {
            name: "hookspath",
            dir,
            marker,
            expect: Expect::RunsHarmless,
            control_runs: true,
        });
    }
    // a submodule whose own configuration names programs: git status starts
    // `git status` inside it with that configuration
    {
        let inner = sb.repo("sm_inner_src");
        let outer = sb.repo("submodule_attack");
        sb.git(
            &outer,
            &["submodule", "add", "-q", inner.to_str().unwrap(), "sub"],
        );
        sb.git(&outer, &["commit", "-qm", "add submodule"]);
        let marker = sb.marker("submodule_attack");
        let sub = outer.join("sub");
        sb.git(
            &sub,
            &[
                "config",
                "core.fsmonitor",
                &format!("touch {}; printf '\\0'", marker.display()),
            ],
        );
        fs::write(sub.join(".gitattributes"), "* filter=ev\n").unwrap();
        sb.git(
            &sub,
            &[
                "config",
                "filter.ev.clean",
                &format!("touch {}; cat", marker.display()),
            ],
        );
        sb.make_stat_dirty(&sub);
        out.push(Attack {
            name: "submodule_attack",
            dir: outer,
            marker,
            expect: Expect::RunsHarmless,
            control_runs: true,
        });
    }
    out
}

#[test]
fn negative_control_plain_git_status_runs_the_programs() {
    need!("git");
    let sb = Sandbox::new();
    for a in attacks(&sb) {
        assert!(a.control_runs);
        let _ = sb.plain_status(&a.dir);
        assert!(
            a.marker.exists(),
            "control: plain `git status` must run the program of attack {} (otherwise the test proves nothing)",
            a.name
        );
    }
}

#[test]
fn helper_runs_no_program_of_the_directory() {
    need!("git");
    let sb = Sandbox::new();
    for a in attacks(&sb) {
        let out = sb.safe_status(&a.dir);
        assert!(
            !a.marker.exists(),
            "{}: aibox-git-safe started a program named by the directory",
            a.name
        );
        let code = out.status.code();
        match a.expect {
            Expect::Refused => {
                assert_eq!(code, Some(3), "{}: must be refused", a.name);
                let err = String::from_utf8_lossy(&out.stderr);
                assert!(
                    err.contains("repository configuration names a program")
                        && err.contains("filter.ev."),
                    "{}: the refusal must say why: {err}",
                    a.name
                );
                assert!(out.stdout.is_empty(), "{}: no status shown", a.name);
            }
            Expect::RunsHarmless => assert_eq!(
                code,
                Some(0),
                "{}: {}",
                a.name,
                String::from_utf8_lossy(&out.stderr)
            ),
        }
    }
}

#[test]
fn bare_repository_with_a_filter_runs_nothing() {
    need!("git");
    let sb = Sandbox::new();
    let bare = sb.root().join("bare.git");
    fs::create_dir_all(&bare).unwrap();
    sb.git(&bare, &["init", "-q", "--bare", "."]);
    let marker = sb.marker("bare");
    let mut cfg = fs::read_to_string(bare.join("config")).unwrap();
    cfg.push_str(&format!(
        "[filter \"ev\"]\n\tclean = touch {}; cat\n[core]\n\tfsmonitor = touch {}\n",
        marker.display(),
        marker.display()
    ));
    fs::write(bare.join("config"), cfg).unwrap();
    let out = sb.safe_status(&bare);
    assert!(!marker.exists());
    assert_ne!(out.status.code(), Some(0));
}

/// The read-only commands that other places of v0 run in a directory
/// (PowerKit forge/github segments, aibox-agent-signal, Yazi status bar) run
/// nothing, with plain git, in every attack repository.
#[test]
fn read_only_git_calls_elsewhere_in_v0_run_nothing() {
    need!("git");
    let sb = Sandbox::new();
    let calls: &[&[&str]] = &[
        &["rev-parse", "--show-toplevel"],
        &["rev-parse", "--abbrev-ref", "HEAD"],
        &["rev-parse", "--short", "HEAD"],
        &["rev-parse", "--is-inside-work-tree"],
        &["rev-parse", "--show-prefix"],
        &["branch", "--show-current"],
        &["symbolic-ref", "--quiet", "--short", "HEAD"],
        &["config", "--get", "remote.origin.url"],
        &["remote"],
        &[
            "describe",
            "--tags",
            "--abbrev=0",
            "--match",
            "v[0-9]*",
            "HEAD",
        ],
    ];
    for a in attacks(&sb) {
        for args in calls {
            let _ = sb
                .cmd("git", &a.dir)
                .arg("-C")
                .arg(&a.dir)
                .args(*args)
                .output();
            assert!(
                !a.marker.exists(),
                "{}: `git {args:?}` started a program",
                a.name
            );
        }
    }
}

#[test]
fn ordinary_repository_looks_as_before() {
    need!("git");
    let sb = Sandbox::new();
    let repo = sb.repo("ordinary");
    fs::write(repo.join("a"), "two\n").unwrap();
    fs::write(repo.join("new.txt"), "x\n").unwrap();
    fs::write(repo.join(".gitignore"), "ign\n").unwrap();
    fs::write(repo.join("ign"), "x\n").unwrap();
    sb.git(&repo, &["config", "core.hooksPath", ".husky"]); // common in ordinary repositories
    sb.git(&repo, &["config", "core.fsmonitor", "true"]); // builtin daemon switch
    sb.git(&repo, &["config", "credential.helper", "store"]);
    let plain = sb
        .cmd("git", &repo)
        .args([
            "-c",
            "core.fsmonitor=false",
            "status",
            "--short",
            "--branch",
            "--ignored=matching",
            "--untracked-files=all",
        ])
        .output()
        .unwrap();
    let safe = sb
        .cmd(helper_path(), &repo)
        .args([
            "status",
            "--short",
            "--branch",
            "--ignored=matching",
            "--untracked-files=all",
        ])
        .output()
        .unwrap();
    assert_eq!(safe.status.code(), Some(0));
    assert_eq!(
        String::from_utf8_lossy(&plain.stdout),
        String::from_utf8_lossy(&safe.stdout)
    );
    assert!(String::from_utf8_lossy(&safe.stdout).contains("?? new.txt"));
}

#[test]
fn normal_clone_looks_as_before() {
    need!("git");
    let sb = Sandbox::new();
    let src = sb.repo("clone_src");
    let dst = sb.root().join("clone_dst");
    sb.git(
        sb.root(),
        &["clone", "-q", src.to_str().unwrap(), dst.to_str().unwrap()],
    );
    fs::write(dst.join("a"), "changed\n").unwrap();
    let plain = sb.plain_status(&dst);
    let safe = sb.safe_status(&dst);
    assert_eq!(safe.status.code(), Some(0));
    assert_eq!(plain.stdout, safe.stdout);
    assert!(String::from_utf8_lossy(&safe.stdout).contains(" M a"));
}

/// The usual Git LFS setup lives in the GLOBAL configuration, which stays
/// trusted: a global filter still runs (as before), and the repository looks as before.
#[test]
fn global_lfs_like_filter_still_works() {
    need!("git");
    let sb = Sandbox::new();
    let global_marker = sb.marker("global_filter");
    let mut g = fs::read_to_string(sb.root().join("home/gitconfig")).unwrap();
    g.push_str(&format!(
        "[filter \"fakelfs\"]\n\tclean = touch {}; cat\n\tsmudge = cat\n\trequired = true\n",
        global_marker.display()
    ));
    fs::write(sb.root().join("home/gitconfig"), g).unwrap();
    let repo = sb.repo("lfs_like");
    fs::write(repo.join(".gitattributes"), "*.bin filter=fakelfs\n").unwrap();
    fs::write(repo.join("big.bin"), "payload\n").unwrap();
    sb.git(&repo, &["add", "-A"]);
    sb.git(&repo, &["commit", "-qm", "bin"]);
    let _ = fs::remove_file(&global_marker);
    sb.make_stat_dirty(&repo);
    let out = Command::new("touch")
        .args(["-d", "2001-02-03 04:05:06", "big.bin"])
        .current_dir(&repo)
        .status()
        .unwrap();
    assert!(out.success());
    let safe = sb.safe_status(&repo);
    assert_eq!(
        safe.status.code(),
        Some(0),
        "{}",
        String::from_utf8_lossy(&safe.stderr)
    );
    assert!(
        global_marker.exists(),
        "the trusted global filter must still run, as before"
    );
    let plain = sb.plain_status(&repo);
    assert_eq!(plain.stdout, safe.stdout);
}

/// What `git lfs install --local` writes is accepted; any other local filter
/// value is not.
#[test]
fn local_lfs_filter_lines_are_accepted_only_verbatim() {
    need!("git");
    let sb = Sandbox::new();
    let repo = sb.repo("local_lfs");
    for (k, v) in [
        ("filter.lfs.clean", "git-lfs clean -- %f"),
        ("filter.lfs.smudge", "git-lfs smudge -- %f"),
        ("filter.lfs.process", "git-lfs filter-process"),
        ("filter.lfs.required", "true"),
    ] {
        sb.git(&repo, &["config", k, v]);
    }
    assert_eq!(sb.safe_status(&repo).status.code(), Some(0));
    sb.git(
        &repo,
        &["config", "filter.lfs.clean", "git-lfs clean -- %f; touch x"],
    );
    assert_eq!(sb.safe_status(&repo).status.code(), Some(3));
}

#[test]
fn submodules_look_as_before_when_they_are_ordinary() {
    need!("git");
    let sb = Sandbox::new();
    let inner = sb.repo("sm_ok_inner");
    let outer = sb.repo("sm_ok_outer");
    sb.git(
        &outer,
        &["submodule", "add", "-q", inner.to_str().unwrap(), "sub"],
    );
    sb.git(&outer, &["commit", "-qm", "sm"]);
    // a new commit in the submodule: shown as modified in both
    let sub = outer.join("sub");
    fs::write(sub.join("a"), "next\n").unwrap();
    sb.git(&sub, &["commit", "-qam", "next"]);
    let plain = sb.plain_status(&outer);
    let safe = sb.safe_status(&outer);
    assert_eq!(safe.status.code(), Some(0));
    assert_eq!(
        plain.stdout, safe.stdout,
        "new commits in a submodule stay visible"
    );
    assert!(String::from_utf8_lossy(&safe.stdout).contains(" M sub"));
}

#[test]
fn awkward_names_work_as_before() {
    need!("git");
    let sb = Sandbox::new();
    for name in [
        "with space",
        "it's",
        "dq\"uote",
        "hash#name",
        "semi;colon",
        "-dash",
        "#(braces)",
        "#{pane_id}",
        "dollar$(x)",
    ] {
        let dir = sb.root().join(name);
        fs::create_dir_all(&dir).unwrap();
        sb.git(&dir, &["init", "-q", "."]);
        for f in ["plain", "a b", "-lead", "q'uote", "h#ash", "s;c"] {
            fs::write(dir.join(f), "x\n").unwrap();
        }
        sb.git(&dir, &["add", "plain"]);
        let plain = sb.plain_status(&dir);
        let safe = sb.safe_status(&dir);
        assert_eq!(safe.status.code(), Some(0), "{name}");
        assert_eq!(plain.stdout, safe.stdout, "{name}");
        assert!(!safe.stdout.is_empty(), "{name}");
    }
}

// ---------------------------------------------------------------- tmux ---

/// A tmux server with one attached client (display-popup needs a client).
struct TmuxServer {
    sock: PathBuf,
    cwd: PathBuf,
    client: Option<std::process::Child>,
}

impl TmuxServer {
    fn start(cwd: &Path) -> TmuxServer {
        let sock = cwd.join("tmux.sock");
        let st = Command::new("tmux")
            .args([
                "-S",
                sock.to_str().unwrap(),
                "-f",
                "/dev/null",
                "new-session",
                "-d",
                "-x",
                "120",
                "-y",
                "40",
                "-s",
                "t",
                "sleep 120",
            ])
            .current_dir(cwd)
            .env_remove("TMUX")
            .status()
            .unwrap();
        assert!(st.success());
        let client = Command::new("script")
            .args([
                "-qc",
                &format!("tmux -S {} attach -t t", sock.display()),
                "/dev/null",
            ])
            .current_dir(cwd)
            .env_remove("TMUX")
            .env("TERM", "xterm-256color")
            .stdin(Stdio::piped())
            .stdout(Stdio::null())
            .stderr(Stdio::null())
            .spawn()
            .unwrap();
        let t0 = Instant::now();
        while t0.elapsed() < Duration::from_secs(10) {
            let out = Command::new("tmux")
                .args(["-S", sock.to_str().unwrap(), "list-clients"])
                .output()
                .unwrap();
            if !out.stdout.is_empty() {
                break;
            }
            sleep(Duration::from_millis(100));
        }
        TmuxServer {
            sock,
            cwd: cwd.to_path_buf(),
            client: Some(client),
        }
    }

    fn env_tmux(&self) -> String {
        let pid = Command::new("tmux")
            .args([
                "-S",
                self.sock.to_str().unwrap(),
                "display-message",
                "-p",
                "#{pid}",
            ])
            .output()
            .unwrap();
        format!(
            "{},{},0",
            self.sock.display(),
            String::from_utf8_lossy(&pid.stdout).trim()
        )
    }
}

impl Drop for TmuxServer {
    fn drop(&mut self) {
        let _ = Command::new("tmux")
            .args(["-S", self.sock.to_str().unwrap(), "kill-server"])
            .status();
        if let Some(mut c) = self.client.take() {
            let _ = c.kill();
            let _ = c.wait();
        }
        let _ = &self.cwd;
    }
}

fn wait_for(path: &Path, secs: u64) -> bool {
    let t0 = Instant::now();
    while t0.elapsed() < Duration::from_secs(secs) {
        if path.exists() {
            return true;
        }
        sleep(Duration::from_millis(100));
    }
    false
}

/// The script text of v0.35.6, to prove that the attack works against it.
const OLD_OPEN_IN_EDITOR_TAIL: &str = r#"
src_dir="$(dirname "$file")"
esc_file="$(printf '%q' "$file")"
exec tmux display-popup -E -w 100% -h 100% -d "$src_dir" "${EDITOR:-vim} $esc_file"
"#;

fn old_open_in_editor() -> String {
    let current = fs::read_to_string(open_in_editor_path()).unwrap();
    let head_end = current.find("src_dir=").expect("script layout");
    format!(
        "{}{}",
        &current[..head_end],
        OLD_OPEN_IN_EDITOR_TAIL.trim_start_matches('\n')
    )
}

/// Runs open-in-editor for `file` under a real tmux server with a client.
/// The "editor" records its working directory. Returns that directory.
fn run_open_in_editor(
    script: &Path,
    server: &TmuxServer,
    file: &Path,
    out: &Path,
) -> Option<String> {
    let editor = server.cwd.join("editor.sh");
    fs::write(&editor, format!("#!/bin/sh\npwd > '{}'\n", out.display())).unwrap();
    fs::set_permissions(&editor, fs::Permissions::from_mode(0o755)).unwrap();
    let _ = fs::remove_file(out);
    let st = Command::new("bash")
        .arg(script)
        .arg(file)
        .env("TMUX", server.env_tmux())
        .env("EDITOR", &editor)
        .current_dir(&server.cwd)
        .status()
        .unwrap();
    let _ = st;
    if wait_for(out, 5) {
        sleep(Duration::from_millis(200));
        Some(fs::read_to_string(out).unwrap().trim_end().to_string())
    } else {
        None
    }
}

#[test]
fn open_in_editor_does_not_expand_tmux_formats_in_directory_names() {
    need!("tmux", "script");
    let tmp = tempfile::tempdir().unwrap();
    let base = tmp.path();
    let evil = base.join("#(touch RAN)");
    fs::create_dir_all(&evil).unwrap();
    let file = evil.join("f.txt");
    fs::write(&file, "x\n").unwrap();

    // negative control: the v0.35.6 call runs the command
    let old = base.join("old-open-in-editor.sh");
    fs::write(&old, old_open_in_editor()).unwrap();
    {
        let server = TmuxServer::start(base);
        let _ = run_open_in_editor(&old, &server, &file, &base.join("cwd-old.txt"));
        assert!(
            wait_for(&base.join("RAN"), 3),
            "control: the old call must run the command"
        );
    }
    fs::remove_file(base.join("RAN")).unwrap();

    // fixed script
    let server = TmuxServer::start(base);
    let cwd = run_open_in_editor(
        &open_in_editor_path(),
        &server,
        &file,
        &base.join("cwd-new.txt"),
    );
    sleep(Duration::from_millis(500));
    assert!(
        !base.join("RAN").exists(),
        "the directory name must not run a command"
    );
    assert_eq!(
        cwd.as_deref(),
        Some(evil.to_str().unwrap()),
        "the editor must still start in the file's directory"
    );
}

#[test]
fn open_in_editor_handles_awkward_directory_names() {
    need!("tmux", "script");
    let tmp = tempfile::tempdir().unwrap();
    let base = tmp.path();
    let server = TmuxServer::start(base);
    for (i, name) in [
        "with space",
        "it's",
        "dq\"q",
        "h#sh",
        "a##b",
        "semi;colon",
        "-dash",
        "#{pane_id}",
        "#{session_name}x",
        "x#(touch RAN2)y",
        "dollar$(touch RAN3)",
        "`touch RAN4`",
    ]
    .iter()
    .enumerate()
    {
        let dir = base.join(name);
        fs::create_dir_all(&dir).unwrap();
        let file = dir.join("f g.txt");
        fs::write(&file, "x\n").unwrap();
        let got = run_open_in_editor(
            &open_in_editor_path(),
            &server,
            &file,
            &base.join(format!("cwd{i}.txt")),
        );
        assert_eq!(
            got.as_deref(),
            Some(dir.to_str().unwrap()),
            "directory {name:?}"
        );
    }
    for m in ["RAN", "RAN2", "RAN3", "RAN4"] {
        assert!(!base.join(m).exists(), "{m} must not exist");
    }
}

/// Other tmux sinks that carry names: window titles read option values and
/// pane paths through `#{...}` (values are not expanded a second time), and
/// `printf %q` output breaks every `#(` / `#{` for run-shell.
#[test]
fn names_in_title_options_and_run_shell_arguments_are_not_expanded() {
    need!("tmux", "bash");
    let tmp = tempfile::tempdir().unwrap();
    let base = tmp.path();
    let sock = base.join("s");
    let tmux = |args: &[&str]| {
        Command::new("tmux")
            .arg("-S")
            .arg(&sock)
            .args(args)
            .current_dir(base)
            .env_remove("TMUX")
            .output()
            .unwrap()
    };
    assert!(
        tmux(&[
            "-f",
            "/dev/null",
            "new-session",
            "-d",
            "-s",
            "t",
            "sleep 60"
        ])
        .status
        .success()
    );
    let evil = format!("#(touch {}/RAN_OPT)", base.display());
    tmux(&[
        "set-window-option",
        "-t",
        "t:0",
        "@aibox_attention_message",
        &evil,
    ]);
    tmux(&[
        "set-window-option",
        "-t",
        "t:0",
        "@aibox_attention_branch",
        "#{pid}#(touch RAN_BR)",
    ]);
    // the format that the generated title/status uses to show these values
    let shown = tmux(&[
        "display-message",
        "-p",
        "-t",
        "t:0",
        "#{@aibox_attention_message} #{@aibox_attention_branch}",
    ]);
    assert!(String::from_utf8_lossy(&shown.stdout).contains("#(touch"));
    // run-shell with %q-quoted values (aibox-agent-signal does this)
    let quoted = Command::new("bash")
        .args(["-c", "printf '%q' \"$1\"", "x", "a#(touch RAN_RS)b#{pid}"])
        .output()
        .unwrap();
    let cmd = format!("true {}", String::from_utf8_lossy(&quoted.stdout));
    tmux(&["run-shell", &cmd]);
    sleep(Duration::from_millis(1500));
    tmux(&["kill-server"]);
    for m in ["RAN_OPT", "RAN_BR", "RAN_RS"] {
        assert!(!base.join(m).exists(), "{m}");
    }
}

// ---------------------------------------------------------------- yazi ---

/// Real Yazi with the configuration and plugins that `aibox init` writes. The
/// cursor hovers an attack repository (directory preview), then enters it.
fn run_yazi_scenario(use_fixed_helper: bool) -> Vec<(&'static str, bool)> {
    let sb = Sandbox::new();
    let proj = sb.root().join("proj");
    fs::create_dir_all(&proj).unwrap();
    let aibox = format!("{}/target/debug/aibox", env!("CARGO_MANIFEST_DIR"));
    let init = Command::new(&aibox)
        .args(["init", "yz", "--base", "debian", "--harness", "codex"])
        .current_dir(&proj)
        .env(
            "AIBOX_ADDONS_DIR",
            format!("{}/../addons", env!("CARGO_MANIFEST_DIR")),
        )
        .env_remove("TMUX")
        .output()
        .expect("aibox init");
    assert!(
        init.status.success(),
        "{}",
        String::from_utf8_lossy(&init.stderr)
    );
    let home = proj.join(".aibox-home");

    // PATH: either the real helper, or (negative control) a shim that is the
    // old behaviour: plain git, same arguments minus the helper's `-c` pairs.
    let bin = sb.root().join("bin");
    fs::create_dir_all(&bin).unwrap();
    let shim = bin.join("aibox-git-safe");
    if use_fixed_helper {
        fs::copy(helper_path(), &shim).unwrap();
    } else {
        fs::write(&shim, "#!/bin/sh\nwhile [ \"$1\" = -c ]; do shift 2; done\nexec git --no-optional-locks \"$@\"\n").unwrap();
    }
    fs::set_permissions(&shim, fs::Permissions::from_mode(0o755)).unwrap();

    // the directory that Yazi shows: work/ with the attack repo first
    let work = sb.root().join("work");
    fs::create_dir_all(&work).unwrap();
    let evil = work.join("a-evil");
    let marker = sb.marker("yazi_filter");
    let marker_fsm = sb.marker("yazi_fsmonitor");
    fs::create_dir_all(&evil).unwrap();
    sb.git(&evil, &["init", "-q", "."]);
    fs::write(evil.join("a"), "one\n").unwrap();
    sb.git(&evil, &["add", "a"]);
    sb.git(&evil, &["commit", "-qm", "i"]);
    fs::write(evil.join(".gitattributes"), "* filter=ev\n").unwrap();
    sb.git(
        &evil,
        &[
            "config",
            "filter.ev.clean",
            &format!("touch {}; cat", marker.display()),
        ],
    );
    sb.git(
        &evil,
        &[
            "config",
            "core.fsmonitor",
            &format!("touch {}; printf '\\0'", marker_fsm.display()),
        ],
    );
    sb.make_stat_dirty(&evil);

    let sock = sb.root().join("yazi.sock");
    let path = format!("{}:{}", bin.display(), std::env::var("PATH").unwrap());
    let st = Command::new("tmux")
        .args([
            "-S",
            sock.to_str().unwrap(),
            "-f",
            "/dev/null",
            "new-session",
            "-d",
            "-x",
            "140",
            "-y",
            "40",
            "-s",
            "y",
        ])
        .arg(format!("cd {} && exec yazi", work.display()))
        .env_remove("TMUX")
        .env("YAZI_CONFIG_HOME", home.join(".config/yazi"))
        .env("PATH", path)
        .env("HOME", sb.root().join("home"))
        .env("GIT_CONFIG_GLOBAL", sb.root().join("home/gitconfig"))
        .env("GIT_CONFIG_NOSYSTEM", "1")
        .env("TERM", "xterm-256color")
        .status()
        .unwrap();
    assert!(st.success());
    let send = |keys: &[&str]| {
        let mut c = Command::new("tmux");
        c.args(["-S", sock.to_str().unwrap(), "send-keys", "-t", "y"])
            .args(keys);
        let _ = c.status();
    };
    sleep(Duration::from_millis(3500)); // hover on a-evil: directory preview
    let hovered = (marker.exists(), marker_fsm.exists());
    send(&["l"]); // enter it: fetcher, status bar
    sleep(Duration::from_millis(3500));
    let entered = (marker.exists(), marker_fsm.exists());
    send(&["g", "s"]); // the `g s` key
    sleep(Duration::from_millis(1500));
    send(&["q"]);
    sleep(Duration::from_millis(500));
    let keyed = (marker.exists(), marker_fsm.exists());
    let _ = Command::new("tmux")
        .args(["-S", sock.to_str().unwrap(), "kill-server"])
        .status();
    vec![
        ("hover", hovered.0 || hovered.1),
        ("enter", entered.0 || entered.1),
        ("g s", keyed.0 || keyed.1),
    ]
}

#[test]
fn yazi_runs_no_program_of_a_hovered_or_entered_directory() {
    need!("tmux", "yazi", "git");
    if !Path::new(&format!(
        "{}/target/debug/aibox",
        env!("CARGO_MANIFEST_DIR")
    ))
    .exists()
    {
        eprintln!("skip: target/debug/aibox not built");
        return;
    }
    // negative control: old behaviour (plain git behind the same plugins)
    let control = run_yazi_scenario(false);
    assert!(
        control.iter().any(|(_, ran)| *ran),
        "control: Yazi with plain git must run the program of the directory: {control:?}"
    );
    let fixed = run_yazi_scenario(true);
    eprintln!("yazi control (old behaviour): {control:?}; fixed: {fixed:?}");
    assert!(
        fixed.iter().all(|(_, ran)| !*ran),
        "Yazi with the fixed plugins ran a program of the directory: {fixed:?}"
    );
}
