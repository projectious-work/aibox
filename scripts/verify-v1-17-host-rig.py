#!/usr/bin/env python3
"""Real-product rig for the host script of V1-17 (integration, item 6).

`scripts/verify-v1-17-host.py --selftest` proves the host script against a stand-in that its author wrote; it models the author's assumptions.
This rig proves the script's own journey functions j18 and j20 against the real products:

  * the release binaries of this commit (aibox-sidebar, aibox-agent-signal), copied from the package that scripts/v1-05-features.mjs stages,
  * the real install.sh of the Feature workspace/sidebar run as root in a container (the marker, the pins, the snippet),
  * real tmux 3.5a and strace of the gate image, a pseudo-terminal for the client, `docker exec` words through a shim to Podman,
  * stand-ins only for external programs: the harness (`claude`, a link to sleep) and the marker of workspace/terminal (its install.sh cannot run).

A second container without the Feature serves as `--container-without`. Everything the rig creates (two containers) is in a ledger and removed
by name at the end, never forced. The checks that need what a rig does not have are reported as the named gaps they are: `examples_customized_valid`
(needs `aibox up`: a container engine inside the container), `terminal_journeys_unchanged` (needs the evidence of the terminal journeys); J-SB-19 is human.

    python3 scripts/verify-v1-17-host-rig.py --artifacts DIR [--image IMAGE] [--journey J-SB-18 ...] [--variant NAME | --all-variants]

A variant applies one product defect inside the container; the check that belongs to it must fail, and the rig exits 0 only when it does.
Exit status: 0 as just said; 1 a check failed that must pass, or a variant passed; 2 infrastructure (Podman refused, no artifacts).
"""
from __future__ import annotations

import argparse
import importlib.util
import json
import os
import platform
import shutil
import subprocess
import sys
import tempfile
import uuid
from pathlib import Path

HERE = Path(__file__).resolve().parent
_spec = importlib.util.spec_from_file_location("verify_v1_17_host", HERE / "verify-v1-17-host.py")
h17 = importlib.util.module_from_spec(_spec)
sys.modules["verify_v1_17_host"] = h17
_spec.loader.exec_module(h17)

GAPS = {"examples_customized_valid", "terminal_journeys_unchanged"}  # named gaps of the rig, not failures of the product
RIG_JOURNEYS = ["J-SB-18", "J-SB-20"]
HOME = "/root"
REAL = "/usr/local/bin/aibox-sidebar"

# One product defect each, applied as root inside the container: (script, journey, the check that must fail).
VARIANTS = {
    # the snippet binds the keys but the client-attached hook is gone (SB-055)
    "no-attach-hook": ("sed -i '/client-attached/d' /usr/local/share/aibox/sidebar/sidebar.tmux.conf && ! grep -q client-attached /usr/local/share/aibox/sidebar/sidebar.tmux.conf",
                       "J-SB-18", "sidebar_opens_on_attach"),
    # ingest waits for its whole input without a deadline (SB-040)
    "ingest-blocks": (f"mv {REAL} {REAL}.real && printf '%s\\n' '#!/bin/sh' 'case \"$1\" in ingest) cat >/dev/null;; esac' 'exec {REAL}.real \"$@\"' > {REAL} && chmod 755 {REAL}",
                      "J-SB-18", "canary_absent"),
    # ingest keeps its input in a file (SB-044, SB-116)
    "ingest-keeps-payload": (f"mv {REAL} {REAL}.real && printf '%s\\n' '#!/bin/sh' 'case \"$1\" in ingest) tee /root/kept.json | exec {REAL}.real \"$@\";; esac' 'exec {REAL}.real \"$@\"' > {REAL} && chmod 755 {REAL}",
                             "J-SB-18", "canary_absent"),
    # the helper opens a network socket (SB-009)
    "network": (f"mv {REAL} {REAL}.real && printf '%s\\n' '#!/usr/bin/env python3' 'import os, socket, sys' 'try: socket.socket(socket.AF_INET).close()' 'except OSError: pass' 'os.execv(\"{REAL}.real\", [\"{REAL}.real\"] + sys.argv[1:])' > {REAL} && chmod 755 {REAL}",
                "J-SB-18", "no_network_socket"),
    # a collection takes far longer than 50 ms (SB-067)
    "slow-once": (f"mv {REAL} {REAL}.real && printf '%s\\n' '#!/bin/sh' 'case \"$1\" in once) sleep 0.4;; esac' 'exec {REAL}.real \"$@\"' > {REAL} && chmod 755 {REAL}",
                  "J-SB-20", "demo_once_json"),
    # a hidden sidebar keeps its process (SB-066): the pane process ignores its own end
    "survives-hide": (f"mv {REAL} {REAL}.real && printf '%s\\n' '#!/bin/sh' 'case \"$1\" in run) trap \"\" HUP TERM; (while :; do sleep 1; done) & wait;; esac' 'exec {REAL}.real \"$@\"' > {REAL} && chmod 755 {REAL}",
                      "J-SB-20", "hidden_stops_polling"),
}


class Ledger:
    def __init__(self):
        self.containers: list[str] = []

    def cleanup(self):
        for c in reversed(self.containers):
            subprocess.run(["podman", "rm", "-f", c], capture_output=True)  # only the containers this run created, by name
        self.containers = []


def podman(*a, check=True, **kw):
    return subprocess.run(["podman", *a], capture_output=True, text=True, **kw)


def start(ledger: Ledger, image: str, art: Path, name: str) -> bool:
    r = podman("run", "-d", "--name", name, "--network", "none", "--cap-add", "SYS_PTRACE", "-v", f"{art}:{art}:ro", image, "sleep", "7200")
    if r.returncode != 0:
        print(f"verify-v1-17-host-rig: podman refused to start a container: {r.stderr.strip()[:300]}", file=sys.stderr)
        return False
    ledger.containers.append(name)
    return True


def sh(name: str, script: str, timeout=300):
    r = podman("exec", name, "bash", "-c", script, timeout=timeout)
    return r.returncode, r.stdout, r.stderr


def prepare(name: str, art: Path, arch: str, with_feature: bool) -> tuple[bool, str]:
    steps = [f"install -m 755 {art}/bin/aibox-agent-signal-linux-{arch} /usr/local/bin/aibox-agent-signal", "ln -sf /usr/bin/sleep /usr/local/bin/claude",
             "mkdir -p /root/project/.devcontainer /root/.tmux /usr/local/share/aibox/terminal /usr/local/share/aibox/1.0.0/terminal",
             # the marker of workspace/terminal, which install.sh of the sidebar does not need and the rig cannot install (a stand-in, said above)
             "printf '{\"featureVersion\":\"1.0.0\",\"configPath\":\"/root/project/.devcontainer/devcontainer.json\",\"assetRoot\":\"/usr/local/share/aibox/1.0.0/terminal/\",\"items\":[]}\\n' > /usr/local/share/aibox/terminal/feature.json"]
    definition = {"name": "rig", "image": "debian:13", "customizations": {"aibox": {"workspace": {"sidebar": {"enabled": True}}}}}
    steps.append(f"printf '%s' '{json.dumps(definition)}' > /root/project/.devcontainer/devcontainer.json")
    if with_feature:
        pkg = next(art.glob("stage/*/sidebar"), None)
        if pkg is None:
            return False, "no staged package"
        steps.append(f"cd {pkg} && VERSION=1.0.0 sh install.sh")
    code, out, err = sh(name, " && ".join(steps))
    return code == 0, (out + err)[-400:]


def run_journeys(ledger: Ledger, selected, variant: str | None, args, with_name: str, without_name: str):
    env = h17.Env(["docker", "exec", "-i", with_name], {"HOME": HOME})
    env_without = h17.Env(["docker", "exec", "-i", without_name], {}, strace=None)
    h17.SOCK = f"{HOME}/.tmux/aibox.sock"
    ctx = h17.Ctx(argparse.Namespace(soak_seconds=args.soak_seconds, container=with_name, terminal_evidence=None, human_evidence=None, up_evidence_ok=lambda: False))
    ctx.up_equal = lambda: False  # the named gap
    out = Path(tempfile.mkdtemp(prefix="aibox-v1-17-rig-out-"))
    tmux_v = (env.run(["tmux", "-V"])[1].split() or ["tmux", "0.0"])[-1]
    h17.run_all(env, env_without, ctx, selected, out, tmux_v)
    res = {}
    for jid in selected:
        doc = json.loads((out / f"{jid}.json").read_text())
        res[jid] = {r["check"]: r["passed"] for r in doc["results"]}
    return res, out


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--artifacts", required=True)
    ap.add_argument("--image", default="localhost/aibox-docs-build:v112")
    ap.add_argument("--journey", action="append", default=[])
    ap.add_argument("--variant")
    ap.add_argument("--all-variants", action="store_true")
    ap.add_argument("--soak-seconds", type=int, default=20)
    args = ap.parse_args(argv)
    art = Path(args.artifacts).resolve()
    arch = {"x86_64": "amd64", "aarch64": "arm64", "arm64": "arm64"}.get(platform.machine())
    if not (art / "bin").is_dir() or arch is None:
        print("verify-v1-17-host-rig: --artifacts holds no bin/ (run scripts/verify-v1-17-host-rig.sh), or the architecture is not supported", file=sys.stderr)
        return 2
    selected = args.journey or RIG_JOURNEYS
    if any(j not in RIG_JOURNEYS for j in selected):
        print(f"verify-v1-17-host-rig: the rig runs {RIG_JOURNEYS} only (J-SB-19 is a human step)", file=sys.stderr)
        return 2
    variants = list(VARIANTS) if args.all_variants else ([args.variant] if args.variant else [None])
    if any(v not in VARIANTS and v is not None for v in variants):
        print(f"verify-v1-17-host-rig: unknown variant; known: {sorted(VARIANTS)}", file=sys.stderr)
        return 2
    code = 0
    ledger = Ledger()
    shim = Path(tempfile.mkdtemp(prefix="aibox-v1-17-rig-shim-"))  # the host script's `docker exec` words, run by Podman
    (shim / "docker").write_text('#!/bin/sh\nexec podman "$@"\n')
    (shim / "docker").chmod(0o755)
    os.environ["PATH"] = f"{shim}:{os.environ['PATH']}"
    try:
        for variant in variants:
            sel = [VARIANTS[variant][1]] if variant else selected
            tag = uuid.uuid4().hex[:8]
            a, b = f"aibox-v117-rig-{tag}-with", f"aibox-v117-rig-{tag}-without"
            if not (start(ledger, args.image, art, a) and start(ledger, args.image, art, b)):
                return 2
            ok, why = prepare(a, art, arch, True)
            ok2, why2 = prepare(b, art, arch, False)
            if not (ok and ok2):
                print(f"verify-v1-17-host-rig: container preparation failed: {why} {why2}", file=sys.stderr)
                return 1
            if variant:
                c, o, e = sh(a, VARIANTS[variant][0])
                if c != 0:
                    print(f"verify-v1-17-host-rig: variant {variant} could not be applied: {o}{e}", file=sys.stderr)
                    return 2
            res, out = run_journeys(ledger, sel, variant, args, a, b)
            if variant:
                _s, jid, check = VARIANTS[variant]
                failed = check in res[jid] and not res[jid][check]
                print(f"variant {variant}: check {check} {'FAILED as it must' if failed else 'PASSED (the defect went unnoticed)'}; evidence {out}")
                code = code or (0 if failed else 1)
            else:
                for jid, checks in res.items():
                    bad = sorted(c for c, p in checks.items() if not p and c not in GAPS)
                    gaps = sorted(c for c, p in checks.items() if not p and c in GAPS)
                    print(f"{jid}: {sum(checks.values())}/{len(checks)} checks pass; failed: {bad or 'none'}; named gaps: {gaps or 'none'}; evidence {out}")
                    code = code or (1 if bad else 0)
            ledger.cleanup()
    finally:
        ledger.cleanup()
        shutil.rmtree(shim, ignore_errors=True)
    return code


if __name__ == "__main__":
    sys.exit(main())
