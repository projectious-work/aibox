"""J-MG-14 to J-MG-19: unknown, invalid and unsafe input; secrets; existing outputs; links, sizes and owners; environment limits."""

from __future__ import annotations

import json
import os
import re

from . import checks as K
from . import model as M
from .core import journey
from .j_convert import definition, run_cases
from .j_plan import golden_envelope
from .proj import case_box

SEAM_VARS = ["AIBOX_TEST_STATE_ROOT", "AIBOX_TEST_CLOCK", "AIBOX_TEST_CRASH_AFTER", "AIBOX_TEST_TORN", "AIBOX_TEST_IO_ERROR", "AIBOX_TEST_ENDPOINT",
             "AIBOX_TEST_CREATE", "AIBOX_TEST_FREE_BYTES", "AIBOX_TEST_LOCK_HELD", "AIBOX_TEST_KINDS", "AIBOX_TEST_OWNERS", "AIBOX_TEST_SIZES", "AIBOX_TEST_UNREADABLE"]


def refused_and_untouched(t, cid: str, reqs) -> None:
    box = case_box(t, cid)
    snap = box.everything()
    pv = box.preview()
    K.preview_matches_case(t, cid, pv, reqs=reqs)
    ap = box.apply()
    t.eq([ap.outcome, ap.code, ap.exit], ["refused", "migration_conflict", 6], "%s: apply with the digest of a blocked plan is refused" % cid, reqs="MG-080", result=ap)
    K.tree_unchanged(t, box, snap, "%s after the refused apply" % cid, "MG-080")
    t.check(not box.migrations.exists(), "%s: a blocked plan leaves no state" % cid, reqs="MG-080")


@journey("J-MG-14", ["MG-013", "MG-014", "MG-020", "MG-021", "MG-042", "MG-080"], "Unknown, invalid and malformed input")
def j14(t):
    if not (t.need_aibox() and t.need_mgtest()):
        return
    for cid in ("b01-malformed-toml", "b02-unknown-keys", "b11-invalid-value", "b23-unsupported-output-path", "b24-managed-entry-invalid", "b30-invalid-latex-engine", "b31-invalid-user-name"):
        with t.case(cid):
            refused_and_untouched(t, cid, ["MG-020", "MG-021"])
    box = case_box(t, "b02-unknown-keys")
    pv = box.preview()
    unk = [c for c in pv.conflicts if c.get("code") == "unknown_key"]
    blob = json.dumps(unk)
    t.check(len(unk) >= 2 and "hostnme" in blob and "telemetry" in blob, "one unknown_key finding per key, naming the key (hostnme, telemetry)", reqs="MG-020", actual=blob[:300])
    t.check("typo" not in blob, "an unknown_key finding names no value", reqs="MG-014")
    box = case_box(t, "b11-invalid-value")
    pv = box.preview()
    t.check(len([c for c in pv.conflicts if c.get("code") == "invalid_value"]) >= 2, "an invalid theme and an invalid layout are two findings: every other finding is still collected", reqs=["MG-021", "MG-014"], actual=sorted(pv.codes))
    # a blocker never stops the other findings from being collected
    box = case_box(t, "b02-unknown-keys", "b02-plus")
    box.files = dict(box.files)
    box.files[".devcontainer/docker-compose.override.yml"] = "services: {}\n"
    box.files[".devcontainer/Dockerfile.local"] = "RUN echo hi\n"
    box.init()
    pv = box.preview()
    t.check("unknown_key" in pv.blockers and "compose_override_manual" in pv.acknowledges, "a blocker never stops the other findings from being collected", reqs="MG-014", actual=sorted(pv.codes))
    t.reading("AM-08")
    t.check(all(c.get("observedAt") for c in pv.conflicts), "the envelope adds observedAt to every finding", reqs="MG-012")


@journey("J-MG-15", ["MG-060", "MG-061", "MG-062", "MG-131"], "Secrets")
def j15(t):
    if not (t.need_aibox() and t.need_mgtest()):
        return
    C = t.c.cases_module()
    for cid in ("b03-secret-in-team-env", "b19-secret-mcp-env", "c20-secrets-everywhere", "c36-credential-shapes", "c43-command-substitution-is-no-credential", "c05-local-overrides", "c37-private-values-never-versioned"):
        with t.case(cid):
            box = case_box(t, cid)
            base = box.project_tree()
            forbidden = K.forbidden_from_sources(t, box.files) if cid != "c43-command-substitution-is-no-credential" else list(C.CANARIES)
            pv = box.preview()
            K.preview_matches_case(t, cid, pv, reqs="MG-060")
            ap = box.apply()
            t.eq(ap.outcome, "succeeded", "%s applies" % cid, reqs="MG-060", result=ap)
            K.canary_scan(t, box, base, [pv, ap], ["MG-060", "MG-062", "MG-131"], forbidden=forbidden)
            dev = definition(t, box)
            if cid == "b03-secret-in-team-env":
                env = dev.get("containerEnv", {})
                t.check("GITHUB_TOKEN" not in env and env.get("GIT_AUTHOR_NAME") == "Example Author" and env.get("APP_ENV") == "dev", "the credential is not written; GIT_AUTHOR_NAME is not a credential", reqs="MG-060", actual=env)
                t.check(any(c.get("code") == "secret_not_written" and "ghp_" not in json.dumps(c) for c in pv.conflicts), "secret_not_written names the place only", reqs="MG-060")
            if cid == "c20-secrets-everywhere":
                ent = json.loads((box.project / ".devcontainer/aibox-migration/managed-entries.json").read_text()) if (box.project / ".devcontainer/aibox-migration/managed-entries.json").is_file() else {}
                names = [s.get("name") for s in ent.get("mcpServers", [])]
                t.check("ok" in names and "svc" not in names, "an MCP server whose arguments look like a credential is omitted; the other stays", reqs="MG-049", actual=names)
                t.check(all("post_create" not in k for k in dev) and "x-access-token" not in json.dumps(dev), "a credential in the post-create command is not written", reqs="MG-060")
            if cid == "c36-credential-shapes":
                env = dev.get("containerEnv", {})
                t.check("GIT_AUTHOR_NAME" in env and "HOST_TOKEN" in json.dumps(env), "GIT_AUTHOR_NAME and a reference to a host variable are not credentials", reqs="MG-060", actual=env)
                for bad in ("DB_PASS", "MYSQL_PWD", "OPENAI_KEY", "ENCRYPTION_KEY"):
                    t.check(bad not in env, "%s (a name that matches the pattern) is not written" % bad, reqs="MG-060")
                ent = json.loads((box.project / ".devcontainer/aibox-migration/managed-entries.json").read_text()) if (box.project / ".devcontainer/aibox-migration/managed-entries.json").is_file() else {}
                names = [s.get("name") for s in ent.get("mcpServers", [])]
                t.check("ok" in names and not any(n in names for n in "abcdefghi"), "the nine MCP servers with credential-shaped arguments are omitted; the clean one stays", reqs="MG-060", actual=names)
            if cid == "c43-command-substitution-is-no-credential":
                t.check("secret_not_written" not in pv.codes, "a command substitution is no credential", reqs="MG-060", actual=sorted(pv.codes))
                t.check("token=$(cat /run/secrets/tok) && echo ok" in (box.project / ".devcontainer/Dockerfile").read_text(), "the Dockerfile.local with the substitution is kept whole", reqs="MG-060")
    # blockers
    for cid, code in (("b10-local-env-not-ignored", "local_env_not_ignored"), ("b29-secret-last-resort", "secret_in_versioned_config")):
        with t.case(cid):
            refused_and_untouched(t, cid, "MG-061" if code.startswith("local") else "MG-060")
            pv = case_box(t, cid).preview()
            t.check(code in pv.blockers, "%s blocks" % code, reqs="MG-060", actual=sorted(pv.blockers))
            t.check(C.CANARY_HOST not in pv.res.out and C.CANARY_ENV not in pv.res.out, "the finding names the place only, never the value", reqs=["MG-062", "MG-131"])
    # the local env file is not a regular file / not ignored: derived variants
    box = case_box(t, "c22-personal-override-wins", "c22-notignored")
    box.files = dict(box.files)
    box.files[".gitignore"] = ".devcontainer/Dockerfile\n.devcontainer/devcontainer.json\n"
    box.init()
    pv = box.preview()
    t.check("local_env_not_ignored" in pv.blockers, "a private env file that .gitignore does not cover blocks", reqs="MG-061", actual=sorted(pv.blockers))
    # a line that git does not honour for the file does not count (MG-061: "ignored by .gitignore"); git's own forms do
    t.reading("AM-25")
    for n, (line, ignored) in enumerate(((".aibox-local.env/", False), (".aibox-local.*/", False), (" .aibox-local.env", False),
                                         (".aibox-local.env", True), (".aibox-local.*", True), ("*.env", True))):
        with t.case(".gitignore %r" % line):
            box = case_box(t, "c22-personal-override-wins", "gi%d" % n)
            box.files = dict(box.files)
            box.files[".gitignore"] = line + "\n"
            box.init()
            pv = box.preview()
            t.check(("local_env_not_ignored" in pv.blockers) != ignored, "the line %r %s the local env file" % (line, "ignores" if ignored else "does not ignore"), reqs="MG-061", actual=sorted(pv.blockers), result=pv)
    t.reading("AM-09")  # MG-011/MG-062 say "a digest of key names only"; the form of that digest is not specified, so no value-independence of the plan digest is asserted


# Private files of MG-060, each with a value that no credential pattern finds (so only the source decides that it stays private).
PRIVATE_ENV = ".aibox-local.env"
PRIVATE_TOML = ".aibox-local.toml"
PRIVATE_HOME = ".aibox-home/.codex/session.txt"


def private_sources(C) -> dict:
    return {PRIVATE_ENV: "ACME_DSN=%s\n" % C.CANARY_PLAIN,
            PRIVATE_TOML: '[container.environment]\nACME_DSN = "%s"\n' % C.CANARY_PLAIN2,
            PRIVATE_HOME: "ACME_DSN=%s\n" % C.CANARY_HOST}


def private_box(t, name: str, paths: dict = None, files: dict = None, lifecycle: str = None, links: dict = None):
    """c01 with the three private files, path settings of [container.paths], extra files and hard links {new name: private file}."""
    C = t.c.cases_module()
    box = case_box(t, "c01-minimal", name)
    box.files = {**box.files, **private_sources(C), ".gitignore": ".aibox-local.*\n*.env\n.aibox-home/\n.root/\n", **(files or {})}
    extra = ""
    if lifecycle is not None:
        extra += '\n[container.lifecycle]\npost_create_command = "%s"\n' % lifecycle
    if paths:
        extra += "\n[container.paths]\n" + "".join('%s = "%s"\n' % kv for kv in paths.items())
    box.files["aibox.toml"] += extra
    box.init()
    for new, old in (links or {}).items():
        p = box.project / new
        p.parent.mkdir(parents=True, exist_ok=True)
        os.link(box.project / old, p)
    return box


@journey("J-MG-15-PATHS", ["MG-060", "MG-062", "MG-131"], "A path setting never brings a private source into a versioned file")
def j15_paths(t):
    if not (t.need_aibox() and t.need_mgtest()):
        return
    C = t.c.cases_module()
    priv = private_sources(C)
    # no value and no digest of the content (MG-062: key names only)
    forbidden = list(C.CANARIES) + [M.sha256_hex(x.encode()) for x in priv.values()]
    dl, ovr, dc = "dockerfile_local", "docker_compose_override", "docker_compose"
    local = ".devcontainer/Dockerfile.local"
    cased = lambda new, old: {new: priv[old]}
    # label, keyword arguments of private_box, the setting that has to be reported as input_not_read (None: not asserted)
    rows = [
        ("Dockerfile.local is the local env file", dict(paths={dl: PRIVATE_ENV}), dl),
        ("Dockerfile.local is the local TOML", dict(paths={dl: PRIVATE_TOML}), dl),
        ("Dockerfile.local is a file of the home", dict(paths={dl: PRIVATE_HOME}), dl),
        ("Dockerfile.local is a file of the legacy home", dict(paths={dl: ".root/.codex/session.txt"}, files={".root/.codex/session.txt": priv[PRIVATE_HOME]}), dl),
        ("another spelling of the path", dict(paths={dl: "./" + PRIVATE_ENV}), dl),
        ("Dockerfile.local is the configured env file", dict(paths={"local_env": "private.env", dl: "private.env"}, files={"private.env": priv[PRIVATE_ENV]}), dl),
        ("other case: the env file", dict(paths={dl: ".AIBOX-LOCAL.ENV"}, files=cased(".AIBOX-LOCAL.ENV", PRIVATE_ENV)), dl),
        ("other case: the local TOML", dict(paths={dl: ".Aibox-Local.toml"}, files=cased(".Aibox-Local.toml", PRIVATE_TOML)), dl),
        ("other case: the home", dict(paths={dl: ".AIBOX-HOME/.codex/session.txt"}, files={".AIBOX-HOME/.codex/session.txt": priv[PRIVATE_HOME]}), dl),
        ("hard link to the env file at the default path", dict(links={local: PRIVATE_ENV}), dl),
        ("hard link to the local TOML", dict(paths={dl: "layers.inc"}, links={"layers.inc": PRIVATE_TOML}), dl),
        ("hard link to a file of the home", dict(paths={dl: "layers.inc"}, links={"layers.inc": PRIVATE_HOME}), dl),
        ("the Compose override is the env file", dict(paths={ovr: PRIVATE_ENV}), ovr),
        ("the Compose override is a file of the home", dict(paths={ovr: PRIVATE_HOME}), ovr),
        ("the Compose file is the env file", dict(paths={dc: PRIVATE_ENV}), None),
        ("the post-create command names the env file", dict(lifecycle=PRIVATE_ENV), None),
        ("the local env file is a file of the home", dict(paths={"local_env": PRIVATE_HOME}), None),
    ]
    t.reading("AM-24")
    for i, (label, kw, key) in enumerate(rows):
        with t.case(label):
            box = private_box(t, "priv%d" % i, **kw)
            base = box.project_tree()
            pv = box.preview()
            ap = box.apply()
            t.check(pv.outcome == "succeeded" and completed_ok(ap), "%s: the migration still works" % label, reqs="MG-060", result=ap if pv.digest else pv)
            K.canary_scan(t, box, base, [pv, ap], ["MG-060", "MG-062", "MG-131"], forbidden=forbidden)
            if key:
                t.check(any(c.get("code") == "input_not_read" and key in str(c.get("path", "")) for c in pv.conflicts),
                        "%s: input_not_read names the setting" % label, reqs="MG-060", actual=sorted({(c.get("code"), c.get("path")) for c in pv.conflicts}))
    # a path setting of an output is a blocker and leaks nothing either
    for key, target in (("devcontainer_json", PRIVATE_ENV), ("dockerfile", PRIVATE_TOML)):
        with t.case("output path " + key):
            box = private_box(t, "out-" + key, paths={key: target})
            base = box.project_tree()
            snap = box.everything()
            pv = box.preview()
            ap = box.apply()
            t.check("unsupported_output_path" in pv.blockers and ap.outcome == "refused" and box.unchanged(snap),
                    "%s on a private file is refused and nothing changes" % key, reqs=["MG-021", "MG-060"], result=ap)
            K.canary_scan(t, box, base, [pv, ap], ["MG-060", "MG-062", "MG-131"], forbidden=forbidden)


def completed_ok(o) -> bool:
    return (not o.crashed) and o.outcome == "succeeded"


@journey("J-MG-16", ["MG-024", "MG-026", "MG-029", "MG-030", "MG-130"], "Existing output files, .gitignore and unsafe paths")
def j16(t):
    if not (t.need_aibox() and t.need_mgtest()):
        return
    refused_and_untouched(t, "b04-foreign-definition", "MG-026")
    refused_and_untouched(t, "b25-destination-symlink", ["MG-024", "MG-130"])
    # a real link on an output path or its parent (no seam)
    for label, mk in (("parent .devcontainer", "dir"), ("output devcontainer.json", "file")):
        with t.case("real link: " + label):
            box = case_box(t, "c01-minimal", "real-" + mk)
            outside = box.base / "outside"
            if mk == "dir":
                os.rename(box.project / ".devcontainer", outside)
                os.symlink(outside, box.project / ".devcontainer")
            else:
                outside.mkdir()
                (outside / "target.json").write_text("{}\n")
                os.remove(box.project / ".devcontainer/devcontainer.json")
                os.symlink(outside / "target.json", box.project / ".devcontainer/devcontainer.json")
            before = M.tree(outside)
            snap = box.everything()
            pv = box.preview()
            t.check("destination_unsafe" in pv.blockers and pv.outcome == "refused", "a link on an output path or its parent is destination_unsafe", reqs=["MG-024", "MG-130"], result=pv)
            ap = box.apply()
            t.check(ap.outcome == "refused" and M.tree(outside) == before and box.unchanged(snap), "nothing is written through the link", reqs=["MG-024", "MG-130"], result=ap)
    # migrated in place; the CLI has no other destination (g28, g38, g39)
    box = case_box(t, "c01-minimal", "cli")
    snap = box.everything()
    for argv in (["migrate", "preview", "--source", "/abs/old"], ["migrate", "preview", "--destination", "/abs/new"], ["migrate", "preview", "extra"], ["migrate", "preview", "--plan-out", "/abs/p.json"],
                 ["migrate", "apply", "--yes"], ["migrate", "apply", "--force", "--plan-id", "mg-" + "0" * 20, "--digest", "sha256:" + "0" * 64]):
        with t.case(" ".join(argv[2:])):
            o = box.raw(argv + ["--project", str(box.project)])
            t.check(o.exit == 2 and o.res.out.strip() == "" and o.res.err.strip() != "", "a flag or operand that the grammar does not offer is a usage error: exit 2, stdout empty, a diagnostic on stderr", reqs="MG-029", result=o)
    K.tree_unchanged(t, box, snap, "after the usage errors", "MG-029")
    # .gitignore: v0's lines removed, mode kept
    box = case_box(t, "c42-gitignore-mode-kept")
    pv = box.preview()
    K.preview_matches_case(t, "c42-gitignore-mode-kept", pv, reqs="MG-030")
    box.apply()
    t.eq("%o" % (os.stat(box.project / ".gitignore").st_mode & 0o7777), "600", "a replaced .gitignore keeps its permission bits (0600)", reqs="MG-083")
    gi = (box.project / ".gitignore").read_text()
    t.check(".devcontainer/Dockerfile" not in gi.split("\n") and ".devcontainer/devcontainer.json" not in gi.split("\n") and ".aibox-home/" in gi and ".aibox-local.toml" in gi, ".gitignore: v0's two lines are gone, `.aibox-home/` and `.aibox-local.*` stay", reqs="MG-030", actual=gi)
    box.rollback()
    t.eq("%o" % (os.stat(box.project / ".gitignore").st_mode & 0o7777), "600", "the rollback restores the permission bits too", reqs="MG-083")
    # a .gitignore without v0's lines is not an output
    box = case_box(t, "c01-minimal", "gi-clean")
    box.files = dict(box.files)
    box.files[".gitignore"] = ".aibox-home/\n.aibox-local.toml\n"
    box.init()
    pv = box.preview()
    t.check(".gitignore" not in pv.outputs and "gitignore_changed" not in pv.acknowledges, "where .gitignore holds none of v0's lines it is not an output", reqs="MG-030", actual=pv.outputs)
    # an unchanged output is planned unchanged
    box = case_box(t, "c01-minimal", "unchanged")
    box.apply_ok()
    snap = box.everything()
    box.write(".devcontainer/devcontainer.json", "// Generated by aibox — do not edit manually.\n" + (box.project / ".devcontainer/devcontainer.json").read_text())
    pv2 = box.preview()
    t.check(pv2.outcome in ("succeeded", "refused"), "a project that is already migrated previews without a failure", reqs="MG-026", result=pv2)


@journey("J-MG-17", ["MG-013", "MG-023"], "Not a v0 project and an unsupported version")
def j17(t):
    if not (t.need_aibox() and t.need_mgtest()):
        return
    box = case_box(t, "b09-not-v0")
    pv = box.preview()
    K.preview_matches_case(t, "b09-not-v0", pv, reqs="MG-013")
    golden_envelope(t, pv, box, "results/preview-failed.json", "MG-013")
    box = case_box(t, "b05-unsupported-v0")
    pv = box.preview()
    K.preview_matches_case(t, "b05-unsupported-v0", pv, reqs="MG-023")
    t.eq([pv.outcome, pv.code, pv.error.get("category"), pv.exit], ["failed", "unsupported_v0_version", "incompatible", 4], "0.20.1 is unsupported_v0_version, category incompatible, exit 4", reqs="MG-013", result=pv)
    # the line 0.35 and what lies outside it (derived from c01-minimal)
    for ver, ok in (("0.35.0", True), ("0.35.6", True), ("0.35.7", True), ("0.35.99", True), ("0.34.9", False), ("0.36.0", False), ("1.0.0", False)):
        with t.case(ver):
            b = case_box(t, "c01-minimal", "v" + ver.replace(".", "-"))
            b.files = dict(b.files)
            b.files["aibox.lock"] = re.sub(r'cli_version = "[^"]*"', 'cli_version = "%s"' % ver, b.files["aibox.lock"])
            b.init()
            pv = b.preview()
            if ok:
                t.check(pv.outcome == "succeeded", "a lock that pins %s is in the line 0.35" % ver, reqs="MG-023", result=pv)
            else:
                t.check(pv.outcome == "failed" and pv.code == "unsupported_v0_version" and pv.exit == 4 and pv.data is None, "a lock that pins %s fails with unsupported_v0_version and no data" % ver, reqs=["MG-013", "MG-023"], result=pv)
    b = case_box(t, "c01-minimal", "unknown-version")
    b.files = dict(b.files)
    b.files["aibox.lock"] = re.sub(r'cli_version = "[^"]*"\n', "", b.files["aibox.lock"])
    b.init()
    pv = b.preview()
    t.check(pv.outcome == "succeeded" and "v0_version_unknown" in pv.acknowledges, "neither lock nor .aibox-version names a version: the acknowledgement v0_version_unknown", reqs="MG-023", actual=pv.acknowledges, result=pv)
    b = case_box(t, "c01-minimal", "old-version-file")
    b.files = dict(b.files)
    b.files["aibox.lock"] = re.sub(r'cli_version = "[^"]*"\n', "", b.files["aibox.lock"])
    b.files[".aibox-version"] = "0.20.1\n"
    b.init()
    pv = b.preview()
    t.check(pv.code == "unsupported_v0_version", ".aibox-version names the version where the lock has none", reqs="MG-023", result=pv)


@journey("J-MG-18", ["MG-016", "MG-024", "MG-130", "MG-141"], "Links, special files, owners, size and paths outside the project")
def j18(t):
    if not (t.need_aibox() and t.need_mgtest()):
        return
    run_cases(t, "J-MG-18")
    # the seams exist only in the mgtest build: the shipped binary refuses every AIBOX_TEST_ variable
    for var in SEAM_VARS:
        with t.case(var):
            box = case_box(t, "c01-minimal", "untagged")
            snap = box.everything()
            val = {"AIBOX_TEST_IO_ERROR": "1:EIO", "AIBOX_TEST_CLOCK": "2026-12-20T12:00:00Z", "AIBOX_TEST_CRASH_AFTER": "3", "AIBOX_TEST_FREE_BYTES": "100", "AIBOX_TEST_KINDS": "aibox.lock=symlink",
                   "AIBOX_TEST_OWNERS": "aibox.toml=0", "AIBOX_TEST_SIZES": "aibox.lock=2000000", "AIBOX_TEST_UNREADABLE": "aibox.lock", "AIBOX_TEST_CREATE": "link", "AIBOX_TEST_ENDPOINT": "x",
                   "AIBOX_TEST_LOCK_HELD": "1", "AIBOX_TEST_TORN": "1", "AIBOX_TEST_STATE_ROOT": str(box.base / "elsewhere")}[var]
            o = box.call("preview", [], mg=False, seams={var: val})
            t.check(o.exit not in (0, None) and o.outcome != "succeeded", "the aibox without the tag mgtest refuses %s" % var, reqs="MG-141", result=o)
            t.check(box.unchanged(snap), "a refused seam changes nothing", reqs="MG-141")
    # the same facts as real files, without a seam
    box = case_box(t, "c01-minimal", "real-kinds")
    os.remove(box.project / "aibox.lock")
    os.mkfifo(box.project / "aibox.lock")
    pv = box.call("preview", [], mg=False)
    t.check("source_special_file" in pv.blockers and pv.exit == 6, "a real FIFO as aibox.lock is source_special_file (never opened)", reqs=["MG-024", "MG-130"], result=pv)
    box = case_box(t, "c05-local-overrides", "real-link")
    os.remove(box.project / ".aibox-local.toml")
    os.symlink(box.project / "aibox.toml", box.project / ".aibox-local.toml")
    pv = box.call("preview", [], mg=False)
    t.check("source_symlink" in pv.blockers and pv.exit == 6, "a real symbolic link as .aibox-local.toml is source_symlink (never followed)", reqs=["MG-024", "MG-130"], result=pv)
    box = case_box(t, "c05-local-overrides", "real-big")
    (box.project / ".aibox-local.toml").write_text("# " + "x" * (1 << 20) + "\n" + box.read(".aibox-local.toml"))
    pv = box.call("preview", [], mg=False)
    t.check("source_too_large" in pv.blockers, "a real .aibox-local.toml above 1 MiB is source_too_large (read no further)", reqs=["MG-016", "MG-130"], result=pv)
    box = case_box(t, "c39-dockerfile-local-too-large", "real-bigdl")
    (box.project / ".devcontainer/Dockerfile.local").write_text("RUN echo big\n# " + "y" * (3 << 20) + "\n")
    pv = box.call("preview", [], mg=False)
    t.check("input_not_read" in pv.acknowledges and not pv.blockers, "a real Dockerfile.local above 1 MiB is input_not_read and nothing of it is converted", reqs=["MG-016", "MG-024"], result=pv)
    ap = box.apply()
    t.check("echo big" not in (box.project / ".devcontainer/Dockerfile").read_text(), "nothing of an unread Dockerfile.local reaches the Dockerfile", reqs="MG-024", result=ap)
    if os.geteuid() != 0:
        box = case_box(t, "c05-local-overrides", "real-unreadable")
        os.chmod(box.project / ".aibox-local.toml", 0)
        pv = box.call("preview", [], mg=False)
        os.chmod(box.project / ".aibox-local.toml", 0o644)
        t.check("source_unreadable" in pv.blockers, "a real unreadable .aibox-local.toml is source_unreadable", reqs="MG-024", result=pv)
    else:
        t.note("running as root: the real unreadable-file variant is skipped (the seam variant b28 ran)")
    # an optional path that leaves the project is not read (c26) and nothing outside is copied
    box = case_box(t, "c01-minimal", "outside-path")
    box.files = dict(box.files)
    box.files["aibox.toml"] = box.files["aibox.toml"] + '\n[container.paths]\ndockerfile_local = "../outside-dockerfile"\n'
    box.init()
    (box.base / "outside-dockerfile").write_text("RUN echo FROM-OUTSIDE\n")
    pv = box.preview()
    ap = box.apply()
    t.check("input_not_read" in pv.acknowledges and "FROM-OUTSIDE" not in (box.project / ".devcontainer/Dockerfile").read_text(), "a `..` path of Dockerfile.local is input_not_read and nothing of it is copied", reqs=["MG-024", "MG-130"], result=pv)


@journey("J-MG-19", ["MG-014", "MG-016", "MG-052"], "Environment names and limits")
def j19(t):
    if not (t.need_aibox() and t.need_mgtest()):
        return
    for cid in ("b12-environment-collision", "b21-too-many-environments", "b22-environment-name-invalid", "b33-snapshot-too-many-files"):
        with t.case(cid):
            refused_and_untouched(t, cid, ["MG-052", "MG-016", "MG-014"])
    box = case_box(t, "b33-snapshot-too-many-files")
    pv = box.preview()
    t.check(any(c.get("code") == "plan_too_large" for c in pv.conflicts) and len(pv.conflicts) < 1000, "a snapshot with 4100 files gives plan_too_large; the plan never cuts a list silently", reqs="MG-016", actual=len(pv.conflicts))
