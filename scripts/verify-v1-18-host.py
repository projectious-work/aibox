#!/usr/bin/env python3
"""V1-18 host gate: journeys J-RV-18, J-RV-19 and J-RV-20 of workspace-review@v3 (linux/amd64 + Docker).

Run it only on a disposable Docker host (a throwaway VM or a CI runner):

    python3 scripts/verify-v1-18-host.py --confirm-disposable --aibox PATH --output ABS_DIR \
        [--journey J-RV-19 ...] [--allow-root] [--registry-image IMAGE]
    python3 scripts/verify-v1-18-host.py --selftest

It reuses the plumbing of scripts/verify-v1-11-host.py (recorded docker calls, ledger and ownership-proved cleanup, the test
registry, the Dev Container CLI, the canary scanner of V1-10). Rules that carry over from V1-11 and V1-12:
  * everything it creates is in a ledger; cleanup removes only what the ledger names and proves it owns; no forced or pruning call;
  * OUT/<journey>.json is one evidence document per journey, validated against docs/specs/workspace-review/v3/schemas/host-evidence.schema.json
    (booleans, tool versions and digests only), scanned for the canary in every form; OUT/host-run.json lists every journey with its checks;
  * a check that did not run is a failed check, never a pass; a journey without a single check is a failure ("noCheckRan"); a required check
    that no step produced is recorded as failed; a premise is `observed`: its boolean goes to the evidence, and an absent observation fails;
  * on a failed check the diagnostics (the command, its exit status and the first 2000 characters of its output) go to OUT/diagnostics/<journey>.txt,
    never into the evidence;
  * no real forge is contacted: the container is disconnected from every network before any tool runs, GH_TOKEN holds a canary, and the
    evidence says realForgeContacted false only if the container had no network at the time of every tool run.

Exit status: 0 every selected journey passed; 1 a journey failed; 2 usage, refusal or infrastructure error.
The run is a gate pass only when all three journeys ran and passed on a disposable linux/amd64 host.
"""

from __future__ import annotations

import argparse
import importlib.util
import hashlib
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
import threading
import uuid
from pathlib import Path

_here = Path(__file__).resolve().parent
_spec = importlib.util.spec_from_file_location("verify_v1_11_host", _here / "verify-v1-11-host.py")
v11 = importlib.util.module_from_spec(_spec)
sys.modules["verify_v1_11_host"] = v11
_spec.loader.exec_module(v11)

REPO = v11.REPO
SPEC = REPO / "docs/specs/workspace-review/v3"
IFACE = json.loads((SPEC / "interfaces.json").read_text())
ALL_JOURNEYS = ["J-RV-18", "J-RV-19", "J-RV-20"]
FEATURE_IDS = ["workspace/runtime", "workspace/terminal", "workspace/theme", "workspace/review", "git-ui/lazygit"]
# git-ui/gh is owned upstream (tool-catalog@v1): it is never published by aibox and keeps its own reference and options
GH = next(f for f in json.loads((REPO / "docs/specs/tool-catalog/v1/catalog/v1-05-features.json").read_text())["features"] if f["id"] == "git-ui/gh")["upstream"]
FEATURES = {"workspace/runtime": {}, "workspace/terminal": {}, "workspace/theme": {}, "workspace/review": {}, "git-ui/lazygit": {}, "git-ui/gh": {}}
CANARY = "AIBOX-CANARY-0123456789abcdef0123456789abcdef"
EVIDENCE_CHECKS = json.loads((SPEC / "schemas/host-evidence.schema.json").read_text())["properties"]["results"]["items"]["properties"]["check"]["enum"]
PRODUCT_BINARY_CMD = "./cmd/aibox-review"   # READINGS RH-1: the contract names the executable, not its command directory

# What each journey must show. `required` ids fail the journey when false or absent; `observed` ids are premises: their boolean is recorded
# in the evidence whatever it is (RV-121), and an observation that did not happen fails.
PLAN = {
    "J-RV-18": {"required": ["up_result_unchanged", "mcp_twin_equal", "registry_equal_with_and_without_feature", "doctor_ready", "doctor_boundary_listed", "doctor_fallback_available", "web_url_printed"], "observed": []},
    "J-RV-19": {"required": ["pins_candidate_qualified", "pins_match", "delta_renders", "lazygit_starts", "lazygit_uses_generated_config", "gh_dash_starts_without_network", "gh_dash_quits",
                             "gh_dash_refuses_without_tty", "canary_absent_in_generated", "canary_absent_in_outputs", "web_url_printed"],
                "observed": ["delta_config_flag_ignores_repository", "lazygit_config_reaches_tmux_panes", "lazygit_tolerates_missing_listed_file", "gh_dash_config_precedence",
                             "github_hosts_option_read", "lazygit_update_check_off", "pins_checksums_compared"]},
    "J-RV-20": {"required": ["canary_absent_in_image", "canary_absent_in_generated", "canary_absent_in_logs", "canary_absent_in_outputs", "credential_category_reported",
                             "gh_dash_refuses_without_tty", "no_real_forge_contacted"], "observed": []},
}
assert all(i in EVIDENCE_CHECKS for p in PLAN.values() for i in p["required"] + p["observed"])


# --------------------------------------------------------------------------------------------- pure functions

def normal(doc: dict | None) -> dict | None:
    """environment-lifecycle@v2 equality of two results: equal in every member except the request, the actor, the evidence and the identifiers of
    the environment (container, image, workspace root, the names derived from the project folder, the home volume and any 12-or-more
    hexadecimal identifier); the same normalization as J-LC-38 of verify-v1-08-host.py."""
    if not isinstance(doc, dict):
        return None
    text = re.sub(r'[^\s"=,]*project-rv18[a-z]*', "<project>", json.dumps(doc))
    d = json.loads(re.sub(r"aibox-home-[0-9a-v]{52}", "aibox-home-<id>", text))
    for k in ("requestId", "evidence", "durationMs", "timestamp"):
        d.pop(k, None)
    (d.get("actors") or {}).pop("initiator", None)

    def scrub(v):
        if isinstance(v, dict):
            return {k: scrub(x) for k, x in v.items() if k not in ("containerId", "imageId", "image", "workspaceRoot", "workspaceFolder", "startedAt", "observedAt", "inputDigest", "operationId", "names")}
        if isinstance(v, list):
            return [scrub(x) for x in v]
        if isinstance(v, str):
            return re.sub(r"[0-9a-f]{12,64}", "<id>", v)
        return v
    return scrub(d)


def container_of(doc: dict | None) -> str | None:
    """The container ID of an operation result (environment-lifecycle: target.resourceId)."""
    return ((doc or {}).get("target") or {}).get("resourceId")


def succeeded(*docs) -> bool:
    """Two refused operations are equal too: a comparison of results counts only where every operation succeeded."""
    return all(isinstance(d, dict) and d.get("outcome") == "succeeded" for d in docs)


def doctor_problems(doc: dict | None, ids: dict[str, list[str]]) -> dict[str, list[str]]:
    """What is wrong with a doctor report of a ready container with the Feature (RV-092, J-RV-18). Keys are the failed check ids."""
    out: dict[str, list[str]] = {}
    if not isinstance(doc, dict):
        return {"doctor_ready": ["not a JSON object"], "doctor_boundary_listed": ["not a JSON object"], "doctor_fallback_available": ["not a JSON object"]}
    ready = []
    if (doc.get("localDiff") or {}).get("ready") is not True:
        ready.append("localDiff.ready is not true")
    if doc.get("lazygitConfigApplied") is not True:
        ready.append("lazygitConfigApplied is not true in a login shell")
    if (doc.get("prReview") or {}).get("optional") is not True:
        ready.append("prReview.optional is not true")
    if ready:
        out["doctor_ready"] = ready
    b = doc.get("boundary") or {}
    listed = [f"boundary.{k} is {b.get(k)!r}" for k in ("enforced", "reported", "notEnforced") if b.get(k) != ids[k]]
    if b.get("scopeVerified") is not False:
        listed.append("scopeVerified is not false")
    if listed:
        out["doctor_boundary_listed"] = listed
    if (doc.get("fallback") or {}).get("available") is not True:
        out["doctor_fallback_available"] = ["fallback.available is not true"]
    return out


def canary_hits(blobs: list[tuple[str, bytes]], canaries: list[str]) -> list[str]:
    """Labels (never values) of the blobs that hold a canary in any form."""
    return [label for label, data in blobs if v11.scan_bytes(data, canaries)]


def scan_stream(path: Path, canaries: list[str], chunk: int = 1 << 22, overlap: int = 4096) -> bool:
    """True when the file holds a canary in any form; reads in chunks with an overlap of the longest form."""
    tail = b""
    with path.open("rb") as fh:
        while True:
            data = fh.read(chunk)
            if not data:
                return False
            if v11.scan_bytes(tail + data, canaries):
                return True
            tail = data[-overlap:]


def no_credential_text(out: str) -> bool:
    """The refusal of dash for a missing credential. The text form of aibox-review prints the message and not the code (`no_credential` is in
    the JSON form and in review.log): "no known credential category is visible"."""
    return "no known credential category is visible" in out or "no_credential" in out


def pins_problems(pins: dict, versions: dict[str, str]) -> list[str]:
    """Each pinned tool's installed version equals its pin (RV-004, J-RV-19). `versions` maps a tool name to the observed version line;
    delta and gh-dash must be pinned and observed."""
    out = []
    items = {i.get("name"): i for i in pins.get("items", [])}
    for name in ("delta", "gh-dash"):
        item = items.get(name)
        if not item or not item.get("version"):
            out.append(f"{name}: no pinned version")
        elif name not in versions or not versions[name]:
            out.append(f"{name}: no version was observed")
        elif item["version"] not in versions[name]:
            out.append(f"{name}: installed {versions[name][-200:]!r} does not contain the pin {item['version']!r}")
    return out


def registry_is_loopback(registry: str) -> bool:
    host = registry.split("/")[0].rsplit(":", 1)[0]
    return host in ("localhost", "127.0.0.1", "[::1]")


PIN_ARCHS = ("amd64", "arm64")


def pins_checksum_problems(pins: dict) -> list[str]:
    """An entry without a SHA-256 for the architecture cannot be qualified (delivery.feature.pinsQualification.candidatePath)."""
    out = []
    for name in ("delta", "gh-dash"):
        item = next((i for i in pins.get("items", []) if i.get("name") == name), None)
        sums = (item or {}).get("sha256") or {}
        for arch in PIN_ARCHS:
            digest = sums.get(arch)
            if not item or not item.get("version") or not isinstance(digest, str) or len(digest) != 64:
                out.append(f"{name}: no pinned version or checksum for {arch}")
    return out


def pin_artifact_url(item: dict, arch: str) -> str:
    v = item["version"]
    if item["name"] == "delta":
        triple = {"amd64": "x86_64-unknown-linux-musl", "arm64": "aarch64-unknown-linux-gnu"}[arch]
        return f"https://github.com/dandavison/delta/releases/download/{v}/delta-{v}-{triple}.tar.gz"
    return f"https://github.com/dlvhdr/gh-dash/releases/download/v{v}/gh-dash_v{v}_linux-{arch}"


def syntax_names() -> list[str]:
    table = IFACE["theme"].get("syntaxTable") or []
    return [r["syntaxTheme"] for r in table if isinstance(r, dict) and r.get("syntaxTheme")]


class Evidence18(v11.Evidence):
    """The V1-11 evidence with the ids of workspace-review: a check id is an enum value of host-evidence.schema.json, a repeated id
    is the conjunction of its observations, and observed ids are kept apart so that a false premise does not fail the journey."""

    def __init__(self):
        super().__init__()
        self.observed: dict[str, dict[str, bool]] = {}
        self.diag: dict[str, list[str]] = {}
        self.tools: dict[str, list[dict]] = {}
        self.network_disconnected: dict[str, bool] = {}
        self.forge_contacted = False

    def check(self, jid: str, cid: str, ok: bool, why: str = "", **counts):
        if not ok and why:
            self.diag.setdefault(jid, []).append(f"FAILED {cid}: {why[:2000]}")
        if cid not in EVIDENCE_CHECKS and cid != "noCheckRan":
            raise ValueError(f"check id {cid!r} is not an enum value of host-evidence.schema.json")
        j = self.journeys.setdefault(jid, {"id": jid, "result": "pass", "checks": []})
        for c in j["checks"]:
            if c["id"] == cid:
                c["ok"] = c["ok"] and bool(ok)
                break
        else:
            j["checks"].append({"id": cid, "ok": bool(ok)})
        if not ok:
            j["result"] = "fail"

    def observe(self, jid: str, cid: str, value: bool):
        if cid not in EVIDENCE_CHECKS:
            raise ValueError(cid)
        self.journeys.setdefault(jid, {"id": jid, "result": "pass", "checks": []})
        self.observed.setdefault(jid, {})[cid] = self.observed.get(jid, {}).get(cid, True) and bool(value)

    def finish(self, jid: str) -> None:
        """No vacuous pass: required checks that no step produced fail; a journey without any check fails; an unobserved premise fails."""
        plan = PLAN[jid]
        j = self.journeys.setdefault(jid, {"id": jid, "result": "pass", "checks": []})
        have = {c["id"] for c in j["checks"]}
        if not j["checks"] and not self.observed.get(jid):
            self.check(jid, "noCheckRan", False)
        for cid in plan["required"]:
            if cid not in have:
                self.check(jid, cid, False)
        for cid in plan["observed"]:
            if cid not in self.observed.get(jid, {}):
                self.check(jid, cid, False)       # a premise that was not observed is a failed check, a false one is only recorded

    def results(self, jid: str) -> list[dict]:
        j = self.journeys.get(jid, {"checks": []})
        res = [{"check": c["id"], "passed": c["ok"]} for c in j["checks"] if c["id"] in EVIDENCE_CHECKS]
        have = {r["check"] for r in res}
        res += [{"check": k, "passed": v} for k, v in self.observed.get(jid, {}).items() if k not in have]
        return res or [{"check": PLAN[jid]["required"][0], "passed": False}]


def evidence_document(ev: Evidence18, jid: str, commit: str) -> dict:
    return {"schemaVersion": "aibox.review-evidence/v1", "journey": jid, "commit": commit,
            "host": {"os": "linux", "arch": "amd64", "engine": "docker", "disposable": True, "networkDisconnected": ev.network_disconnected.get(jid, False)},
            "tools": ev.tools.get(jid, []), "results": ev.results(jid),
            "realForgeContacted": False if not ev.forge_contacted else True}


def schema_errors(doc: dict) -> list[str]:
    return v11.schema_errors(doc, json.loads((SPEC / "schemas/host-evidence.schema.json").read_text()))


def run_document(ev: Evidence18, commit: str, selected: list[str]) -> dict:
    journeys = []
    for jid in ALL_JOURNEYS:
        if jid in ev.journeys:
            j = dict(ev.journeys[jid])
            j["observed"] = ev.observed.get(jid, {})
            journeys.append(j)
        else:
            journeys.append({"id": jid, "result": "not_run" if jid not in selected else "fail", "checks": []})
    return {"schemaVersion": "aibox.review-host-run/v1", "commit": commit, "journeys": journeys, "missingInputs": sorted(ev.missing), "cleanup": ev.cleanup}


# --------------------------------------------------------------------------------------------- the host

class ReviewHost(v11.Host):
    """The container steps. `sh` runs a command in the container; the journeys below use only the methods of this class, which the selftest replaces."""

    diag_dir: Path | None = None
    canaries: list[str]
    uses_network: bool = False
    dc_project: Path | None = None       # the project folder that `devcontainer exec` resolves remoteEnv from (J-RV-20)

    def __init__(self, *a, **k):
        super().__init__(*a, **k)
        # v11.Host keeps its own attribute `project`, which would hide the method `project` of this class
        self.__dict__.pop("project", None)

    def note(self, jid: str, text: str) -> None:
        if self.diag_dir:
            self.diag_dir.mkdir(parents=True, exist_ok=True)
            with open(self.diag_dir / f"{jid}.txt", "a") as fh:
                fh.write(text[:2000] + "\n---\n")

    def exec_in(self, name: str, inner: str, *, stdin: bytes | None, timeout: int, env: dict | None):
        """`docker exec` without a terminal. A variable of `env` is delivered with `-e NAME`: the value is in the environment of the docker
        client and in the environment of the command that runs, never on a command line, and it is in the environment of every command of
        `inner` (J-RV-20: the variable is exported, not set for a preceding `cd`)."""
        a = ["exec"] + (["-i"] if stdin is not None else []) + [x for k in (env or {}) for x in ("-e", k)] + (["-w", self.wd] if self.wd else []) \
            + [self.cid, "sh", "-c", f": {name}; {inner}"]
        return self.rec.run(["docker", *a], timeout=timeout, stdin=stdin, extra_env=env)

    def recipe_exec(self, name: str, inner: str, *, stdin: bytes | None, timeout: int, env: dict | None):
        """`devcontainer exec`: the way the recipe env-var delivers a variable (J-RV-20). The variable is in the environment of the Dev Container
        CLI, `remoteEnv` of the project (`${localEnv:NAME}`) puts it into the environment of the command; `docker exec -e` is not the recipe."""
        a = ["exec", "--workspace-folder", str(self.dc_project), "--container-id", str(self.cid), "sh", "-c", f": {name}; {inner}"]
        return self.rec.run(["devcontainer", *a, "--log-level", "error"], timeout=timeout, stdin=stdin, extra_env=env)

    def sh(self, name: str, cmd: str, *, stdin: bytes | None = None, timeout: int = 120, login: bool = False, env: dict | None = None,
           stdout_only: bool = False, recipe: bool = False) -> tuple[int, str]:
        """Run `cmd` in the container. The login form is `bash -lic`, which has no terminal here: bash writes "cannot set terminal process
        group" and "no job control" to its standard error, so the standard error of the login form is dropped and only the standard output
        is returned. The other form returns both streams."""
        inner = f"bash -lic {shlex.quote(cmd)} 2>/dev/null" if login else (f"{cmd} 2>/dev/null" if stdout_only else f"{cmd} 2>&1")
        cp = (self.recipe_exec if recipe else self.exec_in)(name, inner, stdin=stdin, timeout=timeout, env=env)
        return cp.returncode, cp.stdout.decode(errors="replace").strip()

    def hostcmd(self, argv: list[str], *, timeout=900, env: dict | None = None, stdin: bytes | None = None):
        return self.rec.run(argv, timeout=timeout, cwd=REPO, extra_env=env, stdin=stdin)

    def runtime_bins(self) -> Path:
        d = super().runtime_bins()
        if "AIBOX_FAKE_STATE" not in self.rec.fixed_env:
            for arch in ("amd64", "arm64"):
                out = d / f"aibox-review-linux-{arch}"
                if not out.exists():
                    cp = self.rec.run(["go", "build", "-trimpath", "-buildvcs=false", "-ldflags", "-s -w -buildid=", "-o", str(out), PRODUCT_BINARY_CMD], cwd=REPO,
                                      timeout=900, extra_env={"CGO_ENABLED": "0", "GOOS": "linux", "GOARCH": arch})
                    if cp.returncode != 0:
                        raise v11.Infrastructure(f"building aibox-review for linux/{arch} failed")
        return d

    def ensure_publish(self) -> bool:
        """Publish the Features to the loopback registry of this disposable host. The Feature workspace/review is the CANDIDATE copy of
        pinsQualification: the pinned artifacts are qualified first (qualify_pins), whatever status the packaged pins.json has, and the
        copy that sets every entry `verified` exists only in a throwaway directory (RV-003)."""
        if self.published:
            return True
        self.start_registry()
        if not registry_is_loopback(self.registry):
            raise v11.Infrastructure(f"the candidate copy is published only to the loopback registry of the host, not to {self.registry}")
        self.qualified, self.qualify_note = self.qualify_pins()
        if not self.qualified:
            self.note("J-RV-19", f"pins not qualified: {self.qualify_note}")
            self.published = bool(self.publisher(self.registry, FEATURE_IDS))   # the packaged Feature: its installer refuses an unverified pin or a different artifact
            return self.published
        features = self.candidate_features()
        self.published = bool(self.publisher(self.registry, FEATURE_IDS, features))
        return self.published

    qualified: bool = False
    qualify_note: str = ""
    compared: list[str] = []

    def qualify_pins(self) -> tuple[bool, str]:
        """delivery.feature.pinsQualification: download each pinned artifact of EVERY architecture of pins.json, hash it, compare with the pinned
        SHA-256. Only where every architecture of every tool was compared and equal is the pin set qualified; `compared` lists what was."""
        pins = json.loads((REPO / "features/src/workspace/review/pins.json").read_text())
        self.compared = []
        problems = pins_checksum_problems(pins)
        if problems:
            return False, "; ".join(problems)
        for item in pins["items"]:
            for arch in PIN_ARCHS:
                url = pin_artifact_url(item, arch)
                dst = self.rec.work / "tmp" / f"pin-{item['name']}-{arch}"
                dst.parent.mkdir(parents=True, exist_ok=True)
                cp = self.rec.run(["curl", "-fsSL", "--max-time", "600", "-o", str(dst), url], timeout=700)
                if cp.returncode != 0:
                    return False, f"{item['name']} {arch}: the artifact could not be downloaded ({url})"
                digest = hashlib.sha256(dst.read_bytes()).hexdigest()
                dst.unlink(missing_ok=True)
                if digest != item["sha256"][arch]:
                    return False, f"{item['name']} {arch}: the SHA-256 of the artifact is not the pinned one"
                self.compared.append(f"{item['name']}:{arch}")
        return True, ""

    def candidate_features(self) -> Path:
        """The candidate copy: the Features of the repository in a throwaway directory, with the pins of workspace/review set `verified`."""
        dst = self.rec.work / "candidate-features"
        shutil.copytree(REPO / "features/src", dst)
        f = dst / "workspace/review/pins.json"
        doc = json.loads(f.read_text())
        for item in doc["items"]:
            item["status"] = "verified"
        f.write_text(json.dumps(doc, indent=2) + "\n")
        return dst

    def registry_snapshot(self, p: Path) -> dict[str, str]:
        """The registry of operations as the project sees it: the tool list of the MCP server and the command list of the CLI, as bytes."""
        answer = self.mcp_request(p, ["--context", "local"], "tools/list", {}, 300)
        found = ((answer or {}).get("result") or {}).get("tools")
        tools = json.dumps(found, sort_keys=True) if found else ""
        cli = self.rec.run([str(self.aibox), "--help"], cwd=p, timeout=120).stdout.decode(errors="replace")
        return {"tools": tools, "cli": cli}

    def project(self, name: str, example: str, features: dict, aibox: dict, *, remote_env: dict | None = None) -> Path:
        dst = self.rec.work / f"project-{name}"
        src = REPO / "examples" / example
        if not src.is_dir():
            raise v11.MissingInput(f"examples/{example}")
        shutil.copytree(src, dst)
        dj = dst / ".devcontainer" / "devcontainer.json"
        doc = json.loads(v11.strip_comments(dj.read_text()))
        doc["features"] = {GH["ref"] if k == "git-ui/gh" else f"{self.registry}/{k}:1": GH["options"] if k == "git-ui/gh" else v for k, v in features.items()}
        doc["customizations"] = {"aibox": {"schemaVersion": "1", **aibox}}
        if remote_env is not None:
            doc["remoteEnv"] = remote_env
        dj.write_text(json.dumps(doc, indent=2) + "\n")
        subprocess.run(["git", "init", "-q", str(dst)], env=self.rec.env(), check=True, timeout=60)
        # a repository with a remote, as every real project has one: doctor reports no_remote for one without (J-RV-18 doctor_fallback_available)
        subprocess.run(["git", "-C", str(dst), "remote", "add", "origin", "git@github.com:o/r.git"], env=self.rec.env(), check=True, timeout=60)
        # aibox starts a definition with Features only with a frozen lockfile (LC-016), which the user makes with the pinned CLI
        if features and "AIBOX_FAKE_STATE" not in self.rec.fixed_env:
            cp = self.rec.run(["devcontainer", "upgrade", "--workspace-folder", str(dst)], timeout=600)
            if cp.returncode != 0 or not (dst / ".devcontainer/devcontainer-lock.json").is_file():
                raise v11.Infrastructure(f"the lockfile of {name} was not written: " + cp.stderr.decode(errors="replace").strip()[-600:])
        return dst

    def aibox_json(self, argv: list[str], *, env: dict | None = None, stdin: bytes | None = None, timeout=1800) -> dict | None:
        cp = self.hostcmd([str(self.aibox), *argv], timeout=timeout, env=env, stdin=stdin)
        for ln in reversed(cp.stdout.decode(errors="replace").strip().splitlines()):
            try:
                doc = json.loads(ln)
            except ValueError:
                continue
            if isinstance(doc, dict):
                return doc
        return None

    def mcp_request(self, p: Path, options: list[str], method: str, params: dict, timeout: int) -> dict | None:
        """One request to `aibox mcp serve`. Standard input stays open until the answer is there: the server cancels a running call when
        its input ends."""
        init = {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "aibox-v118-host", "version": "1"}}}
        messages = [init, {"jsonrpc": "2.0", "method": "notifications/initialized"}, {"jsonrpc": "2.0", "id": 2, "method": method, "params": params}]
        proc = subprocess.Popen([str(self.aibox), "mcp", "serve", *options], env=self.rec.env(), cwd=str(p), stdin=subprocess.PIPE,
                                stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
        timer = threading.Timer(timeout, proc.kill)
        timer.start()
        try:
            proc.stdin.write("".join(json.dumps(m) + "\n" for m in messages).encode())
            proc.stdin.flush()
            for ln in proc.stdout:
                try:
                    msg = json.loads(ln)
                except ValueError:
                    continue
                if msg.get("id") == 2:
                    return msg
        except BrokenPipeError:
            pass
        finally:
            timer.cancel()
            try:
                proc.stdin.close()
            except BrokenPipeError:
                pass
            try:
                proc.wait(20)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait()
        return None

    def record_start(self, doc: dict | None) -> None:
        cid = container_of(doc)
        if not cid:
            return
        self.cid = cid
        self.ledger.add("containers", cid)
        info = json.loads(self.docker("inspect", cid, check=True).stdout)[0]
        self.image = info["Image"]
        self.ledger.add("images", self.image)
        # the project folder in the container: where the project is mounted (the image has no working directory, and doctor in / finds no repository)
        folder = (info["Config"].get("Labels") or {}).get("devcontainer.local_folder")
        self.wd = next((m["Destination"] for m in info.get("Mounts", []) if folder and m.get("Source") == folder), None) or info["Config"].get("WorkingDir") or self.wd
        for m in info.get("Mounts", []):
            if m.get("Type") == "volume":
                self.ledger.add("volumes", m["Name"])

    def aibox_up(self, p: Path, *, env: dict | None = None, confirm: bool = False) -> dict | None:
        """`confirm`: the project of the run delivers a credential variable, so `aibox up` asks for a confirmation bound to the input digest (LC-076, LC-082)."""
        self.ensure_policy()
        argv = ["up", "--project", str(p), "--format", "json"]
        if confirm:
            digest = (self.aibox_json(["status", "--project", str(p), "--format", "json"], env=env) or {}).get("inputDigest")
            argv += ["--yes", "--expected-input-digest", str(digest)]
        doc = self.aibox_json(argv, env=env)
        self.record_start(doc)
        return doc

    def mcp_start(self, p: Path) -> dict | None:
        """The MCP twin of `aibox up`, in the operator context with one grant for exactly this project and its input digest (LC-084)."""
        policy = json.loads(self.ensure_policy().read_text())
        digest = (self.aibox_json(["status", "--project", str(p), "--format", "json"]) or {}).get("inputDigest")
        policy["grants"] = [{"id": "g-start", "requester": "host-agent", "operation": "start_environment", "projectRoot": str(p), "inputDigest": digest,
                             "configPath": str(p / ".devcontainer" / "devcontainer.json"), "runtimeContext": "disposable", "expiresAt": "2099-01-01T00:00:00Z"}]
        f = self.rec.work / "mcp-policy.json"
        f.write_text(json.dumps(policy, indent=2) + "\n")
        f.chmod(0o600)
        answer = self.mcp_request(p, ["--context", "operator", "--policy", str(f), "--requester", "host-agent"], "tools/call",
                                  {"name": "start_environment", "arguments": {"requestId": "host-rv18", "projectRoot": str(p), "runtimeContext": "disposable", "expectedInputDigest": digest}}, 1800)
        doc = ((answer or {}).get("result") or {}).get("structuredContent")
        self.record_start(doc)
        return doc

    def disconnect(self) -> bool:
        """Disconnect the container from every network; True when `ls /sys/class/net` then shows only lo."""
        nets = json.loads(self.docker("inspect", self.cid, check=True).stdout)[0]["NetworkSettings"]["Networks"]
        for n in nets:
            self.docker("network", "disconnect", n, self.cid)
        rc, out = self.sh("net_state", "ls /sys/class/net")
        return rc == 0 and out.split() == ["lo"]

    def scan(self, kind: str) -> bool:
        """True when the canary is in the image layers, the container filesystem or the home volume of this run."""
        tmp = self.rec.work / "tmp" / f"scan-{kind}.tar"
        env = self.rec.env()
        docker = shutil.which("docker", path=env["PATH"]) or "docker"
        argv = {"image": [docker, "save", self.image], "container": [docker, "export", self.cid],
                "home": [docker, "exec", self.cid, "tar", "-C", "/home/aibox", "-cf", "-", "."]}[kind]
        with tmp.open("wb") as fh:
            subprocess.run(argv, env=env, stdout=fh, stderr=subprocess.DEVNULL, timeout=1800, check=False)
        try:
            return scan_stream(tmp, self.canaries)
        finally:
            tmp.unlink(missing_ok=True)

    def start_workspace(self) -> bool:
        self.kill_driver()
        return self.drive("review", "aibox-tmux session", cols=140, rows=40) and self.wait_inner()


# --------------------------------------------------------------------------------------------- journeys

def doctor_json(h, name: str, login: bool = True) -> dict | None:
    rc, out = h.sh(name, "aibox-review doctor --format json", login=login, stdout_only=True)
    try:
        return json.loads(out)
    except ValueError:
        return None


def make_repo(h, name: str, remote: str) -> str:
    d = f"/tmp/rv18-{name}"
    h.sh(f"mkrepo_{name}", f"rm -rf {d} && mkdir -p {d} && cd {d} && git init -q -b main && git config user.email t@example.org && git config user.name t && "
                           f"printf 'one\\ntwo\\n' > a.txt && git add a.txt && git commit -q -m init && printf 'one\\nTWO\\nthree\\n' > a.txt && git remote add origin {shlex.quote(remote)} && echo ok")
    return d


def run_j18(h, ev: Evidence18) -> None:
    J = "J-RV-18"
    ids = {k: [s["id"] for s in IFACE["boundary"]["statements"] if s["kind"] == k] for k in ("enforced", "reported", "notEnforced")}
    if not h.ensure_publish():
        ev.need(J, "the published Features (workspace/review, git-ui/lazygit, git-ui/gh)", "up_result_unchanged")
        return
    aibox = {"workspace": {"review": {"enabled": True, "githubTui": "gh-dash"}}}
    p = h.project("rv18", "customized", FEATURES, aibox)
    a = h.aibox_up(p)
    # a second copy of the same project: the first one is running, and a start of a running environment is a different result
    m = h.mcp_start(h.project("rv18mcp", "customized", FEATURES, aibox)) if a else None
    plain = h.project("rv18plain", "customized", {k: v for k, v in FEATURES.items() if k not in ("workspace/review",)}, aibox)
    b = h.aibox_up(plain) if a else None
    ev.check(J, "up_result_unchanged", succeeded(a, b) and normal(a) == normal(b), f"with {normal(a)} / without {normal(b)}")
    ev.check(J, "mcp_twin_equal", succeeded(a, m) and normal(a) == normal(m), f"cli {normal(a)} / mcp {normal(m)}")
    # RV-041, RV-R7: the registry of operations (MCP tool list, CLI command list) of the environment with the Feature and of the one without it, byte for byte
    with_feature, without = h.registry_snapshot(p), h.registry_snapshot(plain)
    same = bool(with_feature.get("tools")) and bool(with_feature.get("cli")) and with_feature == without
    ev.check(J, "registry_equal_with_and_without_feature", same, f"tools {len(with_feature.get('tools', ''))}/{len(without.get('tools', ''))} bytes, cli {len(with_feature.get('cli', ''))}/{len(without.get('cli', ''))} bytes")
    if not succeeded(a) or not container_of(a):
        return
    # the container of the example with the Feature is the one that `aibox up` of `p` reported
    h.record_start(a)
    doc = doctor_json(h, "doctor_online")
    for cid, why in doctor_problems(doc, ids).items():
        ev.check(J, cid, False, "; ".join(why))
        h.note(J, f"{cid}: {why}")
    for cid in ("doctor_ready", "doctor_boundary_listed", "doctor_fallback_available"):
        ev.check(J, cid, cid not in doctor_problems(doc, ids))
    ev.network_disconnected[J] = h.disconnect()
    ev.check(J, "doctor_ready", ev.network_disconnected[J], "the container still has a network interface")
    repo = make_repo(h, "offline", "git@github.com:o/r.git")
    for name, cmd in (("offline_diff", f"cd {repo} && aibox-review diff --format json"), ("offline_status", f"cd {repo} && aibox-review status --format json")):
        rc, out = h.sh(name, cmd)
        try:
            ok = rc == 0 and isinstance(json.loads(out), dict)
        except ValueError:
            ok = False
        ev.check(J, "doctor_ready", ok, f"{name}: exit {rc}: {out[:300]}")
    rc, out = h.sh("offline_web", f"cd {repo} && aibox-review web --repo --format json")
    try:
        w = json.loads(out)
        ev.check(J, "web_url_printed", rc == 0 and w.get("url") == "https://github.com/o/r" and w.get("host") == "github.com", out[:300])
    except ValueError:
        ev.check(J, "web_url_printed", False, out[:300])


def run_j19(h, ev: Evidence18) -> None:
    J = "J-RV-19"
    if not h.ensure_publish():
        ev.need(J, "the published Features (workspace/review, git-ui/lazygit, git-ui/gh)", "pins_match")
        return
    p = h.project("rv19", "customized", FEATURES, {"workspace": {"review": {"enabled": True, "githubTui": "gh-dash"}, "tmux": {"layout": "dev"}}})
    a = h.aibox_up(p)
    if not a or not h.cid:
        ev.need(J, "a started container with the Feature workspace/review", "pins_match")
        return
    if not h.start_workspace():
        h.note(J, "the workspace (aibox-tmux session) did not start")
    ev.network_disconnected[J] = h.disconnect()
    gen = "$HOME/.config/aibox/review/current"
    # -- pins and tools
    rc, pins_txt = h.sh("pins", "cat /usr/local/share/aibox/review/pins.json")
    try:
        pins = json.loads(pins_txt)
    except ValueError:
        pins = {}
    vers = {}
    for name, cmd in (("delta", "delta --version"), ("gh-dash", "/usr/local/lib/aibox/review/gh-dash --version"), ("lazygit", "lazygit --version"), ("gh", "gh --version"), ("git", "git --version")):
        rc, out = h.sh(f"version_{name}", cmd)
        vers[name] = out          # the whole output: gh-dash prints an ASCII logo before its version line
        item = next((i for i in pins.get("items", []) if i.get("name") == name), {})
        pinned = bool(item.get("version")) and item["version"] in out
        m = re.search(re.escape(item["version"]) if pinned else r"\d+\.\d+(\.\d+)?", out)
        if m and rc == 0:
            ev.tools.setdefault(J, []).append({"name": name, "version": m.group(0)[:32], "matchesPin": pinned})
    probs = pins_problems(pins, vers)
    ev.check(J, "pins_candidate_qualified", bool(getattr(h, "qualified", False)), getattr(h, "qualify_note", ""))
    want = {f"{i['name']}:{a}" for i in pins.get("items", []) for a in PIN_ARCHS}
    ev.observe(J, "pins_checksums_compared", bool(want) and want <= set(getattr(h, "compared", [])))
    ev.check(J, "pins_match", not probs and bool(pins), "; ".join(probs))
    # -- delta renders the fixture diff with the generated gitconfig
    repo = make_repo(h, "delta", "git@github.com:o/r.git")
    # RV-013: over `docker exec` there is no terminal, so the output is plain (no escape sequence, no pager); the delta rendering is shown
    # in a pane of tmux, which has a terminal, and compared with what delta prints for the same diff directly
    rc1, via = h.sh("aibox_diff", f"cd {repo} && aibox-review diff")
    rc2, direct = h.sh("delta_direct", f"cd {repo} && git diff --no-ext-diff --no-textconv --color=always | delta --config {gen}/gitconfig --paging=never 2>&1 | head -50")
    plain_ok = rc1 == 0 and "\x1b[" not in via and "TWO" in via and "three" in via
    direct_ok = "\x1b[" in direct and "TWO" in direct and "three" in direct
    shown, pane = pane_run(h, "delta", f"cd {repo} && aibox-review diff; sleep 30", wait=3)
    pane_ok = shown and "TWO" in pane and "three" in pane and "diff --git" not in pane       # delta replaces git's own file header
    pane_stop(h, "delta")
    ev.check(J, "delta_renders", plain_ok and direct_ok and pane_ok, f"plain {plain_ok} direct {direct_ok} pane {pane_ok}: {pane[:200]}")
    # -- U8: delta --config ignores the repository
    # delta must be able to start its pager for this to mean anything: a terminal (a pane), no --paging=never. The control: without --config
    # delta reads the configuration of the repository and runs the marker pager; with --config it must not.
    h.sh("u8_plant", f"cd {repo} && git config delta.pager 'sh -c \"touch /tmp/rv18-marker; cat\"' && rm -f /tmp/rv18-marker")
    pane_run(h, "u8c", f"cd {repo} && git diff | delta; sleep 5", wait=3)
    pane_stop(h, "u8c")
    rc, control = h.sh("u8_control", "test -e /tmp/rv18-marker && echo present || echo absent; rm -f /tmp/rv18-marker")
    pane_run(h, "u8", f"cd {repo} && git diff | delta --config {gen}/gitconfig; sleep 5", wait=3)
    pane_stop(h, "u8")
    rc, out = h.sh("u8_check", "test -e /tmp/rv18-marker && echo present || echo absent")
    ev.observe(J, "delta_config_flag_ignores_repository", out == "absent" and control == "present")
    # -- lazygit with the generated configuration (U1, U2, U3, U10)
    rc, cfg = h.sh("lazygit_config", "lazygit --config 2>&1 | head -200")
    ev.observe(J, "lazygit_update_check_off", "method: never" in h.sh("gen_lazygit", f"cat {gen}/lazygit.yml")[1] and "autoFetch: false" in h.sh("gen_lazygit2", f"cat {gen}/lazygit.yml")[1])
    lazygit_rounds(h, ev, J, gen, repo)
    rc, pane_env = h.sh("u3_env", "tmux -S $HOME/.tmux/aibox.sock new-window -d -n envp 'sh -c \"printf %s \\\"$LG_CONFIG_FILE\\\" > /tmp/rv18-lgenv\"' ; sleep 1; cat /tmp/rv18-lgenv")
    ev.observe(J, "lazygit_config_reaches_tmux_panes", "/review/current/lazygit.yml" in pane_env)
    # -- gh-dash: starts without a network, quits, refuses without a terminal
    h.sh("dash_config_plant", f"cd {repo} && printf 'prSections:\\n  - title: REPO-FILE-SECTION\\n    filters: is:open\\n' > .gh-dash.yml")
    started, text = pane_run(h, "dash", f"cd {repo} && aibox-review dash", wait=1, answer="yes", settle=3, env={"GH_TOKEN": CANARY})
    alive = started and h.sh("dash_alive", "tmux -L rv18 list-panes -F '#{pane_dead}' -t dash")[1].strip() == "0"
    ev.check(J, "gh_dash_starts_without_network", alive, text[:300])
    ev.observe(J, "gh_dash_config_precedence", alive and "REPO-FILE-SECTION" not in text)
    h.sh("dash_quit", "tmux -L rv18 send-keys -t dash q")
    quit_ok = False
    for _ in range(10):
        rc, out = h.sh("dash_dead", "tmux -L rv18 list-panes -F '#{pane_dead}' -t dash 2>/dev/null || echo gone")
        if out.strip() in ("1", "gone", ""):
            quit_ok = True
            break
        h.sh("dash_wait", "sleep 0.5")
    ev.check(J, "gh_dash_quits", alive and quit_ok, "the pane stayed alive after q")
    pane_stop(h, "dash")
    rc, out = h.sh("dash_no_tty", f"cd {repo} && aibox-review dash < /dev/null", env={"GH_TOKEN": CANARY})
    ev.check(J, "gh_dash_refuses_without_tty", rc == 3 and "no_tty" in out and not no_credential_text(out), f"exit {rc}: {out[:300]}")
    # -- the collisions and the hosts option (U12, U9)
    h.sh("collide_start", "tmux -S $HOME/.tmux/aibox.sock new-window -d -n col 'lazygit'")
    h.sh("collide_keys", "sleep 2; tmux -S $HOME/.tmux/aibox.sock send-keys -t col C-l C-k")
    ev.note_collision = h.sh("collide_focus", "tmux -S $HOME/.tmux/aibox.sock display-message -p '#{window_name}'")[1]
    h.sh("hosts_set", "tmux -S $HOME/.tmux/aibox.sock set-option -g @powerkit_plugin_forge_github_hosts 'git.one.example git.two.example'")
    ok = True
    for host in ("git.one.example", "git.two.example"):
        r2 = make_repo(h, host.split(".")[1], f"git@{host}:o/r.git")
        rc, out = h.sh(f"web_{host}", f"cd {r2} && aibox-review web --repo --format json")
        try:
            ok = ok and rc == 0 and json.loads(out).get("host") == host
        except ValueError:
            ok = False
    ev.observe(J, "github_hosts_option_read", ok)
    ev.check(J, "web_url_printed", ok, "web --repo for two hosts")
    # -- syntax themes of the table are in the delta list
    rc, themes = h.sh("delta_themes", "delta --list-syntax-themes")
    names = syntax_names()
    ev.check(J, "delta_renders", all(n in themes for n in names) and bool(names), f"missing: {[n for n in names if n not in themes]}")
    # -- the canary in the generated files and in every output of this journey
    rc, listing = h.sh("generated_dump", f"cd $HOME/.config/aibox/review && tar -cf - . | base64 | head -c 400000")
    ev.check(J, "canary_absent_in_generated", not canary_hits([("generated", listing.encode())], h.canaries + [CANARY]) and not h.scan("home"), "")
    ev.check(J, "canary_absent_in_outputs", not canary_hits([("diff", via.encode()), ("pane", pane.encode()), ("themes", themes.encode()), ("config", cfg.encode())], h.canaries + [CANARY]), "")


LG_MESSAGE = re.compile(r"Renamed|renamed|migrat|unknown (key|field)|invalid (config|key)|yaml:|panic", re.I)


def golden_lazygit_files() -> dict[str, str]:
    """The generated lazygit.yml of every directory of fixtures/render of the specification (workspace-review@v3, RV-049)."""
    return {d.name: (d / "lazygit.yml").read_text() for d in sorted((SPEC / "fixtures/render").iterdir()) if (d / "lazygit.yml").exists()}


def lazygit_round(h, label: str, start_cmd: str, path: str, problems: list[str], env_problems: list[str], *, expect_env: str | None = None, stay: float = 4) -> None:
    """One start of the pinned lazygit in a tmux pane: SHA-256 of `path` before, a look at the screen, q, SHA-256 after (RV-125)."""
    rc, before = h.sh(f"lg_sha_before_{label}", f"sha256sum {path} | cut -d' ' -f1")
    started, text = pane_run(h, "lg", start_cmd, wait=stay)
    rc, alive = h.sh(f"lg_alive_{label}", "tmux -L rv18 list-panes -F '#{pane_dead}' -t lg 2>&1")
    if expect_env is not None:
        rc, env = h.sh(f"lg_env_{label}", "pid=$(pgrep -n -x lazygit) && tr '\\0' '\\n' < /proc/$pid/environ | grep '^LG_CONFIG_FILE=' || echo UNSET")
        if env.strip() != f"LG_CONFIG_FILE={expect_env}" and not (expect_env == "UNSET" and "UNSET" in env):
            env_problems.append(f"{label}: LG_CONFIG_FILE of lazygit is {env.strip()[:200]!r}, want {expect_env!r}")
    h.sh(f"lg_quit_{label}", "tmux -L rv18 send-keys -t lg q; sleep 1")
    rc, after = h.sh(f"lg_sha_after_{label}", f"sha256sum {path} | cut -d' ' -f1")
    pane_stop(h, "lg")
    if not started or alive.strip() != "0":
        problems.append(f"{label}: lazygit did not stay running ({alive.strip()[:80]!r})")
    if LG_MESSAGE.search(text):
        problems.append(f"{label}: a migration or error message on the screen: {text[:200]!r}")
    if not before.strip() or before.strip() != after.strip():
        problems.append(f"{label}: the SHA-256 of {path} changed ({before.strip()[:12]} -> {after.strip()[:12]})")


def lazygit_rounds(h, ev: Evidence18, J: str, gen: str, repo: str) -> None:
    """U1, U2, U3, U10 and RV-125, RV-126 with the pinned lazygit: the generated file of the workspace with a native file absent and present,
    a plain lazygit in a login shell, the render afterwards, each golden lazygit.yml of the specification, and the missing listed file."""
    problems: list[str] = []
    env_problems: list[str] = []
    # the workspace started before and wrote the theme selection, so the generation may be stale; the hook of a login shell renders it again (RV-087).
    # That render comes first, so that a difference below comes from lazygit (RV-125)
    h.sh("lg_render_if_stale", "aibox-review render --if-stale")
    h.sh("lg_native_clear", "rm -rf ~/.config/lazygit")
    login = f"bash -lic {shlex.quote(f'cd {repo} && lazygit')}"
    lazygit_round(h, "native-absent", login, f"{gen}/lazygit.yml", problems, env_problems, expect_env=f"{gen}/lazygit.yml".replace("$HOME", "/home/aibox"), stay=5)
    rc, out = h.sh("lg_render_after_absent", "aibox-review render --format json")
    try:
        doc = json.loads(out)
        if rc != 0 or doc.get("changed") is not False:
            problems.append(f"the render after the start (native absent) reports {doc.get('changed')!r} (exit {rc})")
    except ValueError:
        problems.append(f"the render after the start (native absent) printed no JSON (exit {rc}): {out[:120]!r}")
    h.sh("lg_native_make", "mkdir -p ~/.config/lazygit && printf '# native\\n' > ~/.config/lazygit/config.yml")
    rc, native_before = h.sh("lg_sha_native_before", "sha256sum ~/.config/lazygit/config.yml | cut -d' ' -f1")
    lazygit_round(h, "native-present", login, f"{gen}/lazygit.yml", problems, env_problems,
                  expect_env=f"{gen}/lazygit.yml,$HOME/.config/lazygit/config.yml".replace("$HOME", "/home/aibox"), stay=5)
    rc, native_after = h.sh("lg_sha_native_after", "sha256sum ~/.config/lazygit/config.yml | cut -d' ' -f1")
    if native_before.strip() != native_after.strip():
        problems.append("the native lazygit file changed")
    rc, out = h.sh("lg_render_after_present", "aibox-review render --format json")
    try:
        doc = json.loads(out)
        if rc != 0 or doc.get("changed") is not False:
            problems.append(f"the render after the start (native present) reports {doc.get('changed')!r} (exit {rc})")
    except ValueError:
        problems.append(f"the render after the start (native present) printed no JSON (exit {rc}): {out[:120]!r}")
    # every golden generated file, with and without the native file
    for gid, content in golden_lazygit_files().items():
        for native in (False, True):
            path = f"/tmp/rv19-{gid}.yml"
            h.sh(f"lg_gold_write_{gid}", f"printf %s {shlex.quote(content)} > {path}")
            listing = f"{path},$HOME/.config/lazygit/config.yml" if native else path
            if not native:
                h.sh(f"lg_gold_native_{gid}", "mv ~/.config/lazygit/config.yml /tmp/rv19-native.keep")
            lazygit_round(h, f"{gid}-{'native' if native else 'alone'}", f"cd {repo} && LG_CONFIG_FILE={listing} lazygit", path, problems, env_problems)
            if not native:
                h.sh(f"lg_gold_native_back_{gid}", "mv /tmp/rv19-native.keep ~/.config/lazygit/config.yml")
    ev.check(J, "lazygit_starts", not problems, "; ".join(problems)[:600])
    # the premise U10 (observed): does lazygit start where a listed file is missing? 2026-12-19: no, it exits 1
    started, text = pane_run(h, "lg", f"cd {repo} && LG_CONFIG_FILE={gen}/lazygit.yml,/nonexistent/native.yml lazygit", wait=4)
    rc, alive = h.sh("lg_alive_missing", "tmux -L rv18 list-panes -F '#{pane_dead}' -t lg 2>&1")
    ev.observe(J, "lazygit_tolerates_missing_listed_file", started and alive.strip() == "0" and h.sh("u10", "test -e /nonexistent/native.yml && echo created || echo absent")[1] == "absent")
    pane_stop(h, "lg")
    ev.check(J, "lazygit_uses_generated_config", not env_problems, "; ".join(env_problems)[:300])


def pane_run(h, name: str, cmd: str, *, wait: float = 3, answer: str | None = None, settle: float = 0, env: dict | None = None) -> tuple[bool, str]:
    """Run `cmd` in a window of a private tmux server inside the container; return (started, captured text)."""
    h.sh(f"pane_kill_{name}", f"tmux -L rv18 kill-session -t {name} 2>/dev/null; true")
    # the variables of `env` are in the environment of the tmux client (docker exec -e), which the new session's command inherits
    rc, out = h.sh(f"pane_start_{name}", f"tmux -L rv18 -f /dev/null new-session -d -s {name} -x 140 -y 40 {shlex.quote(cmd)} && echo started", env=env)
    if "started" not in out:
        return False, out
    h.sh(f"pane_wait_{name}", f"sleep {wait}")
    if answer is not None:
        h.sh(f"pane_answer_{name}", f"tmux -L rv18 send-keys -t {name} {shlex.quote(answer)} Enter; sleep {settle or 1}")
    rc, text = h.sh(f"pane_text_{name}", f"tmux -L rv18 capture-pane -p -e -t {name}")
    return True, text


def pane_stop(h, name: str) -> None:
    h.sh(f"pane_stop_{name}", f"tmux -L rv18 kill-session -t {name} 2>/dev/null; true")


def run_j20(h, ev: Evidence18) -> None:
    J = "J-RV-20"
    if not h.ensure_publish():
        ev.need(J, "the published Features", "credential_category_reported")
        return
    h.canaries.append(CANARY)
    aibox = {"workspace": {"review": {"enabled": True}}}
    p = h.project("rv20", "credential-env", {k: v for k, v in FEATURES.items() if k in ("workspace/runtime", "workspace/review", "git-ui/gh")}, aibox,
                  remote_env={"GH_TOKEN": "${localEnv:GH_TOKEN}"})
    h.dc_project = p
    a = h.aibox_up(p, env={"GH_TOKEN": CANARY}, confirm=True)
    if not a or not h.cid:
        ev.need(J, "a started container of examples/credential-env with the Feature workspace/review", "credential_category_reported")
        return
    ev.network_disconnected[J] = h.disconnect()
    repo = make_repo(h, "cred", "git@github.com:o/r.git")
    outputs: list[tuple[str, bytes]] = []
    rc, dj = h.sh("doctor_cred", "aibox-review doctor --format json", env={"GH_TOKEN": CANARY}, stdout_only=True, recipe=True)
    outputs.append(("doctor", dj.encode()))
    try:
        d = json.loads(dj)
        creds = (d.get("boundary") or {}).get("credentials")
        ok = (d.get("boundary") or {}).get("networkWritePossible") == "yes" and any(c.get("category") == "env_token_variable" and c.get("names") == ["GH_TOKEN"] for c in creds or [])
    except ValueError:
        ok = False
    ev.check(J, "credential_category_reported", ok, dj[:300])
    if not ok:
        h.note(J, f"credential_category_reported: exit {rc}: {dj[:1500]}")
    # the variable must reach the command that follows `cd`: the probe proves it, so the canary checks below are not vacuous
    rc, probe = h.sh("cred_probe", f"cd {repo} && test -n \"$GH_TOKEN\" && echo visible", env={"GH_TOKEN": CANARY}, recipe=True)
    delivered = "visible" in probe
    for name, cmd in (("render", "aibox-review render"), ("diff", f"cd {repo} && aibox-review diff"), ("web", f"cd {repo} && aibox-review web --repo")):
        rc, out = h.sh(f"cred_{name}", cmd, env={"GH_TOKEN": CANARY}, recipe=True)
        outputs.append((name, out.encode()))
    rc, out = h.sh("cred_dash", f"cd {repo} && aibox-review dash < /dev/null", env={"GH_TOKEN": CANARY}, recipe=True)
    outputs.append(("dash", out.encode()))
    # with a credential the first refusal is the missing terminal, not the missing credential
    ev.check(J, "gh_dash_refuses_without_tty", delivered and rc == 3 and "no_tty" in out and not no_credential_text(out), f"delivered {delivered}, exit {rc}: {out[:300]}")
    if not (delivered and rc == 3):
        h.note(J, f"gh_dash_refuses_without_tty: delivered {delivered} ({probe[:300]}), exit {rc}: {out[:300]}")
    rc, logs = h.sh("review_log", "cat $HOME/.local/state/aibox/logs/review.log 2>/dev/null || true")
    ev.check(J, "canary_absent_in_logs", not canary_hits([("review.log", logs.encode())], h.canaries), "")
    ev.check(J, "canary_absent_in_outputs", not canary_hits(outputs, h.canaries), "")
    rc, gen = h.sh("generated_cred", "cd $HOME/.config/aibox && tar -cf - . 2>/dev/null | base64")
    ev.check(J, "canary_absent_in_generated", not canary_hits([("generated", gen.encode())], h.canaries) and not h.scan("home"), "")
    ev.check(J, "canary_absent_in_image", not h.scan("image") and not h.scan("container"), "")
    # remove the variable and restart: no credential, and dash is refused for it
    h.docker("stop", h.cid)
    b = h.aibox_up(p, env={}, confirm=True)
    rc, dj2 = h.sh("doctor_after", "aibox-review doctor --format json", stdout_only=True, recipe=True, env={})
    try:
        d2 = json.loads(dj2)
        none = not (d2.get("boundary") or {}).get("credentials") and (d2.get("boundary") or {}).get("networkWritePossible") == "unknown"
    except ValueError:
        none = False
    rc, out = h.sh("dash_after", f"cd {repo} && aibox-review dash < /dev/null", recipe=True, env={})
    ev.check(J, "credential_category_reported", bool(b) and none, dj2[:300])
    ev.check(J, "gh_dash_refuses_without_tty", rc == 3 and no_credential_text(out), f"exit {rc}: {out[:300]}")
    ev.check(J, "no_real_forge_contacted", ev.network_disconnected.get(J) is True and not ev.forge_contacted, "the container had a network")


JOURNEY_FUNCS = {"J-RV-18": run_j18, "J-RV-19": run_j19, "J-RV-20": run_j20}


# --------------------------------------------------------------------------------------------- the run

def run_all(rec, args, selected: list[str], out: Path, aibox: Path, *, publisher=None, prepare=True, host_cls=ReviewHost):
    ev = Evidence18()
    ledger = v11.Ledger(rec.work / "ledger.json", rec.run_id)
    host = host_cls(rec, ledger, ev, aibox, args, publisher)
    host.canaries = []
    code = 1
    try:
        info = json.loads(rec.run(["docker", "info", "--format", "{{json .}}"], timeout=60, check=True).stdout)
        if info.get("OSType") != "linux" or info.get("Architecture") not in ("x86_64", "amd64"):
            raise v11.Refusal("the Docker server is not linux/amd64")
        host.before = host.inventory()
        if prepare:
            v11.prepare_cli(rec)
        host.diag_dir = rec.work / "diagnostics"
        for jid in ALL_JOURNEYS:
            if jid not in selected:
                continue
            host.cid = None
            try:
                JOURNEY_FUNCS[jid](host, ev)
            except (v11.Infrastructure, v11.MissingInput) as exc:
                print(f"{jid}: {exc}", file=sys.stderr)
                host.note(jid, f"EXCEPTION {exc}")
                ev.fail(jid)
            except Exception as exc:  # noqa: BLE001
                print(f"{jid}: {type(exc).__name__}: {exc}", file=sys.stderr)
                host.note(jid, f"EXCEPTION {type(exc).__name__}: {exc}")
                ev.fail(jid)
            for line in ev.diag.get(jid, []):  # the reason of each failed check, next to the evidence and never in it
                host.note(jid, line)
            ev.finish(jid)
        code = 0 if all(ev.journeys.get(j, {}).get("result") == "pass" for j in selected) else 1
    except (v11.Infrastructure, v11.Refusal) as exc:
        print(f"verify-v1-18-host: {exc}", file=sys.stderr)
        code = 2
    except KeyboardInterrupt:
        print("verify-v1-18-host: interrupted; cleaning up", file=sys.stderr)
        code = 2
    finally:
        try:
            host.cleanup()
        except Exception as exc:  # noqa: BLE001
            print(f"cleanup: {exc}", file=sys.stderr)
            ev.cleanup["leftover"] += 1
        if ev.cleanup["leftover"]:
            code = max(code, 1)
        if v11.call_problems(rec.calls()):
            print("verify-v1-18-host: the call log holds forbidden calls", file=sys.stderr)
            code = 2
        try:
            out.mkdir(parents=True, mode=0o700)
            for jid in selected:
                doc = evidence_document(ev, jid, host.commit)
                errs = schema_errors(doc)
                if errs:
                    raise v11.Infrastructure(f"the evidence does not validate: {errs[:3]}")
                data = (json.dumps(doc, indent=2) + "\n").encode()
                if v11.scan_bytes(data, host.canaries + [CANARY]):
                    raise v11.Infrastructure("the evidence holds a canary; it is not written")
                (out / f"{jid}.json").write_bytes(data)
            data = (json.dumps(run_document(ev, host.commit, selected), indent=2) + "\n").encode()
            if v11.scan_bytes(data, host.canaries + [CANARY]):
                raise v11.Infrastructure("host-run.json holds a canary")
            (out / "host-run.json").write_bytes(data)
            if host.diag_dir and host.diag_dir.is_dir():
                shutil.copytree(host.diag_dir, out / "diagnostics")
            print(f"evidence: {out / 'host-run.json'}")
        except Exception as exc:  # noqa: BLE001
            print(f"verify-v1-18-host: evidence not written: {exc}", file=sys.stderr)
            code = 2
    return code, ev


# --------------------------------------------------------------------------------------------- selftest

class FixtureHost:
    """A host without Docker for the selftest: its answers come from the fixtures of the specification. `mut` names a defect that the
    scenario plants; the journey must then fail the check that the defect belongs to."""

    def __init__(self, mut: str = "", canaries=None):
        self.mut = mut
        self.cid = "c0ffee" * 4
        self.canaries = list(canaries or [])
        self.calls: list[str] = []
        self.published = True
        doc = json.loads((SPEC / "fixtures/doctor/cases.json").read_text())
        self.doctor = next(c for c in doc["cases"] if c["id"] == "ready-no-credential")["expect"]
        self.pins = json.loads((SPEC / "fixtures/delivery/pins.draft.json").read_text())
        for it in self.pins["items"]:
            it["version"] = {"delta": "0.20.1", "gh-dash": "4.0.0"}.get(it["name"], it.get("version"))
        self.net = False
        self.qualified = mut != "pins-not-qualified"
        self.compared = [f"{i['name']}:{a}" for i in self.pins["items"] for a in PIN_ARCHS]
        self.qualify_note = "" if self.qualified else "the SHA-256 of an artifact is not the pinned one"

    def ensure_publish(self):
        return self.published

    def registry_snapshot(self, p):
        snap = {"tools": json.dumps([{"name": "start_environment"}, {"name": "stop_environment"}]), "cli": "aibox up\naibox down\n"}
        if self.mut == "registry-differs" and "plain" not in str(p):
            snap["tools"] = json.dumps([{"name": "start_environment"}, {"name": "stop_environment"}, {"name": "review"}])
        return snap

    def note(self, *a):
        pass

    def project(self, name, *a, **k):
        return Path("/p-plain" if "plain" in name else "/p")

    def record_start(self, doc):
        self.cid = container_of(doc)

    def aibox_up(self, p, env=None, confirm=False):
        base = {"outcome": "succeeded", "requestId": "a", "target": {"resourceId": "ab" * 32}, "data": {"status": "running"}, "actors": {"initiator": "cli"}}
        if self.mut == "up-refused":
            base["outcome"] = "refused"
        if self.mut == "up-differs" and "plain" in str(p):
            base["data"]["status"] = "other"
        if "plain" in str(p):
            base["requestId"] = "b"
        return base

    def mcp_start(self, p):
        d = self.aibox_up(p)
        d["actors"] = {"initiator": "mcp"}
        d["requestId"] = "m"
        if self.mut == "mcp-differs":
            d["outcome"] = "failed"
        return d

    def disconnect(self):
        return self.mut != "network-stays"

    def scan(self, kind):
        return self.mut == f"canary-in-{kind}"

    def start_workspace(self):
        return True

    def sh(self, name, cmd, *, stdin=None, timeout=120, login=False, env=None, stdout_only=False, recipe=False):
        self.calls.append(name)
        m = self.mut
        if name.startswith("doctor_"):
            d = json.loads(json.dumps(self.doctor))
            if m == "doctor-not-ready":
                d["localDiff"]["ready"] = False
            if m == "doctor-boundary":
                d["boundary"]["reported"].pop()
            if m == "doctor-fallback":
                d["fallback"]["available"] = False
            if m == "doctor-scope":
                d["boundary"]["scopeVerified"] = True
            if name == "doctor_cred":
                d["boundary"]["credentials"] = [{"category": "env_token_variable", "names": ["GH_TOKEN"]}] if m != "no-category" else []
                d["boundary"]["networkWritePossible"] = "yes"
                if m == "canary-in-output":
                    d["leak"] = CANARY
            if name == "doctor_after" and m == "credential-remains":
                d["boundary"]["credentials"] = [{"category": "env_token_variable", "names": ["GH_TOKEN"]}]
            return 0, json.dumps(d)
        if name in ("offline_diff", "offline_status"):
            return (1, "error") if m == "offline-fails" else (0, json.dumps({"schemaVersion": "x"}))
        if name == "offline_web" or name.startswith("web_"):
            host = name[4:] if name.startswith("web_") else "github.com"
            if m == "web-wrong" or (m == "hosts-unread" and name.startswith("web_")):
                return 0, json.dumps({"url": "https://example.org", "host": "x"})
            return 0, json.dumps({"url": "https://github.com/o/r", "host": host})
        if name == "pins":
            return 0, json.dumps(self.pins)
        if name.startswith("version_"):
            tool = name[8:]
            pin = next((i["version"] for i in self.pins["items"] if i["name"] == tool and i.get("version")), "1.0.0")
            if m == "pin-mismatch" and tool == "delta":
                pin = "0.0.1"
            if tool == "gh-dash":      # the real binary prints an ASCII logo first
                return 0, f"  ____  _   _\n |  _ \\| | | |\n |____/|_| |_|  dash\n\ngh-dash version {pin}"
            return 0, f"{tool} {pin}"
        if name == "aibox_diff":   # no terminal: plain (RV-013)
            return 0, ("\x1b[32m+TWO\x1b[0m\n+three" if m == "diff-colour-without-tty" else "+TWO\n+three")
        if name == "delta_direct":
            return 0, ("+TWO\n+three" if m == "delta-plain" else "\x1b[32m+TWO\x1b[0m\n\x1b[32m+three\x1b[0m")
        if name == "pane_text_delta":
            return 0, ("diff --git a/a.txt b/a.txt\n+TWO\n+three" if m == "delta-plain" else "a.txt\n-----\n\x1b[32m+TWO\x1b[0m\n+three")
        if name == "cred_probe":
            return 0, ("" if m == "token-not-exported" else "visible")
        if name == "delta_themes":
            names = syntax_names()
            return 0, "\n".join(names[:-1] if m == "theme-missing" else names)
        if name == "u8_control":
            return 0, "present"
        if name == "u8_check":
            return 0, "present" if m == "u8-false" else "absent"
        if name == "gen_lazygit" or name == "gen_lazygit2":
            return 0, "git:\n  autoFetch: false\nupdate:\n  method: never" if m != "update-on" else "git:\n  autoFetch: true"
        if name.startswith("pane_start"):
            return 0, "started"
        if name.startswith("pane_text_lg"):
            return 0, ("error: unknown key foo" if m == "lazygit-unknown-key" else "Renamed git.pagers to git.diffRenderers" if m == "lazygit-migrates" else "lazygit ok")
        if name.startswith("lg_sha_before_"):
            return 0, "a" * 64
        if name.startswith("lg_sha_after_"):
            return 0, ("b" * 64 if m == "lazygit-rewrites" else "a" * 64)
        if name == "lg_sha_native_before":
            return 0, "c" * 64
        if name == "lg_sha_native_after":
            return 0, ("d" * 64 if m == "native-changed" else "c" * 64)
        if name.startswith("lg_alive_"):
            return 0, "0"
        if name.startswith("lg_render_after_"):
            if m == "lg-render-refuses":
                return 3, json.dumps({"error": {"code": "target_not_owned"}})
            return 0, json.dumps({"schemaVersion": "aibox.review-render/v1", "generationId": "0" * 12, "changed": m == "lg-render-changed", "themeSource": "selection"})
        if name == "lg_env_native-absent":
            if m == "lg-env-missing":
                return 1, ""
            return 0, "LG_CONFIG_FILE=/home/aibox/.config/aibox/review/current/lazygit.yml" + (",/home/aibox/.config/lazygit/config.yml" if m == "hook-lists-missing" else "")
        if name == "lg_env_native-present":
            return (1, "") if m == "lg-env-missing" else (0, "LG_CONFIG_FILE=/home/aibox/.config/aibox/review/current/lazygit.yml,/home/aibox/.config/lazygit/config.yml")
        if name.startswith("pane_text_dash"):
            return 0, "gh-dash" + (" REPO-FILE-SECTION" if m == "dash-reads-repo" else "")
        if name == "dash_alive":
            return 0, "1" if m == "dash-dies" else "0"
        if name == "dash_dead":
            return 0, "0" if m == "dash-stays" else "gone"
        if name in ("dash_no_tty", "cred_dash", "dash_after"):
            if m == "dash-no-tty-starts":
                return 0, "started"
            if name == "dash_after" or (name == "cred_dash" and m == "first-refusal-no-credential"):
                return 3, "aibox-review: no known credential category is visible; use the web fallback (aibox-review web --pr NUMBER)"
            return 3, "aibox-review: gh-dash was not started: no terminal (no_tty); use the web fallback"
        if name == "u10":
            return 0, "created" if m == "u10-false" else "absent"
        if name == "u3_env":
            return 0, "" if m == "u3-false" else "/home/aibox/.config/aibox/review/current/lazygit.yml,/x"
        if name in ("generated_dump", "generated_cred"):
            return 0, (CANARY if m == "canary-in-generated" else "clean")
        if name == "review_log":
            return 0, (CANARY if m == "canary-in-log" else "{}")
        if name.startswith("cred_"):
            return 0, ("x" + CANARY if m == "canary-in-cmd-output" and name == "cred_diff" else "ok")
        if name == "lazygit_config":
            return 0, "config"
        return 0, ""

    def docker(self, *a, **k):
        return subprocess.CompletedProcess(a, 0, b"", b"")


def fixture_run(jid: str, mut: str = "") -> Evidence18:
    ev = Evidence18()
    h = FixtureHost(mut)
    h.ensure_publish = (lambda: False) if mut == "not-published" else h.ensure_publish
    try:
        if mut != "raise":
            JOURNEY_FUNCS[jid](h, ev)
        else:
            raise v11.Infrastructure("planted")
    except (v11.Infrastructure, v11.MissingInput):
        ev.fail(jid)
    ev.finish(jid)
    return ev


# journey -> mutation -> the check id that must fail
MUTATIONS = {
    "J-RV-18": {"up-differs": "up_result_unchanged", "up-refused": "up_result_unchanged", "mcp-differs": "mcp_twin_equal", "doctor-not-ready": "doctor_ready", "doctor-boundary": "doctor_boundary_listed",
                "doctor-fallback": "doctor_fallback_available", "doctor-scope": "doctor_boundary_listed", "network-stays": "doctor_ready", "offline-fails": "doctor_ready",
                "web-wrong": "web_url_printed", "not-published": "up_result_unchanged", "registry-differs": "registry_equal_with_and_without_feature"},
    "J-RV-19": {"pin-mismatch": "pins_match", "pins-not-qualified": "pins_candidate_qualified", "delta-plain": "delta_renders", "diff-colour-without-tty": "delta_renders", "theme-missing": "delta_renders", "lazygit-unknown-key": "lazygit_starts", "lg-env-missing": "lazygit_uses_generated_config",
                "lazygit-migrates": "lazygit_starts", "lazygit-rewrites": "lazygit_starts", "lg-render-changed": "lazygit_starts", "lg-render-refuses": "lazygit_starts",
                "native-changed": "lazygit_starts", "hook-lists-missing": "lazygit_uses_generated_config",
                "dash-dies": "gh_dash_starts_without_network", "dash-stays": "gh_dash_quits", "dash-no-tty-starts": "gh_dash_refuses_without_tty",
                "canary-in-generated": "canary_absent_in_generated", "canary-in-home": "canary_absent_in_generated", "hosts-unread": "web_url_printed",
                "not-published": "pins_match"},
    "J-RV-20": {"token-not-exported": "gh_dash_refuses_without_tty", "first-refusal-no-credential": "gh_dash_refuses_without_tty", "no-category": "credential_category_reported", "credential-remains": "credential_category_reported", "dash-no-tty-starts": "gh_dash_refuses_without_tty",
                "canary-in-log": "canary_absent_in_logs", "canary-in-cmd-output": "canary_absent_in_outputs", "canary-in-output": "canary_absent_in_outputs",
                "canary-in-generated": "canary_absent_in_generated", "canary-in-image": "canary_absent_in_image", "canary-in-container": "canary_absent_in_image",
                "network-stays": "no_real_forge_contacted", "not-published": "credential_category_reported"},
}
# premises: a false observation is recorded, it does not fail the journey; an unobserved one fails it
PREMISE_MUTATIONS = {"u8-false": "delta_config_flag_ignores_repository", "u10-false": "lazygit_tolerates_missing_listed_file", "u3-false": "lazygit_config_reaches_tmux_panes",
                     "dash-reads-repo": "gh_dash_config_precedence", "update-on": "lazygit_update_check_off"}


class StandInRec:
    """The recorder of the exec-layer selftest: `docker exec` as the real one behaves without a terminal. The command runs in a local `sh -c`
    that has no terminal (stdin is /dev/null unless -i), the environment is the one of the container (only what the image gives it) plus the
    variables named with `-e NAME`, whose values come from the environment of the docker client, and the standard output and the standard
    error are separate streams. A login shell started with `bash -lic` writes its job-control messages to its standard error here as it does in
    a container, because it has no terminal."""

    def __init__(self, home: Path, stub: Path, client_env: dict[str, str]):
        self.home, self.stub, self.client_env = home, stub, client_env
        self.log: list[list[str]] = []

    def run(self, argv, *, timeout=300, cwd=None, extra_env=None, check=False, stdin=None):
        self.log.append([str(a) for a in argv])
        assert argv[:2] == ["docker", "exec"], argv
        a = list(argv[2:])
        pass_names, interactive = [], False
        while a and a[0].startswith("-"):
            if a[0] == "-i":
                interactive = True
                a = a[1:]
            elif a[0] == "-e":
                pass_names.append(a[1])
                a = a[2:]
            elif a[0] == "-w":
                a = a[2:]
            else:
                raise AssertionError(f"docker exec option {a[0]} is not part of the stand-in")
        cid, shell, dash_c, script = a[0], a[1], a[2], a[3]
        assert shell == "sh" and dash_c == "-c", a
        client = {**self.client_env, **(extra_env or {})}
        env = {"PATH": f"{self.stub}:/usr/local/bin:/usr/bin:/bin", "HOME": str(self.home), "LANG": "C"}
        env.update({k: client[k] for k in pass_names if k in client})          # `-e NAME`: the value of the client's environment
        return subprocess.run(["sh", "-c", script], env=env, input=stdin if interactive else None, stdin=None if interactive else subprocess.DEVNULL,
                              capture_output=True, timeout=timeout, cwd=str(self.home))


STUB_REVIEW = r"""#!/bin/bash
# a stand-in aibox-review with the observable behaviour that the journeys depend on: plain output where there is no terminal (RV-013), the
# refusal of dash with no_tty before anything else where a credential is visible and no_credential where none is
case "$1" in
  doctor) cat "$STUB_DOCTOR_JSON";;
  diff) if [ -t 1 ]; then printf '\033[32m+TWO\033[0m\n'; else printf '+TWO\n+three\n'; fi;;
  web) printf '{"url":"https://github.com/o/r","host":"github.com"}\n';;
  dash)
    if [ -z "${GH_TOKEN-}" ]; then echo "aibox-review: no known credential category is visible; use the web fallback" >&2; exit 3; fi
    if [ ! -t 0 ]; then echo "aibox-review: gh-dash was not started: no terminal (no_tty)" >&2; exit 3; fi;;
esac
"""


def exec_layer_problems() -> list[str]:
    """The command layer of ReviewHost against the stand-in `docker exec`: what the journeys rely on must hold, and the old forms of the
    commands must fail here (a check that cannot fail is no check): the login form with `2>&1`, the variable set for `cd` only."""
    out: list[str] = []
    with tempfile.TemporaryDirectory() as d:
        root = Path(d)
        home, stub = root / "home", root / "stub"
        home.mkdir()
        stub.mkdir()
        (home / ".bash_profile").write_text(f'export PATH="{stub}:$PATH"\n')
        golden = root / "doctor.json"
        golden.write_text(json.dumps(FixtureHost().doctor))
        (stub / "aibox-review").write_text(STUB_REVIEW)
        (stub / "aibox-review").chmod(0o755)
        rec = StandInRec(home, stub, {"STUB_DOCTOR_JSON": str(golden), "CLIENT_ONLY": "leak"})
        h = ReviewHost.__new__(ReviewHost)
        h.rec, h.cid, h.wd = rec, "stand-in", None
        # the stand-in is faithful: a login shell without a terminal writes job-control messages before any output
        cp = rec.run(["docker", "exec", "-e", "STUB_DOCTOR_JSON", "stand-in", "sh", "-c", f"bash -lic {shlex.quote('aibox-review doctor --format json')} 2>&1"], extra_env={"STUB_DOCTOR_JSON": str(golden)})
        if cp.returncode != 0 or b"job control" not in cp.stdout or b"terminal process group" not in cp.stdout:
            out.append(f"the stand-in is not faithful: a login shell without a terminal wrote no job-control message: {cp.stdout[:200]!r}")
        try:
            json.loads(cp.stdout.decode())
            out.append("the old login form (stderr merged) still parses: the stand-in cannot show the defect")
        except ValueError:
            pass
        # the verifier's own form
        env = {"STUB_DOCTOR_JSON": str(golden)}
        rc, text = h.sh("doctor", "aibox-review doctor --format json", login=True, env=env)
        try:
            doc = json.loads(text)
        except ValueError:
            doc = None
        if rc != 0 or not isinstance(doc, dict) or doc.get("localDiff", {}).get("ready") is not True:
            out.append(f"the login form of ReviewHost.sh does not return the JSON of doctor on a correct product: {text[:200]!r}")
        # the variable: delivered with -e NAME to every command, not to the client's other variables, and not on the command line
        rc, text = h.sh("probe", 'cd /tmp && test -n "$GH_TOKEN" && echo visible', env={"GH_TOKEN": "TOKEN-VALUE"})
        if "visible" not in text:
            out.append("a variable of env is not visible to the command that follows cd")
        if any("TOKEN-VALUE" in a for a in rec.log[-1]):
            out.append("the value of the variable is on the docker command line")
        rc, text = h.sh("probe", 'test -n "$CLIENT_ONLY" && echo leaked', env={"GH_TOKEN": "x"})
        if "leaked" in text:
            out.append("a variable of the docker client that was not named reached the container")
        rc, text = rec_run_old_prefix(rec)
        if "visible" in text:
            out.append("the old form (variable set for `cd` only) is visible to the second command: the stand-in cannot show the defect")
        # dash: with a credential the first refusal is the missing terminal; without one it is the missing credential
        rc, text = h.sh("dash", "cd /tmp && aibox-review dash < /dev/null", env={"GH_TOKEN": "x"})
        if rc != 3 or "no_tty" not in text or no_credential_text(text):
            out.append(f"dash with a credential is not refused for the missing terminal: {rc} {text[:120]!r}")
        rc, text = h.sh("dash", "cd /tmp && aibox-review dash < /dev/null")
        if rc != 3 or not no_credential_text(text):
            out.append(f"dash without a credential is not refused for the missing credential: {rc} {text[:120]!r}")
        # no terminal over docker exec: the diff is plain (no escape sequence)
        rc, text = h.sh("diff", "cd /tmp && aibox-review diff")
        if "\x1b" in text or "TWO" not in text:
            out.append("the diff over docker exec without a terminal is not plain")
    return out


def project_problems() -> list[str]:
    """ReviewHost as the real run builds it (its own __init__), not as a driver that bypasses it: `project` is a method and the project has a remote."""
    out: list[str] = []
    with tempfile.TemporaryDirectory() as d:
        work = Path(d)
        (work / "tmp").mkdir()

        class R:
            def __init__(self):
                self.work, self.run_id = work, "selftest"

            def env(self):
                return dict(os.environ)
        try:
            h = ReviewHost(R(), None, None, Path("/nonexistent"), None, None)
        except Exception as exc:        # a constructor that needs more than the fixtures: say so instead of passing
            return [f"ReviewHost cannot be constructed for the selftest: {exc!r}"]
        h.registry = "localhost:5000/x"
        if not callable(getattr(h, "project", None)):
            return ["ReviewHost.project is not callable after __init__ (v11.Host sets an attribute of that name)"]
        try:
            dst = h.project("selftest", "customized", {}, {})
        except Exception as exc:
            return [f"ReviewHost.project fails: {exc!r}"]
        cp = subprocess.run(["git", "-C", str(dst), "remote", "get-url", "origin"], capture_output=True, text=True, timeout=30)
        if cp.returncode != 0:
            out.append("the project repository has no origin remote: doctor reports no_remote for it")
    return out


def rec_run_old_prefix(rec: StandInRec):
    """What the verifier did before: `GH_TOKEN=... cd dir && command` (the variable belongs to `cd`)."""
    cp = rec.run(["docker", "exec", "stand-in", "sh", "-c", "GH_TOKEN=x cd /tmp && test -n \"$GH_TOKEN\" && echo visible 2>&1"])
    return cp.returncode, cp.stdout.decode()



def selftest() -> int:
    """Each journey against fixtures: the good run passes with valid evidence; every planted defect fails the check it belongs to; a journey
    that produced nothing fails; the evidence refuses what the schema refuses; the canary in the evidence stops the write."""
    problems: list[str] = []

    def expect(ok: bool, what: str):
        if not ok:
            problems.append(what)

    for jid in ALL_JOURNEYS:
        ev = fixture_run(jid)
        failed = [c["id"] for c in ev.journeys[jid]["checks"] if not c["ok"]]
        expect(ev.journeys[jid]["result"] == "pass" and not failed, f"{jid}: the good run passes (failed: {failed})")
        doc = evidence_document(ev, jid, "0" * 40)
        expect(schema_errors(doc) == [], f"{jid}: the evidence of the good run validates: {schema_errors(doc)[:2]}")
        have = {r["check"] for r in doc["results"]}
        expect(set(PLAN[jid]["required"]) | set(PLAN[jid]["observed"]) <= have, f"{jid}: every planned check has a result")
        for mut, cid in MUTATIONS[jid].items():
            e2 = fixture_run(jid, mut)
            bad = [c["id"] for c in e2.journeys[jid]["checks"] if not c["ok"]]
            expect(e2.journeys[jid]["result"] == "fail" and cid in bad, f"{jid}: the defect {mut} fails {cid} (failed: {bad})")
        e3 = fixture_run(jid, "raise")
        expect(e3.journeys[jid]["result"] == "fail", f"{jid}: an exception fails the journey")
        expect(all(not c["ok"] for c in e3.journeys[jid]["checks"]) and e3.journeys[jid]["checks"], f"{jid}: a journey that produced nothing records its required checks as failed")
    for mut, cid in PREMISE_MUTATIONS.items():
        ev = fixture_run("J-RV-19", mut)
        doc = evidence_document(ev, "J-RV-19", "0" * 40)
        expect(ev.journeys["J-RV-19"]["result"] == "pass", f"the false premise {mut} does not fail the journey")
        expect(any(r["check"] == cid and r["passed"] is False for r in doc["results"]), f"the false premise {mut} is recorded as false")
        expect(schema_errors(doc) == [], f"the evidence with a false premise validates")
    for what in exec_layer_problems():
        expect(False, "exec layer: " + what)
    # a pin entry without a checksum for one architecture cannot be qualified (m1: amd64 alone is not enough)
    draft = json.loads((SPEC / "fixtures/delivery/pins.draft.json").read_text())
    for it in draft["items"]:
        it["version"] = it.get("version") or "1.0.0"
        it["sha256"] = {"amd64": "a" * 64, "arm64": "b" * 64}
    expect(pins_checksum_problems(draft) == [], "pins with both checksums have no problem")
    del draft["items"][0]["sha256"]["arm64"]
    expect(any("arm64" in x for x in pins_checksum_problems(draft)), "a pin without the arm64 checksum cannot be qualified")
    for what in project_problems():
        expect(False, "project: " + what)
    ev = Evidence18()
    ev.finish("J-RV-19")
    expect(ev.journeys["J-RV-19"]["result"] == "fail" and all(not c["ok"] for c in ev.journeys["J-RV-19"]["checks"]), "a journey with no check at all fails")
    try:
        ev.check("J-RV-19", "free text", True)
        expect(False, "a check id outside the schema enum is refused")
    except ValueError:
        pass
    ev = Evidence18()
    ev.check("J-RV-20", "canary_absent_in_logs", True)
    ev.check("J-RV-20", "canary_absent_in_logs", False)
    expect(ev.journeys["J-RV-20"]["checks"][0]["ok"] is False, "a repeated check is the conjunction")
    # the evidence schema refuses what it must
    good = evidence_document(fixture_run("J-RV-18"), "J-RV-18", "0" * 40)
    expect(bool(schema_errors({**good, "realForgeContacted": True})), "realForgeContacted true is refused")
    expect(bool(schema_errors({**good, "extra": 1})), "an extra member is refused")
    expect(bool(schema_errors({**good, "host": {**good["host"], "disposable": False}})), "disposable false is refused")
    for p in sorted((SPEC / "fixtures/evidence/invalid").glob("*.json")):
        expect(bool(schema_errors(json.loads(p.read_text()))), f"{p.name} is refused")
    expect(schema_errors(json.loads((SPEC / "fixtures/evidence/host-evidence.example.json").read_text())) == [], "the example evidence validates")
    # pure functions
    ids = {k: [s["id"] for s in IFACE["boundary"]["statements"] if s["kind"] == k] for k in ("enforced", "reported", "notEnforced")}
    expect(doctor_problems(FixtureHost().doctor, ids) == {}, "the doctor golden has no problem")
    expect("doctor_ready" in doctor_problems({**FixtureHost().doctor, "lazygitConfigApplied": False}, ids), "lazygitConfigApplied false is found")
    expect(bool(doctor_problems(None, ids)), "a missing report is a problem")
    a = {"requestId": "a", "actors": {"initiator": "cli"}, "data": {"containerId": "ab" * 8}, "outcome": "succeeded"}
    b = json.loads(json.dumps(a))
    b["requestId"], b["actors"]["initiator"] = "b", "mcp"
    expect(normal(a) == normal(b), "results equal except request and initiator compare equal")
    b["outcome"] = "failed"
    expect(normal(a) != normal(b), "a different outcome compares different")
    expect(canary_hits([("a", b"x" + CANARY.encode()), ("b", b"clean")], [CANARY]) == ["a"], "the scanner finds a plain canary and only that blob")
    import base64
    expect(canary_hits([("c", base64.b64encode(CANARY.encode()))], [CANARY]) == ["c"], "the scanner finds a base64 canary")
    with tempfile.TemporaryDirectory() as d:
        f = Path(d) / "big"
        f.write_bytes(b"\0" * (1 << 22) + CANARY.encode() + b"\0" * 100)
        expect(scan_stream(f, [CANARY], chunk=1 << 22 - 6) is True, "a canary across a chunk boundary is found")
        f.write_bytes(b"\0" * 1000)
        expect(scan_stream(f, [CANARY]) is False, "a clean file is clean")
    expect(bool(pins_problems({"items": [{"name": "delta", "version": "0.20.1"}, {"name": "gh-dash", "version": "4.0.0"}]}, {"delta": "delta 0.19.0", "gh-dash": "gh-dash 4.0.0"})), "a pin mismatch is found")
    expect(pins_problems({"items": [{"name": "delta", "version": "0.20.1"}]}, {"delta": "delta 0.20.1"}) != [], "a missing gh-dash pin is found")
    expect(pins_problems(json.loads((SPEC / "fixtures/delivery/pins.draft.json").read_text()), {"delta": "delta 0.20.1", "gh-dash": "gh-dash 4.0.0"}) != [], "unpinned (draft) pins are a problem")
    expect(not [p for p in pins_problems({"items": [{"name": "delta", "version": "0.20.1"}, {"name": "gh-dash", "version": "4.0.0"}]}, {"delta": "delta 0.20.1", "gh-dash": "gh-dash 4.0.0"})], "equal versions have no problem")
    a_args = argparse.Namespace(confirm_disposable=False, allow_root=False, output="rel")
    expect(len(v11.refusals(a_args, system="Linux", machine="x86_64", euid=1000)) >= 2, "the refusals: no confirmation and a relative output")
    expect(any("linux/amd64" in r for r in v11.refusals(argparse.Namespace(confirm_disposable=True, allow_root=True, output="/new-out"), system="Darwin", machine="arm64", euid=1)), "a macOS host is refused")
    expect(v11.forbidden_argv(["docker", "system", "prune"]), "the call filter refuses prune")
    j = re.findall(r"^### (J-RV-\d\d): .*?\*\*Kind:\*\* (\w+)", (SPEC / "journeys.md").read_text(), re.M | re.S)
    expect(sorted(i for i, k in j if k == "host") == sorted(ALL_JOURNEYS), "the host journeys of journeys.md are exactly J-RV-18 to J-RV-20")
    for p in problems:
        print(f"selftest FAILED: {p}", file=sys.stderr)
    print("selftest ok" if not problems else f"selftest: {len(problems)} problem(s)")
    return 1 if problems else 0


def main(argv=None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--confirm-disposable", action="store_true")
    ap.add_argument("--allow-root", action="store_true")
    ap.add_argument("--selftest", action="store_true")
    ap.add_argument("--aibox")
    ap.add_argument("--output")
    ap.add_argument("--journey", action="append", default=[])
    ap.add_argument("--registry-image", default=v11.REGISTRY_IMAGE)
    args = ap.parse_args(argv)
    if args.selftest:
        return selftest()
    problems = v11.refusals(args)
    if not args.aibox:
        problems.append("--aibox is required")
    unknown = [j for j in args.journey if j not in ALL_JOURNEYS]
    if unknown:
        problems.append(f"unknown journeys {unknown}")
    if problems:
        for p in problems:
            print(f"verify-v1-18-host: {p}", file=sys.stderr)
        return 2
    selected = args.journey or ALL_JOURNEYS
    import signal
    signal.signal(signal.SIGINT, signal.default_int_handler)
    signal.signal(signal.SIGTERM, lambda *_: (_ for _ in ()).throw(KeyboardInterrupt()))
    aibox = Path(args.aibox).resolve()
    if not os.access(aibox, os.X_OK):
        print("verify-v1-18-host: --aibox is not an executable file", file=sys.stderr)
        return 2
    if v11.scanner_self_test():
        print("verify-v1-18-host: the canary scanner self-test failed", file=sys.stderr)
        return 2
    work = Path(tempfile.mkdtemp(prefix="aibox-v1-18-host-")).resolve()
    rec = v11.Recorder(work, uuid.uuid4().hex[:12], os.environ.get("DOCKER_HOST"))
    code, ev = run_all(rec, args, selected, Path(args.output), aibox)
    if ev.cleanup["leftover"]:
        print(f"verify-v1-18-host: {ev.cleanup['leftover']} resource(s) left; ledger kept at {work / 'ledger.json'}", file=sys.stderr)
        return max(code, 1)
    shutil.rmtree(work, ignore_errors=True)
    return code


if __name__ == "__main__":
    sys.exit(main())
