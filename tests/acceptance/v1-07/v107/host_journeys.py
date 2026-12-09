"""The host journeys of journeys.md (linux/amd64 with Docker), driven by scripts/verify-v1-07-host.py.

Each journey is a function (t, run). `t` is the framework's T (soft checks, scrubbed
failure details); `run` is the HostRun. Evidence goes to `run.evidence[journey]` as
booleans, hashes, counts and fixed vocabulary only.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import stat
import time
from pathlib import Path
from typing import Callable

from . import host_collect as hc
from .canary import KeyCanary, StringCanary
from .contract import CONTRACT
from .evidence import sha256_hex
from .framework import T, strict_equal
from .host_modes import (Agent, MissingInput, Session, classify_variant, contains, env_var_status, example_path,
                         file_state, make_file_source, parse_up_output, precheck_private_dir, prepare_project,
                         rewrite_config, select_branch, start_agent)
from .host_run import (T_BUILD, T_DOCKER, T_EXEC, T_QUICK, T_SAVE, T_UP, HostRun, expected_calls_seen,
                       found_locations, scan_table, violations)

HOST_JOURNEYS: dict[str, Callable] = {}
READONLY_ERROR = re.compile(r"(?i)read-only file system|operation not permitted|permission denied|resource busy")
NO_AGENT = re.compile(r"(?i)could not open a connection|error connecting to agent|no such file|"
                      r"communication with agent failed|the agent has no identities|connection refused")


def host_journey(jid: str):
    def wrap(f):
        HOST_JOURNEYS[jid] = f
        return f
    return wrap


# --- shared steps -------------------------------------------------------------------------------

def fresh(run: HostRun) -> None:
    """Each journey scans only what it produced itself."""
    from .host_run import Artifacts
    run.artifacts = Artifacts(os.path.join(run.rundir, f"artifacts-{run.next_seq()}"))
    run.mark_window()


def engine_facts(run: HostRun) -> dict:
    res = run.docker(["info", "--format", "{{json .}}"], capture=None)
    facts: dict = {"target": "linux/amd64+docker", "engineReadable": res.ok}
    if res.ok:
        try:
            info = json.loads(res.out)
        except ValueError:
            info = {}
        facts.update(engineVersion=info.get("ServerVersion"), osType=info.get("OSType"),
                     architecture=info.get("Architecture"),
                     rootless=any("rootless" in str(o) for o in info.get("SecurityOptions") or []))
    cli = run.dc(["--version"], run.env(), None, T_QUICK, capture=None)
    facts["cliVersion"] = cli.out.strip() if cli.ok else None
    facts["hostUid"], facts["hostGid"] = os.getuid(), os.getgid()
    return facts


def qualified_target(facts: dict) -> bool:
    return facts.get("osType") == "linux" and facts.get("architecture") in ("x86_64", "amd64")


def recorder_check(t: T, run: HostRun, expected: list[tuple[str, ...]], since: int = 0) -> None:
    calls = run.recorder_calls()[since:]
    missing = expected_calls_seen(calls, expected)
    t.check(bool(calls) and not missing, "the docker recorder logged the docker calls the journey performs (CT-100)",
            actual={"calls": len(calls), "missing": [list(m) for m in missing]})


def finish_scan(t: T, run: HostRun, jid: str, mode: str, s: Session, env: dict, *, exclude: list[str] | None = None,
                project: str | None = None, started: float | None = None, key: str = "scan",
                host_files: dict[str, list[str]] | None = None, targets: list[str] | None = None,
                extra_allowed: list[str] | None = None) -> dict:
    """Collect every scan location for the session's container and image, scan, and check CT-070."""
    if s.cid:
        hc.collect_container(run, s.cid, exclude=exclude)
    if s.image:
        hc.collect_image(run, s.image)
        if s.volume:
            hc.collect_volume(run, s.volume, s.image)
    hc.collect_host_dirs(run, project or s.ws)
    hc.collect_git(run, project or s.ws)
    hc.collect_host_env(run, env)
    hc.collect_buildx_history(run)
    hc.collect_journal(run, started or run.started)
    hc.collect_docs(run)
    for loc, paths in (host_files or {}).items():
        hc.collect_files(run, loc, paths)
    for target in targets or []:
        res = s.exec(["cat", target], capture="container_target")
        if not res.ok:
            run.artifacts.mark_unreadable("container_target")
    table = scan_table(run.artifacts, run.scanner, [*CONTRACT.allowed_locations(mode), *(extra_allowed or [])])
    bad = violations(table)
    t.eq(bad, [], f"no canary in any location the {mode} mode does not allow, and every location was readable (CT-070, CT-074)")
    run.evidence.setdefault(jid, {})[key] = table
    return table


def lines(res) -> list[str]:
    return [ln for ln in res.out.splitlines() if ln.strip()]


def start_example(t: T, run: HostRun, name: str, env_extra: dict[str, str], *, edit=None, build_tag: str | None = None,
                  without_tools: set[str] | None = None) -> Session | None:
    try:
        ws = prepare_project(run, example_path(run, name), name, edit)
    except MissingInput as exc:
        t.missing(str(exc))
        return None
    s = Session(run, ws, env_extra, without_tools or set())
    return s


def run_sequence(t: T, run: HostRun, s: Session, tag: str) -> bool:
    """read-configuration, build, up. Returns whether the container runs."""
    rc = s.read_configuration()
    t.check(rc.ok, "devcontainer read-configuration succeeds (CT-024)", actual=rc.describe())
    b = s.build(tag)
    t.check(b.ok, "devcontainer build succeeds", actual=b.describe(t.ctx.writer.scrub))
    u = s.up()
    return t.check(u.ok and s.cid is not None, "devcontainer up starts the container", actual=u.describe(t.ctx.writer.scrub))


# --- J-CT-10 ---------------------------------------------------------------------------------------

@host_journey("J-CT-10")
def j_ct_10(t: T, run: HostRun) -> None:
    fresh(run)
    started = time.time()
    cs = run.canaries
    decoys = {"var": cs.new_string("decoy variable"), "sock": cs.new_string("decoy socket"),
              "ssh": cs.new_string("decoy ssh file")}
    ssh_dir = os.path.join(run.home, ".ssh")
    os.makedirs(ssh_dir, mode=0o700)
    with open(os.path.join(ssh_dir, "id_decoy"), "w") as fh:
        fh.write(decoys["ssh"].value + "\n")
    os.chmod(os.path.join(ssh_dir, "id_decoy"), 0o600)
    decoy_sock = os.path.join(run.home, "decoy-agent.sock")
    with open(decoy_sock, "w") as fh:               # a decoy path that holds a canary, not a live agent
        fh.write(decoys["sock"].value)
    run.set_decoys({"EXAMPLE_DECOY_API_TOKEN": decoys["var"].value, "SSH_AUTH_SOCK": decoy_sock})
    since = len(run.recorder_calls())
    with t.case("(a) minimal starter, no credential"):
        s = start_example(t, run, "minimal", {})
        if s is None:
            return
        if run_sequence(t, run, s, run.image_tag("min")):
            names = s.exec(["sh", "-c", "env | cut -d= -f1 | sort"])
            run.evidence.setdefault("J-CT-10", {})["baselineEnvNames"] = lines(names)
            run.baseline_env_names = set(lines(names))
            s.exec(["sh", "-c", "cat /proc/self/mountinfo"])
            s.exec(["sh", "-c", 'ls -la "$HOME"; find "$HOME" -maxdepth 3 -type f | head -100'])
            info = hc.container_inspect(run, s.cid) or {}
            dests = sorted(m.get("Destination") for m in info.get("Mounts", []))
            home_dest = [d for d in dests if d.startswith("/home/")]
            t.check(len(dests) == 2 and len(home_dest) == 1,
                    "the container mounts only the project and the home volume (CT-040)", actual={"mounts": len(dests)})
            sock_mounts = [d for d in dests if d.endswith(".sock")]
            t.eq(sock_mounts, [], "no socket is mounted")
            var = s.exec(["sh", "-c", "printenv EXAMPLE_DECOY_API_TOKEN SSH_AUTH_SOCK; true"], capture=None)
            t.check(not contains(var.stdout, decoys["var"]), "the decoy variable is not in the container (CT-101)")
            t.eq(lines(var), [], "neither decoy variable exists in the container")
            env = run.env()
            finish_scan(t, run, "J-CT-10", "no-secret", s, env, started=started)
    with t.case("(b) read-configuration of each credential example, input absent"):
        out = {}
        for name in CONTRACT.credential_examples:
            fresh_ws = start_example(t, run, name, {})
            if fresh_ws is None:
                continue
            res = fresh_ws.read_configuration()
            out[name] = res.ok
            t.check(res.ok, f"{name}: read-configuration passes with the input absent (CT-024)", actual=res.describe())
        run.evidence.setdefault("J-CT-10", {})["readConfiguration"] = out
    recorder_check(t, run, [("run", "create"), ("exec",), ("build", "buildx build")], since)
    run.clear_decoys()


# --- J-CT-11 ---------------------------------------------------------------------------------------

@host_journey("J-CT-11")
def j_ct_11(t: T, run: HostRun) -> None:
    fresh(run)
    started = time.time()
    since = len(run.recorder_calls())
    path, canary = make_file_source(run, "file-bind")
    before = file_state(path)
    s = start_example(t, run, "credential-file-bind", {"EXAMPLE_CREDENTIAL_FILE": path})
    if s is None:
        return
    target = "/run/secrets/example-credential"
    ev = run.evidence.setdefault("J-CT-11", {})
    if run_sequence(t, run, s, run.image_tag("fb")):
        run.keep_container(s, "file-bind", [path])
        read = s.exec(["cat", target], capture=None)
        t.check(read.ok and contains(read.stdout, canary), "reading the target returns the canary (CT-044)")
        for label, script in (("write", f"echo x > {target}"), ("append", f"echo x >> {target}"),
                              ("rm", f"rm -f {target}"), ("mv", f"mv {target} {target}.moved")):
            res = s.sh(script + " 2>&1")
            failed = (not res.ok) or bool(READONLY_ERROR.search(res.out + res.err))
            t.check(failed and bool(READONLY_ERROR.search(res.out + res.err)), f"{label} fails with a read-only error (CT-044)")
        mount = s.sh(f"findmnt -no OPTIONS {target} || grep ' {target} ' /proc/self/mountinfo")
        t.check(re.search(r"(^|[ ,])ro([ ,]|$)", mount.out) is not None, "the mount is ro (CT-044)")
        t.eq(file_state(path), before, "the host file is unchanged in content, owner and mode (CT-081)")
        ids = s.sh("id -u; id -g; stat -c '%u %g %a' " + target)
        ev["containerIdentity"] = lines(ids)
        env = run.env(s.env_extra)
        finish_scan(t, run, "J-CT-11", "file-bind", s, env, exclude=[target], started=started,
                    host_files={"host_source": [path]}, targets=[target])
    with t.case("file absent"):
        s2 = start_example(t, run, "credential-file-bind", {"EXAMPLE_CREDENTIAL_FILE": path + ".absent"})
        if s2 is not None:
            res = s2.up()
            t.check(not res.ok or s2.cid is None, "the start fails with the engine's error (CT-022, CT-080)", actual=res.describe(t.ctx.writer.scrub))
            t.check(not contains(res.stdout + res.stderr, canary), "no canary in the error message")
            left = run.docker(["ps", "-a", "-q", "--filter", f"label=aibox-v107-ws={os.path.basename(s2.ws)}"], capture=None)
            t.eq(lines(left), [], "no container remains")
    recorder_check(t, run, [("run", "create"), ("exec",), ("build", "buildx build")], since)


# --- J-CT-12 ---------------------------------------------------------------------------------------

@host_journey("J-CT-12")
def j_ct_12(t: T, run: HostRun) -> None:
    fresh(run)
    started = time.time()
    since = len(run.recorder_calls())
    agent = start_agent(run)
    if not t.check(agent is not None, "a per-run ssh-agent with a generated key starts (needs ssh-agent, ssh-add, ssh-keygen)"):
        return
    ev = run.evidence.setdefault("J-CT-12", {})
    s = start_example(t, run, "credential-agent", {"SSH_AUTH_SOCK": agent.sock})
    if s is None:
        agent.stop()
        return
    try:
        if run_sequence(t, run, s, run.image_tag("ag")):
            run.keep_container(s, "agent-socket", [agent.sock])
            listing = s.exec(["ssh-add", "-l"], capture=None)
            t.check(listing.ok and agent.fingerprint in listing.out, "ssh-add -l lists the public key (CT-046)")
            data = os.path.join(run.rundir, "challenge.txt")
            Path(data).write_text("aibox-v107 challenge\n")
            pubfile = os.path.join(run.rundir, "work.pub")
            Path(pubfile).write_text(agent.pub + "\n")
            sign = s.sh("cd /tmp && printf 'aibox-v107 challenge\\n' > ch.txt && printf '%s\\n' '" + agent.pub +
                        "' > k.pub && ssh-keygen -Y sign -n aibox-v107 -f k.pub ch.txt && cat ch.txt.sig", capture=None)
            sig = os.path.join(run.rundir, "ch.sig")
            Path(sig).write_bytes(sign.stdout)
            signers = os.path.join(run.rundir, "signers")
            Path(signers).write_text("work " + agent.pub + "\n")
            ver = run.sh(["ssh-keygen", "-Y", "verify", "-f", signers, "-I", "work", "-n", "aibox-v107", "-s", sig],
                         run.env(), run.rundir, T_QUICK, capture=None, stdin=b"aibox-v107 challenge\n")
            t.check(sign.ok and ver.ok, "a signature made through the agent verifies on the host (CT-046)")
            socks = s.sh("find / -xdev -type s 2>/dev/null; cat /proc/net/unix | awk '{print $NF}'")
            t.eq([x for x in lines(socks) if re.search(r"(docker|podman|containerd)\.sock", x)], [],
                 "no runtime socket exists in the container (CT-034)")
            keys = s.sh("find / -xdev \\( -name 'id_*' -o -name '*.pem' -o -name '*_key' \\) -type f 2>/dev/null | head")
            t.eq(lines(keys), [], "no private key file in the container (CT-046)")
            names = s.sh("env | cut -d= -f1 | sort")
            base = getattr(run, "baseline_env_names", None)
            if base is None:
                t.note("no J-CT-10 baseline in this run: the environment comparison uses the variable name only")
                added = [n for n in lines(names) if n == "SSH_AUTH_SOCK"]
            else:
                added = sorted(set(lines(names)) - base - {"_", "PWD", "OLDPWD", "SHLVL"})
            t.eq(added, ["SSH_AUTH_SOCK"], "only SSH_AUTH_SOCK was added to the environment (CT-046)")
            finish_scan(t, run, "J-CT-12", "agent-socket", s, run.env(s.env_extra), started=started)
        agent.stop()
        time.sleep(0.5)
        run.expect_source(agent.sock)              # the agent was stopped on purpose
        with t.case("agent stopped"):
            s2 = start_example(t, run, "credential-agent", {"SSH_AUTH_SOCK": agent.sock})
            if s2 is not None:
                res = s2.up()
                if s2.cid:
                    check = s2.exec(["ssh-add", "-l"], capture=None)
                    t.check(not check.ok or bool(NO_AGENT.search(check.out + check.err)),
                            "ssh-add -l reports no agent (CT-047)")
                    keys = s2.sh("find / -xdev -name 'id_*' -type f 2>/dev/null | head")
                    t.eq(lines(keys), [], "no key file was created (CT-047)")
                else:
                    t.check(True, "the start fails with the agent stopped (CT-047)")
        with t.case("no socket path"):
            s3 = start_example(t, run, "credential-agent", {})
            if s3 is not None:
                res = s3.up()
                t.check(not res.ok or s3.cid is None, "the start fails with no socket path (CT-022, CT-047)")
    finally:
        agent.stop()
    recorder_check(t, run, [("run", "create"), ("exec",), ("build", "buildx build")], since)


# --- J-CT-13 ---------------------------------------------------------------------------------------

VARIANTS = ("containerEnv-localEnv", "remoteEnv-localEnv", "runArgs-env-file")


def variant_edit(variant: str, envfile: str | None):
    def edit(root: Path) -> None:
        def fn(cfg: dict) -> None:
            cfg.pop("remoteEnv", None)
            cfg.pop("containerEnv", None)
            ref = {"EXAMPLE_API_TOKEN": "${localEnv:EXAMPLE_API_TOKEN}"}
            if variant == "containerEnv-localEnv":
                cfg["containerEnv"] = ref
            elif variant == "remoteEnv-localEnv":
                cfg["remoteEnv"] = ref
            else:
                cfg["runArgs"] = [*(a for a in cfg.get("runArgs", []) if not str(a).startswith("--env")),
                                  "--env-file", envfile]
        rewrite_config(str(root), fn)
    return edit


BUILDKIT_NAMED = re.compile(r"buildkit|buildx|builder", re.I)


def check_unset_variant(t: T, s2: Session, canary) -> dict:
    """The variable unset: the container variable is unset (absent, or empty where the CLI expands an
    unset ${localEnv:} to an empty string) and nothing falls back to a value (J-CT-13, READINGS R-40)."""
    up = s2.up()                      # up() returns the CmdResult; the container ID is s2.cid
    if not s2.cid:
        t.check(True, "with the variable unset the start fails and nothing falls back",
                actual=up.describe(t.ctx.writer.scrub))
        t.check(not contains(up.stdout + up.stderr, canary), "no canary in the output of the unset start")
        return {"started": False}
    unset = s2.exec(["printenv", "EXAMPLE_API_TOKEN"], capture=None)
    state = "absent" if not unset.ok and not unset.stdout.strip() else "empty" if unset.ok and not unset.stdout.strip() else "set"
    t.check(state in ("absent", "empty") and not contains(unset.stdout, canary),
            "with the variable unset the container variable is unset or empty and holds no value")
    return {"started": True, "containerVariable": state}


@host_journey("J-CT-13")
def j_ct_13(t: T, run: HostRun) -> None:
    since = len(run.recorder_calls())
    results: dict[str, dict] = {}
    ev = run.evidence.setdefault("J-CT-13", {})
    allowed = CONTRACT.allowed_locations("env-var")
    for variant in VARIANTS:
        with t.case(variant):
            fresh(run)
            started = time.time()
            canary = run.canaries.new_string(f"env {variant}")
            envfile = os.path.join(run.next_dir(run.secrets, "envf"), "provider.env")
            with open(os.open(envfile, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w") as fh:
                fh.write(f"EXAMPLE_API_TOKEN={canary.value}\n")
            extra = {} if variant == "runArgs-env-file" else {"EXAMPLE_API_TOKEN": canary.value}
            n0 = len(run.recorder_calls())
            s = start_example(t, run, "credential-env", extra, edit=variant_edit(variant, envfile))
            if s is None:
                continue
            if not run_sequence(t, run, s, run.image_tag(f"env-{variant[:3]}")):
                continue
            run.keep_container(s, "env-var", [envfile])
            seen = s.exec(["printenv", "EXAMPLE_API_TOKEN"], capture=None)
            e1 = s.sh("cat /proc/1/environ | tr '\\0' '\\n'", capture=None)
            e2 = s.sh("sh -c 'printenv EXAMPLE_API_TOKEN'", capture=None)
            info = run.docker(["inspect", s.cid], capture="runtime_inspect_env")
            hc.collect_container(run, s.cid)
            finish = finish_scan_quiet(run, "env-var", s, run.env(s.env_extra), started)
            argv_leak = any(contains(" ".join(c.argv).encode(), canary) for c in run.recorder_calls()[n0:])
            cls = classify_variant(found_locations(finish), allowed, argv_leak)
            cls.update(visibleInContainer=contains(seen.stdout, canary), inProc1Environ=contains(e1.stdout, canary),
                       inChildEnviron=contains(e2.stdout, canary))
            t.check(cls["visibleInContainer"], "the container variable is set when the value is supplied")
            results[variant] = cls
            # the variable unset: the container variable is unset and nothing falls back
            with t.case("variable unset"):
                Path(envfile).write_text("")
                run.expect_source(envfile)         # emptied on purpose: J-CT-20 expects the empty file
                s2 = start_example(t, run, "credential-env", {}, edit=variant_edit(variant, envfile))
                if s2 is not None:
                    ev.setdefault("unset", {})[variant] = check_unset_variant(t, s2, canary)
    status = env_var_status(results)
    ev["variants"] = results
    ev["envVarStatus"] = status
    ev["compose-env_file"] = "unverified, not run"
    t.check(set(results) == set(VARIANTS), "every derived variant was run (CT-048)", actual=sorted(results))
    recorder_check(t, run, [("run", "create"), ("exec",), ("build", "buildx build")], since)


def finish_scan_quiet(run: HostRun, mode: str, s: Session, env: dict, started: float) -> dict:
    if s.image:
        hc.collect_image(run, s.image)
    hc.collect_host_dirs(run, s.ws)
    hc.collect_git(run, s.ws)
    hc.collect_host_env(run, env)
    hc.collect_buildx_history(run)
    hc.collect_journal(run, started)
    if s.volume and s.image:
        hc.collect_volume(run, s.volume, s.image)
    return scan_table(run.artifacts, run.scanner, CONTRACT.allowed_locations(mode))


# --- J-CT-14 (human) ---------------------------------------------------------------------------

@host_journey("J-CT-14")
def j_ct_14(t: T, run: HostRun) -> None:
    fresh(run)
    started = time.time()
    ev = run.evidence.setdefault("J-CT-14", {})
    since = len(run.recorder_calls())
    env = run.env()
    d = run.next_dir(run.secrets, "sops")
    os.chmod(d, 0o700)
    key_file = os.path.join(d, "age.key")
    gen = run.sh(["age-keygen", "-o", key_file], env, d, T_QUICK, capture=None)
    if not t.check(gen.ok, "age-keygen creates a per-run age key (needs age and sops)", actual=gen.describe()):
        return
    os.chmod(key_file, 0o600)
    key_text = Path(key_file).read_text()
    secret_line = next((ln for ln in key_text.splitlines() if ln.startswith("AGE-SECRET-KEY-")), "")
    pub = next((ln.split(":", 1)[1].strip() for ln in key_text.splitlines() if ln.startswith("# public key:")), "")
    from .canary import LiteralNeedle
    run.canaries.add(LiteralNeedle(secret_line, "age secret key"))
    canary = run.canaries.new_string("sops")
    plain = os.path.join(d, "plain.txt")
    Path(plain).write_text(canary.value + "\n")
    s = start_example(t, run, "credential-sops", {})
    if s is None:
        return
    cipher = os.path.join(s.ws, "secret.enc")
    enc = run.sh(["sops", "encrypt", "--age", pub, "--input-type", "binary", "--output-type", "binary", plain],
                 env, d, T_QUICK, capture=None)
    Path(cipher).write_bytes(enc.stdout)
    os.unlink(plain)
    t.check(enc.ok and not contains(enc.stdout, canary), "the ciphertext is produced and holds no plaintext")
    private = run.next_dir(run.secrets, "private")
    os.chmod(private, 0o700)
    out_file = os.path.join(private, "example-credential")
    card = run.recipe_card("sops-age")
    approval = run.approve(card)               # the harness never approves on its own
    ev["authorization"] = approval
    t.check(approval.get("approved") is True, "the operator reviewed and approved the card (CT-030)")
    if not approval.get("approved"):
        return
    pre_ok = precheck_private_dir(private, s.ws)
    ev["precheck"] = pre_ok
    t.check(pre_ok["ok"], "the precheck passes for a 0700 directory owned by the user outside the project (CT-052)")
    old_umask = os.umask(0o077)
    try:
        dec = run.sh(["sops", "decrypt", "--output", out_file, cipher],
                     run.env({"SOPS_AGE_KEY_FILE": key_file}), d, T_QUICK, capture="native_cli_output")
    finally:
        os.umask(old_umask)
    t.check(dec.ok, "sops decrypt --output succeeds (CT-050)", actual=dec.describe(t.ctx.writer.scrub))
    st = os.stat(out_file) if os.path.exists(out_file) else None
    t.check(st is not None and stat.S_IMODE(st.st_mode) == 0o600, "the plaintext is mode 0600 (CT-052)")
    t.check(stat.S_IMODE(os.stat(private).st_mode) == 0o700, "the plaintext is in a 0700 directory (CT-052)")
    t.check(not str(Path(out_file).resolve()).startswith(str(Path(s.ws).resolve())), "the plaintext is outside the project (CT-052)")
    s.env_extra = {"EXAMPLE_SOPS_OUTPUT": out_file}
    if run_sequence(t, run, s, run.image_tag("sops")):
        run.keep_container(s, "sops-age", [out_file])
        read = s.exec(["cat", "/run/secrets/example-credential"], capture=None)
        t.check(read.ok and contains(read.stdout, canary), "the target holds the canary (CT-083)")
        finish_scan(t, run, "J-CT-14", "sops-age", s, run.env(s.env_extra), exclude=["/run/secrets/example-credential"],
                    started=started, host_files={"host_ciphertext": [cipher], "host_private_plaintext": [out_file]},
                    targets=["/run/secrets/example-credential"])
        s.stop()
        gone = cleanup_plaintext(out_file, private)
        run.expect_source(out_file)                # removed on purpose: J-CT-20 expects it absent
        t.check(gone, "after cleanup no plaintext exists on the host (CT-054)")
    with t.case("failures"):
        # the age key missing
        o1 = os.path.join(private, "missing-key.dec")
        r1 = run.sh(["sops", "decrypt", "--output", o1, cipher], run.env({"SOPS_AGE_KEY_FILE": os.path.join(d, "nokey")}), d, T_QUICK)
        t.check(not r1.ok and not os.path.exists(o1), "a missing age key fails with no plaintext left (CT-053)")
        # a corrupted ciphertext
        bad = os.path.join(d, "corrupt.enc")
        Path(bad).write_bytes(Path(cipher).read_bytes()[:-7] + b"corrupt")
        o2 = os.path.join(private, "corrupt.dec")
        r2 = run.sh(["sops", "decrypt", "--output", o2, bad], run.env({"SOPS_AGE_KEY_FILE": key_file}), d, T_QUICK)
        t.check(not r2.ok and not os.path.exists(o2), "a corrupted ciphertext fails with no plaintext left (CT-053)")
        # a wide output directory: the precheck refuses before sops runs
        wide = run.next_dir(run.secrets, "wide")
        os.chmod(wide, 0o755)
        pre = precheck_private_dir(wide, s.ws)
        refused_wide = (not pre["ok"]) and (not pre["mode0700"])
        t.check(refused_wide, "a 0755 output directory is refused by the precheck, before sops runs (CT-052)", actual=pre)
        inside = os.path.join(s.ws, "plain-out")
        os.makedirs(inside, mode=0o700, exist_ok=True)
        pre_inside = precheck_private_dir(inside, s.ws)
        refused_inside = (not pre_inside["ok"]) and (not pre_inside["outsideProject"])
        t.check(refused_inside, "an output directory inside the project is refused by the precheck (CT-052)", actual=pre_inside)
        t.check(not os.listdir(wide), "no plaintext is written to the wide directory")
        ev["precheckRefusals"] = {"mode0755": refused_wide, "insideProject": refused_inside}
        ev["precheckDirectoryRefused"] = refused_wide and refused_inside
        # a failed start after a successful decrypt: the cleanup step removes the plaintext
        o3 = os.path.join(private, "after-failed-start.dec")
        r3 = run.sh(["sops", "decrypt", "--output", o3, cipher], run.env({"SOPS_AGE_KEY_FILE": key_file}), d, T_QUICK)
        s4 = Session(run, s.ws, {"EXAMPLE_SOPS_OUTPUT": o3}, set())
        broken = run.hostenv.build({"EXAMPLE_SOPS_OUTPUT": o3, "DOCKER_HOST": "unix:///nonexistent/docker.sock"})
        up = run.dc(["up", "--workspace-folder", s4.ws, *s4.labels], broken, s4.ws, 120)
        t.check(r3.ok and not up.ok, "a failed start follows a successful decrypt (CT-053)")
        t.check(cleanup_plaintext(o3, private), "the cleanup step removes the plaintext after the failed start (CT-054)")
    ev.setdefault("precheckDirectoryRefused", False)       # set only by the observation above
    recorder_check(t, run, [("run", "create"), ("exec",), ("build", "buildx build")], since)


def cleanup_plaintext(path: str, directory: str) -> bool:
    """The recipe's manual cleanup, as a command the operator would run, then its check."""
    try:
        if os.path.exists(path):
            size = os.path.getsize(path)
            with open(path, "r+b") as fh:
                fh.write(b"\0" * size)
            os.unlink(path)
    except OSError:
        return False
    return not os.path.exists(path)


# --- J-CT-16 ---------------------------------------------------------------------------------------

@host_journey("J-CT-16")
def j_ct_16(t: T, run: HostRun) -> None:
    fresh(run)
    since = len(run.recorder_calls())
    env = run.env()
    probe: dict = {"cliVersion": None, "engineVersion": None, "buildxVersion": None, "exitCodeWithSecret": None,
                   "exitCodeWithoutSecret": None, "imageProducedWithoutSecret": None, "failingStep": None,
                   "selectedBranch": "probe_invalid"}
    # CT-107: the record-only read-configuration probe comes first, before EXAMPLE_FIXTURE_TOKEN is set.
    run.evidence["read-configuration-probe"] = read_configuration_probe(t, run)
    facts = engine_facts(run)
    probe["cliVersion"], probe["engineVersion"] = facts.get("cliVersion"), facts.get("engineVersion")
    bx = run.docker(["buildx", "version"], env, capture="native_cli_output")
    probe["buildxVersion"] = bx.out.strip() if bx.ok else None
    if not bx.ok:
        t.check(True, "docker buildx version fails: the probe is probe_invalid and stops")
        run.evidence["buildkit-probe"] = probe
        return
    canary = run.canaries.new_string("buildkit probe")
    ws = prepare_project(run, CONTRACT.fixture("buildkit-project"), "buildkit-probe")
    rewrite_config(ws, lambda cfg: cfg["build"].update(options=["--secret", "id=fixture_token,env=EXAMPLE_FIXTURE_TOKEN"]))
    s = Session(run, ws, {"EXAMPLE_FIXTURE_TOKEN": canary.value})
    tag1, tag2 = run.image_tag("probe-a"), run.image_tag("probe-b")
    first = s.build(tag1)
    probe["exitCodeWithSecret"] = first.exit
    second_session = Session(run, ws, {})
    second = second_session.build(tag2)
    probe["exitCodeWithoutSecret"] = second.exit
    image = run.docker(["image", "inspect", "--format", "{{.Id}}", tag2], capture=None)
    probe["imageProducedWithoutSecret"] = image.ok
    probe["failingStep"] = failing_step(second.out + second.err)
    probe["selectedBranch"] = select_branch(True, first.exit, second.exit, image.ok)
    for res in (first, second, bx):
        t.check(not run.scanner.scan_bytes(res.stdout + res.stderr).found, "no canary in the probe's captured output (CT-063)")
    t.check(probe["selectedBranch"] in ("A", "B"), "the probe selects a branch")
    run.evidence["buildkit-probe"] = probe
    recorder_check(t, run, [("build", "buildx build")], since)


PROBE_MEMBERS = ("mounts", "privileged", "workspaceMount", "capAdd", "securityOpt", "containerEnv")
CWF = "${containerWorkspaceFolder}"


def json_type(v) -> str:
    if v is None:
        return "null"
    if isinstance(v, bool):
        return "boolean"
    if isinstance(v, (int, float)):
        return "number"
    return {str: "string", list: "array", dict: "object"}.get(type(v), "other")


def probe_projects(repo: Path | None = None) -> list[tuple[str, Path]]:
    """Exactly the projects of evidence.readConfigurationProbe: never malicious-project or classification."""
    out = [(ex["root"], (repo or CONTRACT.repo) / ex["root"]) for ex in CONTRACT.credential_examples.values()]
    out += [(f"fixtures/{n}", CONTRACT.fixture(n)) for n in ("type-probe", "type-probe-mounts", "buildkit-project", "canary-project")]
    return out


def probe_record(project: str, exit_code: int | None, merged) -> dict:
    """The record of one project: only exit code, JSON types and counts, member names, and booleans. Never a value."""
    rec: dict = {"project": project, "exitCode": exit_code, "members": {}, "mountElements": [],
                 "containsContainerWorkspaceFolder": {"mounts": [], "runArgs": []}}
    if not isinstance(merged, dict):
        return rec
    for name in PROBE_MEMBERS:
        if name not in merged:
            continue                       # an absent member has no JSON type: nothing is recorded
        v = merged[name]
        rec["members"][name] = {"type": json_type(v), "count": len(v) if isinstance(v, (list, dict)) else None}
    mounts = merged.get("mounts")
    if isinstance(mounts, list):
        for el in mounts:
            item = {"type": json_type(el)}
            if isinstance(el, dict):
                item["members"] = {str(k): json_type(v) for k, v in el.items()}
            rec["mountElements"].append(item)
            if isinstance(el, str):
                rec["containsContainerWorkspaceFolder"]["mounts"].append(CWF in el)
    run_args = merged.get("runArgs")
    if isinstance(run_args, list):
        rec["containsContainerWorkspaceFolder"]["runArgs"] = [CWF in a for a in run_args if isinstance(a, str)]
    return rec


def read_configuration_probe(t: T, run: HostRun) -> dict:
    """`devcontainer read-configuration --include-merged-configuration` on each probe project. Stdout is
    parsed in memory and never captured or written. Record-only: no check depends on the outcome."""
    import json as _json
    records = []
    for label, src in probe_projects(run.repo):
        exit_code, merged = None, None
        if src.is_dir():
            ws = prepare_project(run, src, "probe-" + label.replace("/", "-"))
            res = run.dc(["read-configuration", "--include-merged-configuration", "--workspace-folder", ws], run.env(), ws,
                         T_DOCKER, capture=None)
            exit_code = res.exit
            try:
                merged = (_json.loads(res.out.strip().splitlines()[-1]) if res.out.strip() else {}).get("mergedConfiguration")
            except (ValueError, IndexError, AttributeError):
                merged = None
        records.append(probe_record(label, exit_code, merged))
    t.check("EXAMPLE_FIXTURE_TOKEN" not in run.env(), "the read-configuration probe ran before EXAMPLE_FIXTURE_TOKEN is set (CT-107)")
    return {"projects": records}


def failing_step(output: str) -> str | None:
    """The failing step as `[n/m] RUN ...` from the Dockerfile (no secret value is on that line)."""
    m = re.findall(r"\[\s*\d+/\d+\]\s+RUN[^\n]*", output)
    return m[-1][:160] if m else None


OPENSSH_CLIENT_VERSION = "1:10.0p1-7+deb13u4"      # Debian 13 package, recorded in the J-CT-19 evidence
DERIVED_LAYER = """
# test-only layer of the V1-07 acceptance run (not part of the starter)
USER root
RUN apt-get -o Acquire::https::Verify-Peer=true update \\
    && apt-get install -y --no-install-recommends openssh-client=%s \\
    && rm -rf /var/lib/apt/lists/*
USER ${USERNAME}
CMD ["sleep", "infinity"]
"""


def add_openssh_client(root: Path) -> None:
    """Append the test-only layer to the disposable copy of the starter's Dockerfile."""
    df = root / ".devcontainer" / "Dockerfile"
    df.write_text(df.read_text() + DERIVED_LAYER % OPENSSH_CLIENT_VERSION)


def dir_hash(path: Path) -> str:
    h = hashlib.sha256()
    for p in sorted(path.rglob("*")):
        if p.is_file():
            h.update(str(p.relative_to(path)).encode())
            h.update(p.read_bytes())
    return h.hexdigest()


# --- J-CT-17 / 18 / 19 ----------------------------------------------------------------------------

@host_journey("J-CT-17")
def j_ct_17(t: T, run: HostRun) -> None:
    fresh(run)
    path, canary = make_file_source(run, "custom-user")
    target = "/home/dev/example-credential"

    def edit(root: Path) -> None:
        rewrite_config(str(root), lambda cfg: cfg.setdefault("mounts", []).append(
            f"type=bind,source=${{localEnv:EXAMPLE_CREDENTIAL_FILE}},target={target},readonly"))
    try:
        ws = prepare_project(run, run.repo / "examples" / "custom-user", "custom-user", edit)
    except MissingInput as exc:
        t.missing(str(exc))
        return
    s = Session(run, ws, {"EXAMPLE_CREDENTIAL_FILE": path})
    if not run_sequence(t, run, s, run.image_tag("cu")):
        return
    run.keep_container(s, "file-bind", [path])
    read = s.exec(["sh", "-c", f"id -un; cat {target}"], capture=None)
    t.check(read.ok and contains(read.stdout, canary) and lines(read)[0] == "dev",
            "the container user dev reads the file at the stated target (CT-025)")
    st = s.sh(f"stat -c '%u %g %a' {target}; stat -c '%u %g %a' $(dirname {target}); id -u; id -g")
    rows = lines(st)
    t.check(len(rows) >= 4, "owner and mode of the target and of its parent directory were read")
    if len(rows) >= 4:
        parent_mode = int(rows[1].split()[2], 8)
        t.check(parent_mode & 0o002 == 0, "the parent directory is not world-writable (CT-025)")
        host_uid = os.getuid()
        run.evidence["J-CT-17"] = {"hostUid": host_uid, "hostGid": os.getgid(), "containerUid": int(rows[2]),
                                   "containerGid": int(rows[3]), "targetOwnerUid": int(rows[0].split()[0]),
                                   "targetMode": rows[0].split()[2], "parentMode": rows[1].split()[2],
                                   "rootless": engine_facts(run).get("rootless")}
        statement = recipe_owner_statement(run)
        t.check(statement is not None, "the file-bind recipe states who owns the target (CT-025)")
        owner = int(rows[0].split()[0])
        observed = "host user" if owner == host_uid else ("container user" if owner == int(rows[2]) else "other")
        run.evidence["J-CT-17"]["observedOwner"] = observed
        t.check(statement == observed, "the recipe's statement about ownership matches the observed owner (CT-025)",
                actual={"statement": statement, "observed": observed})


def recipe_owner_statement(run: HostRun) -> str | None:
    page = run.repo / CONTRACT.modes["file-bind"]["recipePath"]
    if not page.is_file():
        return None
    text = page.read_text()
    m = re.search(r"(?i)owned by (the )?(host user|container user|root)", text)
    return m.group(2).lower() if m else None


@host_journey("J-CT-18")
def j_ct_18(t: T, run: HostRun) -> None:
    ev = run.evidence.setdefault("J-CT-18", {})
    modes = {"credential-file-bind": "file-bind", "credential-agent": "agent-socket", "credential-env": "env-var",
             "credential-sops": "sops-age"}
    for name, mode in modes.items():
        fresh(run)
        with t.case(name):
            extra, cleanup = mode_source(t, run, name)
            if extra is None:
                continue
            s = start_example(t, run, name, extra)
            if s is None or not run_sequence(t, run, s, run.image_tag("c18")):
                continue
            run.keep_container(s, mode, [])
            socks = s.sh("find / -xdev -type s 2>/dev/null; awk '{print $NF}' /proc/net/unix | tail -n +2")
            allowed_sock = ["/run/host-agent.sock"] if mode == "agent-socket" else []
            found = [x for x in lines(socks) if x.startswith("/") and x not in allowed_sock]
            t.eq([x for x in found if re.search(r"(docker|podman|containerd|buildkit)", x)], [], "no runtime socket (CT-033, CT-034)")
            gw = s.sh(gateway_script())
            ip = lines(gw)[0] if gw.ok and lines(gw) else None
            refused = []
            if ip:
                for port in (2375, 2376):
                    c = s.exec(["bash", "-c", f"timeout 3 bash -c 'echo > /dev/tcp/{ip}/{port}'"])
                    refused.append(not c.ok)
            t.check(bool(refused) and all(refused), "connect attempts to the bridge gateway on 2375 and 2376 are refused (CT-033)")
            hosts = s.sh("printenv DOCKER_HOST CONTAINER_HOST; true")
            t.eq(lines(hosts), [], "DOCKER_HOST and CONTAINER_HOST are unset")
            bins = s.sh("command -v docker podman nerdctl; test -e \"$HOME/.docker/config.json\" && echo cfg; true")
            t.eq(lines(bins), [], "no docker, podman or nerdctl binary and no ~/.docker/config.json")
            mcp = s.sh("find / -xdev \\( -name 'mcp.json' -o -name '.mcp.json' -o -name 'claude_desktop_config.json' "
                       "-o -path '*aibox*policy*' \\) 2>/dev/null | head")
            t.eq(lines(mcp), [], "no operator MCP configuration and no aibox operator policy")
            leak = s.sh("cat /proc/self/mountinfo; for f in /proc/[0-9]*/environ; do tr '\\0' '\\n' < $f 2>/dev/null; done", capture=None)
            t.eq(host_path_leaks(leak.stdout, run, [s.ws, *[v for v in extra.values() if v.startswith("/")]]), [],
                 "no host-home or run-root path in the mount list or any environment, apart from the run's own mounts (CT-033)")
            if mode == "agent-socket":
                keys = s.exec(["ssh-add", "-L"], capture=None)
                t.eq(len(lines(keys)), 1, "ssh-add -L shows only the per-run work key (CT-018)")
                ev["workKeyInAuthorizedKeys"] = run.work_key_authorized(extra.get("SSH_AUTH_SOCK"))
                t.check(ev["workKeyInAuthorizedKeys"] is False, "the work key is not in the host's authorized keys (CT-103)")
            cleanup()


def gateway_script(route: str = "/proc/net/route") -> str:
    """POSIX sh (dash): the default gateway of a /proc/net/route file as dotted decimal."""
    return ("gw=$(awk '$2==\"00000000\"{print $3; exit}' " + route + "); "
            "a=$(echo $gw | cut -c7-8); b=$(echo $gw | cut -c5-6); c=$(echo $gw | cut -c3-4); d=$(echo $gw | cut -c1-2); "
            "echo $((0x$a)).$((0x$b)).$((0x$c)).$((0x$d))")


def host_path_leaks(text: bytes, run: HostRun, own_mounts: list[str]) -> list[str]:
    """Which host roots (home, run root) appear in the mount list or environments outside the
    run's own mounts. The run root is in /proc/self/mountinfo by design: the workspace and the
    delivered source are bind mounts, so lines naming them are not leaks."""
    own = [m.encode() for m in own_mounts if m]
    kept = [ln for ln in text.splitlines() if not any(m in ln for m in own)]
    body = b"\n".join(kept)
    return [name for name, root in (("home", run.home), ("runRoot", run.root)) if root.encode() in body]


def mode_source(t: T, run: HostRun, name: str):
    """(env extras, cleanup callable) for a credential example, or (None, noop)."""
    if name == "credential-file-bind":
        path, _ = make_file_source(run, "c18-file")
        return {"EXAMPLE_CREDENTIAL_FILE": path}, lambda: None
    if name == "credential-agent":
        agent = start_agent(run)
        if not t.check(agent is not None, "a per-run ssh-agent starts"):
            return None, lambda: None
        run.agents[agent.sock] = agent
        return {"SSH_AUTH_SOCK": agent.sock}, agent.stop
    if name == "credential-env":
        c = run.canaries.new_string("c18-env")
        return {"EXAMPLE_API_TOKEN": c.value}, lambda: None
    path, _ = make_file_source(run, "c18-sops")
    return {"EXAMPLE_SOPS_OUTPUT": path}, lambda: None


@host_journey("J-CT-19")
def j_ct_19(t: T, run: HostRun) -> None:
    fresh(run)
    ev = run.evidence.setdefault("J-CT-19", {})
    # The frozen starter has no ssh-keygen. A test-only image derived from it adds the pinned
    # openssh-client package; the observation is of a real provider tool's file mode (READINGS R-30).
    src = example_path(run, "minimal")
    starter_hash = dir_hash(src)
    s = start_example(t, run, "minimal", {}, edit=add_openssh_client)
    ev.update(testOnlyDerivedImage=True, opensshClientPinned=OPENSSH_CLIENT_VERSION, starterSha256=starter_hash,
              starterUnchanged=dir_hash(src) == starter_hash)
    if s is None or not run_sequence(t, run, s, run.image_tag("home")):
        return
    ver = s.sh("dpkg-query -W -f='${Version}' openssh-client", capture=None)
    ev["opensshClientInstalled"] = ver.out.strip()
    t.eq(ver.out.strip(), OPENSSH_CLIENT_VERSION, "the derived image holds the pinned openssh-client")
    mk = s.sh("umask 022; ssh-keygen -q -t ed25519 -m PKCS8 -N '' -f \"$HOME/.provider-credential\" && "
              "stat -c '%U %a' \"$HOME\" \"$HOME/.provider-credential\"")
    t.check(mk.ok, "ssh-keygen creates a provider-native credential file inside the container")
    rows = lines(mk)
    ev["homeOwnerMode"], ev["fileOwnerMode"] = (rows + ["", ""])[:2]
    pem = s.sh("cat \"$HOME/.provider-credential\"", capture=None).out
    try:
        run.canaries.add(KeyCanary.from_pem(pem, "in-container key"))
    except ValueError:
        t.check(False, "the generated file is a PKCS8 Ed25519 key")
    s.stop()
    s.remove()
    s2 = Session(run, s.ws, {})
    s2.up()
    persisted = s2.sh("test -s \"$HOME/.provider-credential\" && echo yes", capture=None)
    t.check("yes" in persisted.out, "the file persists in the named home after the container was removed and started again (CT-041)")
    status = run.sh(["git", "-C", s.ws, "status", "--porcelain"], run.env(), s.ws, T_QUICK, capture=None)
    t.eq(lines(status), [], "git status of the project is clean")
    hc.collect_host_dirs(run, s.ws)
    hc.collect_git(run, s.ws)
    table = scan_table(run.artifacts, run.scanner, [], not_scanned_reason={
        "home_volume": "the home volume is sensitive and is not scanned for absence (CT-076)"})
    t.eq([loc for loc in violations(table) if loc != "home_volume"], [], "no project file or aibox output holds the key (CT-076)")
    ev["scan"] = table
    ev["homeVolumeSensitive"] = True
    ev["homeVolumeScannedForAbsence"] = False
    run.keep_container(s2, "persistent-home", [])


# --- J-CT-20 / 21 -------------------------------------------------------------------------------------

@host_journey("J-CT-20")
def j_ct_20(t: T, run: HostRun) -> None:
    fresh(run)
    ev = run.evidence.setdefault("J-CT-20", {"modes": {}})
    kept = list(run.kept)
    t.check(bool(kept), "containers of J-CT-11 to J-CT-14 are available to stop and remove")
    for item in kept:
        mode = item["mode"]
        with t.case(mode):
            s: Session = item["session"]
            stop = s.stop()
            t.check(stop.ok, "the container stops")
            rm = s.remove()
            t.check(rm.ok, "the container is removed by its exact ID")
            t.check(not s.exists(), "the container no longer exists (CT-081)")
            t.eq([n for n, st in item["sources"].items() if st != file_state(n)] if item["sources"] else [], [],
                 "host sources are unchanged in content, owner and mode (CT-081)")
            vol = run.docker(["volume", "inspect", "--format", "{{.Name}}", s.volume], capture=None) if s.volume else None
            t.check(vol is None or vol.ok, "the named home volume still exists (CT-081)")
            if s.volume and s.image:
                hc.collect_volume(run, s.volume, s.image)
            if s.image:
                run.docker(["image", "rm", "-f", s.image], capture=None)
            ev["modes"][mode] = {"containerGone": not s.exists(), "homeVolumeExists": bool(vol and vol.ok)}
    hc.collect_host_dirs(run)
    table = scan_table(run.artifacts, run.scanner, [])
    t.eq([loc for loc in violations(table) if loc != "home_volume"], [], "no canary remains in any scanned location that is not allowed (CT-081)")
    ev["scan"] = table
    ev["leftovers"] = run.leftovers()
    run.kept.clear()


def recipe_prereq_commands(run: HostRun, mode: str) -> list[str]:
    """The prerequisite check commands the recipe's Prerequisites section gives: fenced shell
    lines and inline `command -v ...` / `test ...` spans."""
    from . import docs
    page = run.repo / CONTRACT.modes[mode]["recipePath"]
    if not page.is_file():
        return []
    sec = docs.parse(page.read_text()).section("prerequisites")
    if sec is None:
        return []
    cmds: list[str] = []
    for blk in docs.blocks(sec.lines):
        cmds += [ln.strip() for ln in blk.lines if ln.strip() and not ln.strip().startswith("#")]
    prose = "\n".join(ln for ln in sec.lines)
    for span in re.findall(r"`([^`\n]+)`", prose):
        if re.match(r"(command -v|which|type|test)\b", span.strip()):
            cmds.append(span.strip())
    if not cmds:                                      # a check written in plain prose
        cmds += [m.strip() for m in re.findall(r"\b(command -v [A-Za-z0-9_. -]+?)(?=[.;,]|$)", prose, re.M)]
    return cmds


def run_prereq_check(t: T, run: HostRun, mode: str, tools: list[str], without: set[str]) -> dict:
    """Run the recipe's own prerequisite check with the provider removed from PATH (CT-059).
    Named is true only if the check failed and names a missing tool, in its output or its text."""
    cmds = recipe_prereq_commands(run, mode)
    out = {"commandsFound": len(cmds), "failed": False, "named": False}
    if not t.check(bool(cmds), f"the {mode} recipe gives a runnable prerequisite check (CT-059)"):
        return out
    env = run.env(without_tools=without)
    d = run.next_dir(run.secrets, "prereq")
    for cmd in cmds:
        res = run.sh(["/bin/sh", "-c", cmd], env, d, T_QUICK, capture="native_cli_output")
        if res.ok:
            continue
        out["failed"] = True
        text = res.out + res.err + " " + cmd
        if any(tool in text for tool in tools):
            out["named"] = True
    t.check(out["failed"], f"the recipe's prerequisite check fails when {'/'.join(tools)} is unavailable (CT-059)")
    t.check(out["named"], "the failing prerequisite check names the missing tool (CT-059)")
    return out


@host_journey("J-CT-21")
def j_ct_21(t: T, run: HostRun) -> None:
    fresh(run)
    ev = run.evidence.setdefault("J-CT-21", {})
    since = len(run.recorder_calls())

    other_used = False

    def window(mark: int) -> list:
        return run.recorder_calls()[mark:]
    with t.case("agent-socket"):
        ev["agent-socket"] = run_prereq_check(t, run, "agent-socket", ["ssh-add", "ssh-agent"], {"ssh-agent", "ssh-add"})
        mark = len(run.recorder_calls())
        s = start_example(t, run, "credential-agent", {})
        if s is not None:
            up = s.up()
            t.check(not up.ok or s.cid is None, "the native sequence fails at up with SSH_AUTH_SOCK unset (CT-059, CT-080)")
            left = run.docker(["ps", "-a", "-q", "--filter", f"label=aibox-v107-ws={os.path.basename(s.ws)}"], capture=None)
            t.eq(lines(left), [], "no container remains, so no other mode delivered anything (CT-059)")
            # this mode legitimately reaches docker run; what it must not do is mount anything else
            runs = [c for c in window(mark) if c.sub in (("run",), ("create",))]
            other = any(re.search(r"docker\.sock|podman\.sock|\.ssh|/run/secrets", " ".join(c.argv)) for c in runs)
            other_used = other_used or other
            t.check(not other, "the failed start mounted no other credential source (CT-059)")
            t.check(not run.scanner.scan_bytes(up.stdout + up.stderr).found, "no canary in the output (CT-080)")
    with t.case("sops-age"):
        ev["sops-age"] = run_prereq_check(t, run, "sops-age", ["sops", "age"], {"sops", "age", "age-keygen"})
        mark = len(run.recorder_calls())
        s = start_example(t, run, "credential-sops", {})
        if s is not None:
            d = run.next_dir(run.secrets, "no-sops")
            res = run.sh(["sops", "decrypt", "--output", os.path.join(d, "out"), "x"], run.env(without_tools={"sops", "age", "age-keygen"}),
                         d, T_QUICK)
            t.check(res.missing_tool or not res.ok, "the native sops step fails at the exact step when sops is not on PATH (CT-059)")
            t.check(not os.listdir(d), "no plaintext copy is made")
            started = [c.sub for c in window(mark) if c.sub[:1] in (("run",), ("create",), ("exec",))]
            other_used = other_used or bool(started)
            t.eq(started, [], "no container was started or used instead (CT-059)")
    with t.case("buildkit"):
        other_used = buildkit_unavailable_case(t, run, ev) or other_used
    ev["otherModeUsed"] = other_used


def buildkit_off_env(run: HostRun) -> dict[str, str]:
    """BuildKit unavailable for this run only: DOCKER_BUILDKIT=0 for the classic client and a builder that
    does not exist for buildx, which ignores DOCKER_BUILDKIT (READINGS R-40, deviation for credential-transfer@v3)."""
    return {"DOCKER_BUILDKIT": "0", "BUILDX_BUILDER": f"aibox-v107-missing-{run.run_id}"}


def buildkit_unavailable_case(t: T, run: HostRun, ev: dict) -> bool:
    """The buildkit case of J-CT-21. Returns whether another mode or a container was used."""
    off = buildkit_off_env(run)
    premise = run.docker(["buildx", "inspect"], run.env(off), capture=None)
    ev["buildkit"] = {"premise": {"buildxInspectFailed": not premise.ok, "builder": off["BUILDX_BUILDER"]}}
    if premise.ok:
        t.missing("BuildKit cannot be made unavailable here: `docker buildx inspect` still succeeds with "
                  f"DOCKER_BUILDKIT=0 and BUILDX_BUILDER={off['BUILDX_BUILDER']} (J-CT-21 premise)")
        return False
    canary = run.canaries.new_string("disabled buildkit")
    mark = len(run.recorder_calls())
    ws = prepare_project(run, CONTRACT.fixture("buildkit-project"), "buildkit-off")
    rewrite_config(ws, lambda cfg: cfg["build"].update(options=["--secret", "id=fixture_token,env=EXAMPLE_FIXTURE_TOKEN"]))
    s = Session(run, ws, {"EXAMPLE_FIXTURE_TOKEN": canary.value, **off})
    tag = run.image_tag("nobk")
    res = s.build(tag)
    t.check(not res.ok, "the build fails with BuildKit made unavailable (DOCKER_BUILDKIT=0 and a missing buildx builder) (CT-059)",
            actual=res.describe(t.ctx.writer.scrub))
    t.check(not run.docker(["image", "inspect", tag], capture=None).ok, "no image is built")
    t.check(not run.scanner.scan_bytes(res.stdout + res.stderr).found, "no canary in the output (CT-080)")
    t.check(BUILDKIT_NAMED.search(res.out + res.err) is not None,
            "the failure output names the missing prerequisite: BuildKit, buildx or the builder (CT-059)")
    started = [c.sub for c in run.recorder_calls()[mark:] if c.sub[:1] in (("run",), ("create",))]
    t.eq(started, [], "no container was started instead (CT-059)")
    return bool(started)


def tool_missing(run: HostRun, env: dict, tools: list[str]) -> list[str]:
    from .proc import which_in
    return [x for x in tools if not which_in(x, env["PATH"])]


def prereq_names(text: str, pattern: str) -> bool:
    return re.search(pattern, text, re.I) is not None


# --- J-CT-23 / 24 -------------------------------------------------------------------------------------

def buildkit_common(t: T, run: HostRun, jid: str, branch: str) -> None:
    fresh(run)
    started = time.time()
    since = len(run.recorder_calls())
    canary = run.canaries.new_string(f"buildkit {branch}")
    ws = prepare_project(run, CONTRACT.fixture("buildkit-project"), f"buildkit-{branch}")
    ev = run.evidence.setdefault(jid, {"branch": branch})
    tag = run.image_tag(f"bk{branch.lower()}")
    if branch == "A":
        rewrite_config(ws, lambda cfg: cfg["build"].update(options=["--secret", "id=fixture_token,env=EXAMPLE_FIXTURE_TOKEN"]))
        s = Session(run, ws, {"EXAMPLE_FIXTURE_TOKEN": canary.value})
        res = s.build(tag)
        image = tag
        # `up` must run the image that was built with the secret, not rebuild without it (NEW-1):
        # a second project references the tag as `image`; `ws` keeps `build` for the unset build below.
        up_ws = prepare_project(run, CONTRACT.fixture("buildkit-project"), "buildkit-A-up")
        rewrite_config(up_ws, lambda cfg: (cfg.pop("build", None), cfg.update(image=tag)))
        s.ws = up_ws
    else:
        s = Session(run, ws, {"EXAMPLE_FIXTURE_TOKEN": canary.value})
        res = run.docker(["buildx", "build", "--no-cache", "--secret", "id=fixture_token,env=EXAMPLE_FIXTURE_TOKEN", "--load", "-t", tag,
                          "-f", os.path.join(ws, ".devcontainer", "Dockerfile"), os.path.join(ws, ".devcontainer")],
                         s.env(), timeout=T_BUILD, capture="build_log")
        run.register("image", tag)
        image = tag
        rewrite_config(ws, lambda cfg: (cfg.pop("build", None), cfg.update(image=tag)))
    t.check(res.ok, "the build with the secret succeeds (CT-061, CT-062)", actual=res.describe(t.ctx.writer.scrub))
    n_before_up = len(run.recorder_calls())
    s.image = image
    # host_process_env is allowed for the process that runs the build only (CT-070 v2): the build's
    # environment is the only one that holds the secret; up and exec run without it (READINGS R-29).
    build_env = run.env(s.env_extra)
    s.env_extra = {}
    up = s.up()
    t.check(up.ok and s.cid is not None, "the image runs")
    builds = [c for c in run.recorder_calls()[n_before_up:] if c.sub in (("build",), ("buildx", "build"))]
    t.eq(len(builds), 0, f"the Dev Container CLI performs no build at up for branch {branch} (CT-061, CT-062)")
    if s.cid:
        no_secrets = s.sh("test ! -e /run/secrets && echo absent", capture=None)
        t.check("absent" in no_secrets.out, "/run/secrets does not exist at runtime (CT-058)")
        run.keep_container(s, "buildkit", [])
    # Only the build process's environment is collected as host_process_env, and it is allowed
    # there because the source is env=; the up and exec environments must not hold the canary.
    runtime_env = run.env(s.env_extra)
    t.check(not any(contains(f"{k}={v}".encode(), canary) for k, v in runtime_env.items()),
            "the environment of up and exec does not hold the secret (CT-070 v2)")
    finish_scan(t, run, jid, "buildkit", s, build_env, started=started)
    ev["hostProcessEnvAllowedFor"] = "build process only"
    with t.case("variable unset"):
        tag2 = run.image_tag(f"bk{branch.lower()}-unset")
        s2 = Session(run, ws, {})
        if branch == "A":
            res2 = s2.build(tag2)
        else:
            res2 = run.docker(["buildx", "build", "--no-cache", "--secret", "id=fixture_token,env=EXAMPLE_FIXTURE_TOKEN", "--load", "-t", tag2,
                               "-f", os.path.join(ws, ".devcontainer", "Dockerfile"), os.path.join(ws, ".devcontainer")],
                              s2.env(), timeout=T_BUILD, capture="build_log")
        t.check(not res2.ok, "the build with the variable unset fails (CT-058)")
        t.check(not run.docker(["image", "inspect", tag2], capture=None).ok, "no image is built when the variable is unset")
    recorder_check(t, run, [("buildx build", "build")], since)


@host_journey("J-CT-23")
def j_ct_23(t: T, run: HostRun) -> None:
    buildkit_common(t, run, "J-CT-23", "A")


@host_journey("J-CT-24")
def j_ct_24(t: T, run: HostRun) -> None:
    buildkit_common(t, run, "J-CT-24", "B")


def applicable(jid: str, probe: dict | None) -> tuple[bool, str]:
    """J-CT-23 and J-CT-24 apply only by the selectedBranch of buildkit-probe.json."""
    branch = (probe or {}).get("selectedBranch")
    if jid == "J-CT-23":
        return branch == "A", f"selectedBranch is {branch!r}; J-CT-23 needs A"
    if jid == "J-CT-24":
        return branch == "B", f"selectedBranch is {branch!r}; J-CT-24 needs B"
    return True, ""


# J-CT-16 runs first (CT-063: the first host run executes the probe), so J-CT-23 or J-CT-24 can be chosen.
ORDER = ["J-CT-16", "J-CT-10", "J-CT-11", "J-CT-12", "J-CT-13", "J-CT-14", "J-CT-17", "J-CT-18", "J-CT-19",
         "J-CT-20", "J-CT-21", "J-CT-23", "J-CT-24"]
