#!/usr/bin/env python3
"""Real-product rig for the host script of V1-12 (round 2 verification, F1).

`scripts/verify-v1-12-host.py --selftest` proves the host script against a stand-in that the script's author wrote; it models the
author's assumptions. This rig proves the script's own journey methods j30, j31, j32, j35 and j36 against the real product:

  * the release binaries of this commit (aibox, aibox-tmux, aibox-agent-signal, aibox-status, aibox-theme),
  * the real install.sh of the Feature workspace/theme (pinned Starship, profile.d, init, the marked bashrc block, the marker),
  * the files of the Feature workspace/terminal (profile.d, binaries, marker; its pins are not verified yet, so its install.sh cannot run),
  * real tmux and real Starship, the user `aibox` without sudo, a pty for every shell probe, `docker exec -it ... bash` for the recovery entry;
  * stand-ins only for the external programs: yazi, lnav, claude, codex, lazygit and the tmux plugins.

The engine is Podman, rootless, with the project directory bind-mounted: the same `docker exec` words as the host script, through a shim.
Nothing outside the container is changed; everything the rig creates (one container per `up`, one volume, one image tag) is in a ledger
and removed at the end by name, never forced.

    python3 scripts/verify-v1-12-host-rig.py --artifacts DIR [--journey J-TH-31 ...] [--variant NAME] [--keep-image]
    python3 scripts/verify-v1-12-host-rig.py --artifacts DIR --all-variants

`--artifacts DIR` holds bin/ and stage/ as scripts/host-rig-v1-12/build-binaries.sh writes them (scripts/verify-v1-12-host-rig.sh does both).
With no variant every selected journey must pass its checks (a journey with a named gap is reported `incomplete`, as the host script does).
A variant applies one product defect inside the container (the reviewer's broken product variants of round 2); the check that belongs to it
must fail, and the rig exits 0 only when it does. Exit status: 0 as just said; 1 a check failed that must pass, or a variant passed; 2 infrastructure.
"""

from __future__ import annotations

import argparse
import importlib.util
import json
import os
import shutil
import subprocess
import sys
import tempfile
import uuid
from pathlib import Path

HERE = Path(__file__).resolve().parent
_spec = importlib.util.spec_from_file_location("verify_v1_12_host", HERE / "verify-v1-12-host.py")
h12 = importlib.util.module_from_spec(_spec)
sys.modules["verify_v1_12_host"] = h12
_spec.loader.exec_module(h12)
v11 = h12.v11
REPO = v11.REPO
IMAGE_TAG = "localhost/aibox-v112-rig:run"
RIG_JOURNEYS = ["J-TH-30", "J-TH-31", "J-TH-32", "J-TH-35", "J-TH-36"]

# One product defect each, applied as root inside the container: (command, journey, the check that must fail).
VARIANTS = {
    # the bashrc block without its TMUX guard: the recovery shell then runs the init (TH-103)
    "no-tmux-guard": ("sed -i 's/^if \\[ -n \"${TMUX-}\" \\] \\&\\& \\[ -r /if [ -r /' /etc/bash.bashrc && ! grep -q 'TMUX-' /etc/bash.bashrc",
                      "J-TH-36", "recoveryShellQuietHealthy"),
    # the init never re-reads the generation at a prompt (TH-054): a shell that was open stays on the old theme
    "no-resource-at-prompt": ("sed -i '/PROMPT_COMMAND=/d' /usr/local/share/aibox/1.0.0/theme/init.sh && ! grep -q 'PROMPT_COMMAND=' /usr/local/share/aibox/1.0.0/theme/init.sh",
                              "J-TH-31", "openShellFollowsAtNextPrompt"),
    # YAZI_CONFIG_HOME is set but not exported (TW-291)
    "yazi-not-exported": ("sed -i '/^      export YAZI_CONFIG_HOME$/d' /etc/profile.d/aibox-tmux.sh && ! grep -q 'export YAZI_CONFIG_HOME' /etc/profile.d/aibox-tmux.sh",
                          "J-TH-31", "yaziConfigHomeExportedToGenerated"),
}


class RigHost(h12.ThemeHost):
    """ThemeHost on a Podman container instead of a Dev Container: only the container lifecycle differs; every journey method is the host script's own."""

    context: Path
    variant: str | None = None

    def ensure_publish(self) -> bool:
        return True

    def up(self, p: Path) -> bool:
        """Start (or, after a rebuild, restart) the container of the project with the home directory on a volume (it outlasts a rebuild)."""
        if self.cid:
            self.docker("stop", "-t", "2", self.cid)
            self.docker("rm", self.cid)
            self.cid = None
        wd = f"/workspaces/{p.name}"
        home = f"aibox-rig-{self.rec.run_id}-home"
        self.ledger.add("volumes", home)
        cp = self.docker("run", "-d", "--label", f"aibox.verify.run={self.rec.run_id}", "--userns=keep-id:uid=1000,gid=1000", "--user", "aibox",
                         "-v", f"{p}:{wd}", "-v", f"{home}:/home/aibox", "-w", wd, self.image or IMAGE_TAG)
        if cp.returncode != 0:
            print(cp.stderr.decode(errors="replace")[-600:], file=sys.stderr)
            return False
        self.cid = cp.stdout.decode().strip()
        self.ledger.add("containers", self.cid)
        self.wd, self.project = wd, p
        if self.variant:
            cp = self.probe("variant", VARIANTS[self.variant][0], user="root")
            if cp.returncode != 0:
                raise v11.Infrastructure(f"the variant {self.variant} could not be applied: {cp.stdout.decode(errors='replace')[-300:]}")
        return True

    def build(self, p: Path, tag: str):
        """The rebuild of J-TH-32: the image is built again from the same context (cached layers), and the container is made anew by up()."""
        cp = self.docker("build", "-t", IMAGE_TAG, str(self.context), timeout=1800)
        self.image = IMAGE_TAG
        return cp

    def cleanup(self):
        for c in list(self.ledger.containers):
            label = self.docker("inspect", "-f", '{{index .Config.Labels "aibox.verify.run"}}', c).stdout.decode().strip()
            if label != self.rec.run_id:
                continue
            self.docker("stop", "-t", "2", c)
            if self.docker("rm", c).returncode == 0:
                self.ev.cleanup["containersRemoved"] += 1
        for v in list(self.ledger.volumes):
            if self.docker("volume", "rm", v).returncode == 0:
                self.ev.cleanup["volumesRemoved"] += 1
        left = self.docker("ps", "-a", "-q", "--filter", f"label=aibox.verify.run={self.rec.run_id}").stdout.split()
        self.ev.cleanup["leftover"] = len(left)


def ensure_image(context: Path, art: Path) -> None:
    for name in ("stage", "bin"):
        if not (art / name).is_dir():
            raise v11.Infrastructure(f"{art / name} is missing: run scripts/host-rig-v1-12/build-binaries.sh")
    if context.exists():
        shutil.rmtree(context)
    context.mkdir(parents=True)
    shutil.copytree(art / "stage", context / "stage")
    shutil.copytree(HERE / "host-rig-v1-12" / "standins", context / "standins")
    shutil.copy(HERE / "host-rig-v1-12" / "Containerfile", context / "Containerfile")
    cp = subprocess.run(["podman", "build", "-t", IMAGE_TAG, str(context)], capture_output=True, timeout=1800)
    if cp.returncode != 0:
        raise v11.Infrastructure("podman build failed: " + cp.stderr.decode(errors="replace")[-800:])


def run_rig(art: Path, journeys: list[str], variant: str | None, work: Path, context: Path) -> dict:
    v11.PAUSE_SCALE = 1.0
    # the engine keeps its storage under the real HOME and its sockets under XDG_RUNTIME_DIR; the recorder's allowlisted environment would hide both
    keep = {k: os.environ[k] for k in ("HOME", "XDG_RUNTIME_DIR", "XDG_DATA_HOME", "XDG_CONFIG_HOME", "CONTAINERS_CONF", "CONTAINERS_STORAGE_CONF") if k in os.environ}
    rec = v11.Recorder(work, uuid.uuid4().hex[:12], None, real_docker=shutil.which("podman"), fixed_env=keep)
    ev = v11.Evidence()
    ledger = v11.Ledger(work / "ledger.json", rec.run_id)
    host = RigHost(rec, ledger, ev, Path("/bin/true"), argparse.Namespace(human_evidence=None, registry_image=""))
    host.gaps, host.human_docs, host.context, host.variant, host.image = {}, {}, context, variant, IMAGE_TAG
    host.diag_dir = work / "diagnostics"
    host.before = {"containers": set(), "images": set(), "volumes": set()}
    stderr_note = ""
    try:
        for jid in journeys:
            try:
                getattr(host, h12.JOURNEY_METHODS[jid])()
            except Exception as exc:  # noqa: BLE001
                print(f"{jid}: {type(exc).__name__}: {exc}", file=sys.stderr)
                ev.fail(jid)
            if not ev.journeys.get(jid, {}).get("checks"):
                ev.check(jid, "noCheckRan", False)
            if host.gaps.get(jid) and ev.journeys[jid]["result"] == "pass":
                ev.journeys[jid]["result"] = "incomplete"
    finally:
        try:
            host.cleanup()
        except Exception as exc:  # noqa: BLE001
            stderr_note = f"cleanup: {exc}"
            ev.cleanup["leftover"] += 1
    problems = v11.call_problems(rec.calls())
    return {"journeys": {k: {"result": v["result"], "failed": [c["id"] for c in v["checks"] if not c["ok"]], "checks": [c["id"] for c in v["checks"]]} for k, v in ev.journeys.items()},
            "gaps": host.gaps, "cleanup": ev.cleanup, "forbiddenCalls": problems, "note": stderr_note, "diagnostics": str(host.diag_dir)}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--artifacts", required=True)
    ap.add_argument("--journey", action="append", default=[])
    ap.add_argument("--variant", choices=sorted(VARIANTS))
    ap.add_argument("--all-variants", action="store_true")
    ap.add_argument("--keep-work", action="store_true")
    args = ap.parse_args(argv)
    unknown = [j for j in args.journey if j not in RIG_JOURNEYS]
    if unknown:
        print(f"verify-v1-12-host-rig: unknown or human journeys {unknown}; the rig runs {RIG_JOURNEYS}", file=sys.stderr)
        return 2
    if not shutil.which("podman"):
        print("verify-v1-12-host-rig: podman is not available; no other engine is tried", file=sys.stderr)
        return 2
    art = Path(args.artifacts).resolve()
    top = Path(tempfile.mkdtemp(prefix="aibox-v1-12-rig-")).resolve()
    code = 0
    try:
        try:
            ensure_image(top / "context", art)
        except v11.Infrastructure as exc:
            print(f"verify-v1-12-host-rig: {exc}", file=sys.stderr)
            return 2
        runs = [(None, args.journey or RIG_JOURNEYS)]
        if args.all_variants:
            runs = [(n, [VARIANTS[n][1]]) for n in sorted(VARIANTS)]
        elif args.variant:
            runs = [(args.variant, [VARIANTS[args.variant][1]])]
        for variant, journeys in runs:
            res = run_rig(art, journeys, variant, top / f"work-{variant or 'product'}", top / "context")
            for jid, j in res["journeys"].items():
                print(f"{variant or 'product'}: {jid} {j['result']} ({len(j['checks'])} checks, failed: {', '.join(j['failed']) or 'none'})")
            print(json.dumps({"variant": variant, **res}))
            if res["forbiddenCalls"] or res["cleanup"]["leftover"]:
                code = max(code, 2)
            if variant is None:
                bad = {k: v["failed"] for k, v in res["journeys"].items() if v["result"] not in ("pass", "incomplete")}
                if bad:
                    print(f"RIG FAILED: checks of the real product failed: {bad}", file=sys.stderr)
                    code = max(code, 1)
            else:
                _, jid, cid = VARIANTS[variant]
                j = res["journeys"].get(jid, {"checks": [], "failed": []})
                if cid not in j["checks"] or cid not in j["failed"]:
                    print(f"RIG FAILED: variant {variant}: {cid} did not fail in {jid} (ran: {cid in j['checks']}, failed: {j['failed']})", file=sys.stderr)
                    code = max(code, 1)
                else:
                    print(f"variant {variant}: {cid} fails as it must")
    finally:
        if not args.keep_work:
            shutil.rmtree(top, ignore_errors=True)
        subprocess.run(["podman", "rmi", IMAGE_TAG], capture_output=True)
    print("rig ok" if code == 0 else f"rig exit {code}")
    return code


if __name__ == "__main__":
    sys.exit(main())
