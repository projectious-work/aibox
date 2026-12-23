//! `stop`, `delete runtime` and `up` must not touch another project's
//! containers. The engine is the fake one of the e2e tests.

#[allow(dead_code)]
#[path = "e2e/mock_runtime.rs"]
mod mock_runtime;

use std::fs;
use std::path::{Path, PathBuf};
use std::process::{Command, Output};

use mock_runtime::MockRuntime;

const NAME: &str = "shared-name";

struct Setup {
    dir: tempfile::TempDir,
    mock: MockRuntime,
    project: PathBuf,
    other: PathBuf,
    containers: PathBuf,
}

impl Setup {
    fn new() -> Self {
        let dir = tempfile::tempdir().unwrap();
        let project = dir.path().join("project");
        let other = dir.path().join("other");
        let containers = dir.path().join("containers");
        for path in [&project, &other] {
            fs::create_dir_all(path.join(".devcontainer")).unwrap();
            fs::write(
                path.join("aibox.toml"),
                format!(
                    "[aibox]\nversion = \"{}\"\n\n[container]\nname = \"{NAME}\"\n\n\
                     [processkit]\nversion = \"unset\"\n",
                    env!("CARGO_PKG_VERSION")
                ),
            )
            .unwrap();
        }
        fs::create_dir_all(&containers).unwrap();
        Self {
            dir,
            mock: MockRuntime::new(),
            project,
            other,
            containers,
        }
    }

    fn container(&self, name: &str, compose_project: &str, labels: &str, mounts: &str) {
        let dir = self.containers.join(name);
        fs::create_dir_all(&dir).unwrap();
        fs::write(dir.join("project"), compose_project).unwrap();
        fs::write(dir.join("labels"), labels).unwrap();
        fs::write(dir.join("mounts"), mounts).unwrap();
    }

    /// A container as Compose creates it for the project in `directory`.
    fn composed(&self, name: &str, compose_project: &str, directory: &Path) {
        let working_dir = directory.join(".devcontainer");
        self.container(
            name,
            compose_project,
            &format!(
                r#"{{"com.docker.compose.project":"{compose_project}","com.docker.compose.project.working_dir":"{}"}}"#,
                working_dir.display()
            ),
            "[]",
        );
    }

    /// A container without any label, with one directory mounted at /workspace.
    fn unlabelled(&self, name: &str, source: Option<&Path>) {
        let mounts = source.map_or("[]".to_string(), |source| {
            format!(
                r#"[{{"Source":"{}","Destination":"/workspace","RW":true}}]"#,
                source.display()
            )
        });
        self.container(name, "", "{}", &mounts);
    }

    fn run_from(&self, directory: &Path, args: &[&str]) -> Output {
        self.run_with(directory, args, &[])
    }

    fn run_with(&self, directory: &Path, args: &[&str], env: &[(&str, &str)]) -> Output {
        Command::new(env!("CARGO_BIN_EXE_aibox"))
            .args(args)
            .current_dir(directory)
            .env(
                "AIBOX_ADDONS_DIR",
                concat!(env!("CARGO_MANIFEST_DIR"), "/../addons"),
            )
            .env("HOME", self.dir.path())
            .env("PATH", self.mock.path_env())
            .env("MOCK_LOG_FILE", self.mock.log_file_str())
            .env("MOCK_CONTAINERS_DIR", &self.containers)
            .env_remove("COMPOSE_PROJECT_NAME")
            .envs(env.iter().copied())
            .output()
            .unwrap()
    }

    fn run(&self, args: &[&str]) -> Output {
        self.run_from(&self.project, args)
    }

    /// The calls that change a container or run something in one.
    fn effects(&self) -> Vec<String> {
        self.mock
            .invocations()
            .into_iter()
            .filter(|line| {
                let mut words = line.split_whitespace().skip(1);
                match words.next() {
                    Some("rm" | "stop" | "exec") => true,
                    Some("compose") => words.any(|w| matches!(w, "up" | "stop" | "down")),
                    _ => false,
                }
            })
            .collect()
    }

    fn assert_refused(&self, args: &[&str], container: &str, expected: &str) {
        let output = self.run(args);
        let text = text(&output);
        assert!(!output.status.success(), "{args:?} must fail:\n{text}");
        for part in [container, expected, "container.name"] {
            assert!(text.contains(part), "{args:?}: no '{part}' in:\n{text}");
        }
        assert_eq!(self.effects(), Vec::<String>::new(), "{args:?}");
    }

    fn assert_runs(&self, directory: &Path, args: &[&str]) {
        let output = self.run_from(directory, args);
        assert!(output.status.success(), "{args:?}:\n{}", text(&output));
    }
}

fn text(output: &Output) -> String {
    format!(
        "{}{}",
        String::from_utf8_lossy(&output.stdout),
        String::from_utf8_lossy(&output.stderr)
    )
}

const ACTING: [&[&str]; 3] = [&["down"], &["delete", "runtime"], &["up"]];

#[test]
fn own_containers_are_stopped_and_removed() {
    let setup = Setup::new();
    setup.composed(NAME, NAME, &setup.project);
    setup.composed(&format!("{NAME}-diagnostics"), NAME, &setup.project);

    setup.assert_runs(&setup.project, &["down"]);
    setup.assert_runs(&setup.project, &["delete", "runtime"]);
    setup
        .mock
        .assert_invoked(&format!("rm -f id-{NAME}-diagnostics"));
}

#[test]
fn containers_of_an_old_project_name_of_this_directory_are_removed() {
    let setup = Setup::new();
    setup.composed(NAME, "old-name", &setup.project);
    setup.composed("old-sidecar", "old-name", &setup.project);

    setup.assert_runs(&setup.project, &["delete", "runtime"]);
    setup.mock.assert_invoked(&format!("rm -f id-{NAME}"));
    setup.mock.assert_invoked("rm -f id-old-sidecar");
}

#[test]
fn a_foreign_container_with_the_same_name_is_left_alone() {
    let setup = Setup::new();
    setup.composed(NAME, NAME, &setup.other);
    let other = setup.other.join(".devcontainer");

    for args in ACTING {
        setup.assert_refused(args, NAME, other.to_str().unwrap());
    }
    setup.assert_refused(&["up", "--apply"], NAME, other.to_str().unwrap());
    assert!(
        !setup
            .project
            .join(".devcontainer/docker-compose.yml")
            .exists()
    );
}

/// The command succeeds, removes the own container by id and nothing else,
/// and leaves `compose down` alone.
fn assert_removes_only_own(setup: &Setup, env: &[(&str, &str)]) {
    let output = setup.run_with(&setup.project, &["delete", "runtime"], env);
    assert!(output.status.success(), "{}", text(&output));
    let mut effects = setup.effects();
    effects.retain(|line| line.contains(" rm ") || line.contains(" down"));
    assert_eq!(effects.last(), Some(&format!("docker rm -f id-{NAME}")));
    assert!(
        effects
            .iter()
            .all(|line| line.ends_with(&format!("id-{NAME}")))
    );
}

#[test]
fn others_in_a_shared_compose_project_are_skipped() {
    // Another directory's container in the project of this name, and in the
    // project "devcontainer" that old containers share.
    for project in [NAME, "devcontainer"] {
        let setup = Setup::new();
        setup.composed("their-service", project, &setup.other);
        setup.composed(NAME, project, &setup.project);
        assert_removes_only_own(&setup, &[]);

        setup.assert_runs(&setup.project, &["down"]);
        setup.mock.assert_not_invoked("stop id-their-service");
        setup.mock.assert_not_invoked("compose -f");
        setup.mock.assert_invoked(&format!("stop id-{NAME}"));
    }
}

#[test]
fn without_an_own_container_the_others_of_the_project_are_left_alone() {
    let setup = Setup::new();
    setup.composed("their-service", NAME, &setup.other);
    for args in [["down"].as_slice(), &["delete", "runtime"]] {
        setup.assert_runs(&setup.project, args);
    }
    assert_eq!(setup.effects(), Vec::<String>::new());
}

#[test]
fn a_stack_of_the_user_in_the_project_folder_is_not_removed() {
    // Named by the variable, as `.envrc` files do, or like the container.
    for (project, env) in [
        ("myapp", [("COMPOSE_PROJECT_NAME", "myapp")].as_slice()),
        (NAME, &[]),
    ] {
        for directory in ["", "deploy"] {
            let setup = Setup::new();
            setup.composed(NAME, NAME, &setup.project);
            let labels = format!(
                r#"{{"com.docker.compose.project":"{project}","com.docker.compose.project.working_dir":"{}"}}"#,
                setup.project.join(directory).display()
            );
            fs::create_dir_all(setup.project.join(directory)).unwrap();
            setup.container("myapp-db-1", project, &labels, "[]");
            assert_removes_only_own(&setup, env);
        }
    }
}

#[test]
fn a_container_that_takes_over_the_name_during_compose_down_is_kept() {
    let setup = Setup::new();
    setup.composed(NAME, NAME, &setup.project);
    let labels = setup.containers.join(NAME).join("labels");
    let script = setup.dir.path().join("on-down.sh");
    fs::write(
        &script,
        format!(
            "printf '%s' '{{\"com.docker.compose.project.working_dir\":\"{}\"}}' > '{}'\n",
            setup.other.join(".devcontainer").display(),
            labels.display()
        ),
    )
    .unwrap();

    let output = setup.run_with(
        &setup.project,
        &["delete", "runtime"],
        &[("MOCK_ON_DOWN", script.to_str().unwrap())],
    );
    assert!(output.status.success(), "{}", text(&output));
    setup.mock.assert_invoked("down");
    setup.mock.assert_not_invoked("rm -f");
}

#[test]
fn no_advice_to_remove_the_container_of_a_project_that_exists() {
    let setup = Setup::new();
    setup.composed(NAME, NAME, &setup.other);
    let output = setup.run(&["delete", "runtime"]);
    assert!(!text(&output).contains("rm -f"), "{}", text(&output));

    // A moved project leaves a directory that is gone.
    setup.composed(NAME, NAME, &setup.dir.path().join("moved-away"));
    let output = setup.run(&["delete", "runtime"]);
    assert!(text(&output).contains("rm -f"), "{}", text(&output));
}

#[test]
fn a_session_restart_does_not_end_a_foreign_session() {
    let setup = Setup::new();
    setup.composed(NAME, NAME, &setup.other);
    setup.assert_refused(
        &["set", "theme.name", "nord", "--apply", "--restart-session"],
        NAME,
        "other",
    );
}

#[cfg(unix)]
#[test]
fn a_project_reached_through_a_symbolic_link_is_the_same_project() {
    let setup = Setup::new();
    let link = setup.dir.path().join("link");
    std::os::unix::fs::symlink(&setup.project, &link).unwrap();

    setup.composed(NAME, NAME, &link);
    setup.assert_runs(&setup.project, &["down"]);
    setup.composed(NAME, NAME, &setup.project);
    setup.assert_runs(&link, &["delete", "runtime"]);

    let labels = format!(
        r#"{{"com.docker.compose.project.config_files":"{}/.devcontainer/docker-compose.yml"}}"#,
        link.display()
    );
    setup.container(NAME, NAME, &labels, "[]");
    setup.assert_runs(&setup.project, &["down"]);
}

#[test]
fn without_labels_a_mount_from_this_project_decides() {
    let setup = Setup::new();
    setup.unlabelled(NAME, Some(&setup.project));
    setup.assert_runs(&setup.project, &["delete", "runtime"]);

    let setup = Setup::new();
    setup.unlabelled(NAME, Some(&setup.other));
    for args in ACTING {
        setup.assert_refused(args, NAME, "other");
    }

    let setup = Setup::new();
    setup.unlabelled(NAME, None);
    for args in ACTING {
        setup.assert_refused(args, NAME, "cannot be determined");
    }

    // A project nested in this one is another project.
    let setup = Setup::new();
    let nested = setup.project.join("nested");
    fs::create_dir_all(&nested).unwrap();
    fs::write(nested.join("aibox.toml"), "").unwrap();
    setup.unlabelled(NAME, Some(&nested));
    setup.assert_refused(&["delete", "runtime"], NAME, "nested");
}
