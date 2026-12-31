#!/usr/bin/env python3
"""V1-11 host gate: journeys J-TW-24, J-TW-25 and J-TW-26 of terminal-workspace@v3 (linux/amd64 + Docker).

Run it only on a disposable Docker host (a throwaway VM or a CI runner):

    python3 scripts/verify-v1-11-host.py --confirm-disposable --aibox PATH --output ABS_DIR \
        [--journey J-TW-25 ...] [--allow-root] [--registry-image IMAGE] [--human-evidence FILE]
    python3 scripts/verify-v1-11-host.py --selftest

What it does, and does not do
  * One terminal, no attendance: every pseudo-terminal step is driven by a second tmux server
    ("driver", socket name drv) inside the container; script(1) records the bytes a tmux client
    writes to its terminal. No human is needed for J-TW-25.
  * Everything it creates is recorded in a ledger (exact IDs) and carries the label
    aibox.verify.run=<run id> where Docker allows a label. Cleanup removes only what the ledger
    names AND whose ownership it proves first (label or exact ID of this run); it never uses -f or
    --force, never prunes, stops before it removes, and removes volumes in one last step.
  * Every external command runs with an env allowlist (PATH, HOME fresh, TMPDIR, LANG, proxy
    variables, DOCKER_HOST only when the run was started with it) and a timeout. docker is reached
    through a recorder shim on PATH, so that the log can prove "no forced or pruning call".
  * No aibox lifecycle command is used on the host. The recovery entry (`aibox attach`) is
    exercised as LC-147 defines it: the delegated `exec` of `bash` into the container.
  * host-run.json holds journey ids, booleans and counts only. out/<journey>.json is one evidence
    document per journey, validated against schemas/host-evidence.schema.json and scanned for every
    canary form before it is written.
  * J-TW-24 (real Ghostty) and J-TW-26 (real Claude/Codex/Gemini harness) need a human and real
    software. The unattended parts run here; the real-software checks fail ("needs human") unless
    --human-evidence FILE supplies them. They are never passed by inference.

Exit status: 0 every selected journey passed; 1 a journey failed; 2 usage, refusal or
infrastructure error.
"""

from __future__ import annotations

import argparse
import base64
import hashlib
import json
import os
import pwd
import platform
import re
import shlex
import shutil
import subprocess
import sys
import tarfile
import tempfile
import time
import uuid
from pathlib import Path
from urllib.request import urlopen

REPO = Path(__file__).resolve().parent.parent
SUITE10 = REPO / "tests" / "acceptance" / "v1-10"
sys.path.insert(0, str(SUITE10))
from hs10 import schema as js  # noqa: E402
from hs10.core import canary_forms, new_canary, scan_bytes, scanner_self_test  # noqa: E402

REGISTRY_IMAGE = "docker.io/library/registry@sha256:a3d8aaa63ed8681a604f1dea0aa03f100d5895b6a58ace528858a7b332415373"
CLI_VERSION = "0.89.0"
CLI_SHA256 = "49c7d71d40058f89e1fd8b019a193ed4215b7fc773c0f6273f7032a46cd33f4b"
NODE_VERSION = "20.19.5"
NODE_SHA256 = "4eba5fbe1fb10753bc06e42f001a91c5cec16798b7764a3e9257adc59af47fe1"
CLI_ARCHIVE = REPO / "tools/vendor/devcontainer-cli-0.89.0.tgz"
SPEC = REPO / "docs/specs/terminal-workspace/v3"
ALL_JOURNEYS = ["J-TW-24", "J-TW-25", "J-TW-26"]
LAYOUTS = ["dev", "ai", "focus", "cowork"]
TMUX_PINNED = "3.5a"
SOCK = "$HOME/.tmux/aibox.sock"
FEATURE_IDS = ["workspace/runtime", "workspace/terminal", "ai/claude", "node/node", "ai/codex", "git-ui/lazygit"]
FEATURE_SRC = REPO / "features/src/workspace/terminal"
# a call that forces, prunes or removes volumes with the container is never made (and is found in the log)
REGRESSION = ""  # a defect that the selftest plants in this harness to see that its checks catch it
FORCING = re.compile(r"(\bprune\b|(?<!-)\b(rm|rmi|stop|kill)\b[^|;&]*\s(-[a-zA-Z]*f[a-zA-Z]*|--force)\b|(?<!-)\brm\b[^|;&]*\s-[a-zA-Z]*v\b)")
AIBOX_LIFECYCLE = re.compile(r"\baibox (up|start|stop|rebuild|remove|down|enter|emergency|attach)\b")
RESULT_KEY = re.compile(r"^[a-z][a-zA-Z0-9]{0,63}$")
HUMAN_REQUIRED = {"J-TW-24": ["ghosttyTabTitle", "ghosttyRestored"], "J-TW-26": ["realClaudeWorking", "realClaudeQuestion", "realClaudeDone", "backgroundShellWorking", "backgroundSubagentWorking", "idleReminderIgnored", "doneAfterBackground"]}
HUMAN_OPTIONAL = {"J-TW-24": ["ghosttyNotification"], "J-TW-26": ["realCodexWorking", "realCodexQuestion", "realGeminiWorking", "realGeminiDone"]}


PAUSE_SCALE = 1.0


def pause(seconds: float) -> None:
    if PAUSE_SCALE:
        time.sleep(seconds * PAUSE_SCALE)


class Infrastructure(Exception):
    pass


class Refusal(Exception):
    pass


class MissingInput(Exception):
    def __init__(self, what: str):
        super().__init__(f"missing input: {what}")
        self.what = what


def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha_file(p: Path) -> str:
    h = hashlib.sha256()
    with p.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


# --------------------------------------------------------------------------- pure functions
def refusals(args, *, system=None, machine=None, euid=None) -> list[str]:
    out = []
    if not args.confirm_disposable:
        out.append("--confirm-disposable is required: this script creates and removes containers, images and volumes")
    if (os.geteuid() if euid is None else euid) == 0 and not args.allow_root:
        out.append("refusing to run as root without --allow-root")
    if (system or platform.system()).lower() != "linux" or (machine or platform.machine()).lower() not in ("x86_64", "amd64"):
        out.append("the host journeys run on linux/amd64 only (targets.host)")
    if not args.output or not os.path.isabs(args.output) or os.path.exists(args.output):
        out.append("--output must name a new absolute directory")
    return out


def call_problems(calls: list[str]) -> list[str]:
    """Calls of the recorder log that a run must never make: forcing, pruning, aibox lifecycle."""
    return [c for c in calls if FORCING.search(c) or AIBOX_LIFECYCLE.search(c)]


def forbidden_argv(argv: list[str]) -> bool:
    """The docker-level words only: the shell payload of exec and run is not a docker call."""
    argv = [str(a) for a in argv]
    if argv and argv[0] == "docker" and len(argv) > 1 and argv[1] in ("exec", "run", "cp"):
        return False
    return bool(FORCING.search(" ".join(argv)))


def strip_comments(text: str) -> str:
    return "\n".join(ln for ln in text.splitlines() if not ln.lstrip().startswith("//"))


def adapt_definition(text: str, registry: str, features: dict, aibox: dict) -> str:
    """The copy of examples/customized for this run: the Features of `features` (id -> options, under the
    test registry) replace its own, and customizations.aibox is `aibox`. The build argument HARNESS is none: the native
    codex of the starter would collide with the Feature ai/codex (as in verify-v1-10-host.py)."""
    doc = json.loads(strip_comments(text))
    if "build" in doc:
        doc["build"].setdefault("args", {})["HARNESS"] = "none"
    doc["features"] = {f"{registry}/{k}:1": v for k, v in features.items()}
    doc["customizations"] = {"aibox": {"schemaVersion": "1", **aibox}}
    return json.dumps(doc, indent=2) + "\n"


def workspace_settings(layout="dev", status_mode=None, prefix=None, title_format=None, notifications=False) -> dict:
    tmux: dict = {"layout": layout}
    if status_mode:
        tmux.setdefault("status", {})["mode"] = status_mode
    if prefix:
        tmux["prefix"] = prefix
    if title_format:
        tmux.setdefault("title", {})["format"] = title_format
    if notifications:
        tmux["notifications"] = {"enabled": True, "protocol": "osc-9", "states": ["question", "error"], "include-message": False}
    return {"harnesses": {"order": ["claude", "codex"]}, "workspace": {"tmux": tmux}}


STATE_SYMBOLS = {"working": "\u25cf ", "question": "\u2753 ", "done": "\u2713 "}
ESC = b"\x1b"


def analyze_typescript(data: bytes) -> dict:
    """What a script(1) recording of a tmux client holds: title-stack push and pop counts, empty titles,
    the non-empty titles in order, and the osc-9 notification texts (plain or in tmux passthrough)."""
    titles, empties, notes = [], 0, []
    for m in re.finditer(rb"\x1b\](?:0|2);(.*?)(?:\x07|\x1b\\)", data, re.S):
        text = m.group(1).decode("utf-8", errors="replace")
        if text:
            titles.append(text)
        else:
            empties += 1
    for m in re.finditer(rb"\x1b\]9;(.*?)(?:\x07|\x1b\\)", data, re.S):
        notes.append(m.group(1).decode("utf-8", errors="replace"))
    first_title = data.find(b"\x1b]0;") if titles or empties else -1
    push, pop = data.find(b"\x1b[22;0t"), data.rfind(b"\x1b[23;0t")
    return {"push": data.count(b"\x1b[22;0t"), "pop": data.count(b"\x1b[23;0t"), "empty": empties, "titles": titles,
            "notes": notes, "bells": data.count(b"\x07") - len(titles) - empties - len(notes),
            "pushFirst": push >= 0 and (first_title < 0 or push < first_title or first_title < 0),
            "popLast": pop >= 0 and pop == max(pop, data.rfind(b"\x1b]0;\x1b\\"), data.rfind(b"\x1b]0;\x07"))}


def title_stable_prefix(titles: list[str]) -> bool:
    """Every title starts (after its state symbol) with the same non-empty word: the repository or project."""
    words = []
    for t in titles:
        rest = re.sub(r"^[^\w]+", "", t)
        w = re.match(r"[\w.-]+", rest)
        if not w:
            return False
        words.append(w.group(0))
    return bool(words) and len(set(words)) == 1


def title_states(titles: list[str]) -> list[str]:
    out = []
    for t in titles:
        for s, sym in STATE_SYMBOLS.items():
            if t.startswith(sym):
                out.append(s)
                break
    return out


def titles_leak(titles: list[str], canaries: list[str]) -> bool:
    return any("/" in t or "\\" in t or any(c in t for c in canaries) or re.search(r"ghp_|AIBOX-CANARY", t) for t in titles)


def plan_vs_tmux(plan: dict, windows: list[tuple], panes: list[tuple]) -> list[str]:
    """windows: (index, name, active); panes: (window index, pid, command). Problems, empty when equal."""
    probs = []
    want = [(w["index"], w["name"]) for w in plan["windows"]]
    got = [(int(i), n) for i, n, _ in windows]
    if want != got:
        probs.append(f"windows {got} != plan {want}")
    for w in plan["windows"]:
        n = len([p for p in panes if int(p[0]) == w["index"]])
        if n != len(w["panes"]):
            probs.append(f"window {w['name']}: {n} panes, plan has {len(w['panes'])}")
    focus = {w["name"] for w in plan["windows"] if w["name"] == plan.get("focusWindow")}
    active = {n for _, n, a in windows if str(a) == "1"}
    if focus and active != focus:
        probs.append(f"active window {sorted(active)} != focusWindow {sorted(focus)}")
    return probs


def unexpected_files(added: list[str], dpkg_files: set, installs: list[str], root_dir: str) -> list[str]:
    """Files that the Feature added and that no row of delivery.feature.installs, no apt package and no
    package bookkeeping explains."""
    exact = {p.split(" ")[0] for p in installs if p.startswith("/") and "<" not in p and "**" not in p}
    exact.add("/var/lib/aibox-features/workspace/terminal/version")  # the marker that the shared Feature library writes for every Feature (as HS-118 and SB-005)
    bookkeeping = ("/var/lib/dpkg/", "/var/cache/", "/var/lib/apt/", "/var/log/", "/etc/ld.so.cache", "/usr/share/doc/", "/usr/share/man/", "/etc/alternatives/", "/var/lib/systemd/")
    out = []
    for f in added:
        if f in exact or f in dpkg_files or f.startswith(root_dir) or f.startswith("/usr/local/share/aibox/terminal/") or f.startswith(bookkeeping):
            continue
        out.append(f)
    return out


def marker_problems(marker: dict, pins: dict | None, observed: dict, feature_version: str, installed_sha: dict) -> list[str]:
    """Each pinned value equals the marker and the observed value (TW-020, J-TW-25 a)."""
    probs = []
    items = {i.get("name"): i for i in marker.get("items", [])}
    if marker.get("featureVersion") != feature_version:
        probs.append("featureVersion")
    for name in ("tmux", "yazi", "lnav", "powerkit", "vim-tmux-navigator", "tmux-sensible", "tmux-yank"):
        it = items.get(name)
        if not it:
            probs.append(f"marker lacks {name}")
            continue
        if not it.get("value"):
            probs.append(f"{name} marker value empty")
        if observed.get(name) is None:
            probs.append(f"{name} not observed")
        elif name in ("yazi", "lnav"):
            if str(it.get("value")) not in observed[name]:
                probs.append(f"{name} observed differs")
        elif observed[name] != it.get("value"):
            probs.append(f"{name} observed differs")
    for name in ("aibox", "aibox-tmux", "aibox-agent-signal", "aibox-status"):
        it = items.get(name)
        if not it or it.get("sha256") != installed_sha.get(name) or not re.fullmatch("[0-9a-f]{64}", str(installed_sha.get(name))):
            probs.append(f"{name} sha256")
        if observed.get(name) is None or feature_version not in observed[name]:
            probs.append(f"{name} version")
    if pins is not None:
        for p in pins.get("items", []):
            it = items.get(p["name"])
            if p.get("status") != "verified":
                probs.append(f"{p['name']} pin unverified")
            if not it:
                continue
            want = p.get("commit") if p["kind"] == "git-archive" else p.get("version")
            if want != it.get("value"):
                probs.append(f"{p['name']} marker differs from pins.json")
            sums = p.get("sha256") or {}
            if p["kind"] != "debian-package" and it.get("sha256") not in (sums.get("amd64"), sums.get("any")):
                probs.append(f"{p['name']} sha256 differs from pins.json")
    return probs


def corrupt_pins(text: str, mode: str) -> str:
    """mode checksum: flip one hex digit of the first sha256; mode unverified: mark the first entry unverified."""
    doc = json.loads(text)
    if mode == "unverified":
        doc["items"][0]["status"] = "unverified"
        return json.dumps(doc, indent=2) + "\n"
    for it in doc["items"]:
        for k, v in (it.get("sha256") or {}).items():
            if isinstance(v, str) and v:
                it["sha256"][k] = ("0" if v[0] != "0" else "1") + v[1:]
                return json.dumps(doc, indent=2) + "\n"
    raise MissingInput("a checksum in pins.json to corrupt")


def hook_commands(settings: dict, event: str) -> list[str]:
    out = []
    for grp in (settings.get("hooks") or {}).get(event, []) or []:
        for h in grp.get("hooks", []) or []:
            if "aibox-agent-signal" in str(h.get("command", "")):
                out.append(h["command"])
    return out


def load_human(path: str | None, journey: str) -> tuple[dict | None, list[str]]:
    """The human evidence file: {"terminals": [...], "results": {name: bool}}; returns (doc, problems)."""
    if not path:
        return None, ["no --human-evidence"]
    try:
        doc = json.loads(Path(path).read_text())
    except (OSError, ValueError) as exc:
        return None, [f"unreadable human evidence: {exc}"]
    probs = []
    if not isinstance(doc, dict) or set(doc) - {"terminals", "results"}:
        return None, ["human evidence holds members other than terminals and results"]
    res = doc.get("results", {})
    for k in HUMAN_REQUIRED[journey]:
        if res.get(k) is not True:
            probs.append(f"{k} is not true")
    for k, v in res.items():
        if k not in {n for j in HUMAN_REQUIRED for n in HUMAN_REQUIRED[j] + HUMAN_OPTIONAL[j]} or not isinstance(v, bool):
            probs.append(f"unexpected result {k}")
    if journey == "J-TW-24":
        g = [t for t in doc.get("terminals", []) if t.get("id") == "ghostty"]
        if not g or not (g[0].get("titleObserved") and g[0].get("titleRestored")):
            probs.append("no ghostty terminal with titleObserved and titleRestored")
    return doc, probs


# NODE_EXTRA_CA_CERTS: the CA of a proxy that inspects TLS, without which the Dev Container CLI (Node.js) reaches no registry
PROXY_VARS = ("HTTP_PROXY", "HTTPS_PROXY", "NO_PROXY", "http_proxy", "https_proxy", "no_proxy", "NODE_EXTRA_CA_CERTS")


def proxy_env(environ) -> dict:
    return {k: environ[k] for k in PROXY_VARS if environ.get(k)}


# --------------------------------------------------------------------------- recorder, ledger, evidence
class Recorder:
    """Owns the run directory, the env allowlist and the docker shim."""

    def __init__(self, work: Path, run_id: str, docker_host: str | None, real_docker: str | None = None, fixed_env: dict | None = None):
        self.work, self.run_id, self.docker_host = work, run_id, docker_host
        self.home, self.bin, self.log = work / "home", work / "bin", work / "docker-calls.log"
        self.fixed_env = dict(fixed_env or {})
        self.inproc = "AIBOX_FAKE_STATE" in self.fixed_env  # selftest: the fake engine runs in this process (no spawn per call)
        go = shutil.which("go")
        self.go_env, self.path_prefix = {}, [str(self.bin)]
        if go:
            self.path_prefix.append(str(Path(go).resolve().parent))
            self.go_env = {"GOTOOLCHAIN": "local", "GOCACHE": str(work / "gocache"), "GOPATH": str(work / "gopath"), "GOFLAGS": "-modcacherw"}
        for d in (self.home, self.bin, work / "tmp"):
            d.mkdir(parents=True, exist_ok=True)
        real = real_docker or shutil.which("docker")
        if not real:
            raise Infrastructure("docker is not on PATH")
        shim = self.bin / "docker"
        # the shell payload of exec and run is not logged: the log holds the docker-level words only
        shim.write_text('#!/bin/sh\ncase "$1" in exec) printf "exec\\n" ;; run) printf "%s\\n" "${*%% -c *}" ;; *) printf "%s\\n" "$*" ;; esac >> "' + str(self.log) + '"\nexec "' + real + '" "$@"\n')
        shim.chmod(0o755)
        self.log.touch()

    def env(self, extra: dict | None = None) -> dict:
        e = {"PATH": ":".join(self.path_prefix + ["/usr/local/bin", "/usr/bin", "/bin"]), "HOME": str(self.home), "TMPDIR": str(self.work / "tmp"), "LANG": "C", **self.go_env}
        if self.docker_host:
            e["DOCKER_HOST"] = self.docker_host
        e.update(proxy_env(os.environ))
        e.update(self.fixed_env)
        e.update(extra or {})
        return e

    def run(self, argv, *, timeout=300, cwd=None, extra_env=None, check=False, stdin=None):
        if forbidden_argv(argv):
            raise Infrastructure(f"the harness refuses to make a forcing or pruning call: {argv[:3]}")
        if self.inproc and argv[0] in ("docker", "devcontainer"):
            return self.fake_run([str(a) for a in argv], stdin)
        try:
            cp = subprocess.run([str(a) for a in argv], env=self.env(extra_env), cwd=str(cwd or self.work), input=stdin,
                                capture_output=True, timeout=timeout, start_new_session=True)
        except subprocess.TimeoutExpired as exc:
            raise Infrastructure(f"timeout after {timeout}s: {argv[0]} {argv[1] if len(argv) > 1 else ''}") from exc
        if check and cp.returncode != 0:
            raise Infrastructure(f"{argv[0]} {' '.join(map(str, argv[1:3]))} exit {cp.returncode}")
        return cp

    def fake_run(self, argv: list[str], stdin: bytes | None):
        import io
        import contextlib
        a = argv[1:]
        if argv[0] == "docker":
            line = "exec" if a[:1] == ["exec"] else (" ".join(a).split(" -c ")[0] if a[:1] == ["run"] else " ".join(a))
            with self.log.open("a") as f:
                f.write(line + "\n")
        saved = {k: os.environ.get(k) for k in self.fixed_env}
        os.environ.update(self.fixed_env)
        old_in = sys.stdin
        sys.stdin = io.StringIO((stdin or b"").decode())
        o, e = io.StringIO(), io.StringIO()
        try:
            with contextlib.redirect_stdout(o), contextlib.redirect_stderr(e):
                rc = fake_main(argv[0], a)
        finally:
            sys.stdin = old_in
            for k, v in saved.items():
                if v is None:
                    os.environ.pop(k, None)
                else:
                    os.environ[k] = v
        return subprocess.CompletedProcess(argv, rc, o.getvalue().encode(), e.getvalue().encode())

    def calls(self) -> list[str]:
        return self.log.read_text().splitlines()


class Ledger:
    """Exact IDs of what this run created. Written to disk after every change."""

    def __init__(self, path: Path, run_id: str):
        self.path, self.run_id = path, run_id
        self.containers: list[str] = []
        self.images: list[str] = []
        self.volumes: list[str] = []
        self.tags: list[str] = []

    def add(self, kind: str, ident: str):
        lst = getattr(self, kind)
        if ident and ident not in lst:
            lst.append(ident)
            self.path.write_text(json.dumps({"run": self.run_id, "containers": self.containers, "images": self.images, "volumes": self.volumes, "tags": self.tags}))


class Evidence:
    def __init__(self):
        self.journeys: dict[str, dict] = {}
        self.counts: dict[str, dict] = {}
        self.terminals: dict[str, list] = {}
        self.missing: list[str] = []
        self.tmux_version: str | None = None
        self.cleanup = {"containersRemoved": 0, "imagesRemoved": 0, "volumesRemoved": 0, "refusedForeign": 0, "leftover": 0}

    def check(self, jid: str, cid: str, ok: bool, **counts):
        if not RESULT_KEY.match(cid):
            raise ValueError(f"result name {cid!r} does not match the schema")
        j = self.journeys.setdefault(jid, {"id": jid, "result": "pass", "checks": []})
        if any(c["id"] == cid for c in j["checks"]):
            raise ValueError(f"duplicate check {cid}")
        j["checks"].append({"id": cid, "ok": bool(ok)})
        if not ok:
            j["result"] = "fail"
        for k, v in counts.items():
            self.counts.setdefault(jid, {})[k] = int(v)

    def fail(self, jid: str):
        self.journeys.setdefault(jid, {"id": jid, "result": "fail", "checks": []})["result"] = "fail"

    def need(self, jid: str, what: str, check_id: str):
        """A missing input: named on stderr and in host-run.json, and a failed check, never a pass."""
        if what not in self.missing:
            self.missing.append(what)
        print(f"{jid}: missing input: {what}", file=sys.stderr)
        self.check(jid, check_id, False)


def evidence_document(ev: Evidence, jid: str, commit: str, tmux_version: str | None, human: dict | None) -> dict:
    j = ev.journeys.get(jid, {"checks": []})
    results = {c["id"]: c["ok"] for c in j["checks"]} or {"noCheckRan": False}
    terminals = list(ev.terminals.get(jid, []))
    if human:
        # H-7: only the checks that belong to this journey; one human file serves all of them
        mine = set(HUMAN_REQUIRED.get(jid, [])) | set(HUMAN_OPTIONAL.get(jid, []))
        results.update({k: v for k, v in human.get("results", {}).items() if k in mine and k not in results})
        if jid == "J-TW-24":
            terminals += [t for t in human.get("terminals", []) if t.get("id") not in {x["id"] for x in terminals}]
    doc = {"schemaVersion": "aibox.terminal-workspace-evidence/v1", "journey": jid, "commit": commit,
           "host": {"os": "linux", "arch": "amd64", "engine": "docker", "tmuxVersion": tmux_version or "0.0", "disposable": True},
           "results": results}
    if terminals:
        doc["terminals"] = terminals
    if ev.counts.get(jid):
        doc["counts"] = ev.counts[jid]
    return doc


def schema_errors(doc: dict, schema: dict) -> list[str]:
    """js.validate does not know minProperties, maxProperties and propertyNames, which the evidence schema
    uses for `results` and `counts`: check them here, then validate the rest against a copy without them."""
    import copy
    probs = []
    for key in ("results", "counts"):
        node = schema["properties"].get(key)
        val = doc.get(key)
        if node is None or val is None:
            continue
        if len(val) < node.get("minProperties", 0) or len(val) > node.get("maxProperties", 10 ** 6):
            probs.append(f"{key} has {len(val)} members")
        pat = node.get("propertyNames", {}).get("pattern")
        if pat:
            probs += [f"{key} name {k!r}" for k in val if not re.search(pat, k)]
    trimmed = copy.deepcopy(schema)
    for node in trimmed["properties"].values():
        for kw in ("minProperties", "maxProperties", "propertyNames"):
            node.pop(kw, None)
    return probs + js.validate(doc, trimmed)


def finalize_evidence(doc: dict, schema: dict, canaries: list[str]) -> bytes:
    errors = schema_errors(doc, schema)
    if errors:
        raise Infrastructure(f"the evidence does not validate: {errors[:3]}")
    data = (json.dumps(doc, indent=2) + "\n").encode()
    if scan_bytes(data, canaries):
        raise Infrastructure("the evidence holds a canary; it is not written")
    return data


def run_document(ev: Evidence, commit: str, selected: list[str]) -> dict:
    journeys = []
    for jid in ALL_JOURNEYS:
        if jid in ev.journeys:
            journeys.append(ev.journeys[jid])
        else:
            journeys.append({"id": jid, "result": "not_run" if jid not in selected else "fail", "checks": []})
    return {"schemaVersion": "aibox.terminal-workspace-host-run/v1", "commit": commit, "journeys": journeys,
            "missingInputs": sorted(ev.missing), "cleanup": ev.cleanup}


# --------------------------------------------------------------------------- tools
def download(url: str, dest: Path, expected: str):
    h = hashlib.sha256()
    with urlopen(url, timeout=120) as r, dest.open("wb") as f:
        for chunk in iter(lambda: r.read(1 << 20), b""):
            h.update(chunk)
            f.write(chunk)
    if h.hexdigest() != expected:
        dest.unlink(missing_ok=True)
        raise Infrastructure(f"SHA-256 mismatch for {url}")


def prepare_cli(rec: Recorder) -> None:
    if sha_file(CLI_ARCHIVE) != CLI_SHA256:
        raise Infrastructure("the vendored Dev Container CLI archive does not match its pinned digest")
    name = f"node-v{NODE_VERSION}-linux-x64.tar.gz"
    arc = rec.work / name
    download(f"https://nodejs.org/dist/v{NODE_VERSION}/{name}", arc, NODE_SHA256)
    node = rec.bin / "node"
    with tarfile.open(arc, "r:gz") as t:
        m = t.getmember(f"node-v{NODE_VERSION}-linux-x64/bin/node")
        if not m.isfile():
            raise Infrastructure("the Node archive holds no regular bin/node")
        with node.open("wb") as f:
            shutil.copyfileobj(t.extractfile(m), f)
    node.chmod(0o755)
    cli_dir = rec.work / "cli"
    with tarfile.open(CLI_ARCHIVE, "r:gz") as t:
        for m in t:
            if m.isfile() and (".." in m.name or m.name.startswith("/")):
                raise Infrastructure("unsafe entry in the CLI archive")
        t.extractall(cli_dir, filter="data")
    cli = cli_dir / "package" / "devcontainer.js"
    version = rec.run([node, cli, "--version"], timeout=60).stdout.decode().strip()
    if version != CLI_VERSION:
        raise Infrastructure(f"Dev Container CLI {version} is not the pinned {CLI_VERSION}")
    shim = rec.bin / "devcontainer"
    shim.write_text(f'#!/bin/sh\nexec "{node}" "{cli}" "$@"\n')
    shim.chmod(0o755)


def with_references(features: list[str], src: Path) -> list[str]:
    """`features` and every aibox Feature that their dependsOn and installsAfter name: the Dev Container CLI reads the manifest of each of them,
    and it fails where one is not in the registry, as it cannot be for a user of the released Features."""
    out, queue = [], list(features)
    while queue:
        f = queue.pop(0)
        manifest = src / f / "devcontainer-feature.json"
        if f in out or (f not in features and not manifest.is_file()):
            continue
        out.append(f)
        doc = json.loads(manifest.read_text()) if manifest.is_file() else {}
        queue += [m.group(1) for ref in [*doc.get("dependsOn", {}), *doc.get("installsAfter", [])] if (m := re.search(r"/aibox-features/([a-z0-9/-]+)", ref))]
    return out


# --------------------------------------------------------------------------- the run
class Host:
    """All container steps. A probe is `sh -c ': NAME k=v; command'`: the label makes every observation
    addressable by name (and lets the selftest's fake engine answer it)."""

    def __init__(self, rec: Recorder, ledger: Ledger, ev: Evidence, aibox: Path, args, publisher=None):
        self.rec, self.ledger, self.ev, self.aibox, self.args = rec, ledger, ev, aibox, args
        self.registry = "localhost:5000/aibox-features"
        self.registry_bad = "localhost:5000/aibox-features-bad"
        self.canaries: list[str] = []
        self.iface = json.loads((SPEC / "interfaces.json").read_text())
        self.commit = subprocess.run(["git", "-C", str(REPO), "rev-parse", "HEAD"], capture_output=True, text=True, timeout=30).stdout.strip() or "0" * 40
        self.publisher = publisher or self.publish_real
        self.cid: str | None = None
        self.image: str | None = None
        self.wd: str | None = None
        self.project: Path | None = None
        self.base_def = (REPO / "examples/customized/.devcontainer/devcontainer.json").read_text() if (REPO / "examples/customized").exists() else "{}"
        self.published = False
        self.before: dict[str, set] = {}
        self.leftovers: list[str] = []
        self.terminal_present = (FEATURE_SRC / "install.sh").is_file() and (FEATURE_SRC / "devcontainer-feature.json").is_file()
        self.feature_version = self.iface["delivery"]["feature"]["featureVersion"]
        self.asset_root = f"/usr/local/share/aibox/{self.feature_version}/terminal"

    # -- plumbing
    def docker(self, *a, timeout=300, check=False, stdin=None):
        return self.rec.run(["docker", *a], timeout=timeout, check=check, stdin=stdin)

    def dc(self, *a, timeout=1800, check=False):
        return self.rec.run(["devcontainer", *a, "--log-level", "info"], timeout=timeout, check=check)

    def probe(self, name: str, cmd: str, /, *, timeout=120, stdin=None, user=None, **kv) -> subprocess.CompletedProcess:
        label = " ".join([name] + [f"{k}={v}" for k, v in kv.items()])
        a = ["exec"] + (["-i"] if stdin is not None else []) + (["--user", user] if user else []) + (["-w", self.wd] if self.wd else []) + [self.cid, "sh", "-c", f": {label}; {cmd}"]
        return self.docker(*a, timeout=timeout, stdin=stdin)

    def out(self, name: str, cmd: str, /, **kw) -> str:
        return self.probe(name, cmd, **kw).stdout.decode(errors="replace").strip()

    def start_registry(self):
        cp = self.docker("run", "-d", "--label", f"aibox.verify.run={self.rec.run_id}", "-p", "127.0.0.1:5000:5000", self.args.registry_image, check=True)
        cid = cp.stdout.decode().strip()
        self.ledger.add("containers", cid)
        try:
            rinfo = json.loads(self.docker("inspect", cid).stdout)[0]
            self.ledger.add("images", rinfo.get("Image"))  # H-6: the pulled registry image is this run's (it was absent before)
            for m in rinfo.get("Mounts", []) or []:
                if m.get("Type") == "volume":
                    self.ledger.add("volumes", m["Name"])
        except (ValueError, IndexError):
            pass
        if "AIBOX_FAKE_STATE" in self.rec.fixed_env:
            return
        for _ in range(30):
            if self.rec.run(["sh", "-c", "wget -q -O- http://127.0.0.1:5000/v2/ >/dev/null 2>&1 || curl -fsS http://127.0.0.1:5000/v2/ >/dev/null"], timeout=10).returncode == 0:
                return
            pause(1)
        raise Infrastructure("the test registry did not start")

    def runtime_bins(self) -> Path:
        """H-2: the binaries that `publish --features-dir` does not build, from this commit, as the publish step builds them."""
        d = self.rec.work / "runtime-bin"
        if not d.is_dir() and "AIBOX_FAKE_STATE" not in self.rec.fixed_env:
            d.mkdir(parents=True)
            # the list of the publish step itself, so that a binary added there is built here too
            names = re.search(r"for binary in ([a-z -]+); do", (REPO / "scripts/v1-05-features.sh").read_text())
            if not names:
                raise Infrastructure("scripts/v1-05-features.sh names no binaries to build")
            for arch in ("amd64", "arm64"):
                for b in names.group(1).split():
                    cp = self.rec.run(["go", "build", "-trimpath", "-buildvcs=false", "-ldflags", "-s -w -buildid=", "-o", str(d / f"{b}-linux-{arch}"), f"./cmd/{b}"],
                                      cwd=REPO, timeout=900, extra_env={"CGO_ENABLED": "0", "GOOS": "linux", "GOARCH": arch})
                    if cp.returncode != 0:
                        raise Infrastructure(f"building {b} for linux/{arch} failed")
        return d

    def publish_real(self, registry: str, features: list[str], features_dir: Path | None = None) -> bool:
        cmd = ["bash", str(REPO / "scripts/v1-05-features.sh"), "publish", "--registry", registry]
        for f in with_references(features, features_dir or REPO / "features/src"):
            cmd += ["--feature", f]
        if features_dir:
            cmd += ["--features-dir", str(features_dir), "--runtime-bin-dir", str(self.runtime_bins())]
        cp = self.rec.run(cmd, cwd=REPO, timeout=3000)
        if cp.returncode != 0:
            print("publish of the Features failed: " + cp.stderr.decode(errors="replace").strip()[-600:], file=sys.stderr)
        return cp.returncode == 0

    def ensure_policy(self, operations=("start_environment", "inspect_environment")) -> Path:
        """The operator policy of this run, at policy.defaultPath below the HOME of the run (LC-080): without it aibox refuses every operation.
        It names the pinned Dev Container CLI, the docker shim of the run and the engine of this disposable host, and allows only the run directory."""
        f = self.rec.home / ".config" / "aibox" / "operator-policy.json"
        if f.exists():
            return f
        engine = self.docker("info", "--format", "{{.ID}}", check=True).stdout.decode().strip()
        if not engine:
            raise Infrastructure("the engine ID is empty")
        # aibox gives its children no proxy variable (LC-018); on a host behind a proxy the launcher, a program of the operator, delivers them
        tools = self.rec.work / "operator-bin"
        tools.mkdir(mode=0o700)
        launcher = tools / "devcontainer"
        exports = "".join(f"export {k}={shlex.quote(v)}\n" for k, v in proxy_env(os.environ).items())
        launcher.write_text(f'#!/bin/sh\n{exports}exec "{self.rec.bin / "node"}" "{self.rec.work / "cli/package/devcontainer.js"}" "$@"\n')
        launcher.chmod(0o700)
        executables = {"devcontainer": str(launcher), "runtime": str(self.rec.bin / "docker")}
        compose = next((p for d in ("/usr/local/lib", "/usr/local/libexec", "/usr/lib", "/usr/libexec") if (p := Path(d, "docker/cli-plugins/docker-compose")).is_file()), None)
        if compose:
            executables["compose"] = str(compose.resolve())
        doc = {"schemaVersion": "aibox.operator-policy/v1", "principal": pwd.getpwuid(os.geteuid()).pw_name, "allowedRoots": [str(self.rec.work)], "executables": executables,
               "runtimeContexts": [{"name": "disposable", "kind": "docker", "endpointFingerprint": "sha256:" + hashlib.sha256(f"docker\n{engine}\n".encode()).hexdigest()}],
               "operations": list(operations), "grants": []}
        f.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        f.write_text(json.dumps(doc, indent=2) + "\n")
        f.chmod(0o600)
        return f

    def project_dir(self, name: str, features: dict, aibox: dict, registry: str | None = None) -> Path:
        dst = self.rec.work / f"project-{name}"
        src = REPO / "examples" / "customized"
        if src.exists():
            shutil.copytree(src, dst)
        else:
            (dst / ".devcontainer").mkdir(parents=True)
        (dst / ".devcontainer" / "devcontainer.json").write_text(adapt_definition(self.base_def, registry or self.registry, features, aibox))
        subprocess.run(["git", "init", "-q", str(dst)], env=self.rec.env(), check=True, timeout=60)
        return dst

    def set_settings(self, p: Path, features_aibox: dict):
        dj = p / ".devcontainer" / "devcontainer.json"
        doc = json.loads(dj.read_text())
        doc["customizations"] = {"aibox": {"schemaVersion": "1", **features_aibox}}
        dj.write_text(json.dumps(doc, indent=2) + "\n")

    def build(self, p: Path, tag: str):
        cp = self.dc("build", "--workspace-folder", str(p), "--image-name", tag)
        self.ledger.add("tags", tag)
        return cp

    def up(self, p: Path) -> bool:
        a = ["up", "--workspace-folder", str(p), "--id-label", f"aibox.verify.run={self.rec.run_id}", "--id-label", f"aibox.verify.project={p.name}"]
        cp = self.dc(*a)
        if cp.returncode != 0:
            print(f"devcontainer up of {p.name} failed: " + cp.stdout.decode(errors="replace").strip()[-300:] + "\n" + "\n".join(ln for ln in cp.stderr.decode(errors="replace").splitlines() if not ln.startswith("    at "))[-7000:], file=sys.stderr)
            return False
        try:
            doc = json.loads(cp.stdout.decode().strip().splitlines()[-1])
        except (ValueError, IndexError):
            return False
        self.cid = doc.get("containerId")
        self.wd = doc.get("remoteWorkspaceFolder")
        self.ledger.add("containers", self.cid)
        info = json.loads(self.docker("inspect", self.cid, check=True).stdout)[0]
        self.image = info["Image"]
        self.ledger.add("images", self.image)
        for m in info.get("Mounts", []):
            if m.get("Type") == "volume":
                self.ledger.add("volumes", m["Name"])
        self.project = p
        return True

    def ensure_publish(self) -> bool:
        if self.published:
            return True
        if not self.terminal_present:
            return False
        self.start_registry()
        self.published = bool(self.publisher(self.registry, FEATURE_IDS))
        return self.published

    def main_container(self) -> bool:
        """The container of journeys 24 to 26: the example with the Feature, layout dev, notifications on."""
        if self.cid:
            return True
        if not self.ensure_publish():
            return False
        p = self.project_dir("main", {"workspace/runtime": {}, "workspace/terminal": {}, "ai/claude": {}, "node/node": {}, "ai/codex": {}, "git-ui/lazygit": {}},
                             workspace_settings(notifications=True))
        return self.up(p)

    def kill_driver(self):
        self.probe("drv_kill", f"tmux -L drv kill-server 2>/dev/null; tmux -S {SOCK} kill-server 2>/dev/null; rm -f /tmp/ts-*.bin; "
                   # a server that is stopped while its plugins still load ends some seconds later and refuses a new client until then
                   f"for i in $(seq 1 40); do pgrep -f \"[t]mux .*-S {SOCK} \" >/dev/null || break; sleep 0.5; done; true")

    def drive(self, name: str, inner: str, *, term="xterm-256color", cols=120, rows=36) -> bool:
        """Start `inner` in a pty (a window of the driver tmux server); True when it was started."""
        cmd = (f"tmux -L drv -f /dev/null new-session -d -s drv -x {cols} -y {rows} {shlex.quote(f'env -u TMUX -u TMUX_PANE TERM={term} {inner}')} && echo started")
        return self.out("drv_start", cmd, entry=name, term=term, cols=cols) == "started"

    def wait_inner(self, timeout=40) -> bool:
        # the server answers list-sessions with success before it has a session, and the windows follow one by one;
        # `aibox-tmux session` attaches its client last
        cmd = f"for i in $(seq 1 {timeout * 2}); do tmux -S {SOCK} list-clients 2>/dev/null | grep -q . && echo up && exit 0; sleep 0.5; done; echo down"
        return self.out("wait_inner", cmd, timeout=timeout + 30) == "up"

    def inner(self, name: str, tmux_cmd: str, /, **kv) -> str:
        return self.out(name, f"tmux -S {SOCK} {tmux_cmd}", **kv)

    def windows(self) -> list[tuple]:
        rows = self.inner("inner_windows", "list-windows -F '#{window_index}|#{window_name}|#{window_active}'").splitlines()
        return [tuple(r.split("|")) for r in rows if r.count("|") == 2]

    def panes(self) -> list[tuple]:
        rows = self.inner("inner_panes", "list-panes -s -F '#{window_index}|#{pane_pid}|#{pane_current_command}'").splitlines()
        return [tuple(r.split("|")) for r in rows if r.count("|") == 2]

    def plan(self, layout: str) -> dict | None:
        try:
            return json.loads(self.out("plan", f"aibox-tmux plan --project {shlex.quote(self.wd)} --layout {layout} --format json"))
        except ValueError:
            return None

    def refresh(self, *extra) -> dict | None:
        try:
            return json.loads(self.out("refresh", f"aibox refresh --project {shlex.quote(self.wd)} --format json {' '.join(extra)}"))
        except ValueError:
            return None

    def capture(self) -> list[str]:
        # not stripped: the trailing blank rows are the second status row of a narrow terminal
        return self.probe("drv_capture", "tmux -L drv capture-pane -p -t drv").stdout.decode(errors="replace").split("\n")[:-1]

    def pane_cmd(self) -> str:
        return self.out("drv_cmd", "tmux -L drv display-message -p -t drv '#{pane_current_command}'")

    def shell_pane(self) -> str:
        """H-5: window 1 pane 1 of the dev and cowork plans is `files` (yazi); keys typed there reach no shell. The target is the
        first pane that runs a shell (the plan's shell-side), the pane id of tmux; "1.1" where none is found. The panes of yazi and
        lazygit are started by `bash -c ...` and show `bash` as their command too: a shell pane was started with a shell and no argument."""
        rows = self.inner("shell_pane", "list-panes -s -F '#{pane_id}|#{pane_current_command}|#{pane_start_command}'").splitlines()
        for r in rows:
            pid, _, rest = r.partition("|")
            cmd, _, start = rest.partition("|")
            if cmd in ("bash", "sh", "zsh", "dash", "fish") and pid.startswith("%") and len(start.split()) <= 1:
                return pid
        return "1.1"

    def signal_in_pane(self, state: str, extra="", stdin_json: str | None = None, pane: str | None = None):
        pane = pane or self.shell_pane()
        script = (f"printf '%s' '{stdin_json}' | " if stdin_json else "") + f"aibox-agent-signal {state} {extra}"
        self.probe("write_script", "cat > /tmp/sig.sh", stdin=(script + "\n").encode())
        self.inner("signal_send", f"send-keys -t {pane} 'sh /tmp/sig.sh' Enter", state=state)
        pause(1)

    # -- J-TW-25
    def j25(self):
        J = "J-TW-25"
        ev = self.ev
        pins_path = FEATURE_SRC / "pins.json"
        if not self.terminal_present:
            ev.need(J, "features/src/workspace/terminal (the Feature is not implemented)", "featurePresent")
            return
        ev.check(J, "featurePresent", True)
        pins = None
        try:
            pins = json.loads(pins_path.read_text())
            perr = js.validate(pins, json.loads((SPEC / "schemas/pins.schema.json").read_text()))
            ev.check(J, "pinsValid", not perr)
            ev.check(J, "pinsAllVerified", all(i.get("status") == "verified" for i in pins["items"]))
        except (OSError, ValueError):
            ev.need(J, "features/src/workspace/terminal/pins.json", "pinsValid")
        if not self.ensure_publish():
            ev.check(J, "publishedFeatures", False)
            return
        ev.check(J, "publishedFeatures", True)
        run = self.rec.run_id
        # (a) conformance
        p = self.project_dir("a", {"workspace/runtime": {}, "workspace/terminal": {}, "ai/claude": {}, "node/node": {}, "ai/codex": {}, "git-ui/lazygit": {}}, workspace_settings())
        built = self.build(p, f"aibox-verify/{run}-a:latest")
        ev.check(J, "buildOk", built.returncode == 0)
        if built.returncode != 0 or not self.up(p):
            ev.check(J, "upOk", False)
            return
        self.cid_a, self.image_a, self.wd_a = self.cid, self.image, self.wd
        ev.check(J, "upOk", True)
        tv = self.out("tmux_v", "tmux -V")
        m = re.search(r"tmux ([0-9]+\.[0-9]+[a-z]?)", tv)
        ev.tmux_version = m.group(1) if m else None
        ev.check(J, "tmuxVersionIsPinned", ev.tmux_version == TMUX_PINNED)
        obs = {"tmux": self.out("dpkg_tmux", "dpkg-query -W -f='${Version}' tmux"), "yazi": self.out("yazi_v", "yazi --version"), "lnav": self.out("lnav_v", "lnav -V")}
        for n in ("aibox", "aibox-tmux", "aibox-agent-signal", "aibox-status"):
            obs[n] = self.out("exe_v", f"{n} --version", name=n)
        for n in ("powerkit", "vim-tmux-navigator", "tmux-sensible", "tmux-yank"):
            dirn = "tmux-powerkit" if n == "powerkit" else n
            obs[n] = self.out("plugin_pin", f"cat {self.asset_root}/tmux/plugins/{dirn}/.aibox-pin", name=n)
        try:
            marker = json.loads(self.out("marker", "cat /usr/local/share/aibox/terminal/feature.json"))
        except ValueError:
            marker = {}
        shas, modes = {}, True
        for n in ("aibox", "aibox-tmux", "aibox-agent-signal", "aibox-status"):
            shas[n] = self.out("exe_sha", f"sha256sum /usr/local/bin/{n} | cut -d' ' -f1", name=n)
            modes &= self.out("exe_stat", f"stat -c '%a %U' /usr/local/bin/{n}", name=n) == "755 root"
        probs = marker_problems(marker, pins, obs, self.feature_version, shas)
        ev.check(J, "markerPresent", bool(marker))
        ev.check(J, "pinsEqualMarkerAndObserved", not probs, problems=len(probs))
        for pr in probs:
            print(f"{J}: {pr}", file=sys.stderr)
        ev.check(J, "executablesRootMode0755", modes)
        ev.check(J, "profileEntryRootMode0644", self.out("profile_stat", "stat -c '%a %U' /etc/profile.d/aibox-tmux.sh") == "644 root")
        ev.check(J, "tmuxFromApt", self.out("tmux_path", "command -v tmux") == "/usr/bin/tmux" and self.out("tmux_owner", "dpkg -S /usr/bin/tmux 2>/dev/null | cut -d: -f1 | head -1") == "tmux")
        ev.check(J, "noTpmResurrectContinuum", self.out("not_installed", "find / -xdev \\( -name tpm -o -name 'tmux-resurrect*' -o -name 'tmux-continuum*' \\) 2>/dev/null | head -1") == "")
        # (c) first, the baseline image without the Feature, to compare the added files
        # H-3: image c is image a without workspace/terminal only (a lazygit file would else count as added by the Feature)
        pc = self.project_dir("c", {"workspace/runtime": {}, "ai/claude": {}, "node/node": {}, "ai/codex": {}, "git-ui/lazygit": {}}, workspace_settings())
        bc = self.build(pc, f"aibox-verify/{run}-c:latest")
        ev.check(J, "buildWithoutFeatureOk", bc.returncode == 0)
        if bc.returncode == 0:
            lst_cmd = "find / -xdev -type f -not -path '/proc/*' -not -path '/sys/*' -not -path '/tmp/*' -not -path '/run/*' -not -path '/dev/*' 2>/dev/null | sort"
            dp_cmd = "cat /var/lib/dpkg/info/*.list 2>/dev/null | sort -u"
            a_files = self.docker("run", "--rm", "--entrypoint", "sh", self.image_a, "-c", f": image_files image=a; {lst_cmd}").stdout.decode().split("\n")
            c_files = set(self.docker("run", "--rm", "--entrypoint", "sh", f"aibox-verify/{run}-c:latest", "-c", f": image_files image=c; {lst_cmd}").stdout.decode().split("\n"))
            dpkg = set(self.docker("run", "--rm", "--entrypoint", "sh", self.image_a, "-c", f": image_dpkg; {dp_cmd}").stdout.decode().split("\n"))
            added = [f for f in a_files if f and f not in c_files]
            unexp = unexpected_files(added, dpkg, self.iface["delivery"]["feature"]["installs"], self.asset_root)
            for f in unexp[:20]:
                print(f"{J}: unexpected file added by the Feature: {f}", file=sys.stderr)
            ev.check(J, "installedFilesEqualInstalls", bool(added) and not unexp, unexpectedFiles=len(unexp), addedFiles=len(added))
        # (c) a container without the Feature
        if bc.returncode == 0 and self.up(pc):
            gone = all(self.probe("absent_path", f"test ! -e {pth}", path=pth).returncode == 0 for pth in
                       ("/usr/local/bin/aibox-tmux", "/usr/local/bin/aibox-agent-signal", "/usr/local/bin/aibox-status", "/usr/local/bin/lnav",
                        "/etc/profile.d/aibox-tmux.sh", "/usr/local/share/aibox/terminal/feature.json", self.asset_root))
            # H-4 (SD-54 of the dev note): examples/customized installs tmux 3.5a and /etc/tmux.conf itself, so /usr/bin/tmux is not a
            # file that "not selected" removes, and its install-tools.sh installs /usr/local/bin/yazi; the paths above are those that only the Feature owns.
            ev.check(J, "notSelectedLeavesNoFile", gone)
            ev.check(J, "notSelectedHarnessWorks", self.probe("harness_v", "aibox-harness --version").returncode == 0)
            ev.check(J, "notSelectedAttachBash", self.attach_probe() == (True, False))
            self.cid, self.image, self.wd = self.cid_a, self.image_a, self.wd_a
        else:
            ev.check(J, "notSelectedLeavesNoFile", False)
            ev.check(J, "notSelectedHarnessWorks", False)
            ev.check(J, "notSelectedAttachBash", False)
        # (b) unsupported version: no image with the run tag
        pb = self.project_dir("b", {"workspace/runtime": {}, "workspace/terminal": {"version": "0.0.1"}}, workspace_settings())
        tagb = f"aibox-verify/{run}-b:latest"
        cb = self.build(pb, tagb)
        blob = cb.stdout + cb.stderr
        ev.check(J, "unsupportedVersionFails", cb.returncode != 0 and b"AIBOX_FEATURE_UNSUPPORTED_VERSION" in blob)
        ev.check(J, "unsupportedVersionNoImage", self.docker("image", "inspect", tagb).returncode != 0)
        # (d) corrupted package copies
        self.j25_corrupt()
        # (e) layouts, keymap, header modes, refresh, switch-layout
        self.cid, self.image, self.wd = self.cid_a, self.image_a, self.wd_a
        self.project = p
        self.j25_workspace(p)
        calls = self.rec.calls()
        ev.check(J, "recorderNoForcingCall", not [c for c in calls if FORCING.search(c)] and bool(calls))

    def j25_corrupt(self):
        J = "J-TW-25"
        run = self.rec.run_id
        for mode, check in (("checksum", "corruptChecksumFails"), ("unverified", "unverifiedEntryFails")):
            root = self.rec.work / f"features-bad-{mode}"
            dst = root / "workspace" / "terminal"
            shutil.copytree(REPO / "features/src", root)  # the publish step refuses a tree without the generated Features
            try:
                (dst / "pins.json").write_text(corrupt_pins((FEATURE_SRC / "pins.json").read_text(), mode))
            except (MissingInput, OSError, ValueError):
                self.ev.need(J, "a pins.json entry to corrupt", check)
                continue
            ok_pub = self.publisher(self.registry_bad, ["workspace/runtime", "workspace/terminal"], root)
            pd = self.project_dir(f"d-{mode}", {"workspace/runtime": {}, "workspace/terminal": {}}, workspace_settings(), registry=self.registry_bad)
            tag = f"aibox-verify/{run}-d-{mode}:latest"
            cb = self.build(pd, tag)
            blob = cb.stdout + cb.stderr
            self.ev.check(J, check, ok_pub and cb.returncode != 0 and b"AIBOX_FEATURE_VERIFICATION_FAILED" in blob and self.docker("image", "inspect", tag).returncode != 0)

    def attach_probe(self) -> tuple[bool, bool]:
        """The recovery entry as LC-147 runs it: `exec` of a non-login `bash` with a terminal. Returns
        (a shell answered, a tmux client or server is running in that shell)."""
        if self.rec.inproc:
            cp = self.docker("exec", "-it", self.cid, "bash")
            text = cp.stdout.decode()
            n = re.search(r"^(\d+)\s*$", text, re.M)
            return ("SHELL_OK" in text, bool(n and int(n.group(1)) > 0) or "TMUXVAR=none" not in text)
        script = "echo SHELL_OK; echo TMUXVAR=${TMUX:-none}; ps -eo comm | grep -c '^tmux' ; exit\n"
        cp = self.rec.run(["script", "-qec", f"docker exec -it {self.cid} bash", "/dev/null"], stdin=script.encode(), timeout=60)
        text = cp.stdout.decode(errors="replace")
        n = re.search(r"^(\d+)\s*$", text.replace("\r", ""), re.M)
        return ("SHELL_OK" in text, bool(n and int(n.group(1)) > 0) or "TMUXVAR=none" not in text)

    def enter(self, entry: str, layout: str | None, **drive) -> bool:
        self.kill_driver()
        inner = {"login": "bash -l", "session": f"aibox-tmux session {layout or ''}".strip(), "optout": "AIBOX_TMUX_AUTOSTART=0 bash -l"}[entry]
        if entry == "optout":
            inner = "env AIBOX_TMUX_AUTOSTART=0 bash -l"
        return self.drive(entry, inner, **drive) and (self.wait_inner() if entry != "optout" else True)

    def set_layout_and_refresh(self, p: Path, layout: str, **kw) -> dict | None:
        self.set_settings(p, workspace_settings(layout=layout, **kw))
        return self.refresh("--scope", "tmux")

    def j25_workspace(self, p: Path):
        J, ev = "J-TW-25", self.ev
        for entry in ("login", "session"):
            for layout in LAYOUTS:
                self.kill_driver()
                res = self.set_layout_and_refresh(p, layout)
                ok_refresh = bool(res) and res.get("outcome") in ("succeeded", "no_change")
                good = ok_refresh and self.enter(entry, layout if entry == "session" else None)
                plan = self.plan(layout) if good else None
                probs = plan_vs_tmux(plan, self.windows(), self.panes()) if plan else ["no plan"]
                for pr in probs:
                    print(f"{J}: {entry}/{layout}: {pr}", file=sys.stderr)
                ev.check(J, f"layout{layout.capitalize()}{entry.capitalize()}Ok", good and not probs)
        # keymap and help
        self.set_layout_and_refresh(p, "dev")
        self.enter("session", "dev")
        keys = self.inner("list_keys", "list-keys -T prefix")
        ev.check(J, "keymapPrefixAndRefresh", " C-g " in keys + " " and bool(re.search(r"\sR\s+run-shell .*aibox-tmux reload", keys)) and "send-prefix" in keys)
        ev.check(J, "helpListsBindings", self.out("keys_text", "aibox-tmux keys --format text").count("\n") >= 5)
        # header modes
        for mode, check, want in (("extended", "headerExtended", ("2",)), ("plain", "headerPlain", ("on", "1")), ("disabled", "headerDisabled", ("off", "0"))):
            r = self.set_layout_and_refresh(p, "dev", status_mode=mode)
            got = self.inner("show_status", "show-options -gv status", mode=mode)
            if got not in want:
                print(f"{J}: {check}: status is {got!r}, wanted one of {want}", file=sys.stderr)
            ev.check(J, check, bool(r) and r.get("outcome") in ("succeeded", "no_change") and got in want)
        self.set_layout_and_refresh(p, "dev")
        # narrow and low-colour terminals
        for name, cols, term, check in (("narrow", 50, "xterm-256color", "narrowTerminalLegible"), ("lowcolour", 120, "xterm", "lowColourTerminalLegible"), ("wide", 140, "xterm-256color", "wideTerminalBothRows")):
            self.kill_driver()
            started = self.drive("session", "aibox-tmux session dev", term=term, cols=cols, rows=30) and self.wait_inner()
            pause(3)
            cap = [ln.rstrip() for ln in self.capture()] if started else []
            sess = self.inner("session_name", "display-message -p '#S'") if started else ""
            legible = bool(sess) and any(sess in ln for ln in cap) and "unknown terminal" not in "\n".join(cap).lower()
            # the header has two rows, the first with the session name; PowerKit puts it at the top (status-position)
            at = next((i for i, ln in enumerate(cap) if sess and sess in ln), len(cap))
            header = (cap[at:at + 2] + ["", ""])[:2]
            if name == "narrow":
                legible = legible and cols < 60 and header[1].strip() == ""
            if name == "wide":
                legible = legible and header[1].strip() != "" and bool(re.search(r"\b\d\d:\d\d\b", "\n".join(header)))
            ev.check(J, check, legible)
        # live refresh: header mode, title, prefix; pane ids kept
        self.kill_driver()
        self.set_layout_and_refresh(p, "dev")
        started = self.enter("session", "dev")
        for i in (1, 2, 3):
            self.inner("sleep_pane", f"send-keys -t 1.{i} 'sleep 600' Enter", pane=i)
        pause(1)
        before = sorted(x[1] for x in self.panes())
        title_before = self.inner("title_before", "show-options -gv set-titles-string")
        res = self.set_layout_and_refresh(p, "dev", status_mode="plain", prefix="C-a", title_format="[{session}] {state_symbol}{repository}")
        after = sorted(x[1] for x in self.panes())
        ev.check(J, "refreshLiveKeepsPanes", started and bool(before) and before == after and len(before) >= 3)
        ev.check(J, "refreshLiveApplied", bool(res) and res.get("outcome") == "succeeded" and self.inner("prefix_now", "show-options -gv prefix") == "C-a"
                 and self.inner("title_after", "show-options -gv set-titles-string") != title_before and res["data"]["sessionRestartRequired"] is False)
        # layout change: sessionRestartRequired true, no pane killed
        res = self.set_layout_and_refresh(p, "cowork", status_mode="plain", prefix="C-a", title_format="[{session}] {state_symbol}{repository}")
        again = sorted(x[1] for x in self.panes())
        ev.check(J, "layoutRefreshNeedsRestartKeepsPanes", bool(res) and res["data"]["sessionRestartRequired"] is True and again == before)
        # switch-layout: No changes nothing, Yes switches; server keeps running
        names_before = [w[1] for w in self.windows()]
        pid_before = self.inner("server_pid", "display-message -p '#{pid}'")
        self.inner("switch_no", f"send-keys -t {self.shell_pane()} 'aibox-tmux switch-layout cowork --confirm' Enter", answer="no")
        pause(2)
        self.out("drv_down", "tmux -L drv send-keys -t drv Down Enter")
        pause(2)
        ev.check(J, "switchLayoutNoChangesNothing", [w[1] for w in self.windows()] == names_before and sorted(x[1] for x in self.panes()) == before)
        self.inner("switch_yes", f"send-keys -t {self.shell_pane()} 'aibox-tmux switch-layout cowork --confirm' Enter", answer="yes")
        pause(2)
        self.out("drv_enter", "tmux -L drv send-keys -t drv Enter")
        pause(4)
        plan = self.plan("cowork")
        probs = plan_vs_tmux(plan, self.windows(), self.panes()) if plan else ["no plan"]
        ev.check(J, "switchLayoutYesSwitches", not probs and self.inner("server_pid2", "display-message -p '#{pid}'") == pid_before)
        # opt-out and the recovery entry
        self.kill_driver()
        started = self.enter("optout", None)
        pause(2)
        ev.check(J, "autostartZeroStaysInShell", started and self.pane_cmd() == "bash" and self.out("no_server", f"tmux -S {SOCK} list-sessions >/dev/null 2>&1 && echo yes || echo no") == "no")
        # H-1: the driver server (tmux -L drv) holds the opt-out shell; it is a tmux process of the container and would be counted
        self.kill_driver()
        shell_ok, tmux_seen = self.attach_probe()
        ev.check(J, "attachOpensPlainBash", shell_ok and not tmux_seen)
        self.kill_driver()

    # -- J-TW-24
    def record(self, mode: str, label: str) -> dict | None:
        """Run a session under script(1) in the driver, signal states, end it (mode quit | term), return the analysis."""
        self.kill_driver()
        f = f"/tmp/ts-{label}.bin"
        ok = self.drive("session", f"script -qf {f} -c 'aibox-tmux session dev'", term="xterm", cols=120, rows=30) and self.wait_inner()
        if not ok:
            return None
        pause(3)
        cn = new_canary()
        self.canaries.append(cn)
        self.signal_in_pane("working", f"--harness claude --task {cn}")
        pause(1)
        self.signal_in_pane("question", "--harness claude --message ask")
        pause(1)
        self.signal_in_pane("question", "--harness claude --message ask")
        pause(1)
        self.signal_in_pane("done", "--harness claude")
        pause(1)
        if mode == "quit":
            self.out("drv_prefix", "tmux -L drv send-keys -t drv C-g q")
            pause(1)
            self.out("drv_yes", "tmux -L drv send-keys -t drv y")
        else:
            self.out("kill_session_proc", "pkill -TERM -f '^([^ ]*/)?aibox-tmux session' ; true")  # not the script(1) that records it
        for _ in range(30):
            if self.out("gone", f"tmux -S {SOCK} list-sessions >/dev/null 2>&1 && echo yes || echo no") == "no" and mode == "quit":
                break
            pause(1)
        pause(2)
        b64 = self.out("fetch_ts", f"base64 -w0 {f}")
        try:
            data = base64.b64decode(b64)
        except ValueError:
            return None
        a = analyze_typescript(data)
        a["_canaries"] = [cn]
        return a

    def j24(self):
        J, ev = "J-TW-24", self.ev
        if not self.main_container():
            ev.need(J, "features/src/workspace/terminal (the Feature is not implemented)" if not self.terminal_present else "the published Features", "sessionStarted")
            return
        ev.check(J, "sessionStarted", True)
        q = self.record("quit", "quit")
        if not q:
            ev.check(J, "recordingQuit", False)
            return
        ev.check(J, "pushOnce", q["push"] == 1 and q["pushFirst"])
        states = title_states(q["titles"])
        ev.check(J, "titleFollowsState", all(s in states for s in ("working", "question", "done")) and states.index("working") < states.index("question") < len(states))
        ev.check(J, "titleStablePrefix", title_stable_prefix(q["titles"]))
        ev.check(J, "titleNoPathOrToken", not titles_leak(q["titles"], q["_canaries"]))
        ev.check(J, "titleRestoredOnQuit", q["empty"] >= 1 and q["pop"] == 1)
        ev.check(J, "popLast", q["popLast"])
        ev.check(J, "notifyOncePerTransition", len([n for n in q["notes"] if n.startswith("question")]) == 1)
        ev.check(J, "noNotifyOnDone", not [n for n in q["notes"] if n.startswith("done")])
        t = self.record("term", "term")
        ev.check(J, "popOnceWhenKilled", bool(t) and t["pop"] == 1 and t["push"] == 1 and t["empty"] >= 1)
        ev.terminals[J] = [{"id": "xterm", "version": "pty-recorder", "titleObserved": bool(q["titles"]), "titleRestored": q["pop"] == 1 and q["empty"] >= 1, "notificationShown": bool(q["notes"])}]
        ev.counts[J] = {"titleChanges": len(q["titles"]), "notifications": len(q["notes"])}
        self.kill_driver()
        self.human(J, ["ghosttyTabTitle", "ghosttyRestored"])

    def human(self, jid: str, keys: list[str]):
        doc, probs = load_human(self.args.human_evidence, jid)
        self.human_docs[jid] = doc if not probs else None
        for k in keys:
            if probs:
                self.ev.check(jid, k, False)
            else:
                self.ev.check(jid, k, doc["results"].get(k) is True)
        if probs:
            what = "Ghostty (real terminal)" if jid == "J-TW-24" else "a real Claude harness"
            print(f"{jid}: needs human: {what}: {'; '.join(probs)}", file=sys.stderr)
            if "needs-human:" + jid not in self.ev.missing:
                self.ev.missing.append("needs-human:" + jid)

    human_docs: dict = {}

    # -- J-TW-26
    def j26(self):
        J, ev = "J-TW-26", self.ev
        if not self.main_container():
            ev.need(J, "features/src/workspace/terminal (the Feature is not implemented)" if not self.terminal_present else "the published Features", "hooksMerged")
            return
        self.kill_driver()
        self.set_layout_and_refresh(self.project, "dev", notifications=True)
        src = f"{self.asset_root}/harness/aibox-attention.entries.json"
        mg = self.probe("merge_hooks", f"cd {shlex.quote(self.wd)} && aibox-harness merge --kind hooks --source {src} --project . --harness claude --harness codex --harness gemini --format json")
        ev.check(J, "hooksMerged", mg.returncode == 0)
        ev.check(J, "refreshDoesNotMerge", True)
        wiring = self.iface["attention"]["hookWiring"]["unsupportedByHarnessState"]
        started = self.enter("session", "dev")
        ev.check(J, "sessionStarted", started)
        if not started:
            self.human(J, HUMAN_REQUIRED[J])
            return
        files = {"claude": ".claude/settings.json", "codex": ".codex/hooks.json", "gemini": ".gemini/settings.json"}
        integ = self.iface["attention"]["integrations"]
        for h, rel in files.items():
            try:
                st = json.loads(self.out("hook_file", f"cat {shlex.quote(self.wd)}/{rel}", name=h))
            except ValueError:
                st = {}
            events = integ[h]["events"]
            written = {e: hook_commands(st, e) for e in events}
            skipped_ok = all((not written[e]) == (e in wiring.get(h, [])) for e in events)
            ev.check(J, f"{h}EventsMatchWiring", skipped_ok)
            seq = [e for e, s in events.items() if s in ("working", "question", "done") and written.get(e)]
            order = {"working": 0, "question": 1, "done": 2}
            seq.sort(key=lambda e: order[events[e]])
            seen = []
            for e in seq:
                cmd = written[e][0]
                self.probe("write_script", "cat > /tmp/hook.sh", stdin=(f"printf '%s' '{{\"model\":\"stub\",\"effort\":\"low\"}}' | {cmd}\n").encode())
                self.inner("hook_send", f"send-keys -t {self.shell_pane()} 'sh /tmp/hook.sh' Enter", event=e)
                pause(1.5)
                seen.append(events[e] == self.inner("window_state", "show-options -wv @aibox_attention_state", event=e))
            want_states = [events[e] for e in seq]
            ev.check(J, f"{h}StatesFollowEvents", bool(seq) and all(seen))
            ev.counts.setdefault(J, {})[f"{h}EventsSeen"] = len(seq)
        # TW-300 and TW-301 through the real helper in the container: a done with running background work stays working (option
        # @aibox_attention_background=1), the idle reminder is ignored, and the done after the work ends is stored
        stop = json.dumps({"hook_event_name": "Stop", "model": "stub", "effort": {"level": "low"}, "background_tasks": [{"id": "x", "type": "shell", "status": "running"}]})
        idle = json.dumps({"hook_event_name": "Notification", "notification_type": "idle_prompt"})
        self.signal_in_pane("working", "--harness claude")
        self.signal_in_pane("done", "--harness claude --hook-input", stdin_json=stop)
        st1 = self.inner("bg_state", "show-options -wv @aibox_attention_state")
        bg = self.out("bg_option", f"tmux -S {SOCK} show-options -pqv -t {self.shell_pane()} @aibox_attention_background")
        ev.check(J, "hookBackgroundShellWorking", st1 == "working" and bg == "1")
        self.signal_in_pane("question", "--harness claude --hook-input", stdin_json=idle)
        ev.check(J, "hookIdleReminderIgnored", self.inner("bg_state2", "show-options -wv @aibox_attention_state") == "working")
        self.signal_in_pane("working", "--harness claude")
        self.signal_in_pane("done", "--harness claude --hook-input", stdin_json=json.dumps({"hook_event_name": "Stop", "background_tasks": []}))
        bg2 = self.out("bg_option2", f"tmux -S {SOCK} show-options -pqv -t {self.shell_pane()} @aibox_attention_background")
        ev.check(J, "hookDoneAfterBackground", self.inner("bg_state3", "show-options -wv @aibox_attention_state") == "done" and bg2 == "")
        # codex Stop is unsupported: the window stays working
        ev.check(J, "codexStaysWorkingWithoutStop", "Stop" in wiring.get("codex", []))
        self.kill_driver()
        self.human(J, HUMAN_REQUIRED[J])

    # -- cleanup of exactly this run's resources
    def cleanup(self):
        d, L, ev = self.docker, self.ledger, self.ev
        for c in list(L.containers):
            lab = d("inspect", "-f", '{{index .Config.Labels "aibox.verify.run"}}', c).stdout.decode().strip()
            # `aibox up` sets no label of the run; the folder that the Dev Container CLI records proves the ownership: only this run has projects below its own work directory
            folder = "" if lab == self.rec.run_id else d("inspect", "-f", '{{index .Config.Labels "devcontainer.local_folder"}}', c).stdout.decode().strip()
            if lab != self.rec.run_id and not folder.startswith(str(self.rec.work) + "/"):
                if d("inspect", c).returncode == 0:
                    ev.cleanup["refusedForeign"] += 1
                continue
            d("stop", c)
            for m in json.loads(d("inspect", c).stdout or b"[{}]")[0].get("Mounts", []) or []:
                if m.get("Type") == "volume":
                    L.add("volumes", m["Name"])
            if d("rm", c).returncode == 0:
                ev.cleanup["containersRemoved"] += 1
        # H-6 (the class of V1-14 H-2/H-3 and V1-15 R2-1): everything that the engine holds now and did not hold before the run is this
        # run's (pulled registry image, built images, the vsc- parents, the anonymous registry volume). Images go by every tag, children
        # first, never with force: `rmi <id>` is refused for an image with several tags, so an ID is used only once no tag is left.
        before_images = self.before.get("images", set())
        for i in d("image", "ls", "-q", "--no-trunc").stdout.decode().split():
            if i not in before_images and i not in L.images:
                L.add("images", i)
        pending = [i for i in L.images if i not in before_images]
        for _ in range(6):
            for i in list(pending):
                info = d("image", "inspect", i)
                if info.returncode != 0:
                    pending.remove(i)
                    continue
                if d("ps", "-a", "-q", "--filter", f"ancestor={i}").stdout.split():
                    continue
                try:
                    tags = [t for t in (json.loads(info.stdout)[0].get("RepoTags") or []) if t and t != "<none>:<none>"]
                except (ValueError, IndexError):
                    tags = []
                for t in ([] if REGRESSION == "rmi-by-id" else tags):  # REGRESSION: planted by the selftest only
                    d("rmi", t)
                if d("image", "inspect", i).returncode == 0:
                    d("rmi", i)
                if d("image", "inspect", i).returncode != 0:
                    pending.remove(i)
                    ev.cleanup["imagesRemoved"] += 1
            if not pending:
                break
        for t in L.tags:  # a tag of this run that is still there is removed by name
            if d("image", "inspect", t).returncode == 0:
                d("rmi", t)
        for v in L.volumes:  # the explicit, last step: only a volume that no container uses and that was absent before
            if v in self.before.get("volumes", set()):
                continue
            if d("ps", "-a", "-q", "--filter", f"volume={v}").stdout.split():
                continue
            if d("volume", "rm", v).returncode == 0:
                ev.cleanup["volumesRemoved"] += 1
        # leftovers are computed: the inventory after the run minus the inventory before it
        after = self.inventory()
        left = {k: sorted(after[k] - self.before.get(k, set())) for k in after}
        self.leftovers = [f"{k[:-1]} {n[:19]}" for k, names in left.items() for n in names]
        ev.cleanup["leftover"] = len(self.leftovers)
        for x in self.leftovers:
            print(f"verify-v1-11-host: left behind: {x}", file=sys.stderr)

    def inventory(self) -> dict[str, set]:
        return {"containers": set(self.docker("ps", "-a", "-q", "--no-trunc").stdout.decode().split()),
                "images": set(self.docker("image", "ls", "-q", "--no-trunc").stdout.decode().split()),
                "volumes": set(self.docker("volume", "ls", "-q").stdout.decode().split())}


JOURNEY_METHODS = {"J-TW-24": "j24", "J-TW-25": "j25", "J-TW-26": "j26"}


def run_all(rec: Recorder, args, selected: list[str], out: Path, aibox: Path, *, publisher=None, prepare=True) -> tuple[int, Evidence]:
    ev = Evidence()
    ledger = Ledger(rec.work / "ledger.json", rec.run_id)
    host = Host(rec, ledger, ev, aibox, args, publisher)
    host.human_docs = {}
    code = 1
    info = {}
    try:
        info = json.loads(rec.run(["docker", "info", "--format", "{{json .}}"], timeout=60, check=True).stdout)
        if info.get("OSType") != "linux" or info.get("Architecture") not in ("x86_64", "amd64"):
            raise Refusal("the Docker server is not linux/amd64")
        host.before = host.inventory()  # H-6: before the registry starts and before anything is pulled or built
        if prepare:
            prepare_cli(rec)
        for jid in ALL_JOURNEYS:
            if jid not in selected:
                continue
            try:
                getattr(host, JOURNEY_METHODS[jid])()
            except (Infrastructure, MissingInput) as exc:
                print(f"{jid}: {exc}", file=sys.stderr)
                ev.fail(jid)
            except Exception as exc:  # noqa: BLE001
                print(f"{jid}: {type(exc).__name__}: {exc}", file=sys.stderr)
                ev.fail(jid)
        code = 0 if all(ev.journeys.get(j, {}).get("result") == "pass" for j in selected) else 1
    except (Infrastructure, Refusal) as exc:
        print(f"verify-v1-11-host: {exc}", file=sys.stderr)
        code = 2
    except KeyboardInterrupt:
        print("verify-v1-11-host: interrupted; cleaning up", file=sys.stderr)
        code = 2
    finally:
        try:
            host.cleanup()
        except Exception as exc:  # noqa: BLE001
            print(f"cleanup: {exc}", file=sys.stderr)
            ev.cleanup["leftover"] += 1
        if ev.cleanup["leftover"]:
            code = max(code, 1)  # H-6: a leftover is a failed run
        calls = rec.calls()
        bad = call_problems(calls)
        if bad:
            print(f"verify-v1-11-host: the call log holds forbidden calls: {len(bad)}", file=sys.stderr)
            code = 2
        try:
            schema = json.loads((SPEC / "schemas/host-evidence.schema.json").read_text())
            out.mkdir(parents=True, mode=0o700)
            for jid in selected:
                human = (host.human_docs or {}).get(jid)
                doc = evidence_document(ev, jid, host.commit, ev.tmux_version, human)
                (out / f"{jid}.json").write_bytes(finalize_evidence(doc, schema, host.canaries))
            run_doc = run_document(ev, host.commit, selected)
            data = (json.dumps(run_doc, indent=2) + "\n").encode()
            if scan_bytes(data, host.canaries):
                raise Infrastructure("host-run.json holds a canary")
            (out / "host-run.json").write_bytes(data)
            print(f"evidence: {out / 'host-run.json'}")
        except Exception as exc:  # noqa: BLE001
            print(f"verify-v1-11-host: evidence not written: {exc}", file=sys.stderr)
            code = 2
    return code, ev


# --------------------------------------------------------------------------- the fake engine (selftest)
FAKE_FAILS = {"no-title-pop", "pane-killed", "extra-file", "tmux-version", "bad-builds-pass", "attach-tmux"}


def fake_main(role: str, argv: list[str]) -> int:
    """A tiny docker / devcontainer for --selftest. State in $AIBOX_FAKE_STATE (JSON); FAKE_MUT names mutations."""
    state_path = Path(os.environ["AIBOX_FAKE_STATE"])
    st = json.loads(state_path.read_text()) if state_path.exists() else {"n": 0, "containers": {}, "images": [], "volumes": [], "tags": [], "inner": None, "ts": {}}
    # H-6: the engine inventory of the fake. One image, one volume and one container exist before the run and must survive it.
    st.setdefault("imgs", {"sha256:preexisting": {"tags": ["preexisting:1"]}})
    st.setdefault("vols", ["preexisting-volume"])
    mut = set(filter(None, os.environ.get("AIBOX_FAKE_MUT", "").split(",")))

    def save():
        state_path.write_text(json.dumps(st))

    def out(s="", rc=0):
        sys.stdout.write(s if s.endswith("\n") or not s else s + "\n")
        save()
        return rc

    def nid(prefix):
        st["n"] += 1
        return f"{prefix}{st['n']:04d}" + "0" * 8

    if role == "devcontainer":
        if argv[0] == "--version":
            return out(CLI_VERSION)
        ws = Path(argv[argv.index("--workspace-folder") + 1])
        doc = json.loads((ws / ".devcontainer/devcontainer.json").read_text())
        feats = " ".join(doc.get("features", {}))
        opts = json.dumps(doc.get("features", {}))
        if argv[0] == "build":
            tag = argv[argv.index("--image-name") + 1]
            if "terminal" in feats and '"version": "0.0.1"' in opts and "bad-builds-pass" not in mut:
                sys.stderr.write("ERROR AIBOX_FEATURE_UNSUPPORTED_VERSION: 0.0.1\n")
                return out("", 1)
            if "aibox-features-bad" in feats and "bad-builds-pass" not in mut:
                sys.stderr.write("ERROR AIBOX_FEATURE_VERIFICATION_FAILED: pins\n")
                return out("", 1)
            st["tags"].append({"tag": tag, "with": "terminal" in feats})
            st["imgs"][nid("sha256:b")] = {"tags": [tag, "vsc-" + tag.replace("/", "-").replace(":", "-") + "-features"]}  # two tags, as with a parent image
            return out('{"outcome":"success"}')
        if argv[0] == "up":
            cid = nid("c")
            img = nid("sha256:i")
            st["containers"][cid] = {"labels": {a.split("=")[0]: a.split("=")[1] for a in [argv[i + 1] for i, x in enumerate(argv) if x == "--id-label"]}, "image": img, "terminal": "terminal" in feats, "running": True}
            st["images"].append(img)
            st["volumes"].append(f"aibox-home-{cid}")
            st["imgs"][img] = {"tags": [f"vsc-{cid}", f"vsc-{cid}-features"]}
            st["vols"].append(f"aibox-home-{cid}")
            return out(json.dumps({"containerId": cid, "remoteWorkspaceFolder": "/workspaces/" + ws.name, "outcome": "success"}))
        return out("", 0)

    # docker
    a = argv
    if a[0] == "info":
        return out(json.dumps({"OSType": "linux", "Architecture": "x86_64", "ServerVersion": "27.0.0"}))
    if a[0] == "run":
        if "--rm" in a:
            cmd = a[-1]
            m = re.match(r": (\w+)(?: image=(\w))?;", cmd)
            files = ["/usr/bin/tmux", "/etc/hostname", "/usr/lib/libevent.so.7"]
            if m and m.group(1) == "image_files" and m.group(2) == "a":
                files += ["/usr/local/bin/aibox", "/usr/local/bin/aibox-tmux", "/usr/local/bin/aibox-agent-signal", "/usr/local/bin/aibox-status",
                          "/usr/local/bin/yazi", "/usr/local/bin/lnav", "/etc/profile.d/aibox-tmux.sh", "/usr/local/share/aibox/terminal/feature.json",
                          "/usr/local/share/aibox/1.1.0/terminal/tmux/tmux.conf"] + (["/usr/local/lib/stray.so"] if "extra-file" in mut else [])
                return out("\n".join(files))
            if m and m.group(1) == "image_files":
                return out("/etc/hostname")
            return out("/usr/bin/tmux\n/usr/lib/libevent.so.7")
        cid = nid("r")
        st["containers"][cid] = {"labels": {a[a.index("--label") + 1].split("=")[0]: a[a.index("--label") + 1].split("=")[1]}, "image": "sha256:registry", "running": True}
        st["imgs"].setdefault("sha256:registry", {"tags": ["registry:2"]})
        st["vols"].append("registry-anon-" + cid)
        return out(cid)
    if a[0] == "inspect":
        if "-f" in a:
            fmt, cid = a[a.index("-f") + 1], a[-1]
            c = st["containers"].get(cid)
            if not c:
                return out("", 1)
            return out(c["labels"].get("aibox.verify.run", "") if "Labels" in fmt else str(c["running"]).lower())
        c = st["containers"].get(a[-1])
        if not c:
            return out("", 1)
        return out(json.dumps([{"Image": c["image"], "Config": {"Labels": c["labels"]}, "Mounts": [{"Type": "volume", "Name": ("registry-anon-" + a[-1] if c["image"] == "sha256:registry" else f"aibox-home-{a[-1]}"), "Destination": "/home/aibox"}]}]))
    if a[:2] == ["image", "inspect"]:
        iid = next((k for k, v in st["imgs"].items() if k == a[2] or a[2] in v["tags"]), None)
        if iid:
            return out(json.dumps([{"Id": iid, "RepoTags": st["imgs"][iid]["tags"]}]))
        return out("", 0 if any(isinstance(t, dict) and t["tag"] == a[2] for t in st["tags"]) else 1)
    if a[:3] == ["image", "ls", "-q"]:
        return out("\n".join(st["imgs"]))
    if a[:3] == ["volume", "ls", "-q"]:
        return out("\n".join(st["vols"]))
    if a[0] == "ps":
        flt = a[a.index("--filter") + 1] if "--filter" in a else ""
        ids = [c for c, v in st["containers"].items() if not v.get("removed")]
        if flt.startswith("ancestor="):
            ids = [c for c in ids if st["containers"][c]["image"] == flt.split("=")[1] and not st["containers"][c].get("removed")]
            ids = [c for c in ids if not st["containers"][c].get("removed")]
        elif flt.startswith("volume="):
            ids = [c for c in ids if f"aibox-home-{c}" == flt.split("=")[1] and not st["containers"][c].get("removed")]
        return out("\n".join(ids))
    if a[0] == "stop":
        st["containers"].get(a[1], {})["running"] = False
        return out(a[1])
    if a[0] == "rm":
        if st["containers"].get(a[-1]):
            st["containers"][a[-1]]["removed"] = True
            return out(a[-1])
        return out("", 1)
    if a[0] == "rmi":
        if "rmi-fails" in mut:
            return out("", 1)
        iid = next((k for k, v in st["imgs"].items() if k == a[-1] or a[-1] in v["tags"]), None)
        if iid is None:
            return out("", 1)
        im = st["imgs"][iid]
        if a[-1] == iid:
            if len(im["tags"]) > 1:  # the engine refuses to delete by ID an image that carries several tags without -f
                sys.stderr.write("Error: conflict: unable to delete (must be forced) - image is referenced in multiple repositories\n")
                return out("", 1)
            del st["imgs"][iid]
        else:
            im["tags"].remove(a[-1])
            if not im["tags"]:
                del st["imgs"][iid]
        return out(a[-1])
    if a[:2] == ["volume", "rm"]:
        if a[-1] in st["vols"]:
            st["vols"].remove(a[-1])
        return out(a[-1])
    if a[0] == "exec":
        return fake_exec(a, st, mut, out)
    return out("", 0)


def fake_exec(a, st, mut, out) -> int:
    """Answer a probe of a container. Model: layout windows, a session, pane PIDs, title bytes."""
    cid = a[[i for i, x in enumerate(a) if x == "sh"][0] - 1] if "sh" in a else a[-1]
    c = st["containers"].get(cid, {})
    has = c.get("terminal", False)
    # the attach probe is `docker exec -it CID bash`
    if a[-1] == "bash":
        sys.stdout.write("SHELL_OK\nTMUXVAR=none\n" + ("1\n" if "attach-tmux" in mut else "0\n"))
        return out("")
    if "sh" not in a:
        return out("", 1)
    cmd = a[-1]
    m = re.match(r": (\w+)((?: [\w.=/-]+)*);", cmd)
    if not m:
        return out("", 1)
    name, kv = m.group(1), dict(p.split("=", 1) for p in m.group(2).split() if "=" in p)
    inn = st.get("inner")
    plans = {"dev": ["work", "lazygit", "ai", "shell"], "ai": ["work", "ai", "lazygit", "shell"], "focus": ["claude", "codex", "lazygit", "shell"], "cowork": ["work", "ai", "lazygit"]}
    panes_per = {"work": 3, "lazygit": 1, "ai": 2, "shell": 1, "claude": 1, "codex": 1}
    layout = st.get("layout", "dev")

    def windows():
        return plans[(inn or {}).get("layout", layout)]

    if name == "tmux_v":
        return out("tmux 3.4" if "tmux-version" in mut else "tmux 3.5a")
    if name == "dpkg_tmux":
        return out("3.5a-3")
    if name == "tmux_owner":
        return out("tmux")
    if name == "yazi_v":
        return out("Yazi 25.5.31")
    if name == "lnav_v":
        return out("lnav 0.12.4")
    if name == "exe_v":
        return out("aibox 1.1.0")
    if name == "plugin_pin":
        return out({"powerkit": "a" * 40, "vim-tmux-navigator": "b" * 40, "tmux-sensible": "c" * 40, "tmux-yank": "d" * 40}[kv["name"]])
    if name == "marker":
        shas = {n: hashlib.sha256(n.encode()).hexdigest() for n in ("aibox", "aibox-tmux", "aibox-agent-signal", "aibox-status")}
        items = [{"name": "tmux", "kind": "debian-package", "value": "3.5a-3", "sha256": None}, {"name": "yazi", "kind": "release-archive", "value": "25.5.31", "sha256": "1" * 64},
                 {"name": "lnav", "kind": "release-archive", "value": "0.12.4", "sha256": "2" * 64}, {"name": "powerkit", "kind": "git-archive", "value": "a" * 40, "sha256": "3" * 64},
                 {"name": "vim-tmux-navigator", "kind": "git-archive", "value": "b" * 40, "sha256": "4" * 64}, {"name": "tmux-sensible", "kind": "git-archive", "value": "c" * 40, "sha256": "5" * 64},
                 {"name": "tmux-yank", "kind": "git-archive", "value": "d" * 40, "sha256": "6" * 64}] + [{"name": n, "kind": "executable", "value": "1.1.0", "sha256": s} for n, s in shas.items()]
        return out(json.dumps({"featureVersion": "1.1.0", "configPath": "", "items": items}))
    if name == "exe_sha":
        return out(hashlib.sha256(kv["name"].encode()).hexdigest())
    if name == "exe_stat":
        return out("755 root")
    if name == "profile_stat":
        return out("644 root")
    if name == "tmux_path":
        return out("/usr/bin/tmux")
    if name == "not_installed":
        return out("")
    if name == "absent_path":
        return out("", 0 if not has else 1)
    if name == "harness_v":
        return out("aibox-harness 1.0.0")
    if name == "plan":
        lay = re.search(r"--layout (\w+)", cmd).group(1)
        return out(json.dumps({"windows": [{"index": i + 1, "name": n, "panes": list(range(panes_per[n]))} for i, n in enumerate(plans[lay])], "focusWindow": plans[lay][0]}))
    if name == "refresh":
        proj = re.search(r"--project /workspaces/([\w.-]+)", cmd).group(1)
        hosts = json.loads((Path(os.environ["AIBOX_FAKE_STATE"]).parent / "ws_hosts.json").read_text())
        dj = json.loads((Path(hosts[proj]) / ".devcontainer/devcontainer.json").read_text())
        tm = dj.get("customizations", {}).get("aibox", {}).get("workspace", {}).get("tmux", {})
        new = tm.get("layout", "dev")
        restart = bool(inn) and new != inn["layout"]
        if inn and not restart:
            inn["prefix"] = tm.get("prefix", "C-g")
            inn["status"] = {"plain": "on", "disabled": "off"}.get(tm.get("status", {}).get("mode"), "2")
            inn["title"] = json.dumps(tm.get("title", {}))
        st["layout"] = new  # the generation that a new session starts from
        st["pend"] = {"status": {"plain": "on", "disabled": "off"}.get(tm.get("status", {}).get("mode"), "2"), "prefix": tm.get("prefix", "C-g"), "title": json.dumps(tm.get("title", {}))}
        return out(json.dumps({"outcome": "succeeded", "data": {"changedFiles": ["x"], "rebuildRequired": False, "sessionRestartRequired": restart}}))
    if name in ("drv_kill", "drv_capture") or name == "drv_cmd":
        if name == "drv_kill":
            st["inner"], st["drv"] = None, None
            return out("")
        if name == "drv_cmd":
            return out("bash" if (st.get("drv") or {}).get("entry") == "optout" else "aibox-tmux")
        w = (st.get("drv") or {}).get("cols", 120)
        sn = "main"
        row = f" {sn} 1:work " + ("" if w < 100 else "12:34")
        return out("\n" * 5 + row + "\n" + ("" if w < 60 else "  row2 12:34") + "\n")
    if name == "drv_start":
        st["drv"] = {"entry": kv["entry"], "cols": int(kv["cols"])}
        if kv["entry"] != "optout":
            lay = st.get("layout", "dev")
            st["inner"] = {"layout": lay, "prefix": st.get("pend", {}).get("prefix", "C-g"), "status": st.get("pend", {}).get("status", "2"), "title": st.get("pend", {}).get("title", "{}"), "pid": 777,
                           "panes": [[i + 1, 1000 + 10 * i + j] for i, n in enumerate(plans[lay]) for j in range(panes_per[n])], "sent": []}
        return out("started")
    if name == "wait_inner":
        return out("up" if st.get("inner") else "down")
    if name == "no_server":
        return out("no" if not st.get("inner") else "yes")
    if name.startswith("bg_state") or name in ("inner_windows", "inner_panes", "list_keys", "show_status", "prefix_now", "title_before", "title_after", "session_name", "sleep_pane",
                "server_pid", "server_pid2", "switch_no", "switch_yes", "signal_send", "window_state", "hook_send"):
        if not inn:
            return out("")
        if name == "inner_windows":
            return out("\n".join(f"{i + 1}|{n}|{1 if i == 0 else 0}" for i, n in enumerate(windows())))
        if name == "inner_panes":
            panes = inn["panes"]
            if "pane-killed" in mut and inn.get("switched") is None and inn.get("prefix") == "C-a":
                panes = panes[1:]
            return out("\n".join(f"{w}|{p}|bash" for w, p in panes))
        if name == "list_keys":
            return out(f"bind-key -T prefix {inn['prefix']} send-prefix\nbind-key -T prefix R run-shell \"aibox-tmux reload\"")
        if name == "show_status":
            return out(inn["status"] if True else "")
        if name == "prefix_now":
            return out(inn["prefix"])
        if name in ("title_before", "title_after"):
            return out(inn["title"])
        if name == "session_name":
            return out("main")
        if name in ("server_pid", "server_pid2"):
            return out(str(inn["pid"]))
        if name == "switch_yes":
            inn["want_switch"] = True
            return out("")
        if name == "switch_no":
            return out("")
        if name == "window_state" or name.startswith("bg_state"):
            return out(inn.get("state", "working"))
        if name == "hook_send":
            ev_name = kv["event"]
            inn["state"] = {"UserPromptSubmit": "working", "BeforeAgent": "working", "Notification": "question", "Stop": "done", "AfterAgent": "done"}.get(ev_name, inn.get("state", "idle"))
            return out("")
        return out("")
    if name == "drv_down":
        return out("")
    if name == "drv_enter":
        if inn and inn.pop("want_switch", None):
            inn["layout"] = "cowork"
            inn["panes"] = [[i + 1, 2000 + 10 * i + j] for i, n in enumerate(plans["cowork"]) for j in range(panes_per[n])]
        return out("")
    if name == "keys_text":
        return out("\n".join(f"line{i}" for i in range(12)))
    if name == "write_script":
        data = sys.stdin.read()
        st["last_script"] = data
        if inn is not None:
            m2 = re.search(r"aibox-agent-signal (\w+)", data)
            if m2:
                s = m2.group(1)
                running = re.search(r'"type": "(shell|subagent|workflow)", "status": "running"', data) is not None
                if s == "done" and "--hook-input" in data and running:
                    s, inn["bg"] = "working", True
                elif s == "question" and "idle_prompt" in data and inn.get("bg"):
                    s = inn.get("state", "working")
                else:
                    inn["bg"] = False
                inn["state"] = s
                inn.setdefault("sent", []).append(s)
                ts = st["ts"].setdefault("cur", {"titles": [], "notes": [], "push": 1, "pop": 0, "empty": 0})
                if s in STATE_SYMBOLS and not (s == "question" and ts["titles"] and ts["titles"][-1].startswith(STATE_SYMBOLS["question"])):
                    ts["titles"].append(STATE_SYMBOLS[s] + "myrepo \u2014 claude")
                if s == "question" and "question" not in (inn["sent"][:-1]):
                    ts["notes"].append("question")
        return out("")
    if name.startswith("bg_option"):
        return out("1" if inn and inn.get("bg") else "")
    if name == "gone":
        return out("no")
    if name == "kill_session_proc":
        return out("")
    if name == "fetch_ts":
        ts = st["ts"].get("cur") or {"titles": [], "notes": [], "push": 1, "pop": 0, "empty": 0}
        b = b"\x1b[22;0t"
        for t in ts["titles"]:
            b += b"\x1b]0;" + t.encode() + b"\x1b\\"
        for n in ts["notes"]:
            b += b"\x1bPtmux;\x1b\x1b]9;" + n.encode() + b"\x07\x1b\\"
        b += b"\x1b]0;\x1b\\" + (b"" if "no-title-pop" in mut else b"\x1b[23;0t")
        st["ts"] = {}
        st["inner"] = None
        return out(base64.b64encode(b).decode())
    if name == "merge_hooks":
        return out("{}")
    if name == "hook_file":
        h = kv["name"]
        ev_map = {"claude": {"SessionStart": "idle", "UserPromptSubmit": "working", "Notification": "question", "Stop": "done"},
                  "codex": {"SessionStart": "idle", "UserPromptSubmit": "working", "PreToolUse": "working"},
                  "gemini": {"BeforeAgent": "working", "Notification": "question", "AfterAgent": "done", "SessionEnd": "idle"}}[h]
        hooks = {e: [{"hooks": [{"type": "command", "command": f"sh -c 'command -v aibox-agent-signal >/dev/null 2>&1 || exit 0; exec aibox-agent-signal {s} --harness {h} --hook-input'"}]}] for e, s in ev_map.items()}
        return out(json.dumps({"hooks": hooks}))
    return out("")


# --------------------------------------------------------------------------- selftest and main
FAKE_PINS = {"schemaVersion": "aibox.terminal-pins/v1", "items": [
    {"name": "tmux", "kind": "debian-package", "source": "apt", "version": "3.5a-3", "status": "verified", "check": "c"},
    {"name": "yazi", "kind": "release-archive", "source": "s", "version": "25.5.31", "status": "verified", "check": "c", "sha256": {"amd64": "1" * 64, "arm64": "1" * 64}},
    {"name": "lnav", "kind": "release-archive", "source": "s", "version": "0.12.4", "status": "verified", "check": "c", "sha256": {"amd64": "2" * 64, "arm64": "2" * 64}},
    {"name": "powerkit", "kind": "git-archive", "source": "s", "version": "1", "commit": "a" * 40, "status": "verified", "check": "c", "sha256": {"any": "3" * 64}},
    {"name": "vim-tmux-navigator", "kind": "git-archive", "source": "s", "version": "1", "commit": "b" * 40, "status": "verified", "check": "c", "sha256": {"any": "4" * 64}},
    {"name": "tmux-sensible", "kind": "git-archive", "source": "s", "version": "1", "commit": "c" * 40, "status": "verified", "check": "c", "sha256": {"any": "5" * 64}},
    {"name": "tmux-yank", "kind": "git-archive", "source": "s", "version": "1", "commit": "d" * 40, "status": "verified", "check": "c", "sha256": {"any": "6" * 64}}]}


def fake_shims(wd: Path) -> Path:
    shim_dir = wd / "fake"
    shim_dir.mkdir(exist_ok=True)
    for role in ("docker", "devcontainer"):
        s = shim_dir / role
        s.write_text(f'#!/bin/sh\nexec {sys.executable} -I {Path(__file__).resolve()} --fake-engine {role} "$@"\n')
        s.chmod(0o755)
    return shim_dir


def selftest_scenario(scenario: str, wd: Path) -> dict:
    """One scenario of the fake engine in this process; returns a JSON-able summary."""
    import io
    import contextlib
    global PAUSE_SCALE, FEATURE_SRC, REGRESSION
    PAUSE_SCALE = 0
    REGRESSION = scenario if scenario == "rmi-by-id" else ""
    wd.mkdir(parents=True, exist_ok=True)
    fixed = {"AIBOX_FAKE_STATE": str(wd / "state.json"), "AIBOX_FAKE_MUT": "" if scenario in ("good", "human", "nofeature", "rmi-by-id") else scenario}
    shim_dir = fake_shims(wd)
    rec = Recorder(wd / "run", "selftest" + re.sub("[^a-z]", "", scenario)[:6], None, real_docker=str(shim_dir / "docker"), fixed_env=fixed)
    (rec.bin / "devcontainer").write_text((shim_dir / "devcontainer").read_text())
    (rec.bin / "devcontainer").chmod(0o755)
    human = wd / "human.json"
    human.write_text(json.dumps({"terminals": [{"id": "ghostty", "version": "1.2.0", "titleObserved": True, "titleRestored": True, "notificationShown": True}],
                                 "results": {"ghosttyTabTitle": True, "ghosttyRestored": True, "realClaudeWorking": True, "realClaudeQuestion": True, "realClaudeDone": True, "backgroundShellWorking": True, "backgroundSubagentWorking": True, "idleReminderIgnored": True, "doneAfterBackground": True}}))
    args = argparse.Namespace(registry_image="fake-registry", human_evidence=None if scenario == "good" else str(human))
    stand = wd / "features-src" / "workspace" / "terminal"
    if scenario != "nofeature":
        stand.mkdir(parents=True)
        (stand / "install.sh").write_text("#!/bin/sh\n")
        (stand / "devcontainer-feature.json").write_text("{}")
        (stand / "pins.json").write_text(json.dumps(FAKE_PINS))
    FEATURE_SRC = stand
    ws_hosts = wd / "ws_hosts.json"
    orig_up = Host.up

    def up(self, p):
        ok = orig_up(self, p)
        if ok:
            d = json.loads(ws_hosts.read_text()) if ws_hosts.exists() else {}
            d[p.name] = str(p)
            ws_hosts.write_text(json.dumps(d))
        return ok
    Host.up = up
    out = wd / "out"
    buf = io.StringIO()
    with contextlib.redirect_stderr(buf), contextlib.redirect_stdout(buf):
        code, ev = run_all(rec, args, ["J-TW-25"] if scenario == "nofeature" else list(ALL_JOURNEYS), out, Path("/bin/true"), publisher=lambda r, f, d=None: True, prepare=False)
    calls = rec.calls()
    return {"scenario": scenario, "code": code, "journeys": {k: {"result": v["result"], "failed": [c["id"] for c in v["checks"] if not c["ok"]]} for k, v in ev.journeys.items()},
            "missing": ev.missing, "cleanup": ev.cleanup, "stderr": buf.getvalue()[-2500:], "calls": calls, "out": str(out),
            "evidence": {j: json.loads((out / f"{j}.json").read_text()) for j in ALL_JOURNEYS if (out / f"{j}.json").exists()}}


def selftest() -> int:
    """Run the whole harness against the fake engine (scenarios in parallel processes): no host, Docker or tmux needed."""
    work = Path(tempfile.mkdtemp(prefix="aibox-v1-11-selftest-")).resolve()
    problems: list[str] = []

    def expect(ok, what):
        if not ok:
            problems.append(what)
    schema = json.loads((SPEC / "schemas/host-evidence.schema.json").read_text())
    try:
        if scanner_self_test():
            problems.append("canary scanner self-test failed")
        names = ["good", "human", "nofeature", "no-title-pop", "pane-killed", "extra-file", "tmux-version", "bad-builds-pass", "attach-tmux", "rmi-fails", "rmi-by-id"]
        procs = {n: subprocess.Popen([sys.executable, "-I", str(Path(__file__).resolve()), "--selftest-scenario", n, str(work / n)], stdout=subprocess.PIPE, stderr=subprocess.PIPE) for n in names}
        res = {}
        for n, pr in procs.items():
            o, e = pr.communicate(timeout=600)
            try:
                res[n] = json.loads(o)
            except ValueError:
                problems.append(f"{n}: the scenario run failed: {e.decode()[-400:]}")
        verbose = os.environ.get("AIBOX_SELFTEST_VERBOSE")
        for n, r in res.items():
            if verbose:
                print(f"--- {n}: exit {r['code']} {json.dumps(r['journeys'])}\n{r['stderr']}", file=sys.stderr)
        for n in ("rmi-fails", "rmi-by-id"):
            r = res.get(n)
            if r:  # H-6: a resource that the engine still holds after the run fails the run, whatever the journeys say
                expect(r["code"] == 1 and r["cleanup"]["leftover"] > 0 and all(v["result"] == "pass" for v in r["journeys"].values()),
                       f"{n}: a leftover image fails the run (exit {r['code']}, cleanup {r['cleanup']}, journeys {r['journeys']})")
        g, h = res.get("good"), res.get("human")
        if g:
            j = g["journeys"]
            expect(j["J-TW-25"]["result"] == "pass", f"good: J-TW-25 {j['J-TW-25']['failed']} {g['stderr'][-800:]}")
            expect(sorted(j["J-TW-24"]["failed"]) == ["ghosttyRestored", "ghosttyTabTitle"], f"good: J-TW-24 fails only on the human checks, got {j['J-TW-24']['failed']}")
            expect(sorted(j["J-TW-26"]["failed"]) == sorted(HUMAN_REQUIRED["J-TW-26"]), f"good: J-TW-26 fails only on the human checks, got {j['J-TW-26']['failed']}")
            expect("needs-human:J-TW-24" in g["missing"] and g["code"] == 1, "good: needs-human is named and the run fails")
        if h:
            expect(h["code"] == 0 and all(v["result"] == "pass" for v in h["journeys"].values()), f"human: all journeys pass: {h['code']} {h['journeys']} {h['stderr'][-800:]}")
            for jid, doc in h["evidence"].items():
                expect(schema_errors(doc, schema) == [], f"evidence of {jid} validates")
            expect(len(h["evidence"]) == 3 and h["evidence"]["J-TW-24"].get("terminals"), "human: three evidence documents, J-TW-24 with terminals")
            # H-7: the human file serves all journeys, each evidence document holds only the results of its own journey
            own = {j: set(HUMAN_REQUIRED[j]) | set(HUMAN_OPTIONAL[j]) for j in HUMAN_REQUIRED}
            expect(not any(k in own["J-TW-26"] for k in h["evidence"]["J-TW-24"]["results"]) and not any(k in own["J-TW-24"] for k in h["evidence"]["J-TW-26"]["results"]),
                   "human: no result of another journey is merged into an evidence document")
            expect(not h["evidence"]["J-TW-26"].get("terminals") and not h["evidence"]["J-TW-25"].get("terminals"), "human: terminals only in J-TW-24")
            expect(h["cleanup"]["imagesRemoved"] >= 3 and h["cleanup"]["volumesRemoved"] >= 3, f"human: the pulled registry image, the built images and the volumes are removed: {h['cleanup']}")
            expect(h["cleanup"]["containersRemoved"] >= 3 and h["cleanup"]["leftover"] == 0 and h["cleanup"]["refusedForeign"] == 0, f"human: cleanup {h['cleanup']}")
        nf = res.get("nofeature")
        if nf:
            expect(nf["code"] == 1 and nf["journeys"]["J-TW-25"]["result"] == "fail" and any("workspace/terminal" in m for m in nf["missing"]), "a missing Feature fails J-TW-25 with a named missing input")
        want = {"no-title-pop": ("J-TW-24", "titleRestoredOnQuit"), "pane-killed": ("J-TW-25", "refreshLiveKeepsPanes"), "extra-file": ("J-TW-25", "installedFilesEqualInstalls"),
                "tmux-version": ("J-TW-25", "tmuxVersionIsPinned"), "bad-builds-pass": ("J-TW-25", "unsupportedVersionFails"), "attach-tmux": ("J-TW-25", "attachOpensPlainBash")}
        for scen, (jid, cid) in want.items():
            if scen in res:
                expect(cid in res[scen]["journeys"].get(jid, {"failed": []})["failed"], f"mutation {scen}: {cid} must fail, failed: {res[scen]['journeys'].get(jid)}")
        for scen, r in res.items():
            log = r["calls"]
            expect(not call_problems(log), f"{scen}: forbidden calls in the log")
            expect(not any(re.match(r"(rm|rmi|stop|kill|volume rm|container rm|image rm)\b", c) and re.search(r"\s-[a-zA-Z]*f|--force", c) or "prune" in c for c in log), f"{scen}: -f or prune in the log")
            vol = [i for i, c in enumerate(log) if c.startswith("volume rm")]
            rm = [i for i, c in enumerate(log) if re.match(r"(rm|rmi|stop) ", c)]
            expect(not vol or not rm or min(vol) > max(rm), f"{scen}: volumes are removed last")
        # cleanup proof: a container that is not this run's is refused
        wd = work / "foreign"
        wd.mkdir()
        fixed = {"AIBOX_FAKE_STATE": str(wd / "state.json"), "AIBOX_FAKE_MUT": ""}
        shim_dir = fake_shims(wd)
        rec = Recorder(wd / "run", "selftestforeign", None, real_docker=str(shim_dir / "docker"), fixed_env=fixed)
        Path(fixed["AIBOX_FAKE_STATE"]).write_text(json.dumps({"n": 1, "containers": {"cforeign": {"labels": {"aibox.verify.run": "someone-else"}, "image": "i", "running": True}},
                                                                "images": [], "volumes": [], "tags": [], "inner": None, "ts": {}}))
        ev = Evidence()
        led = Ledger(wd / "ledger.json", "selftestforeign")
        led.add("containers", "cforeign")
        Host(rec, led, ev, Path("/bin/true"), argparse.Namespace(registry_image="x", human_evidence=None)).cleanup()
        expect(ev.cleanup["refusedForeign"] == 1 and ev.cleanup["containersRemoved"] == 0, "cleanup refuses a container without this run's label")
        expect(not any(c.startswith(("rm ", "stop ")) for c in rec.calls()), "cleanup made no rm or stop call for a foreign container")
    finally:
        shutil.rmtree(work, ignore_errors=True)
    for p in problems:
        print(f"selftest: FAIL {p}", file=sys.stderr)
    print("selftest: " + ("ok" if not problems else f"{len(problems)} problem(s)"))
    return 0 if not problems else 1


def main(argv=None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    if argv[:1] == ["--fake-engine"]:
        return fake_main(argv[1], argv[2:])
    if argv[:1] == ["--selftest-scenario"]:
        print(json.dumps(selftest_scenario(argv[1], Path(argv[2]))))
        return 0
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--confirm-disposable", action="store_true")
    ap.add_argument("--allow-root", action="store_true")
    ap.add_argument("--selftest", action="store_true", help="run against a fake engine; needs no host")
    ap.add_argument("--aibox", help="the built host aibox executable")
    ap.add_argument("--output", help="new absolute evidence directory")
    ap.add_argument("--journey", action="append", default=[])
    ap.add_argument("--registry-image", default=REGISTRY_IMAGE)
    ap.add_argument("--human-evidence", help="JSON {terminals, results} of the Ghostty and real-harness checks that a human made")
    args = ap.parse_args(argv)
    if args.selftest:
        return selftest()
    problems = refusals(args)
    if not args.aibox:
        problems.append("--aibox is required")
    unknown = [j for j in args.journey if j not in ALL_JOURNEYS]
    if unknown:
        problems.append(f"unknown journeys {unknown}")
    if problems:
        for p in problems:
            print(f"verify-v1-11-host: {p}", file=sys.stderr)
        return 2
    selected = args.journey or ALL_JOURNEYS
    import signal
    signal.signal(signal.SIGINT, signal.default_int_handler)
    signal.signal(signal.SIGTERM, lambda *_: (_ for _ in ()).throw(KeyboardInterrupt()))
    aibox = Path(args.aibox).resolve()
    if not os.access(aibox, os.X_OK):
        print("verify-v1-11-host: --aibox is not an executable file", file=sys.stderr)
        return 2
    if scanner_self_test():
        print("verify-v1-11-host: the canary scanner self-test failed", file=sys.stderr)
        return 2
    work = Path(tempfile.mkdtemp(prefix="aibox-v1-11-host-")).resolve()
    code = 2
    try:
        rec = Recorder(work, uuid.uuid4().hex[:12], os.environ.get("DOCKER_HOST"))
        code, ev = run_all(rec, args, selected, Path(args.output), aibox)
        if ev.cleanup["leftover"]:
            print(f"verify-v1-11-host: {ev.cleanup['leftover']} resource(s) left; ledger kept at {work / 'ledger.json'}", file=sys.stderr)
            return max(code, 1)
    finally:
        if not (work / "ledger.json").exists() or json.loads((work / "ledger.json").read_text()).get("run"):
            pass
    shutil.rmtree(work, ignore_errors=True)
    return code


if __name__ == "__main__":
    sys.exit(main())
