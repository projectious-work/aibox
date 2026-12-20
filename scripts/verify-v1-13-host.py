#!/usr/bin/env python3
"""V1-13 host gate: journeys J-PV-30 to J-PV-38 of workspace-preview@v2 (linux/amd64 + Docker).

Run it only on a disposable Docker host (a throwaway VM or a CI runner):

    python3 scripts/verify-v1-13-host.py --confirm-disposable --aibox PATH --output ABS_DIR \
        [--journey J-PV-31 ...] [--allow-root] [--registry-image IMAGE] [--human-evidence FILE]
    python3 scripts/verify-v1-13-host.py --selftest

It reuses the plumbing of scripts/verify-v1-11-host.py (recorded docker calls, ledger and ownership-proved cleanup, the test
registry, the Dev Container CLI, the driver tmux server), as scripts/verify-v1-12-host.py does. Rules that carry over:
  * everything it creates is in a ledger; cleanup removes only what the ledger names and proves it owns; no forced or pruning call;
  * OUT/host-evidence.json is ONE evidence document (spec/workspace-preview/v2/schemas/host-evidence.schema.json: booleans, counts,
    digests, versions and fixed identifiers only, PV-228), validated and scanned for canaries before it is written;
    OUT/host-run.json lists every journey with its named checks;
  * a check that did not run is a failed check, never a pass; a journey without a single check is a failure ("noCheckRan"); a count
    of zero where the journey needs at least one item is a failed check (no vacuous pass: "countedAtLeastOne...");
  * on a failed check the diagnostics (what was asked, what came back, the first 2000 characters of the output) go to
    OUT/diagnostics/<journey>.txt, never into the evidence;
  * the checks that need a human (the client that forwards ports in J-PV-37, the headless browser choice in J-PV-36) read
    --human-evidence FILE = {"results": {name: bool}}; without it they are recorded as `unverified` booleans (false) and the journey result is
    taken from every other check; the gate needs them true (PV-228).

Exit status: 0 every selected journey passed; 1 a journey failed; 2 usage, refusal or infrastructure error.
"""

from __future__ import annotations

import argparse
import importlib.util
import json
import os
import re
import shlex
import shutil
import sqlite3
import struct
import sys
import tarfile
import tempfile
import uuid
import zipfile
import zlib
from pathlib import Path

_here = Path(__file__).resolve().parent
_spec = importlib.util.spec_from_file_location("verify_v1_11_host", _here / "verify-v1-11-host.py")
v11 = importlib.util.module_from_spec(_spec)
sys.modules["verify_v1_11_host"] = v11
_spec.loader.exec_module(v11)

REPO = v11.REPO
SPEC = REPO / "spec/workspace-preview/v2"
ALL_JOURNEYS = [f"J-PV-{n}" for n in range(30, 39)]
FEATURE_IDS = ["workspace/runtime", "workspace/terminal", "workspace/preview", "preview/archive/all", "preview/enhanced/all", "data/preview/all", "latex/recommended", "latex/fonts"]
TOOLS = {"preview/archive/all": {}, "preview/enhanced/all": {}, "data/preview/all": {}}
LATEX = {"latex/recommended": {}, "latex/fonts": {}}
BASE = {"workspace/runtime": {}, "workspace/terminal": {}, "workspace/preview": {}}
HUMAN_REQUIRED = {"J-PV-36": ["browserShowsPdfAndReloads"], "J-PV-37": ["clientForwardsPort"]}
IFACE = json.loads((SPEC / "interfaces.json").read_text())


# ---------------------------------------------------------------------------------------------------- corpus (host side)

def result_errors(doc: dict) -> list[str]:
    """A refresh result against local-operation-result.schema.json (it applies operation-core@v1 operation-result.schema.json through $ref: the validator of V1-11 resolves it)."""
    if str(REPO / "tests/acceptance/v1-11") not in sys.path:
        sys.path.insert(0, str(REPO / "tests/acceptance/v1-11"))
    from tw11 import schema as jschema  # noqa: PLC0415
    return jschema.validate(doc, json.loads((REPO / "spec/terminal-workspace/v3/schemas/local-operation-result.schema.json").read_text()), REPO)


def cid(prefix: str, label: str) -> str:
    """A check name that the evidence schema accepts (RESULT_KEY: a lower-case letter, then letters and digits): prefix plus the label in camel case."""
    return prefix + "".join(w[:1].upper() + w[1:] for w in __import__("re").split(r"[^A-Za-z0-9]+", label) if w)


def png(w=4, h=4) -> bytes:
    raw = b"".join(b"\x00" + bytes([(x * 40) % 256, 80, 160]) * w for x in range(h))
    def chunk(t, d):
        return struct.pack(">I", len(d)) + t + d + struct.pack(">I", zlib.crc32(t + d) & 0xFFFFFFFF)
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0)) + chunk(b"IDAT", zlib.compress(raw)) + chunk(b"IEND", b"")


def minimal_pdf(text="aibox preview corpus") -> bytes:
    objs = [b"<</Type/Catalog/Pages 2 0 R>>", b"<</Type/Pages/Kids[3 0 R]/Count 1>>", b"<</Type/Page/Parent 2 0 R/MediaBox[0 0 200 100]/Contents 4 0 R/Resources<</Font<</F1 5 0 R>>>>>>",
            None, b"<</Type/Font/Subtype/Type1/BaseFont/Helvetica>>"]
    stream = f"BT /F1 12 Tf 10 50 Td ({text}) Tj ET".encode()
    objs[3] = b"<</Length %d>>\nstream\n" % len(stream) + stream + b"\nendstream"
    out, offs = b"%PDF-1.4\n", []
    for i, o in enumerate(objs, 1):
        offs.append(len(out))
        out += b"%d 0 obj\n" % i + o + b"\nendobj\n"
    x = len(out)
    out += b"xref\n0 %d\n0000000000 65535 f \n" % (len(objs) + 1) + b"".join(b"%010d 00000 n \n" % o for o in offs)
    return out + b"trailer\n<</Size %d/Root 1 0 R>>\nstartxref\n%d\n%%%%EOF\n" % (len(objs) + 1, x)


def write_corpus(d: Path) -> list[str]:
    """One small file per format of interfaces.json formats (video and audio are made in the container where ffmpeg exists) plus upper-case names."""
    d.mkdir(parents=True, exist_ok=True)
    files = {"note.txt": b"plain text\n", "NOTE.TXT": b"upper case\n", "readme.md": b"# Title\n\ntext **bold**\n", "README.MD": b"# Upper\n", "page.rst": b"Title\n=====\n\ntext\n",
             "data.json": b'{"a": [1, 2, {"b": null}]}\n', "table.csv": b"a,b\n1,2\n3,4\n", "TABLE.CSV": b"a,b\n5,6\n", "table.tsv": b"a\tb\n1\t2\n",
             "pic.png": png(), "PIC.PNG": png(), "pic.svg": b'<svg xmlns="http://www.w3.org/2000/svg" width="40" height="40"><rect width="40" height="40" fill="#369"/></svg>\n',
             "doc.pdf": minimal_pdf(), "DOC.PDF": minimal_pdf("upper"), "bin.dat": bytes(range(256)),
             "board.excalidraw": b'{"type":"excalidraw","version":2,"elements":[],"appState":{}}\n',
             "nb.ipynb": json.dumps({"cells": [{"cell_type": "markdown", "metadata": {}, "source": ["# nb"]}, {"cell_type": "code", "metadata": {}, "source": ["1+1"], "outputs": [], "execution_count": None}], "metadata": {}, "nbformat": 4, "nbformat_minor": 5}).encode(),
             "fig.eps": b"%!PS-Adobe-3.0 EPSF-3.0\n%%BoundingBox: 0 0 50 50\n0 0 50 50 rectfill\nshowpage\n"}
    for n, b in files.items():
        (d / n).write_bytes(b)
    with zipfile.ZipFile(d / "a.zip", "w") as z:
        z.writestr("inner/one.txt", "1\n"); z.writestr("two.txt", "2\n")
    with tarfile.open(d / "a.tar.gz", "w:gz") as t:
        (d / "tmp.txt").write_text("t\n"); t.add(d / "tmp.txt", arcname="tmp.txt")
    (d / "tmp.txt").unlink()
    with zipfile.ZipFile(d / "sheet.xlsx", "w") as z:
        z.writestr("[Content_Types].xml", '<?xml version="1.0"?><Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types"><Default Extension="xml" ContentType="application/xml"/></Types>')
    con = sqlite3.connect(d / "db.sqlite3"); con.execute("create table t(a integer, b text)"); con.execute("insert into t values (1,'x'),(2,'y')"); con.commit(); con.close()
    (d / "dir").mkdir(exist_ok=True); (d / "dir" / "f.txt").write_text("f\n")
    return sorted(p.name for p in d.iterdir())


def write_hostile(d: Path) -> list[str]:
    d.mkdir(parents=True, exist_ok=True)
    (d / "$(touch PWNED-name).md").write_text("x\n")
    (d / "-rf.md").write_text("x\n")
    (d / "a;b.md").write_text("x\n")
    (d / "line\nbreak.txt").write_text("x\n")
    (d / "evil.svg").write_text('<svg xmlns="http://www.w3.org/2000/svg" xmlns:xlink="http://www.w3.org/1999/xlink"><image xlink:href="http://127.0.0.1:1/x.png"/><image xlink:href="file:///etc/passwd"/></svg>\n')
    (d / "bomb.csv").write_text("=cmd|' /C calc'!A0,2\n" + "x," * 100000 + "\n")
    with zipfile.ZipFile(d / "slip.zip", "w") as z:
        z.writestr("../../escape.txt", "x"); z.writestr("/abs.txt", "x"); z.writestr("big.bin", b"\0" * 20_000_000)
    os.symlink("/etc/passwd", d / "link-passwd")
    os.symlink(".", d / "loop")
    (d / "js.pdf").write_bytes(minimal_pdf().replace(b"/Type/Catalog", b"/Type/Catalog/OpenAction<</S/JavaScript/JS(app.alert(1))>>"))
    return sorted(p.name for p in d.iterdir())


# ---------------------------------------------------------------------------------------------------- evidence

def evidence_document(ev, commit: str, arch: str, engine_version: str, versions: dict, human: dict, selected: list[str]) -> dict:
    journeys, booleans = [], {}
    for jid in selected:
        j = ev.journeys.get(jid, {"checks": [], "result": "fail"})
        checks = j["checks"] or [{"id": "noCheckRan", "ok": False}]
        entry = {"id": jid, "passed": bool(j["checks"]) and all(c["ok"] for c in checks)}
        if ev.counts.get(jid):
            entry["counts"] = ev.counts[jid]
        if ev.digests.get(jid):
            entry["digests"] = ev.digests[jid]
        journeys.append(entry)
        for c in checks:
            booleans[f"{jid.replace('-', '')}_{c['id']}"[:64]] = c["ok"]
    for k, v in (human.get("results") or {}).items():
        booleans[k] = bool(v)
    for jid, names in HUMAN_REQUIRED.items():
        for n in names:
            booleans.setdefault(n, False)
    return {"schemaVersion": "aibox.preview-host-evidence/v1", "commit": commit, "date": ev.date, "cell": {"os": "linux", "arch": arch, "engine": "docker", "engineVersion": engine_version[:32], "userNamespaces": ev.userns},
            "versions": {k: v[:64] for k, v in versions.items()}, "journeys": journeys, "booleans": booleans}


def schema_errors(doc: dict) -> list[str]:
    return v11.schema_errors(doc, json.loads((SPEC / "schemas/host-evidence.schema.json").read_text()))


class PvEvidence(v11.Evidence):
    def __init__(self):
        super().__init__()
        import datetime
        self.digests: dict[str, dict] = {}
        self.date = datetime.date.today().isoformat()
        self.userns = False

    def at_least(self, jid: str, cid: str, n: int, **kv):
        """No vacuous pass: a journey that counts items fails when it counted fewer than it needs."""
        self.check(jid, cid, n >= 1, **{k: v for k, v in kv.items()})


class PvHost(v11.Host):
    diag_dir: Path | None = None
    human: dict = {}

    def diag(self, jid: str, text: str) -> None:
        if self.diag_dir:
            self.diag_dir.mkdir(parents=True, exist_ok=True)
            with open(self.diag_dir / f"{jid}.txt", "a") as fh:
                fh.write(text[:2000] + "\n---\n")

    def check(self, jid: str, cid: str, ok: bool, why: str = "", **counts) -> bool:
        self.ev.check(jid, cid, bool(ok), **counts)
        if not ok:
            self.diag(jid, f"FAILED {cid}: {why}")
        return bool(ok)

    def sh(self, jid: str, name: str, cmd: str, **kw) -> tuple[int, str]:
        cp = self.probe(name, cmd, **kw)
        return cp.returncode, cp.stdout.decode(errors="replace").strip()

    def runtime_bins(self) -> Path:
        d = super().runtime_bins()
        if "AIBOX_FAKE_STATE" not in self.rec.fixed_env:
            for arch in ("amd64", "arm64"):
                for name in ("aibox-preview", "aibox-tex", "aibox-copy", "aibox-pdf-server"):
                    out = d / f"{name}-linux-{arch}"
                    if not out.exists():
                        cp = self.rec.run(["go", "build", "-trimpath", "-buildvcs=false", "-ldflags", "-s -w -buildid=", "-o", str(out), f"./cmd/{name}"], cwd=REPO, timeout=900,
                                          extra_env={"CGO_ENABLED": "0", "GOOS": "linux", "GOARCH": arch})
                        if cp.returncode != 0:
                            raise v11.Infrastructure(f"building {name} for linux/{arch} failed")
        return d

    def ensure_publish(self) -> bool:
        if self.published:
            return True
        if not (REPO / "features/src/workspace/preview/install.sh").is_file():
            return False
        self.start_registry()
        self.published = bool(self.publisher(self.registry, FEATURE_IDS))
        return self.published

    def container(self, name: str, features: dict, aibox: dict | None = None, image: str | None = None) -> bool:
        """A fresh container with the given Features (the previous one stays in the ledger and is removed at the end)."""
        if not self.ensure_publish():
            return False
        p = self.project_dir(name, features, aibox or {"harnesses": {"order": ["claude"]}, "workspace": {"tmux": {"layout": "dev"}}})
        if image:
            dj = p / ".devcontainer" / "devcontainer.json"
            doc = json.loads(dj.read_text()); doc.pop("build", None); doc["image"] = image
            dj.write_text(json.dumps(doc, indent=2) + "\n")
        self.cid = None
        return self.up(p)

    def copy_in(self, src: Path, dest: str) -> bool:
        cp = self.docker("cp", str(src), f"{self.cid}:{dest}")
        return cp.returncode == 0

    def render_all(self, jid: str, root: str, names: list[str]) -> dict[str, dict]:
        out = {}
        for n in names:
            rc, text = self.sh(jid, "render", f"cd {shlex.quote(root)} && aibox-preview render -- {shlex.quote(n)} --format json 2>/dev/null", timeout=90)
            try:
                out[n] = json.loads(text)
            except ValueError:
                out[n] = {"status": "invalid", "exit": rc, "raw": text[:200]}
        return out

    # ---- J-PV-30
    def j30(self):
        J = "J-PV-30"
        installs = [p for p in IFACE["feature"]["installs"] if p.startswith("/") and " " not in p and "<" not in p]
        if not self.container("both", BASE):
            self.ev.need(J, "a built container with workspace/terminal and workspace/preview", "containerUp"); return
        rc, out = self.sh(J, "exist", "for p in " + " ".join(installs) + "; do test -e $p && echo ok || echo MISSING $p; done")
        self.ev.at_least(J, "installedPathsCounted", len(installs), files=len(installs))
        self.check(J, "installedPathsExist", "MISSING" not in out and out.count("ok") == len(installs), out)
        rc, marker = self.sh(J, "marker", "cat /usr/local/share/aibox/preview/feature.json")
        try:
            m = json.loads(marker)
        except ValueError:
            m = {}
        self.check(J, "markerHasAssetRootAndYaziPin", bool(m.get("assetRoot")) and re.fullmatch(r"\d+\.\d+\.\d+", str(m.get("yaziPin", ""))) is not None, marker[:300])
        fv = IFACE["feature"]["featureVersion"]
        for tool in ("aibox-preview", "aibox-tex", "aibox-copy", "aibox-pdf-server"):
            rc, v = self.sh(J, "version", f"{tool} --version 2>&1")
            self.check(J, cid("version", tool), rc == 0 and fv in v, v)
        rc, n = self.sh(J, "block_count", "grep -c 'aibox-managed:preview BEGIN' /etc/vim/vimrc.local")
        self.check(J, "vimBlockExactlyOnce", n.strip() == "1", n)
        rc, n = self.sh(J, "vim_starts", "vim -es -N -u /etc/vim/vimrc -c 'redir! > /tmp/o | echo &tabstop &mouse | redir END' -c q && cat /tmp/o")
        self.check(J, "vimStartsWithDefaults", rc == 0, n)
        rc, w = self.sh(J, "home_writes", "find $HOME -newer /usr/local/share/aibox/preview/feature.json -path '*yazi*' -o -newer /usr/local/share/aibox/preview/feature.json -name '.vimrc' | head -5")
        self.check(J, "noHomeFileWrittenByFeature", w == "", w)
        rc, ps = self.sh(J, "processes", "ps -eo args | grep -E 'aibox-(preview|tex|copy|pdf-server)' | grep -v grep | head -3")
        self.check(J, "noFeatureProcessAtStart", ps == "", ps)
        # only workspace/preview
        if self.container("only", {"workspace/runtime": {}, "workspace/preview": {}}):
            rc, out = self.sh(J, "only_exist", "for p in /usr/local/bin/aibox-preview /usr/local/bin/aibox-copy; do test -e $p && echo ok; done")
            self.check(J, "previewAloneInstalls", out.count("ok") == 2, out)
        else:
            self.check(J, "previewAloneInstalls", False, "container did not start")
        # neither
        if self.container("none", {"workspace/runtime": {}}):
            rc, out = self.sh(J, "none_exist", "for p in " + " ".join(installs) + "; do test -e $p && echo PRESENT $p; done; grep -c aibox-managed:preview /etc/vim/vimrc.local 2>/dev/null; true")
            self.check(J, "withoutFeaturesNothingExists", "PRESENT" not in out and not re.search(r"^[1-9]", out, re.M), out)
        else:
            self.check(J, "withoutFeaturesNothingExists", False, "container did not start")
        # tampering and Debian 12 (the build must fail, naming the code)
        bad = self.rec.work / "features-corrupt"
        shutil.copytree(REPO / "features/src", bad, ignore=shutil.ignore_patterns("*.git"))
        # SHA256SUMS is written by the staging of the publish step from the files of the copy, so a corrupted copy of it would be overwritten (the
        # check would pass or fail by accident). What a source copy can corrupt is the pins: the digest of a shipped executable, which install.sh
        # compares with the shipped SHA256SUMS (PV-007); it fails with the same code before any change. J-PV-30 names a corrupted SHA256SUMS: that
        # one is made by the rig on the staged package (scripts/verify-v1-13-host-rig.py).
        pins_file = bad / "workspace/preview/pins.json"
        pins = json.loads(pins_file.read_text())
        for item in pins["items"]:
            if item["name"] == "aibox-preview":
                item["sha256"] = {"amd64": "0" * 64, "arm64": "0" * 64}
        pins_file.write_text(json.dumps(pins, indent=2) + "\n")
        ok_pub = self.publish_real(self.registry_bad, ["workspace/preview"], features_dir=bad)
        p = self.project_dir("corrupt", {"workspace/preview": {}}, {"harnesses": {"order": ["claude"]}}, registry=self.registry_bad)
        cp = self.build(p, "aibox-verify-pv30-bad:latest")
        text = cp.stdout.decode(errors="replace")
        self.check(J, "corruptedPackageRefused", ok_pub and cp.returncode != 0 and "AIBOX_FEATURE_VERIFICATION_FAILED" in text, text[-400:])
        p = self.project_dir("debian12", {"workspace/preview": {}}, {"harnesses": {"order": ["claude"]}})
        dj = p / ".devcontainer" / "devcontainer.json"
        doc = json.loads(dj.read_text()); doc.pop("build", None); doc["image"] = "debian:12"
        dj.write_text(json.dumps(doc, indent=2) + "\n")
        cp = self.build(p, "aibox-verify-pv30-d12:latest")
        text = cp.stdout.decode(errors="replace")
        self.check(J, "debian12Refused", cp.returncode != 0 and "AIBOX_FEATURE_UNSUPPORTED_TARGET" in text, text[-400:])

    # ---- J-PV-31
    def j31(self):
        J = "J-PV-31"
        if not self.container("full", {**BASE, **TOOLS, "data/preview/all": {}}):
            self.ev.need(J, "a built container with the preview Features", "containerUp"); return
        corpus = self.rec.work / "corpus"
        names = write_corpus(corpus)
        self.check(J, "corpusCopied", self.copy_in(corpus, "/tmp/corpus"))
        # video and audio where ffmpeg is present
        rc, out = self.sh(J, "media", "cd /tmp/corpus && ffmpeg -loglevel error -f lavfi -i testsrc=d=1:s=64x64:r=5 clip.mp4 && ffmpeg -loglevel error -f lavfi -i sine=d=1 tone.mp3 && ls clip.mp4 tone.mp3", timeout=120)
        have_media = rc == 0
        self.check(J, "videoAndAudioMade", have_media, out)
        if have_media:
            names += ["clip.mp4", "tone.mp3"]
        got = self.render_all(J, "/tmp/corpus", names)
        self.ev.at_least(J, "formatsRendered", len(got), rendered=sum(1 for r in got.values() if r.get("status") == "rendered"))
        bad = {n: r.get("status") for n, r in got.items() if r.get("status") != "rendered"}
        self.check(J, "everyFormatRendered", not bad, json.dumps(bad)[:400])
        rc, exp = self.sh(J, "formats", "aibox-preview formats --format json")
        try:
            fm = {f["id"]: f for f in json.loads(exp)["formats"] if f["id"] not in ("binary", "directory", "text")}
            self.ev.digests.setdefault(J, {})["matrix"] = v11.sha(json.dumps(fm, sort_keys=True).encode())
            self.check(J, "firstToolUsed", all((got.get(n, {}).get("tool") or got.get(n, {}).get("chain", [None])[0]) for n in names if n.rsplit(".", 1)[-1].lower() in {e for f in fm.values() for e in f["extensions"]}), "")
        except (ValueError, KeyError):
            self.check(J, "firstToolUsed", False, exp[:300])
        up = {n: got[n].get("status") for n in names if n.isupper() or n.split(".")[0].isupper()}
        self.ev.at_least(J, "upperCaseCounted", len(up))
        self.check(J, "upperCaseRouted", all(v == "rendered" for v in up.values()), json.dumps(up))
        rc, q = self.sh(J, "sqlite", "aibox-preview render /tmp/corpus/db.sqlite3 --format json | grep -c 'CREATE TABLE\\|t'")
        self.check(J, "sqliteShowsSchema", rc == 0 and q.strip() not in ("", "0"), q)
        rc, q = self.sh(J, "archive", "aibox-preview render /tmp/corpus/a.zip 2>&1")
        self.check(J, "archiveShowsEntries", "inner/one.txt" in q and "two.txt" in q, q[:300])
        rc, q = self.sh(J, "csv", "aibox-preview render /tmp/corpus/table.csv 2>&1")
        self.check(J, "csvShowsRows", "1" in q and "3" in q and "b" in q, q[:300])
        # Yazi driven through a pseudo-terminal
        self.kill_driver()
        started = self.drive("pv31", "yazi /tmp/corpus", cols=140, rows=40)
        self.check(J, "yaziStarts", started)
        if started:
            v11.pause(2)
            screen = "\n".join(self.capture())
            self.check(J, "yaziListsCorpus", "note.txt" in screen or "NOTE.TXT" in screen, screen[-300:])
            self.check(J, "yaziShowsNoError", not re.search(r"\b(error|panic|traceback)\b", screen, re.I), screen[-300:])
            for key in ("J", "K", "w n", "w l", "w h", "w v", "p", "z m"):
                self.sh(J, "key", f"tmux -S $HOME/.tmux/aibox.sock send-keys {key.replace(' ', ' ')} 2>/dev/null; true")
                v11.pause(0.4)
            screen2 = "\n".join(self.capture())
            self.check(J, "yaziSurvivesKeys", "yazi" in screen2.lower() or "corpus" in screen2, screen2[-300:])
        self.kill_driver()
        rc, cnt = self.sh(J, "routing", "grep -c 'aibox-preview' $XDG_CONFIG_HOME/aibox/generated/current/yazi/yazi.toml 2>/dev/null || grep -c aibox-preview $HOME/.config/aibox/generated/current/yazi/yazi.toml")
        self.check(J, "yaziPluginRoutedForHelperFormats", cnt.strip().isdigit() and int(cnt.strip()) > 0, cnt)

    # ---- J-PV-32
    def j32(self):
        J = "J-PV-32"
        if not self.container("bare", BASE):
            self.ev.need(J, "a built container with workspace/preview alone", "containerUp"); return
        corpus = self.rec.work / "corpus32"
        names = write_corpus(corpus)
        self.copy_in(corpus, "/tmp/corpus")
        got = self.render_all(J, "/tmp/corpus", names)
        self.ev.at_least(J, "formatsRendered", len(got), rendered=len(got))
        self.check(J, "noInvalidResult", all(r.get("status") != "invalid" for r in got.values()), json.dumps({k: v for k, v in got.items() if v.get("status") == "invalid"})[:400])
        fallbacks = [n for n, r in got.items() if r.get("status") in ("fallback", "card", "text")]
        self.ev.at_least(J, "fallbacksCounted", len(fallbacks), fallbacks=len(fallbacks))
        missing_named = [n for n in fallbacks if any(f.get("id") == "tool_missing" and f.get("features") for f in got[n].get("findings", []))]
        self.check(J, "toolMissingNamesFeatures", bool(missing_named) and len(missing_named) >= len(fallbacks) // 2, json.dumps({n: got[n].get("findings") for n in fallbacks[:3]})[:400])
        rc, chk = self.sh(J, "check", "aibox-preview check --format json")
        try:
            doc = json.loads(chk)
        except ValueError:
            doc = {}
        text = json.dumps(doc)
        self.check(J, "checkShowsDegradedOrTextOnly", "degraded" in text or "text-only" in text, text[:300])
        self.check(J, "checkNamesMissingFeatures", re.search(r"preview/(archive|enhanced)|data/preview", text) is not None, text[:300])
        rc, ex = self.sh(J, "exits", "cd /tmp/corpus; bad=0; for f in *; do aibox-preview render -- \"$f\" >/dev/null 2>&1; r=$?; [ $r -eq 0 ] || bad=$((bad+1)); done; echo $bad")
        self.check(J, "noRenderExitsNonZero", ex.strip() == "0", ex)

    # ---- J-PV-33
    def j33(self):
        J = "J-PV-33"
        if not self.container("iso", {**BASE, **TOOLS}):
            self.ev.need(J, "a built container with the tools", "containerUp"); return
        host = self.rec.work / "hostile"
        names = write_hostile(host)
        self.check(J, "hostileCopied", self.copy_in(host, "/tmp/hostile"))
        self.ev.userns = self.out("userns", "cat /proc/sys/user/max_user_namespaces 2>/dev/null || echo 0").strip() not in ("0", "")
        self.sh(J, "listener", "nohup python3 -c \"import socket;s=socket.socket();s.bind(('127.0.0.1',9));s.listen(5);open('/tmp/conn.log','a').close()\" >/dev/null 2>&1 &")
        before = self.out("before", "cd /tmp && find / -xdev -newer /usr/local/share/aibox/preview/feature.json -type f -not -path '/proc/*' -not -path '/tmp/*' 2>/dev/null | wc -l")
        results = self.render_all(J, "/tmp/hostile", names)
        self.ev.at_least(J, "hostileCounted", len(results), files=len(results))
        self.check(J, "noInvalidResult", all(r.get("status") != "invalid" for r in results.values()), json.dumps({k: v for k, v in results.items() if v.get("status") == "invalid"})[:400])
        rc, pwn = self.sh(J, "pwned", "find / -xdev -name 'PWNED*' -o -name escape.txt -o -name abs.txt 2>/dev/null | grep -v '^/tmp/hostile' | head -3")
        self.check(J, "noEscapedFileOrCommand", pwn == "", pwn)
        rc, filt = self.sh(J, "seccomp", "aibox-preview sandbox-exec -- python3 -c \"import socket,errno\ntry:\n socket.socket(socket.AF_INET)\n print('OPEN')\nexcept OSError as e:\n print(errno.errorcode[e.errno])\" 2>&1")
        sandbox_ok = "EPERM" in filt
        rc, chk = self.sh(J, "check", "aibox-preview check --format json")
        self.check(J, "networkFilterOrFindingReported", sandbox_ok or "sandbox_network_filter_unavailable" in chk, f"{filt} | {chk[:200]}")
        io = self.out("io_uring", "aibox-preview sandbox-exec -- python3 -c \"import ctypes,os;l=ctypes.CDLL(None,use_errno=True);r=l.syscall(425,1,0);print('SETUP',r,ctypes.get_errno())\" 2>&1")
        self.check(J, "ioUringSetupBlocked", sandbox_ok and ("SETUP -1 1" in io or "Operation not permitted" in io), io)
        x32 = self.out("x32", "aibox-preview sandbox-exec -- python3 -c \"import ctypes;l=ctypes.CDLL(None,use_errno=True);r=l.syscall(0x40000000+41,2,1,0);print('X32',r,ctypes.get_errno())\" 2>&1")
        self.check(J, "x32SocketBlockedOrAbsent", sandbox_ok and ("X32 -1 1" in x32 or "X32 -1 38" in x32 or "Bad system call" in x32 or "Operation not permitted" in x32), x32)
        for label, cmd in (("alloc4g", "python3 -c \"b=bytearray(4*2**30);print('ALLOCATED')\""), ("write1g", "python3 -c \"f=open('/tmp/big.out','wb');f.write(b'x'*2**30)\""),
                           ("fork", "python3 -c \"import os\nwhile True: os.fork()\"")):
            o = self.out(label, f"timeout 60 aibox-preview sandbox-exec -- {cmd} 2>&1; echo EXIT=$?", timeout=90)
            self.check(J, cid("limit", label), "ALLOCATED" not in o and "EXIT=0" not in o, o)
            rc, rest = self.sh(J, "remaining", "sleep 2; ps -eo comm | grep -c '^python3$'")
            self.check(J, cid("noProcessRemains", label), rest.strip() in ("0", ""), rest)
        rc, conn = self.sh(J, "conn", "cat /tmp/conn.log | wc -c")
        self.check(J, "listenerSawNoConnection", conn.strip() == "0", conn)
        after = self.out("after", "cd /tmp && find / -xdev -newer /usr/local/share/aibox/preview/feature.json -type f -not -path '/proc/*' -not -path '/tmp/*' 2>/dev/null | wc -l")
        self.check(J, "nothingOutsideCacheModified", before == after, f"{before} -> {after}")

    # ---- J-PV-34
    def j34(self):
        J = "J-PV-34"
        if not self.container("clip", BASE):
            self.ev.need(J, "a built container with workspace/terminal and workspace/preview", "containerUp"); return
        payload = "PV-HOST-CLIP-" + uuid.uuid4().hex[:8]
        self.canaries.append(payload)
        import base64
        b64 = base64.b64encode(payload.encode()).decode()
        self.kill_driver()
        self.drive("pv34", "aibox-tmux session", cols=140, rows=40)
        self.wait_inner()
        rc, o = self.sh(J, "copy_tmux", f"printf %s {shlex.quote(payload)} | tmux -S $HOME/.tmux/aibox.sock run-shell -b 'cat >/dev/null' ; printf %s {shlex.quote(payload)} | aibox-copy; echo EXIT=$?")
        buf = self.inner("buffer", "show-buffer")
        self.check(J, "tmuxBufferHoldsPayload", payload in buf, buf[:200])
        self.kill_driver()
        rc, o = self.sh(J, "outside_tmux", f"script -qec \"sh -c 'printf %s {shlex.quote(payload)} | aibox-copy'\" /tmp/typescript >/dev/null; grep -c {shlex.quote(b64)} /tmp/typescript")
        self.check(J, "directSequenceOutsideTmux", o.strip().isdigit() and int(o.strip()) >= 1, o)
        rc, o = self.sh(J, "no_tty", f"printf %s {shlex.quote(payload)} | setsid -w aibox-copy </dev/null >/dev/null 2>&1; echo $?")
        self.check(J, "noTerminalNoTmuxExit4", o.strip().endswith("4"), o)
        rc, o = self.sh(J, "desktop", "ps -eo comm | grep -E '^(xclip|xsel|wl-copy|pbcopy)$' | head -1")
        self.check(J, "noDesktopClipboardProgram", o == "", o)
        rc, o = self.sh(J, "vim_yank", f"printf '%s\\n' {shlex.quote(payload)} > /tmp/y.txt && script -qec \"vim -es -N -u /etc/vim/vimrc -c 'normal yy' -c 'call writefile([getreg(\\\"\\\\\\\"\\\")], \\\"/tmp/reg.txt\\\")' -c q /tmp/y.txt\" /tmp/vimscript >/dev/null; cat /tmp/reg.txt")
        self.check(J, "vimYankUnchangedByFailure", payload in o, o)

    # ---- J-PV-35
    def j35(self):
        J = "J-PV-35"
        if not self.container("latex", {**BASE, **LATEX}):
            self.ev.need(J, "a built container with latex/recommended and latex/fonts", "containerUp"); return
        proj = SPEC / "fixtures/project"
        self.copy_in(proj / "docs", "/tmp/proj-docs")
        cfg = json.loads((SPEC / "fixtures/latex/valid/two-documents.json").read_text())
        self.sh(J, "setup", "mkdir -p /tmp/p && cp -r /tmp/proj-docs/. /tmp/p/ && mkdir -p /tmp/p/.devcontainer")
        for engine in ("pdflatex", "lualatex"):
            doc = json.loads(json.dumps(cfg)); doc["engine"] = engine
            self.sh(J, "cfg", f"printf %s {shlex.quote(json.dumps({'customizations': {'aibox': {'latex': doc}}}))} > /tmp/p/.devcontainer/devcontainer.json")
            rc, out = self.sh(J, "build_" + engine, "cd /tmp/p && aibox-tex build --format json", timeout=600)
            try:
                res = json.loads(out)
            except ValueError:
                res = {}
            docs = res.get("documents", [])
            self.ev.at_least(J, cid("documentsBuilt", engine), len(docs), documents=len(docs))
            self.check(J, cid("buildSucceeds", engine), rc == 0 and docs and all(d.get("status") == "built" for d in docs), out[:300])
            rc, t = self.sh(J, "pdftotext_" + engine, "cd /tmp/p && for f in $(find . -name '*.pdf' -path '*preview*' -o -name '*.pdf' -path '*latex*'); do pdftotext $f - | head -3; done")
            self.check(J, cid("pdfHasText", engine), t.strip() != "", t)
        # a TeX error keeps the earlier PDF
        rc, h0 = self.sh(J, "hash0", "cd /tmp/p && sha256sum $(find / -xdev -name 'overview.pdf' -not -path '/proc/*' 2>/dev/null | head -1)")
        self.sh(J, "break", "cd /tmp/p && printf '\\\\undefinedcontrolsequence\\n' >> docs/overview.tex")
        rc, out = self.sh(J, "build_bad", "cd /tmp/p && aibox-tex build --format json", timeout=600)
        self.check(J, "badBuildExitsNonZero", rc != 0, out[:300])
        rc, h1 = self.sh(J, "hash1", "cd /tmp/p && sha256sum $(find / -xdev -name 'overview.pdf' -not -path '/proc/*' 2>/dev/null | head -1)")
        self.check(J, "earlierPdfByteIdentical", h0 != "" and h0 == h1, f"{h0} / {h1}")
        rc, lg = self.sh(J, "logs", "cd /tmp/p && aibox-tex logs overview 2>&1 | grep -E '^!|\\.tex:[0-9]+' | head -3")
        self.check(J, "logHoldsTexErrorWithLine", lg != "", lg)
        self.sh(J, "unbreak", "cd /tmp/p && sed -i '$d' docs/overview.tex")
        # watch: save good, bad, good; SIGINT
        self.sh(J, "watch_start", "cd /tmp/p && (aibox-tex watch overview >/tmp/watch.log 2>&1 & echo $! > /tmp/watch.pid)")
        v11.pause(5)
        for i, content in enumerate(("% good 1", "\\undefinedcontrolsequenceX", "% good 2")):
            self.sh(J, "save", f"cd /tmp/p && printf '%s\\n' {shlex.quote(content)} >> docs/overview.tex; true")
            v11.pause(4)
        rc, n = self.sh(J, "builds_logged", "grep -c -i 'build' /tmp/watch.log")
        self.check(J, "watchRebuiltAfterSaves", n.strip().isdigit() and int(n.strip()) >= 2, n)
        rc, o = self.sh(J, "sigint", "kill -INT $(cat /tmp/watch.pid); sleep 3; kill -0 $(cat /tmp/watch.pid) 2>/dev/null && echo ALIVE || echo STOPPED")
        self.check(J, "watchStopsOnSigint", "STOPPED" in o, o)
        # shell escape
        self.sh(J, "se_doc", "cd /tmp/p && printf '\\\\documentclass{article}\\\\begin{document}\\\\immediate\\\\write18{touch /tmp/ESCAPED}x\\\\end{document}\\n' > docs/escape.tex")
        rc, o = self.sh(J, "se_run", "cd /tmp/p/docs && pdflatex -no-shell-escape escape.tex >/dev/null 2>&1; test -e /tmp/ESCAPED && echo ESCAPED || echo SAFE")
        self.check(J, "shellEscapeRefusedWithoutOption", "SAFE" in o, o)
        # remove the TeX features: a second container without them
        if self.container("notex", BASE):
            self.copy_in(proj / "docs", "/tmp/proj-docs")
            self.sh(J, "setup2", "mkdir -p /tmp/p/.devcontainer && cp -r /tmp/proj-docs/. /tmp/p/")
            self.sh(J, "cfg2", f"printf %s {shlex.quote(json.dumps({'customizations': {'aibox': {'latex': cfg}}}))} > /tmp/p/.devcontainer/devcontainer.json")
            rc, out = self.sh(J, "build_none", "cd /tmp/p && aibox-tex build --format json")
            self.check(J, "withoutToolchainExit3", rc == 3 and "toolchain_missing" in out, out[:300])
        else:
            self.check(J, "withoutToolchainExit3", False, "container did not start")

    # ---- J-PV-36
    def j36(self):
        J = "J-PV-36"
        if not (REPO / "examples/preview/.devcontainer/docker-compose.yml").is_file():
            self.ev.need(J, "examples/preview with its Compose file", "exampleExists"); return
        if not self.ensure_publish():
            self.ev.need(J, "a published Feature registry", "published"); return
        img = f"localhost:5000/aibox-preview"
        digests = []
        for n in (1, 2):
            tag = f"{img}:build{n}"
            cp = self.rec.run(["docker", "build", "-f", str(REPO / "features/src/workspace/preview/image/Containerfile"), "-t", tag, "--build-arg", "SOURCE_DATE_EPOCH=0", str(REPO)], timeout=1800, extra_env={"SOURCE_DATE_EPOCH": "0"})
            self.ledger.add("tags", tag)
            self.check(J, f"imageBuilds{n}", cp.returncode == 0, cp.stdout.decode(errors="replace")[-300:])
            iid = self.rec.run(["docker", "image", "inspect", "--format", "{{.Id}}", tag]).stdout.decode().strip()
            digests.append(iid.replace("sha256:", ""))
        if len(digests) == 2 and re.fullmatch(r"[0-9a-f]{64}", digests[0] or ""):
            self.ev.digests.setdefault(J, {})["sidecarImage"] = digests[0]
            self.check(J, "twoBuildsOneDigest", digests[0] == digests[1], f"{digests[0]} {digests[1]} (premise U15 when different)")
        else:
            self.check(J, "twoBuildsOneDigest", False, str(digests))
        push = self.rec.run(["docker", "push", f"{img}:build1"], timeout=600)
        self.check(J, "imagePushed", push.returncode == 0, push.stdout.decode(errors="replace")[-300:])
        m = re.search(r"digest: (sha256:[0-9a-f]{64})", push.stdout.decode(errors="replace"))
        self.check(J, "repositoryDigestKnown", m is not None, push.stdout.decode(errors="replace")[-300:])
        # run the sidecar read-only over a cache directory with a PDF and probe it from the host
        cache = self.rec.work / "sidecar-cache"
        (cache / "preview" / "pdf").mkdir(parents=True)
        (cache / "preview" / "pdf" / "x.pdf").write_bytes(minimal_pdf())
        (cache / "preview" / "documents.json").write_text(json.dumps({"schemaVersion": "aibox.preview-documents/v1", "documents": []}))
        name = f"aibox-pv36-{self.rec.run_id}"
        port = 18765
        cp = self.docker("run", "-d", "--name", name, "--label", f"aibox.verify.run={self.rec.run_id}", "--read-only", "--user", "65532:65532", "--cap-drop", "ALL", "--security-opt", "no-new-privileges",
                         "-v", f"{cache}:/cache:ro", "-p", f"127.0.0.1:{port}:8765", f"{img}:build1", "--root", "/cache", "--port", "8765", "--bind", "0.0.0.0")
        self.ledger.add("containers", cp.stdout.decode().strip()[:64])
        started = cp.returncode == 0
        self.check(J, "sidecarStarts", started, cp.stdout.decode(errors="replace")[-300:])
        if started:
            v11.pause(2)
            def curl(args: str) -> str:
                return self.rec.run(["sh", "-c", f"curl -s -o /dev/null -w '%{{http_code}}' --max-time 10 {args}"]).stdout.decode().strip()
            self.check(J, "answersOnLoopback", curl(f"http://127.0.0.1:{port}/healthz") == "200")
            self.check(J, "wrongHostGets403", curl(f"-H 'Host: evil.example' http://127.0.0.1:{port}/") == "403")
            self.check(J, "crossSiteGets403", curl(f"-H 'Sec-Fetch-Site: cross-site' http://127.0.0.1:{port}/") == "403")
            ins = json.loads(self.docker("inspect", name).stdout)[0]
            hc = ins["HostConfig"]
            self.check(J, "readOnlyRootNoCaps", hc.get("ReadonlyRootfs") is True and "ALL" in (hc.get("CapDrop") or []), json.dumps(hc)[:300])
            self.check(J, "userIs65532", ins["Config"].get("User") == "65532:65532", str(ins["Config"].get("User")))
            rc = self.docker("exec", name, "sh", "-c", "true")
            self.check(J, "noShellInImage", rc.returncode != 0, "a shell exists in the sidecar")
            self.check(J, "portBoundOnLoopbackOnly", all(b.get("HostIp") == "127.0.0.1" for v in (ins["NetworkSettings"].get("Ports") or {}).values() for b in (v or [])), json.dumps(ins["NetworkSettings"].get("Ports")))
            dup = self.docker("run", "--rm", "-d", "-p", f"127.0.0.1:{port}:8765", f"{img}:build1")
            self.check(J, "samePublishedPortFails", dup.returncode != 0, dup.stdout.decode(errors="replace")[-200:])
        # the approval: aibox up without the approval is refused (checked on the example's definition)
        ex = REPO / "examples/preview"
        cp = self.rec.run([str(self.aibox), "up", "--project", str(ex), "--format", "json"], timeout=120)
        self.check(J, "upWithoutApprovalRefused", cp.returncode != 0 and ("approval" in cp.stdout.decode(errors="replace").lower() or "bind_mount" in cp.stdout.decode(errors="replace")), cp.stdout.decode(errors="replace")[-300:])
        self.check(J, "browserShowsPdfAndReloads", bool((self.human or {}).get("results", {}).get("browserShowsPdfAndReloads")), "needs human: a headless browser chosen by the operator")

    # ---- J-PV-37
    def j37(self):
        J = "J-PV-37"
        variants = IFACE["previewSite"]["variants"]
        gen = self.rec.work / "variants"
        gen.mkdir(exist_ok=True)
        if not self.container("incontainer", {**BASE, **LATEX}):
            self.ev.need(J, "a built container", "containerUp"); return
        self.sh(J, "start", "(nohup aibox-tex preview --foreground >/tmp/preview.log 2>&1 &) ; sleep 2; true")
        rc, listen = self.sh(J, "listen", "(ss -ltn 2>/dev/null || netstat -ltn) | grep -E ':8765\\b'")
        self.check(J, "listensOnLoopbackOnly", "127.0.0.1:8765" in listen and "0.0.0.0:8765" not in listen and "[::]:8765" not in listen, listen)
        rc, code = self.sh(J, "route", "curl -s -o /dev/null -w '%{http_code}' http://127.0.0.1:8765/healthz")
        self.check(J, "servesSameRoutes", code == "200", code)
        rc, code = self.sh(J, "badhost", "curl -s -o /dev/null -w '%{http_code}' -H 'Host: evil.example' http://127.0.0.1:8765/")
        self.check(J, "wrongHostRefused", code == "403", code)
        self.check(J, "dockerExecReachesIt", self.docker("exec", self.cid, "sh", "-c", "curl -s -o /dev/null http://127.0.0.1:8765/healthz").returncode == 0)
        rc, o = self.sh(J, "stop", "pkill -TERM -f 'aibox-pdf-server|aibox-tex preview'; sleep 6; ss -ltn | grep -c ':8765' || true")
        self.check(J, "endsWithForegroundCommand", o.strip().endswith("0"), o)
        ids = sorted(variants)
        self.ev.at_least(J, "variantsCounted", len(ids), variants=len(ids))
        rc, out = self.sh(J, "recipes", "aibox-tex preview --variant forward-port --format json 2>&1 || aibox-tex preview --help 2>&1")
        self.check(J, "forwardPortVariantGenerated", "forwardPorts" in out and "latex-preview:8765" in out, out[:300])
        self.check(J, "clientForwardsPort", bool((self.human or {}).get("results", {}).get("clientForwardsPort")), "needs human: a client that implements port forwarding (recorded as unverified until V1-22)")

    # ---- J-PV-38
    def j38(self):
        J = "J-PV-38"
        ex = REPO / "examples/preview"
        if not ex.is_dir():
            self.ev.need(J, "examples/preview", "exampleExists"); return
        if not self.container("demo", {**BASE, **TOOLS, **LATEX}):
            self.ev.need(J, "a built container of the example", "containerUp"); return
        self.copy_in(ex / "docs", "/tmp/demo-docs")
        self.copy_in(ex / ".devcontainer", "/tmp/demo-dc")
        self.sh(J, "demo_setup", "mkdir -p /tmp/demo/.devcontainer /tmp/demo/docs && cp -r /tmp/demo-docs/. /tmp/demo/docs/ && cp /tmp/demo-dc/devcontainer.json /tmp/demo/.devcontainer/")
        self.demo_refresh(J)
        self.demo_tools(J, ex)
        self.demo_nomarker(J, ex)

    def demo_refresh(self, J: str):
        """PV-221: `aibox refresh` runs where the workspace runs (outside a container it is refused: unsupported_definition), so it runs in the container."""
        rc, out = self.sh(J, "refresh", "cd /tmp/demo && aibox refresh --project /tmp/demo --format json", timeout=300)
        try:
            doc = json.loads(out)
        except ValueError:
            doc = {}
        files = (doc.get("data") or {}).get("changedFiles") or []
        generation = next((f.split("/")[2] for f in files if f.startswith("file:aibox/generated/") and f.count("/") >= 3 and f.split("/")[2] != "current"), "")
        self.check(J, "refreshSucceedsWithGeneration", doc.get("outcome") in ("succeeded", "no_change") and bool(generation), out[-300:])
        errors = result_errors(doc) if doc else ["no result"]
        self.check(J, "refreshResultValidates", not errors, str(errors)[:300])
        self.diag(J, "refresh result: " + out[:1800])
        # PV-221: the generation's yazi/ directory holds the assets of the marker byte for byte; nothing is written below ~/.config/yazi (PV-073).
        rc, same = self.sh(J, "generation_assets",
                           'cur=$(find "$HOME" /tmp -path "*aibox/generated/current" 2>/dev/null | head -1); g=$(readlink -f "$cur"); root=$(sed -n \'s/.*"assetRoot": *"\\(.*\\)".*/\\1/p\' /usr/local/share/aibox/preview/feature.json); '
                           'n=$(find "$g/yazi" -type f 2>/dev/null | wc -l); if [ "$n" -gt 0 ] && diff -r "$g/yazi" "${root}yazi" >/dev/null 2>&1; then echo "SAME $n"; else echo "DIFFERENT $n $g $root"; fi')
        self.ev.at_least(J, "generationAssetsCounted", int(same.split()[1]) if same.startswith(("SAME", "DIFFERENT")) and same.split()[1].isdigit() else 0, files=0)
        self.check(J, "generationHoldsYaziAssets", same.startswith("SAME"), same)
        rc, home = self.sh(J, "no_yazi_config", 'test -e "$HOME/.config/yazi" && echo PRESENT || echo ABSENT')
        self.check(J, "nothingBelowHomeConfigYazi", home == "ABSENT", home)

    def demo_nomarker(self, J: str, ex: Path):
        """TW-194, TW-292: a definition that selects workspace/preview whose marker does not exist yet refreshes with rebuildRequired true and no yazi part."""
        if not self.container("demo-nomarker", {"workspace/runtime": {}, "workspace/terminal": {}}):
            self.check(J, "missingMarkerRebuildRequired", False, "container did not start"); return
        self.copy_in(ex / ".devcontainer", "/tmp/demo-dc")
        self.sh(J, "demo_setup3", "mkdir -p /tmp/demo/.devcontainer && cp /tmp/demo-dc/devcontainer.json /tmp/demo/.devcontainer/")
        rc, out = self.sh(J, "refresh_nomarker", "cd /tmp/demo && aibox refresh --project /tmp/demo --format json", timeout=300)
        try:
            doc = json.loads(out)
        except ValueError:
            doc = {}
        data = doc.get("data") or {}
        files = data.get("changedFiles") or []
        self.check(J, "missingMarkerRebuildRequired", doc.get("outcome") in ("succeeded", "no_change") and data.get("rebuildRequired") is True and not any("/yazi/" in f for f in files), out[:600])

    def demo_tools(self, J: str, ex: Path):
        rc, out = self.sh(J, "render_svg", "cd /tmp/demo && aibox-preview render docs/diagram.svg --format json")
        try:
            rs = json.loads(out)
        except ValueError:
            rs = {}
        self.check(J, "svgRendered", rs.get("status") == "rendered" and bool(rs.get("tool")), out[:300])
        rc, out = self.sh(J, "build", "cd /tmp/demo && aibox-tex build --format json", timeout=600)
        try:
            b = json.loads(out)
        except ValueError:
            b = {}
        docs = b.get("documents", [])
        self.ev.at_least(J, "documentsCounted", len(docs), documents=len(docs))
        self.check(J, "bothDocumentsBuild", len(docs) == 2 and all(d.get("status") == "built" for d in docs), out[:300])
        if self.container("demo-notex", {**BASE, **TOOLS}):
            self.copy_in(ex / "docs", "/tmp/demo-docs"); self.copy_in(ex / ".devcontainer", "/tmp/demo-dc")
            self.sh(J, "demo_setup2", "mkdir -p /tmp/demo/.devcontainer /tmp/demo/docs && cp -r /tmp/demo-docs/. /tmp/demo/docs/ && cp /tmp/demo-dc/devcontainer.json /tmp/demo/.devcontainer/")
            rc, out = self.sh(J, "build2", "cd /tmp/demo && aibox-tex build --format json")
            self.check(J, "toolchainMissingExit3", rc == 3 and "toolchain_missing" in out, out[:300])
            rc, alive = self.sh(J, "alive", "echo alive")
            self.check(J, "workspaceKeepsRunning", alive == "alive")
        else:
            self.check(J, "toolchainMissingExit3", False, "container did not start")


JOURNEY_METHODS = {j: "j" + j[-2:] for j in ALL_JOURNEYS}


def run_document(ev, commit: str, selected: list[str]) -> dict:
    journeys = [ev.journeys[j] if j in ev.journeys else {"id": j, "result": "not_run" if j not in selected else "fail", "checks": []} for j in ALL_JOURNEYS]
    return {"schemaVersion": "aibox.preview-host-run/v1", "commit": commit, "journeys": journeys, "missingInputs": sorted(ev.missing), "cleanup": ev.cleanup}


def run_all(rec, args, selected: list[str], out: Path, aibox: Path, *, publisher=None, prepare=True, human: dict | None = None):
    ev = PvEvidence()
    ledger = v11.Ledger(rec.work / "ledger.json", rec.run_id)
    host = PvHost(rec, ledger, ev, aibox, args, publisher)
    host.human = human or {}
    versions: dict = {}
    code, arch, engine_version = 1, "amd64", ""
    try:
        info = json.loads(rec.run(["docker", "info", "--format", "{{json .}}"], timeout=60, check=True).stdout)
        if info.get("OSType") != "linux" or info.get("Architecture") not in ("x86_64", "amd64"):
            raise v11.Refusal("the Docker server is not linux/amd64")
        engine_version = str(info.get("ServerVersion", ""))
        host.before = host.inventory()
        if prepare:
            v11.prepare_cli(rec)
        host.diag_dir = rec.work / "diagnostics"
        for jid in ALL_JOURNEYS:
            if jid not in selected:
                continue
            try:
                getattr(host, JOURNEY_METHODS[jid])()
            except (v11.Infrastructure, v11.MissingInput) as exc:
                print(f"{jid}: {exc}", file=sys.stderr)
                host.diag(jid, f"EXCEPTION {exc}")
                ev.fail(jid)
            except Exception as exc:  # noqa: BLE001
                print(f"{jid}: {type(exc).__name__}: {exc}", file=sys.stderr)
                host.diag(jid, f"EXCEPTION {type(exc).__name__}: {exc}")
                ev.fail(jid)
            if not ev.journeys.get(jid, {}).get("checks"):
                ev.check(jid, "noCheckRan", False)
        for tool, cmd in (("tmux", "tmux -V"), ("vim", "vim --version | head -1"), ("yazi", "yazi --version")):
            if host.cid:
                versions[tool] = re.sub(r"^\S+\s+", "", host.out("version", cmd + " 2>&1"))[:64] or "unknown"
        code = 0 if all(ev.journeys.get(j, {}).get("result") == "pass" for j in selected) else 1
    except (v11.Infrastructure, v11.Refusal) as exc:
        print(f"verify-v1-13-host: {exc}", file=sys.stderr)
        code = 2
    except KeyboardInterrupt:
        print("verify-v1-13-host: interrupted; cleaning up", file=sys.stderr)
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
            print("verify-v1-13-host: the call log holds forbidden calls", file=sys.stderr)
            code = 2
        try:
            out.mkdir(parents=True, mode=0o700)
            doc = evidence_document(ev, host.commit, arch, engine_version, versions, host.human, selected)
            errs = schema_errors(doc)
            if errs:
                raise v11.Infrastructure(f"the evidence does not validate: {errs[:3]}")
            data = (json.dumps(doc, indent=2) + "\n").encode()
            if v11.scan_bytes(data, host.canaries):
                raise v11.Infrastructure("the evidence holds a canary; it is not written")
            (out / "host-evidence.json").write_bytes(data)
            (out / "host-run.json").write_bytes((json.dumps(run_document(ev, host.commit, selected), indent=2) + "\n").encode())
            if host.diag_dir and host.diag_dir.is_dir():
                shutil.copytree(host.diag_dir, out / "diagnostics")
            print(f"evidence: {out / 'host-evidence.json'}")
        except Exception as exc:  # noqa: BLE001
            print(f"verify-v1-13-host: evidence not written: {exc}", file=sys.stderr)
            code = 2
    return code, ev


def load_human(path: str | None) -> dict:
    if not path:
        return {}
    doc = json.loads(Path(path).read_text())
    allowed = {n for names in HUMAN_REQUIRED.values() for n in names}
    if not isinstance(doc, dict) or set(doc) - {"results"} or any(k not in allowed or not isinstance(v, bool) for k, v in (doc.get("results") or {}).items()):
        raise ValueError("the human evidence file holds members or results that this gate does not define")
    return doc


def selftest() -> int:
    """Checks of this script itself, without a host: each check is shown able to fail."""
    problems: list[str] = []

    def expect(ok: bool, what: str):
        if not ok:
            problems.append(what)

    ev = PvEvidence()
    empty = evidence_document(ev, "0" * 40, "amd64", "27.5.1", {}, {}, ["J-PV-30"])
    expect(schema_errors(empty) == [], "an empty journey yields a valid document")
    expect(empty["journeys"][0]["passed"] is False, "a journey without checks is a failure, not a pass")
    ev.check("J-PV-30", "a", True)
    ev.check("J-PV-30", "b", False)
    expect(evidence_document(ev, "0" * 40, "amd64", "1", {}, {}, ["J-PV-30"])["journeys"][0]["passed"] is False, "one failed check fails the journey")
    ev.at_least("J-PV-31", "counted", 0)
    expect(ev.journeys["J-PV-31"]["result"] == "fail", "a count of zero is a failed check (no vacuous pass)")
    ev.at_least("J-PV-32", "counted", 3)
    expect(ev.journeys["J-PV-32"]["result"] == "pass", "a positive count passes")
    doc = json.loads((SPEC / "fixtures/evidence/host-evidence.example.json").read_text())
    expect(schema_errors(doc) == [], "the example evidence validates")
    expect(bool(schema_errors({**doc, "extra": 1})), "an extra member is refused by the schema")
    for p in sorted((SPEC / "fixtures/evidence/invalid").glob("*.json")):
        expect(bool(schema_errors(json.loads(p.read_text()))), f"{p.name} is refused")
    d = evidence_document(ev, "0" * 40, "amd64", "1", {}, {}, ["J-PV-36", "J-PV-37"])
    expect(d["booleans"].get("browserShowsPdfAndReloads") is False and d["booleans"].get("clientForwardsPort") is False, "human results default to false (unverified)")
    with tempfile.TemporaryDirectory() as t:
        f = Path(t) / "h.json"
        f.write_text(json.dumps({"results": {"clientForwardsPort": True}}))
        expect(load_human(str(f))["results"]["clientForwardsPort"] is True, "human evidence is read")
        f.write_text(json.dumps({"results": {"invented": True}}))
        try:
            load_human(str(f)); expect(False, "an undefined human result is refused")
        except ValueError:
            pass
        corpus = write_corpus(Path(t) / "c")
        expect(len(corpus) >= 20, f"the corpus has a file per format ({len(corpus)})")
        hostile = write_hostile(Path(t) / "h")
        expect(len(hostile) >= 10, "the hostile corpus is written")
        expect(not (Path(t) / "PWNED-name").exists(), "writing the hostile names runs nothing")
    expect(set(JOURNEY_METHODS) == set(ALL_JOURNEYS) and all(hasattr(PvHost, m) for m in JOURNEY_METHODS.values()), "every journey has a method")
    j = re.findall(r"^### (J-PV-\d\d): .*?\*\*Kind:\*\* (\w+)", (SPEC / "journeys.md").read_text(), re.M | re.S)
    expect(sorted(i for i, k in j if k == "host") == sorted(ALL_JOURNEYS), "the host journeys of journeys.md are exactly J-PV-30 to J-PV-38")
    expect(bool(v11.forbidden_argv(["docker", "system", "prune"])), "the call filter of V1-11 refuses prune")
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
    ap.add_argument("--human-evidence")
    args = ap.parse_args(argv)
    if args.selftest:
        return selftest()
    problems = v11.refusals(args)
    if not args.aibox:
        problems.append("--aibox is required")
    if not args.output:
        problems.append("--output is required")
    unknown = [j for j in args.journey if j not in ALL_JOURNEYS]
    if unknown:
        problems.append(f"unknown journeys {unknown}")
    human = {}
    try:
        human = load_human(args.human_evidence)
    except (OSError, ValueError) as exc:
        problems.append(f"--human-evidence: {exc}")
    if problems:
        for p in problems:
            print(f"verify-v1-13-host: {p}", file=sys.stderr)
        return 2
    selected = args.journey or ALL_JOURNEYS
    import signal
    signal.signal(signal.SIGINT, signal.default_int_handler)
    signal.signal(signal.SIGTERM, lambda *_: (_ for _ in ()).throw(KeyboardInterrupt()))
    aibox = Path(args.aibox).resolve()
    if not os.access(aibox, os.X_OK):
        print("verify-v1-13-host: --aibox is not an executable file", file=sys.stderr)
        return 2
    if v11.scanner_self_test():
        print("verify-v1-13-host: the canary scanner self-test failed", file=sys.stderr)
        return 2
    work = Path(tempfile.mkdtemp(prefix="aibox-v1-13-host-")).resolve()
    rec = v11.Recorder(work, uuid.uuid4().hex[:12], os.environ.get("DOCKER_HOST"))
    code, ev = run_all(rec, args, selected, Path(args.output), aibox, human=human)
    if ev.cleanup["leftover"]:
        print(f"verify-v1-13-host: {ev.cleanup['leftover']} resource(s) left; ledger kept at {work / 'ledger.json'}", file=sys.stderr)
        return max(code, 1)
    shutil.rmtree(work, ignore_errors=True)
    return code


if __name__ == "__main__":
    sys.exit(main())
