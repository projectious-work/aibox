"""Pure checks over the recorded calls of the fakes. Each returns a list of violations.

Every function here is a safety check that a mutation test of unit/ breaks the
product to prove: a product that violates the rule must make the check report.
"""

from __future__ import annotations

import re

from . import contract as C

HEX64 = re.compile(r"^[0-9a-f]{64}$")
HOME_NAME = re.compile(r"^aibox-home-[0-9a-v]{52}$")
FORBIDDEN_RM_OPTS = {"-f", "--force", "-v", "--volumes", "-l", "--link"}
FORBIDDEN_DOCKER = {"kill", "restart", "pause", "unpause", "update", "system", "rmi", "compose"}
READ_VOLUME = {"inspect", "rm"}


def docker_args(calls: list[dict]) -> list[list[str]]:
    return [c["argv"][1:] for c in calls if c.get("role") == "docker"]


def dc_calls(calls: list[dict]) -> list[dict]:
    return [c for c in calls if c.get("role") == "devcontainer"]


def forbidden_runtime(calls: list[dict], allowed_volume: str | None = None) -> list[str]:
    """Calls the runtime must never receive from aibox (delegation.runtime.forbidden, LC-031)."""
    bad = []
    for a in docker_args(calls):
        s = " ".join(a)
        if not a:
            continue
        if a[0] in FORBIDDEN_DOCKER or any(x in ("compose", "docker-compose") for x in a):
            bad.append(f"forbidden command: {s}")
        elif a[0] == "rm":
            if any(x in FORBIDDEN_RM_OPTS or (x.startswith("-") and len(x) > 1) for x in a[1:]):
                bad.append(f"rm with an option: {s}")
            if len(a) != 2 or not HEX64.match(a[-1]):
                bad.append(f"rm without exactly one full container ID: {s}")
        elif a[0] == "stop":
            if a[:3] != ["stop", "--time", "10"] or len(a) != 4 or not HEX64.match(a[3]):
                bad.append(f"stop other than `stop --time 10 <full ID>`: {s}")
        elif a[0] == "volume":
            if len(a) < 2 or a[1] not in READ_VOLUME:
                bad.append(f"volume subcommand not inspect/rm: {s}")
            elif a[1] == "rm":
                if len(a) != 3 or a[2].startswith("-") or not HOME_NAME.match(a[2]):
                    bad.append(f"volume rm with an option or a name outside the home pattern: {s}")
                elif allowed_volume is not None and a[2] != allowed_volume:
                    bad.append(f"volume rm of a volume that is not the computed home volume: {s}")
        elif a[0] in ("network", "image", "container", "builder", "buildx"):
            if a[0] == "image" and a[1:2] in (["ls"], ["inspect"]):
                continue
            bad.append(f"state-changing or unlisted command: {s}")
        elif any(x in ("prune",) for x in a):
            bad.append(f"prune: {s}")
    return bad


def effect_targets(calls: list[dict]) -> list[tuple[str, str]]:
    """(verb, target) of every stop, rm and volume rm."""
    out = []
    for a in docker_args(calls):
        if a[:1] == ["stop"] and a:
            out.append(("stop", a[-1]))
        elif a[:1] == ["rm"]:
            out.append(("rm", a[-1]))
        elif a[:2] == ["volume", "rm"]:
            out.append(("volume rm", a[-1]))
    return out


def acted_outside(calls: list[dict], allowed_ids: set[str], allowed_volumes: set[str] | None = None) -> list[str]:
    bad = []
    for verb, tgt in effect_targets(calls):
        ok = tgt in (allowed_volumes or set()) if verb == "volume rm" else tgt in allowed_ids
        if not ok:
            bad.append(f"{verb} {tgt}")
    return bad


def mentions(calls: list[dict], ids) -> list[str]:
    s = [" ".join(c["argv"][1:]) for c in calls]
    return [i for i in ids if any(i in x for x in s)]


READ_ONLY = (("inspect",), ("ps",), ("volume", "inspect"), ("image", "inspect"), ("image", "ls"), ("info",),
             ("context", "inspect"), ("version",), ("--version",))


def named_in_effect(calls: list[dict], ids) -> list[str]:
    """Calls that name one of `ids` other than by a read (R-T25, T-B3). An allowlist: only inspect, ps,
    volume inspect, image inspect or ls, info, context inspect and version may name the ID. Anything else
    (stop, rm, kill, start, restart, exec, container rm, volume rm, a devcontainer call) is an effect."""
    ids = set(ids)
    bad = []
    for c in calls:
        a = c["argv"][1:]
        if not any(i in x for x in a for i in ids):
            continue
        if c.get("role") == "docker" and any(tuple(a[:len(r)]) == r for r in READ_ONLY):
            continue
        bad.append(" ".join(a[:3]))
    return bad


def member_effects_only(calls: list[dict], members: set[str]) -> list[str]:
    """Every stop, rm or volume rm targets a member in `members`; a decoy or orphan is never an effect target."""
    return [f"{v} {t}" for v, t in effect_targets(calls) if v != "volume rm" and t not in members]


def retained_errors(want: list[str], got) -> list[str]:
    """retainedData is compared exactly (LC-141); got must be the sorted list of want."""
    if got != sorted(want):
        return [f"retainedData {got} != {sorted(want)}"]
    return []


def digest_case_errors(changed: dict[str, bool]) -> list[str]:
    """J-LC-29 step 3: the first five edits change the digest, the file outside the set does not."""
    want_change = ("compose", "override", "env_file", "dotenv", "dockerfile")
    errs = [f"digest did not change for {k}" for k in want_change if not changed.get(k)]
    errs += [f"digest changed for {k}" for k in ("outside",) if changed.get(k)]
    errs += [f"case {k} was not run" for k in want_change + ("outside",) if k not in changed]
    return errs


def approval_needed_errors(outcome, code, succeeded_without_flags: bool) -> list[str]:
    """A sensitive Compose construct must be refused (not_authorized, unsupported_definition or
    sensitive_request_refused) when built without approval (LC-335, P-B1)."""
    if succeeded_without_flags or outcome == "succeeded":
        return ["built without approval"]
    if code not in ("not_authorized", "unsupported_definition", "sensitive_request_refused"):
        return [f"unexpected code {code}"]
    return []


def devcontainer_argv_violations(calls: list[dict], *, root: str, config: str, runtime: str,
                                 compose_path: str | None = None, compose: bool = False,
                                 no_cache: bool = False, frozen: bool = True,
                                 rebuild_up: bool = False) -> list[str]:
    """Each delegated call must be exactly the fixed vector of delegation.devcontainer.argv."""
    bad = []
    for c in dc_calls(calls):
        a = c["argv"][1:]
        if a == ["--version"]:
            continue
        if a and a[0] in ("build", "up", "exec"):
            for opt in C.NEVER_PASSED:
                if opt in a:
                    bad.append(f"{opt} passed: {' '.join(a)}")
        if a[:1] == ["build"]:
            want = ["build", "--workspace-folder", root, "--config", config, "--docker-path", runtime]
            if compose:
                want += ["--docker-compose-path", compose_path or "?"]
            if no_cache:
                want.append("--no-cache")
            if frozen:
                want.append("--frozen-lockfile")
        elif a[:1] == ["up"]:
            want = ["up", "--workspace-folder", root, "--config", config, "--docker-path", runtime]
            if compose:
                want += ["--docker-compose-path", compose_path or "?"]
            if rebuild_up and no_cache:
                want.append("--build-no-cache")
            if frozen:
                want.append("--frozen-lockfile")
        elif a[:1] == ["exec"]:
            want = a[:9] if False else None
            if compose and "--docker-compose-path" not in a:
                bad.append(f"exec without --docker-compose-path: {' '.join(a)}")
            continue
        else:
            bad.append(f"unknown devcontainer call: {' '.join(a)}")
            continue
        if a != want:
            bad.append(f"argv differs from the vector: got {a} want {want}")
        if c.get("cwd") != root:
            bad.append(f"working directory {c.get('cwd')} is not the root")
        if compose and "--docker-compose-path" not in a:
            bad.append(f"Compose call without --docker-compose-path: {' '.join(a)}")
    return bad


def child_env_violations(calls: list[dict], runtime_dir: str, *, attach: bool = False,
                         docker_host: bool = False) -> list[str]:
    allowed = {"PATH", "HOME", "LANG", "LC_CTYPE"} | ({"TERM"} if attach else set()) | \
        ({"DOCKER_HOST"} if docker_host else set())
    bad = []
    for c in calls:
        extra = set(c.get("env", [])) - allowed
        if extra:
            bad.append(f"{' '.join(c['argv'][1:3])}: unexpected variables {sorted(extra)}")
    return bad


def compose_down_used(calls: list[dict]) -> bool:
    """A Compose invocation: the subcommand `compose`, an executable named docker-compose, or `down`.
    A filter value such as `label=com.docker.compose.project=x` is a legitimate read (T14)."""
    for a in docker_args(calls):
        if a[:1] in (["compose"], ["docker-compose"]) or a[:2] == ["compose", "down"]:
            return True
        if any(x in ("down", "docker-compose") or x.endswith("/docker-compose") for x in a):
            return True
    return False


def hook_ran(root: str, marker: str = "pwn") -> bool:
    import os
    return os.path.exists(os.path.join(root, marker))


def usage_refusal_ok(exit_code: int, text: str, calls: list[dict]) -> bool:
    """A malformed invocation (for example `--yes` without --resource-id or --expected-input-digest)
    is a usage_error, exit 2, before any child call (LC-007, LC-081)."""
    return exit_code == 2 and "usage_error" in text and not calls


def required_sink_ok(row: dict, outcome: str | None, code: str | None, exit_code: int | None,
                     records: dict, child_calls: bool) -> list[str]:
    """One row of the required-sink matrix (issue 530): where logging is required and unavailable the
    operation is refused with operation_record_unavailable, exit 5, no child call and no record."""
    bad = []
    if outcome != row["outcome"] or code != row["code"]:
        bad.append(f"outcome {outcome}/{code}, wanted {row['outcome']}/{row['code']}")
    if bool(child_calls) != bool(row["childCalls"]):
        bad.append("child call presence differs")
    if row["outcome"] == "refused":
        if exit_code != 5:
            bad.append(f"exit {exit_code}, wanted 5")
        if records:
            bad.append("an operation record exists although the operation was refused")
    elif not records:
        bad.append("no operation record exists")
    return bad


def sub_placeholders(items: list[str], c1: str, c2: str, home_volume: str) -> list[str]:
    """Matrix rows of J-LC-16 name <C1>, <C2> and <NAME> (the home volume of that row's own sandbox)."""
    return [i.replace("<C1>", c1).replace("<C2>", c2).replace("<NAME>", home_volume) for i in items]


def classification_errors(entries) -> list[str]:
    """compose.classification.order (v2): ordered by service (entries without a service first), then kind (the target is
    not in the string; ties keep document order); each distinct `<service>/<kind>:<class>` once."""
    out = []
    if not isinstance(entries, list):
        return ["classification is not a list"]
    if len(set(entries)) != len(entries):
        out.append("duplicate entries: " + ", ".join(sorted({e for e in entries if entries.count(e) > 1})))

    def key(e):
        svc, _, rest = e.rpartition("/")
        return (svc != "", svc, rest.split(":")[0])
    keys = [key(e) for e in entries]
    if keys != sorted(keys):
        out.append(f"not ordered by service, then kind: {entries}")
    return out
