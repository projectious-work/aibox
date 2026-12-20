#!/usr/bin/env python3
"""Real-product rig for the host script of V1-13 (workspace-preview@v3): the journey methods of scripts/verify-v1-13-host.py against
the real products in rootless Podman containers (precedent: scripts/verify-v1-12-host-rig.py).

`scripts/verify-v1-13-host.py --selftest` proves the script against a stand-in that its author wrote. This rig runs the script's own
methods `j30` to `j38` (Feature install, corpus, fallbacks, isolation, clipboard, LaTeX, sidecar, in-container preview, refresh of the demo) against:

  * the release binaries of this commit (aibox, aibox-tmux, aibox-agent-signal, aibox-status and the four preview executables),
  * the real install.sh of workspace/preview from the staged package, with the committed pins.json (verified digests) and its SHA256SUMS,
  * the files and the marker of workspace/terminal (its pins are unverified, so its install.sh cannot run:
    scripts/host-rig-v1-12/standins/install-terminal.sh installs the same files from the same package; the Yazi version of its marker is
    26.9.1, the real Yazi of the gate image is installed),
  * real tmux, real Yazi 26.9.1, the user `aibox` without sudo;
  * stand-ins only for lnav, claude, codex and lazygit and the tmux plugins.

No catalog tool Feature (glow, resvg, TeX Live, ...) and no Dev Container CLI is available: the container is made from a generated
Containerfile that installs the Features of the request in order, a Debian 12 base or a corrupted SHA256SUMS makes the image build fail as
a Dev Container build does. Where a catalog tool Feature is selected, Debian packages with the same programs stand in for it when Debian has
them (sqlite3, 7z, poppler, chafa, rsvg-convert, latexmk with pdflatex and lualatex); every check that still needs a tool that no package provides
is a NAMED GAP (GAP_CHECKS): the journey is then `incomplete`, never `pass`, and a gap check must be one that fails only for want of the tool.
Every journey of J-PV-30 to J-PV-38 runs; for each one product defect (VARIANTS) a named runnable check must fail.

    python3 scripts/verify-v1-13-host-rig.py --artifacts DIR [--journey J-PV-30 ...] [--variant NAME | --all-variants]

Everything the rig creates (containers, one volume per run, image tags) is in a ledger and removed by name at the end, never forced.
Exit status: 0 the product passes every check that must pass and every variant fails its named check; 1 a check failed that must pass or a
variant passed; 2 infrastructure (also: Podman refused something, the rig then tries no other way).
"""

from __future__ import annotations

import argparse
import hashlib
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
_spec = importlib.util.spec_from_file_location("verify_v1_13_host", HERE / "verify-v1-13-host.py")
h13 = importlib.util.module_from_spec(_spec)
sys.modules["verify_v1_13_host"] = h13
_spec.loader.exec_module(h13)
v11 = h13.v11
REPO = v11.REPO
RIG_JOURNEYS = [f"J-PV-{n}" for n in range(30, 39)]
TAG_PREFIX = "localhost/aibox-v113-rig"
FEATURE_ORDER = ["workspace/terminal", "workspace/preview"]
CORE = "/usr/local/share/aibox/1.0.0/preview"

def WRAP(name: str, body: str) -> str:
    """Replace /usr/local/bin/NAME by a script that runs the original (kept as NAME.real) and changes its behaviour as `body` says."""
    return f"mv /usr/local/bin/{name} /usr/local/bin/{name}.real && printf '#!/bin/sh\\n%s\\n' '{body}' > /usr/local/bin/{name} && chmod 755 /usr/local/bin/{name}"


# One product defect each, applied as root inside the container that has both Features: (command, journey, the check that must fail).
VARIANTS = {
    # the Vim block is written twice (PV-090, "once")
    "vim-block-twice": ("cp /etc/vim/vimrc.local /tmp/v.orig && cat /tmp/v.orig >> /etc/vim/vimrc.local", "J-PV-30", "vimBlockExactlyOnce"),
    # the marker lost its yaziPin (PV-012, PV-073)
    "marker-no-yazipin": ("sed -i '/\"yaziPin\"/d' /usr/local/share/aibox/preview/feature.json && ! grep -q yaziPin /usr/local/share/aibox/preview/feature.json", "J-PV-30", "markerHasAssetRootAndYaziPin"),
    # the Feature wrote below the home directory (PV-073)
    "writes-yazi-config": ("install -d -o aibox -g aibox /home/aibox/.config/yazi && echo x > /home/aibox/.config/yazi/yazi.toml && chown aibox /home/aibox/.config/yazi/yazi.toml", "J-PV-30", "noHomeFileWrittenByFeature"),
    # an executable that prints another version (PV-012)
    "wrong-version": ("printf '#!/bin/sh\\necho aibox-tex 0.0.1\\n' > /usr/local/bin/aibox-tex", "J-PV-30", "versionAiboxTex"),
    # an asset changed after the install: the checksum fails and the part is skipped (PV-074)
    "asset-tampered": (f"echo '-- tampered' >> {CORE}/yazi/plugins/aibox-preview.yazi/main.lua", "J-PV-38", "generationHoldsYaziAssets"),
    # another Yazi than the pin (PV-074)
    "yazi-version-differs": ("printf '#!/bin/sh\\necho \"Yazi 25.1.1 (abc 2025-01-01)\"\\n' > /usr/local/bin/yazi", "J-PV-38", "generationHoldsYaziAssets"),
    # the archive preview lists no entry (PV-040)
    "archive-lists-nothing": (WRAP("aibox-preview", 'exec /usr/local/bin/aibox-preview.real "$@" | sed "s#inner/one.txt#-#g"'), "J-PV-31", "archiveShowsEntries"),
    # tool_missing without the Feature id (PV-006)
    "tool-missing-without-feature": (WRAP("aibox-preview", 'exec /usr/local/bin/aibox-preview.real "$@" | sed "s/\\"feature\\"/\\"feat\\"/g"'), "J-PV-32", "toolMissingNamesFeatures"),
    # the socket filter is never installed and nothing reports it (PV-052)
    "filter-not-installed": (WRAP("aibox-preview", 'if [ "$1" = sandbox-exec ]; then shift; exec /usr/local/bin/aibox-preview.real sandbox-exec --no-filter "$@"; fi; exec /usr/local/bin/aibox-preview.real "$@"'), "J-PV-33", "networkFilterOrFindingReported"),
    # aibox-copy without a terminal and without tmux exits 0 (PV-094)
    "copy-exits-zero": (WRAP("aibox-copy", '/usr/local/bin/aibox-copy.real "$@"; rc=$?; [ $rc -eq 4 ] && exit 0; exit $rc'), "J-PV-34", "noTerminalNoTmuxExit4"),
    # the engine runs with shell escape although aibox-tex passes -no-shell-escape (PV-130)
    "shell-escape-allowed": ("printf '#!/bin/sh\\nargs=\"\"\\nfor a in \"$@\"; do [ \"$a\" = -no-shell-escape ] && a=-shell-escape; args=\"$args $a\"; done\\nexec /usr/bin/latexmk $args\\n' > /usr/local/bin/latexmk && chmod 755 /usr/local/bin/latexmk", "J-PV-35", "shellEscapeRefusedByAiboxTex"),
    # the sidecar runs as root (PV-172): applied where the sidecar is started (RigHost.sidecar_run)
    "sidecar-as-root": ("true", "J-PV-36", "userIs65532"),
    # the in-container preview listens on every address (PV-174)
    "preview-binds-all": (WRAP("aibox-pdf-server", 'exec /usr/local/bin/aibox-pdf-server.real $(echo "$@" | sed "s/127.0.0.1/0.0.0.0/")'), "J-PV-37", "listensOnLoopbackOnly"),
}


# What the stand-in packages cannot run: check id -> why (the check fails here only for want of the tool). A check outside this table that fails on the
# real product fails the rig.
GAP_CHECKS: dict[str, dict[str, str]] = {
    "J-PV-36": {"browserShowsPdfAndReloads": "needs a human at a browser (recorded as unverified until V1-22)",
                "answersOnLoopback": "rootless Podman in this environment does not publish ports (no usable port forwarder)", "otherAddressFound": "the rig host has no second address",
                "wrongHostGets403": "same: the published port cannot be reached", "rebindingNameGets403": "same: the published port cannot be reached",
                "crossSiteGets403": "same: the published port cannot be reached", "samePublishedPortFails": "same: nothing binds the published port",
                "upWithoutApprovalRefused": "needs the real aibox CLI and a Dev Container engine, which the rig does not have",
                "documentPdfIsServed": "same: the published port cannot be reached", "viewerPageIsServed": "same: the published port cannot be reached",
                "secondProjectOnAnotherPortStarts": "same: the published port cannot be reached", "revisionEventAfterABuildWhileConnected": "same: the published port cannot be reached"},
    "J-PV-37": {"clientForwardsPort": "needs a client that implements port forwarding (recorded as unverified until V1-22)"},
    "J-PV-31": {"videoAndAudioMade": "no ffmpeg in the stand-in packages", "everyFormatRendered": "no glow, bat or resvg: those formats end in the built-in fallback",
                "upperCaseRouted": "no glow or bat: upper-case names end in the built-in fallback"},
}
# Debian packages that stand in for the catalog tool Features of a request (same programs where Debian has them)
STAND_INS = {
    "preview/archive/all": ["p7zip-full", "chafa", "librsvg2-bin", "poppler-utils", "sqlite3"],
    "preview/enhanced/all": [],
    "data/preview/all": ["sqlite3"],
    "latex/recommended": ["latexmk", "texlive-latex-base", "poppler-utils"],
    "latex/fonts": ["texlive-luatex"],
}


class RigHost(h13.PvHost):
    """PvHost on Podman containers made from generated Containerfiles: only the container lifecycle differs; every journey method is the script's own."""

    context: Path
    variant: str | None = None
    registry_bad = "bad"

    def __init__(self, *a, **kw):
        super().__init__(*a, **kw)
        self.registry = "good"
        self.tags: list[str] = []
        self.gaps: dict = {}
        self.art: Path = Path()
        self.registry_started = False

    def gap(self, jid: str, what: str) -> None:
        self.gaps.setdefault(jid, []).append(what)

    def demo_tools(self, J: str, ex: Path) -> None:
        self.gap(J, "the rendering of docs/diagram.svg, the TeX builds and the browser preview need the catalog tool Features (resvg, TeX Live) and the sidecar service: not in the rig")

    def runtime_bins(self) -> Path:
        return self.art / "bin"

    def ensure_publish(self) -> bool:
        return True

    def sidecar_run(self, name, port, image, cache, *, extra=None):
        if self.variant == "sidecar-as-root":
            return self.docker("run", "-d", "--name", name, "--label", f"aibox.verify.run={self.rec.run_id}", "--read-only", "--user", "0:0", "--cap-drop", "ALL",
                               "--security-opt", "no-new-privileges", "--memory", "128m", "--pids-limit", "64", "-v", f"{cache}:/preview:ro", "-p", f"127.0.0.1:{port}:8765", image,
                               "serve", "--root", "/preview", "--port", "8765", "--bind", "0.0.0.0")
        return super().sidecar_run(name, port, image, cache, extra=extra)

    def docker(self, *a, **kw):
        # Podman does not treat localhost as an insecure registry as Docker does: the test registry speaks plain HTTP
        if a and a[0] == "pull":
            a = ("pull", "--tls-verify=false", *a[1:])
        return super().docker(*a, **kw)

    def sidecar_image(self, J):
        if not self.registry_started:
            self.start_registry()
            self.registry_started = True
        return super().sidecar_image(J)

    def publish_real(self, registry, ids, features_dir=None):
        return True  # the corrupted package is made in image_for() (SHA256SUMS of the staged preview package, first line)

    def project_dir(self, name: str, features: dict, aibox: dict, registry: str | None = None) -> Path:
        dst = self.rec.work / f"project-{name}"
        (dst / ".devcontainer").mkdir(parents=True, exist_ok=True)
        (dst / ".devcontainer" / "devcontainer.json").write_text(json.dumps({"name": name, "features": {k: {} for k in features}, "registry": registry or self.registry}, indent=2))
        return dst

    # -- images
    def image_for(self, features: list[str], *, base: str = "docker.io/library/debian:trixie-slim", corrupt: bool = False) -> subprocess.CompletedProcess:
        ids = [f for f in FEATURE_ORDER if f in features]
        key = hashlib.sha256(json.dumps([ids, sorted(f for f in features if f in STAND_INS), base, corrupt]).encode()).hexdigest()[:12]
        tag = f"{TAG_PREFIX}:{key}"
        ctx = self.context
        lines = [f"FROM {base}", "ENV DEBIAN_FRONTEND=noninteractive"]
        if "docker.io/library/debian:trixie-slim" == base:
            extra = sorted({pkg for feat, pkgs in STAND_INS.items() if feat in features for pkg in pkgs})
            lines.append("RUN apt-get update && apt-get install -y --no-install-recommends tmux bash util-linux procps curl ca-certificates git unzip xz-utils python3 iproute2 "
                         + " ".join(extra) + " && rm -rf /var/lib/apt/lists/*")
        lines += ["RUN useradd -m -s /bin/bash -u 1000 aibox && mkdir -p /workspaces && chown aibox:aibox /workspaces"]
        if "workspace/terminal" in ids:
            lines += ["COPY stage/namespace-1/terminal /opt/features/terminal", "COPY standins/ /opt/standins/",
                      "RUN sh /opt/standins/install-terminal.sh /opt/features/terminal",
                      "COPY yazi /usr/local/bin/yazi",
                      "RUN install -m 0755 /opt/standins/lnav /usr/local/bin/lnav && for t in claude codex lazygit; do install -m 0755 /opt/standins/tool /usr/local/bin/$t; done"]
        if "workspace/preview" in ids:
            src = "stage-corrupt" if corrupt else "stage"
            lines += [f"COPY {src}/namespace-1/preview /opt/features/preview",
                      "RUN cd /opt/features/preview && AIBOX_FEATURE_ID=workspace/preview VERSION=1.0.0 sh ./install.sh"]
        lines += ["RUN rm -rf /opt/features", "USER aibox", "WORKDIR /home/aibox", 'CMD ["sleep", "infinity"]']
        (ctx / f"Containerfile.{key}").write_text("\n".join(lines) + "\n")
        self.ledger.add("tags", tag)
        self.tags.append(tag)
        cp = self.docker("build", "-t", tag, "-f", str(ctx / f"Containerfile.{key}"), str(ctx), timeout=1800)
        cp.stdout = (cp.stdout or b"") + (cp.stderr or b"")  # the Dev Container build reports the installer's words on one stream
        cp.tag = tag  # type: ignore[attr-defined]
        return cp

    def container(self, name: str, features: dict, aibox: dict | None = None, image: str | None = None) -> bool:
        cp = self.image_for(list(features))
        if cp.returncode != 0:
            print(cp.stdout.decode(errors="replace")[-600:], file=sys.stderr)
            return False
        return self.run_image(cp.tag, name, apply_variant=set(features) >= {"workspace/terminal", "workspace/preview"})  # type: ignore[attr-defined]

    def build(self, p: Path, tag: str):
        doc = json.loads((p / ".devcontainer" / "devcontainer.json").read_text())
        base = doc.get("image") or "docker.io/library/debian:trixie-slim"
        if not base.startswith("docker.io/"):
            base = "docker.io/library/" + base
        return self.image_for(list(doc["features"]), base=base, corrupt=doc.get("registry") == self.registry_bad)

    def run_image(self, tag: str, name: str, apply_variant: bool = False) -> bool:
        if self.cid:
            self.docker("stop", "-t", "2", self.cid)
            self.docker("rm", self.cid)
            self.cid = None
        wd = f"/workspaces/{name}"
        home = f"aibox-rig13-{self.rec.run_id}-{name}"
        self.ledger.add("volumes", home)
        cp = self.docker("run", "-d", "--label", f"aibox.verify.run={self.rec.run_id}", "--userns=keep-id:uid=1000,gid=1000", "--user", "aibox",
                         "-v", f"{home}:/home/aibox", "-w", "/home/aibox", tag)
        if cp.returncode != 0:
            print(cp.stderr.decode(errors="replace")[-600:], file=sys.stderr)
            return False
        self.cid = cp.stdout.decode().strip()
        self.ledger.add("containers", self.cid)
        self.wd = "/home/aibox"
        if self.variant and apply_variant:
            cp = self.probe("variant", VARIANTS[self.variant][0], user="root")
            if cp.returncode != 0:
                raise v11.Infrastructure(f"the variant {self.variant} could not be applied: {cp.stdout.decode(errors='replace')[-300:]}")
        return True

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
        for t in self.tags:
            self.docker("rmi", t)
        left = self.docker("ps", "-a", "-q", "--filter", f"label=aibox.verify.run={self.rec.run_id}").stdout.split()
        self.ev.cleanup["leftover"] = len(left)


def prepare_context(art: Path, ctx: Path) -> None:
    for name in ("stage", "bin", "yazi"):
        if not (art / name).exists():
            raise v11.Infrastructure(f"{art / name} is missing: run scripts/host-rig-v1-13/build-binaries.sh")
    if ctx.exists():
        shutil.rmtree(ctx)
    ctx.mkdir(parents=True)
    shutil.copytree(art / "stage", ctx / "stage")
    shutil.copytree(art / "stage", ctx / "stage-corrupt")
    sums = ctx / "stage-corrupt/namespace-1/preview/SHA256SUMS"
    lines = sums.read_text().splitlines()
    at = next(i for i, ln in enumerate(lines) if ln.endswith("  pins.json"))  # a file of every architecture
    lines[at] = "0" * 64 + lines[at][64:]
    sums.write_text("\n".join(lines) + "\n")
    shutil.copy(art / "yazi", ctx / "yazi")
    shutil.copytree(HERE / "host-rig-v1-12" / "standins", ctx / "standins")
    inst = ctx / "standins" / "install-terminal.sh"
    text = inst.read_text().replace("yazi_version=25.5.31", "yazi_version=26.9.1")
    assert "yazi_version=26.9.1" in text
    inst.write_text(text)


def run_rig(art: Path, journeys: list[str], variant: str | None, work: Path, ctx: Path) -> dict:
    v11.PAUSE_SCALE = 1.0
    keep = {k: os.environ[k] for k in ("HOME", "XDG_RUNTIME_DIR", "XDG_DATA_HOME", "XDG_CONFIG_HOME", "CONTAINERS_CONF", "CONTAINERS_STORAGE_CONF") if k in os.environ}
    rec = v11.Recorder(work, uuid.uuid4().hex[:12], None, real_docker=shutil.which("podman"), fixed_env=keep)
    ev = h13.PvEvidence()
    ledger = v11.Ledger(work / "ledger.json", rec.run_id)
    host = RigHost(rec, ledger, ev, Path("/bin/true"), argparse.Namespace(human_evidence=None, registry_image="docker.io/library/registry:2"))
    host.context, host.variant, host.art = ctx, variant, art
    host.human = {}
    host.diag_dir = work / "diagnostics"
    host.before = {"containers": set(), "images": set(), "volumes": set()}
    note = ""
    try:
        for jid in journeys:
            try:
                getattr(host, h13.JOURNEY_METHODS[jid])()
            except Exception as exc:  # noqa: BLE001
                print(f"{jid}: {type(exc).__name__}: {exc}", file=sys.stderr)
                ev.fail(jid)
            if not ev.journeys.get(jid, {}).get("checks"):
                ev.check(jid, "noCheckRan", False)
            gapped = [c["id"] for c in ev.journeys[jid]["checks"] if not c["ok"] and c["id"] in GAP_CHECKS.get(jid, {})]
            for cid_ in gapped:
                host.gap(jid, f"{cid_}: {GAP_CHECKS[jid][cid_]}")
            real_fail = [c for c in ev.journeys[jid]["checks"] if not c["ok"] and c["id"] not in GAP_CHECKS.get(jid, {})]
            if (host.gaps.get(jid) or gapped) and not real_fail:
                ev.journeys[jid]["result"] = "incomplete"
    finally:
        try:
            host.cleanup()
        except Exception as exc:  # noqa: BLE001
            note = f"cleanup: {exc}"
            ev.cleanup["leftover"] += 1
    return {"journeys": {k: {"result": v["result"], "failed": [c["id"] for c in v["checks"] if not c["ok"] and c["id"] not in GAP_CHECKS.get(k, {})], "gapFailed": [c["id"] for c in v["checks"] if not c["ok"] and c["id"] in GAP_CHECKS.get(k, {})], "checks": [c["id"] for c in v["checks"]]} for k, v in ev.journeys.items()},
            "gaps": host.gaps, "cleanup": ev.cleanup, "forbiddenCalls": v11.call_problems(rec.calls()), "note": note, "diagnostics": str(host.diag_dir)}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--artifacts", required=True)
    ap.add_argument("--journey", action="append", default=[])
    ap.add_argument("--variant", choices=sorted(VARIANTS))
    ap.add_argument("--all-variants", action="store_true")
    ap.add_argument("--keep-work", action="store_true")
    args = ap.parse_args(argv)
    bad = [j for j in args.journey if j not in RIG_JOURNEYS]
    if bad:
        print(f"verify-v1-13-host-rig: the rig runs {RIG_JOURNEYS}, not {bad}", file=sys.stderr)
        return 2
    if not shutil.which("podman"):
        print("verify-v1-13-host-rig: podman is not available; no other engine is tried", file=sys.stderr)
        return 2
    art = Path(args.artifacts).resolve()
    top = Path(tempfile.mkdtemp(prefix="aibox-v1-13-rig-")).resolve()
    code = 0
    try:
        try:
            prepare_context(art, top / "context")
        except v11.Infrastructure as exc:
            print(f"verify-v1-13-host-rig: {exc}", file=sys.stderr)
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
                badj = {k: v["failed"] for k, v in res["journeys"].items() if v["result"] not in ("pass", "incomplete")}
                if badj:
                    print(f"RIG FAILED: checks of the real product failed: {badj}", file=sys.stderr)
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
    print("rig ok" if code == 0 else f"rig exit {code}")
    return code


if __name__ == "__main__":
    sys.exit(main())
