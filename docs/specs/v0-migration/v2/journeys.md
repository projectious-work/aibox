# V0 migration: journeys

Offline journeys J-MG-01 to J-MG-29 run in the gate image against the fixtures of `fixtures/` and the reference model `scripts/spec/migration_reference.py`; `scripts/spec/check-v0-migration-fixtures.py` runs them. Host journeys J-MG-30 to J-MG-34 run on a disposable linux/amd64 Docker host against a project created by the real v0 release 0.35.x. Every journey has a **Covers** line that equals the requirements that cite it, and a negative case where the journey describes an acceptance.

### J-MG-01: A minimal v0 project: preview, apply, repeat

**Kind:** offline

**Covers:** MG-003, MG-011, MG-013, MG-015, MG-028, MG-041, MG-053, MG-085, MG-089

Fixture `c01-minimal`; golden `plans/c01-minimal.plan.json`, `results/preview-succeeded.json`, `scenarios.json` `sequence/c01-minimal`.

1. `migrate_preview` returns `succeeded`, `data.activated` false and the plan; the tree hashes of project, state and home are equal before and after (MG-003).
2. `migrate_apply` with the digest returns `succeeded`; the outputs equal the plan (five files: the two generated v0 files replaced, `install-tools.sh` and `.devcontainer/.gitignore` created, `.gitignore` reduced by v0's two lines); the Dockerfile is the Template's byte for byte; no default is written (MG-041); no container, build or network call happens (MG-085); the other v0 files are untouched (MG-028).
3. The same apply again returns `no_change`, exit 0, and the tree is unchanged (MG-089).

Negative: a source without `aibox.toml` fails with `not_a_v0_project` (J-MG-17).

### J-MG-02: A full v0 project converts completely

**Kind:** offline

**Covers:** MG-040, MG-041, MG-042, MG-043, MG-044, MG-046, MG-049, MG-056, MG-083

Fixture `c02-full`; outputs under `fixtures/outputs/c02-full`.

1. The definition holds `name`, `containerUser`, `remoteUser`, the build arguments, the retained-home mounts, `mounts` for `~` and the named volume, `containerEnv`, the hostname run argument, `postCreateCommand`, `postStartCommand.keepalive` and the Features of the tools with their versions (MG-042, MG-046).
2. The theme `gruvbox-dark` is `gruvbox` and `dark`; `pastel-powerline` is `powerline-pastel`; the tmux status alias is `extended` (MG-044); the harness order and `launch` come from `ai` (MG-045); the information about v0 defaults that are not carried is present (MG-056).
3. `Dockerfile.local` follows the Template Dockerfile between `USER root` and `USER ${USERNAME}` (MG-043); the team MCP server is in the managed-entries document with `envPassthrough` names only (MG-049).
4. The staged definition validates against `customization.schema.json` before activation (MG-083); the plan has no blocker.

Negative: see J-MG-20 for versions, J-MG-21 for volumes, J-MG-15 for secrets.

### J-MG-03: The confirmation is bound to the digest; the plan is deterministic

**Kind:** offline

**Covers:** MG-010, MG-011, MG-012, MG-080, MG-081

Fixture `c02-full`; `scenarios.json` `clock-independent-digest`.

1. Two previews give byte-equal plans and the same `planId` and digest; the plan holds no time value; a preview under another clock gives the same plan and digest and a different `observedAt` in the envelope (MG-010, MG-012).
2. The digest is the hash of the canonical plan without `planId` and `confirmation.digest` and of nothing else out (MG-012).
3. A change of one source byte gives another digest; `migrate_apply` with the old digest fails with `input_changed`, exit 2, and writes nothing (MG-080).
4. The plan lists the acknowledgement codes; `--yes` with the digest acknowledges all of them and prompts for nothing (MG-081).

Negative: `migrate_apply` with a wrong digest (`scenarios.json` `sequence/*` `wrongDigest`).

### J-MG-04: A harness-only project with a host-only harness; install and profile

**Kind:** offline

**Covers:** MG-045, MG-056

Fixtures `c03-harness-only`, `c24-profile-and-install-false`, `c35-continue-and-mistral`.

1. `openai` becomes `codex`; `cursor` has no Feature; the order is kept (MG-045).
2. `context.mode = harness-only` is dropped (MG-040); no processkit finding appears because no processkit key is set (MG-051).
3. A detailed harness entry with `install = false` gets no Feature and the information `harness_install_false`; `enable` is accepted as `enabled`; the profile `headless-runner` is the information `profile_headless_runner` (MG-045, MG-056).
4. The v0 harness `continue` with a version gives the Feature `ai/continue` with the mapped version (its tool is `cn`); `mistral` is in neither `order` nor `launch` (MG-045, fixture `c35-continue-and-mistral`).

Negative: a project that selects `mistral` gets the acknowledgement `harness_mistral_manual` (fixture `c28-atomic-group-and-mistral`).

### J-MG-05: A processkit project becomes a recommendation

**Kind:** offline

**Covers:** MG-051

Fixtures `c04-processkit`, `c04b-processkit-owner-reference`.

1. The plan has `processkit_recommendation` and no processkit Feature; `context/`, `AGENTS.md` and `CLAUDE.md` are untouched (MG-051, MG-028).
2. With the decisions file that supplies a reference, the definition holds exactly that reference and nothing else of processkit.

Negative: an invalid reference in the decisions file gives `decisions_invalid` (J-MG-22).

### J-MG-06: Personal overrides stay personal and win as in v0

**Kind:** offline

**Covers:** MG-049, MG-054, MG-061, MG-062, MG-063, MG-131

Fixtures `c05-local-overrides`, `c22-personal-override-wins`, `c41-mcp-env-reference-to-another-variable`, `c37-private-values-never-versioned`.

1. `container.environment` of `.aibox-local.toml` becomes the run argument `--env-file=${localWorkspaceFolder}/.aibox-local.env`; no value is copied (MG-061); where the same variable is also a team variable, the team variable is not written and `personal_override_wins` is the information (MG-054).
2. The personal MCP server and the personal mount go to `private/` of the state directory with mode 0600, not to the project (MG-049, MG-063); `local.mcp.gateway` and `permissions` are dropped (MG-049).
3. A pattern such as `*.env` in `.gitignore` counts as ignoring the private file (MG-061).
4. A scan of the project, the state directory, the plan and the envelope finds no canary (MG-062, MG-131).
5. An MCP value that refers to another host variable (`GITHUB_TOKEN = "${GH_PAT}"`) keeps only the name and gives `mcp_env_value_manual` (MG-049, fixture `c41-mcp-env-reference-to-another-variable`).
6. Values of the private files that look like nothing (`c37-private-values-never-versioned`) reach no versioned output, whatever their shape (MG-060).

Negative: see J-MG-15.

### J-MG-07: Modified generated files, `.gitignore` and files that stay

**Kind:** offline

**Covers:** MG-026, MG-027, MG-028, MG-030, MG-043, MG-083

Fixtures `c06-modified-generated`, `c15-generated-clients`.

1. A generated definition with the key `forwardPorts` gets `generated_file_edited`; the original is in `backup/` (MG-027, MG-083).
2. `docker-compose.override.yml` gets `compose_override_manual`; `Dockerfile.local` is appended as root layers (MG-043).
3. The two `.gitignore` lines that v0 added for the generated definition are removed and nothing else; the generated MCP client files and `docker-compose.yml` stay (MG-028, MG-030).

Negative: a definition without the v0 header is not replaced (J-MG-16).

### J-MG-08: Named environments with the same transforms

**Kind:** offline

**Covers:** MG-042, MG-052

Fixtures `c07-named-environments`, `c25-environment-transforms`, `b27-environment-invalid-theme`, `b32-invalid-user-name-in-snapshot`.

1. `work` (current) and `Research_2` become `.devcontainer/environments/work/` and `.devcontainer/environments/research-2/`; each definition is converted from its own snapshot (MG-052).
2. A snapshot gets the transforms of the default: build context `../..`, no secret, the Template user for `root`, its own managed entries, the audio recipe (MG-052, MG-054, MG-055).
3. The private export manifest lists the snapshot files with sha256 and executable bit; `.aibox-env/` is untouched (MG-052).
4. An invalid theme in a snapshot blocks the plan (`invalid_value`); it never fails during the apply.
5. A snapshot with the user name `Foo Bar` blocks the plan with `invalid_value` (MG-042, fixture `b32-invalid-user-name-in-snapshot`).

Negative: see J-MG-19.

### J-MG-09: Audio and LaTeX

**Kind:** offline

**Covers:** MG-047, MG-048

Fixture `c08-audio-latex`.

1. `[audio] enabled` gives the recipe `tcp-host-docker`: `PULSE_SERVER`, `AUDIODRIVER`, the `asound.conf` mount, the port attribute and the Features `audio/voice` and `audio/diagnostics` (MG-047).
2. Two latex documents, the engine and the options are written to `customizations.aibox.latex`; the preview service is `latex_preview_manual` (MG-048).

Negative: `[audio] enabled = false` writes nothing of audio (AU-111, fixture `c01-minimal`).

### J-MG-10: Deprecated spellings and the flat lock

**Kind:** offline

**Covers:** MG-022, MG-023, MG-044, MG-053

Fixtures `c09-legacy-aliases`, `c16-legacy-flat-lock`.

1. `metadata.name`, `appearance`, `ai.providers`, `openai`, `vscode` and `pastel-powerline` give the canonical spelling (MG-022, MG-044).
2. The flat v0.16 lock and `.aibox-version` give the pinned version `0.35.2` (MG-023).

Negative: see J-MG-11.

### J-MG-11: Conflicting aliases

**Kind:** offline

**Covers:** MG-022

Fixture `c10-conflicting-aliases`.

1. `metadata.name` against `aibox.project_name`, `container.keepalive` against `container.lifecycle.keepalive`, `audio` against `container.audio` each give `conflicting_alias` with both paths and no value (MG-022).
2. The outcome is `refused`; `migrate_apply` with the digest is refused and changes nothing (MG-080).

### J-MG-12: Home modes retain and new-home; the mounts are those of v0

**Kind:** offline

**Covers:** MG-064, MG-070, MG-071, MG-073, MG-074

Fixtures `c11-home-retain-shadow`, `c12-home-new`, `c18-home-absent`, `c27-legacy-home-directory`, `b18-home-symlink`, `c40-retain-without-home`.

1. Mode `retain` mounts exactly the entries v0 mounted (`.ssh` read-only, the harness directories of the selected harnesses, `.claude.json` for claude, cargo caches for rust, `.asoundrc` for audio), only those that exist (MG-074); generated files on override paths give `home_shadow`; `.ssh` gives `home_credentials_retained` (MG-064, MG-071).
2. Mode `new-home` mounts one new volume and leaves the old home; the credentials finding is absent (MG-070).
3. An absent home mounts nothing and does not refuse; the legacy `.root` directory is used when `.aibox-home` does not exist (MG-074).
4. A tree hash of the old home is equal before and after apply and rollback (MG-073).
5. Mode `retain` without any home adds `home_not_found` (logins and history are lost) and mounts nothing; a home that `AIBOX_HOST_ROOT` placed elsewhere looks the same, the variable is not read (MG-074, fixture `c40-retain-without-home`).

Negative: a home that is a link gives `home_unsafe`; there is no mode that copies a home (MG-070).

### J-MG-13: Real v0.35.7 projects and this repository's own

**Kind:** offline

**Covers:** MG-071, MG-143

Fixtures `c30-real-init-minimal`, `c31-real-init-rich`, `c32-repo-aibox` built from `fixtures/real-init/*.json`.

1. The files that the real v0.35.7 binary wrote (`enable = true`, `model-providers`, `install = true`, `version = "latest"`, the lock with the sectioned shape) convert without a blocker (MG-040, MG-045, MG-046).
2. The reduced `aibox.toml` of this repository converts without a blocker and keeps its audio setting as the recipe (MG-047).
3. The catalogue is checked against the tag `v0.35.7`: its configuration, lock, environment and home-mount source equal the recorded commit's (MG-023, MG-143).

### J-MG-14: Unknown, invalid and malformed input

**Kind:** offline

**Covers:** MG-013, MG-014, MG-020, MG-021, MG-042, MG-080

Fixtures `b01-malformed-toml`, `b02-unknown-keys`, `b11-invalid-value`, `b23-unsupported-output-path`, `b24-managed-entry-invalid`, `b30-invalid-latex-engine`, `b31-invalid-user-name`.

1. Each gives the outcome `refused`, the error `migration_conflict`, exit 6 and the blocker named in the case; the other findings of the project are still listed (MG-020, MG-021, MG-013).
2. `migrate_apply` with the digest of such a plan is refused and writes nothing (MG-080).
3. A value that the Dev Container or customization schema rejects (`latex.engine = "foo"`) and a user name outside `[a-z_][a-z0-9_-]{0,31}` are blockers of the preview, never a failure of the apply (MG-083, MG-042, fixtures `b30-invalid-latex-engine`, `b31-invalid-user-name`).

### J-MG-15: Secrets

**Kind:** offline

**Covers:** MG-060, MG-061, MG-062, MG-131

Fixtures `b03-secret-in-team-env`, `b10-local-env-not-ignored`, `b19-secret-mcp-env`, `c20-secrets-everywhere`, `b29-secret-last-resort`, `c05-local-overrides`, `c36-credential-shapes`, `c43-command-substitution-is-no-credential`, `c37-private-values-never-versioned`.

1. A credential in an environment value, a URL, the post-create command, MCP arguments or `Dockerfile.local` is written nowhere and named as `secret_not_written` (the place only); `GIT_AUTHOR_NAME` is not a credential; an MCP `env` literal is `mcp_env_value_manual` (MG-060, MG-049).
2. Personal values without an ignored env file block (`local_env_not_ignored`) (MG-061); a value that only the last-resort scan finds blocks (`secret_in_versioned_config`).
3. The finding names the place only; the checker scans every output, the plan and the envelope for the canaries (MG-062, MG-131).
4. The shapes of review r2 (`--token`, `--api-key`, bearer headers, `hf_`, `npm_`, `AIza`, `ASIA`, JWTs, `redis://:pw@`, `DB_PASS`, `MYSQL_PWD`, `ENV API_TOKEN ...`) are omitted; `${HOST_TOKEN}` and `token=$(cat ...)` are no credentials (MG-060, fixtures `c36-credential-shapes`, `c43-command-substitution-is-no-credential`).
5. A value of a private source never reaches a versioned file, whatever it looks like; the patterns are a second net and cannot find every credential, which the guide says (MG-060, MG-120).

### J-MG-16: Existing output files, `.gitignore` and unsafe paths

**Kind:** offline

**Covers:** MG-024, MG-026, MG-029, MG-030, MG-130

Fixtures `b04-foreign-definition`, `b25-destination-symlink`, `c01-minimal`, `c42-gitignore-mode-kept`.

1. A definition without the v0 header gives `destination_exists`; a link on an output path or its parent (`.devcontainer`) gives `destination_unsafe` (MG-024, MG-026).
2. Nothing is written in either case (MG-130); the project is migrated in place, with no other destination (MG-029).
3. `.gitignore` is replaced only by the removal of v0's two lines (MG-030).
4. A replaced `.gitignore` keeps its permission bits (`c42-gitignore-mode-kept`; MG-083).

### J-MG-17: Not a v0 project and an unsupported version

**Kind:** offline

**Covers:** MG-013, MG-023

Fixtures `b09-not-v0`, `b05-unsupported-v0`.

1. A root without `aibox.toml` fails with `not_a_v0_project` (exit 2) and no `data` (MG-013).
2. A lock that names 0.20.1 fails with `unsupported_v0_version` (exit 4) and no `data` (MG-013, MG-023).

### J-MG-18: Links, special files, owners, size and paths outside the project

**Kind:** offline

**Covers:** MG-016, MG-024, MG-130, MG-141

Fixtures `b06-symlink`, `b07-special-file`, `b08-foreign-owner`, `b20-source-too-large`, `b28-source-unreadable`, `c26-paths-outside-the-project`, `c38-gitignore-not-utf8`, `c39-dockerfile-local-too-large`.

1. A required input that is a link, a special file, foreign, too large or unreadable gives its blocker; the object is not read, hashed or followed (MG-024, MG-016, MG-130).
2. An absolute or `..` path of `Dockerfile.local` or the Compose override, and a linked snapshot `context/`, give the acknowledgement `input_not_read`; nothing is read or copied (MG-024).
3. The kinds, owners, sizes and readability are injected through the test seams (MG-141); fixtures hold no link.
4. An optional input that is not valid UTF-8 (`.gitignore`) or larger than 1 MiB (`Dockerfile.local`) gives `input_not_read` and nothing of it is converted or changed (MG-024, fixtures `c38-gitignore-not-utf8`, `c39-dockerfile-local-too-large`).

### J-MG-19: Environment names and limits

**Kind:** offline

**Covers:** MG-014, MG-016, MG-052

Fixtures `b12-environment-collision`, `b21-too-many-environments`, `b22-environment-name-invalid`, `b33-snapshot-too-many-files`.

1. `Work_1` and `work-1` collide; a name with a space is invalid; 65 environments exceed the limit (MG-052, MG-016, MG-014).
2. A snapshot with 4100 files gives `plan_too_large`; the plan never cuts a list silently (MG-016, fixture `b33-snapshot-too-many-files`).

### J-MG-20: Versions that v1 does not offer map; atomic groups

**Kind:** offline

**Covers:** MG-046

Fixtures `c19-version-mapping`, `c28-atomic-group-and-mistral`, `c02-full`, `c33-version-release-line`.

1. `python = 2.7`, `latest`, `v22` and an unknown release never block: each maps to a v1 value and gives `tool_version_mapped` with the old and the new value; `3.13` selects the highest 3.13 Feature version silently (MG-046).
2. A per-tool switch inside an atomic group gives `tool_group_atomic` (MG-046).
3. `go 1.26.3`, `rustc 1.96.0` and `python 3.13.2` map to the highest release of the same major and minor number (1.26.6, 1.96.1, 3.13.15), not to a newer line (MG-046, fixture `c33-version-release-line`).

### J-MG-21: Volumes, variables, the root user and the Dockerfile layers

**Kind:** offline

**Covers:** MG-054, MG-055

Fixtures `c21-volumes-and-variables`, `c23-root-user-and-layers`.

1. A bare volume name becomes `<project>_<name>` with the project sanitized as v0 did; `${VAR}` becomes `${localEnv:VAR}`; `${VAR:-x}` is `volume_manual` or `env_interpolation_manual` and is not written (MG-054).
2. `container.user = root` keeps the Template user, mounts no retained home and gives `root_user_manual`; `Dockerfile.local` runs as root and returns to the user (MG-055, MG-043).

### J-MG-22: The decisions file

**Kind:** offline

**Covers:** MG-065

Fixture `b17-bad-decisions`; schema `decisions.schema.json`.

1. A mode other than `retain` or `new-home` (there is no copy mode), a rollback member and an unknown member give `decisions_invalid` (MG-065).
2. The digest of the decisions is part of the plan: another decisions file gives another digest (MG-065).

### J-MG-23: The inventory is complete

**Kind:** offline

**Covers:** MG-020, MG-040, MG-044, MG-049, MG-050, MG-140, MG-143

Fixture `c14-sweep`; `catalog/v0-mapping.json`; `fixtures/coverage.json`, `c34-theme-family-keeps-mode`, `c34b-theme-family-no-legacy-variant`, `c34c-theme-concrete-name`.

1. Every configuration path of the v0 ledger, with a type-shaped value, is accepted: no `unknown_key` (MG-020).
2. The checker derives every v0 name from the v0 source at the recorded commit and finds exactly the rows of the catalogue; each row has one disposition; every row is exercised by a fixture or the table-driven conversion test (MG-140).
3. The authority, gateway, credential-helper and retention keys give acknowledgements and write no file (MG-050).
4. A theme name that is also a family (`tokyo-night`, `projectious`) is read as the family and keeps the project's `mode` and `variant`; a concrete legacy name gives family, mode and variant (MG-044, fixtures `c34-theme-family-keeps-mode`, `c34b-theme-family-no-legacy-variant`, `c34c-theme-concrete-name`).

### J-MG-24: All 98 tools

**Kind:** offline

**Covers:** MG-046, MG-140

Fixture `c17-all-tools`.

1. Every tool of every v0 addon is selected: 93 convert to a Feature, 5 are `tool_removed` (MG-046, MG-140).

### J-MG-25: Interruption, edits during apply, I/O errors and temporary files

**Kind:** offline

**Covers:** MG-003, MG-082, MG-083, MG-084, MG-086, MG-087, MG-090, MG-091, MG-113, MG-141

`fixtures/interrupts.json`, `fixtures/scenarios.json`; cases `c01`, `c06`, `c07`, `c23` (every durable effect) and the nine apply cases of `scenarios.json`.

1. The reference run counts its durable effects. For each point k the run is killed after k effects, once cleanly and once with a torn temporary file or a torn journal line (MG-082, MG-086).
2. At every point each output is in its before or planned state; a second `migrate_apply` resumes and gives the tree of the uninterrupted run (MG-086, MG-087); a torn journal line is cut before the next append (MG-082).
3. A rollback after every crash point, and after every torn resume, gives the original tree (MG-100, MG-104).
4. A file edited between the staging and the rename stops the apply with `migration_conflict`, survives, and leaves no temporary file (MG-084); user files named like `*.aibox-tmp` or `.aibox-stage-*` are never touched (MG-083).
5. No space before the first change fails with nothing changed and no state; an I/O error during the apply gives `partial` with the confirmed and unknown effects, and a resume completes it (MG-090).
6. The state files are mode 0600 and contain no secret (MG-062, MG-113); what cannot be made safe is written down (MG-091).
7. A parent directory of an output that becomes a link during the apply stops it with `migration_conflict` and `changed_during_apply`; nothing is written through the link and no temporary file is removed through it (MG-084, `apply-through-linked-parent`).
8. An output that is edited after its own activation, while later outputs are activated, stops the apply with `migration_conflict`; the edit survives and the plan stays in progress (MG-084, `edit-of-an-activated-output`).
9. A new file is created by a no-replace rename, else by a hard link (with every interruption point resuming to the same tree), else the apply ends with `io_error` before the first change and writes no state (MG-084, `create-without-replace`, `link-only-interruptions`).
10. Everything after the last valid journal line is cut, whether it is two damaged lines, zero bytes or half a line (MG-082, `journal-tail`); a new file in the old home between preview and apply does not change the digest (MG-011, `home-names-are-not-in-the-plan`).

11. A project with private outputs is migrated once; a repeat gives `no_change` (MG-089, `private-outputs-migrate-once`).


### J-MG-26: Rollback restores and keeps; repeats are no-ops

**Kind:** offline

**Covers:** MG-028, MG-073, MG-089, MG-100, MG-101, MG-103, MG-104, MG-105

`fixtures/scenarios.json` `sequence/*`.

1. After apply, rollback gives the original tree and names `rolled-back/<time>/` (MG-100); a second rollback gives `no_change` (MG-103).
2. Applying the same digest again runs from `begin` and gives the tree of the first apply (MG-103, MG-089).
3. Rollback deletes nothing; empty directories the migration made stay (MG-105).
4. A rollback through a parent directory that has become a link is refused with `migration_conflict`; nothing outside the project is changed (MG-101, `rollback-through-linked-parent`).
5. A replaced file keeps its permission bits through the apply and the rollback (MG-083, `replaced-file-keeps-its-mode`).

### J-MG-27: Rollback after a user edit, a missing file and a damaged backup

**Kind:** offline

**Covers:** MG-064, MG-101, MG-104

`fixtures/scenarios.json` `rollback-after-edit`, `rollback-refusals`; `fixtures/interrupts.json` (rollback crash points).

1. A migrated definition edited by the user: rollback succeeds, the edit is kept in `rolled-back/<time>/` (reported as `kept_in_rolled_back`), the original is restored; a created file that is gone and a replaced file that is gone do not stop it (MG-101).
2. A wrong plan id or project root fails with `plan_not_found`, a wrong digest with `input_changed`, a truncated backup is refused with `recovery_required` (exit 6); nothing changes in any case (MG-103, MG-104).
3. The rollback dies at every durable effect, clean and torn, and resumes to the same tree (MG-104).
4. A rollback that is interrupted and resumed loses no kept file: a second content of the same path gets the suffix `.2`; the result names every kept file, also those before the interruption; a file that the migration never wrote stays where it is (MG-101, `rollback-interrupted-keeps-every-edit`, `rollback-leaves-the-users-file`).

### J-MG-28: Another plan in progress, the lock and a damaged journal

**Kind:** offline

**Covers:** MG-082, MG-088, MG-105, MG-111

`fixtures/scenarios.json` `lock`, `foreign-open-journal`, `damaged-journal`.

1. Plan A is killed after some effects; `migrate_preview` of plan B shows `migration_in_progress` and answers `recovery_required` (exit 6); apply of plan B is refused and changes nothing (MG-088).
2. A held environment lock gives `busy` for apply and for rollback (MG-082, MG-105).
3. A journal damaged in the middle is refused with `recovery_required` (MG-082).
4. Without a reachable engine the identity query of the lock fails: apply and rollback end with `dependency_missing` (exit 4) before any effect and write no state; a preview works (MG-082, `engine-unreachable`).
5. Only a journal of the same project counts: the preview of an unrelated project is not blocked by an interrupted migration of another (MG-088, `journal-of-another-project`).
6. A journal without a manifest (the crash came before it) has changed nothing: a new plan of that project is not blocked, and the old plan id gives `plan_not_found` for a rollback (MG-088, `journal-without-manifest`).

### J-MG-29: The result contract and the surface

**Kind:** offline

**Covers:** MG-001, MG-002, MG-004, MG-015, MG-029, MG-080, MG-081, MG-103, MG-110, MG-111, MG-112, MG-113

`fixtures/results/exit-classes.json`; `interfaces.json` `mcp`, `cli`, `gaps`.

1. Every outcome maps to its exit class (MG-110, MG-111).
2. An unknown plan identifier fails with `plan_not_found`; a wrong digest fails with `input_changed` (MG-080, MG-103); `sourceRoot` or `destinationRoot` that differ from `projectRoot` fail with `invalid_input` (MG-029).
3. The registry of operator-interface@v4 lists the three operations as absent; the gap text of `interfaces.json` `gaps[0]` is the change that registers them in the operator context only (MG-001, MG-112).
4. No `up`, `doctor`, `refresh` or lifecycle operation reads a v0 file (MG-002); CLI and MCP call one use case per operation (MG-004).

### J-MG-30: Host: a real v0.35 project, preview and apply

**Kind:** host

**Covers:** MG-085, MG-142

Evidence schema `host-evidence.schema.json`; expected shape `fixtures/host/J-MG-30.expected.json` (digests are zero in the shape; a real run replaces them).

1. On a disposable linux/amd64 Docker host, `aibox init` of the pinned v0.35.x release creates a project, `aibox apply` builds it once, and the project is configured with a theme, two harnesses, three tools, a local overlay and one named environment.
2. `aibox migrate preview` and `apply` of this version run; apply starts no container (MG-085); `devcontainer read-configuration` accepts the definition; `devcontainer up` of the definition, run by the operator afterwards, reaches the container.
3. The evidence holds the tree digests, the plan digest, the exit codes and `secretsFound: 0`.

### J-MG-31: Host: a kill during apply and the resume

**Kind:** host

**Covers:** MG-086, MG-142

Expected shape `fixtures/host/J-MG-31.expected.json` (digests are zero in the shape; a real run replaces them).

1. The process of `migrate apply` is killed with SIGKILL after the third journal record; the tree holds each output in its before or planned state; `migrate apply` again resumes and gives the tree of an uninterrupted run (MG-086).

### J-MG-32: Host: rollback and the pinned v0 starts the project again

**Kind:** host

**Covers:** MG-100, MG-142

Expected shape `fixtures/host/J-MG-32.expected.json` (digests are zero in the shape; a real run replaces them).

1. `migrate rollback` restores the tree; the tree digest equals the digest before the migration; the v0 binary named by the plan starts the project with `aibox start` (MG-100).

### J-MG-33: Host: the manual home copy and a new home

**Kind:** host

**Covers:** MG-120, MG-142

Expected shape `fixtures/host/J-MG-33.expected.json` (digests are zero in the shape; a real run replaces them).

1. With the v0 container stopped, the guide's commands copy the old home into a new named volume with native tools; the sample hashes match; the old home digest is unchanged; the migrated definition with mode `new-home` starts with the copied volume mounted (MG-070, MG-120).
2. The backup warning of the guide is followed: the backups and `rolled-back/` are removed with the native command of the guide (MG-120).

### J-MG-34: Host: the documented workflows

**Kind:** host

**Covers:** MG-120, MG-142

Expected shape `fixtures/host/J-MG-34.expected.json` (digests are zero in the shape; a real run replaces them).

1. The commands of the guide `migration` run on the host: opening a second named environment definition, listing the export manifest, backing up the home with `tar`, removing one Compose volume by its exact name and removing an old migration state directory (MG-120).
