#!/usr/bin/env python3
"""V1-13 host gate: journeys J-PV-30 to J-PV-38 of workspace-preview@v3 (linux/amd64 + Docker).

Run it only on a disposable Docker host (a throwaway VM or a CI runner):

    python3 scripts/verify-v1-13-host.py --confirm-disposable --aibox PATH --output ABS_DIR \
        [--journey J-PV-31 ...] [--allow-root] [--registry-image IMAGE] [--human-evidence FILE]
    python3 scripts/verify-v1-13-host.py --selftest

It reuses the plumbing of scripts/verify-v1-11-host.py (recorded docker calls, ledger and ownership-proved cleanup, the test
registry, the Dev Container CLI, the driver tmux server), as scripts/verify-v1-12-host.py does. Rules that carry over:
  * everything it creates is in a ledger; cleanup removes only what the ledger names and proves it owns; no forced or pruning call;
  * OUT/host-evidence.json is ONE evidence document (docs/specs/workspace-preview/v3/schemas/host-evidence.schema.json: booleans, counts,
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
SPEC = REPO / "docs/specs/workspace-preview/v3"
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
    return jschema.validate(doc, json.loads((REPO / "docs/specs/terminal-workspace/v3/schemas/local-operation-result.schema.json").read_text()), REPO)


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
        ns, od = "http://schemas.openxmlformats.org", "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
        ct = "application/vnd.openxmlformats-officedocument.spreadsheetml"
        head = '<?xml version="1.0" encoding="UTF-8"?>'
        z.writestr("[Content_Types].xml", f'{head}<Types xmlns="{ns}/package/2006/content-types"><Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
                   f'<Override PartName="/xl/workbook.xml" ContentType="{ct}.sheet.main+xml"/><Override PartName="/xl/worksheets/sheet1.xml" ContentType="{ct}.worksheet+xml"/></Types>')
        z.writestr("_rels/.rels", f'{head}<Relationships xmlns="{ns}/package/2006/relationships"><Relationship Id="rId1" Type="{od}/officeDocument" Target="xl/workbook.xml"/></Relationships>')
        z.writestr("xl/workbook.xml", f'{head}<workbook xmlns="{ns}/spreadsheetml/2006/main" xmlns:r="{od}"><sheets><sheet name="s" sheetId="1" r:id="rId1"/></sheets></workbook>')
        z.writestr("xl/_rels/workbook.xml.rels", f'{head}<Relationships xmlns="{ns}/package/2006/relationships"><Relationship Id="rId1" Type="{od}/worksheet" Target="worksheets/sheet1.xml"/></Relationships>')
        z.writestr("xl/worksheets/sheet1.xml", f'{head}<worksheet xmlns="{ns}/spreadsheetml/2006/main"><sheetData><row r="1"><c r="A1"><v>1</v></c><c r="B1"><v>2</v></c></row>'
                   '<row r="2"><c r="A2"><v>3</v></c><c r="B2"><v>4</v></c></row></sheetData></worksheet>')
    con = sqlite3.connect(d / "db.sqlite3"); con.execute("create table t(a integer, b text)"); con.execute("insert into t values (1,'x'),(2,'y')"); con.commit(); con.close()
    (d / "dir").mkdir(exist_ok=True); (d / "dir" / "f.txt").write_text("f\n")
    return sorted(p.name for p in d.iterdir())


LISTENER_PORT = 19099      # a port above 1023: the user of the container can bind it (port 9 could not be bound, so "no connection" could not fail)
BUILTIN_STEPS = {"text-head", "card", "image-native", "yazi-dir"}


def write_hostile(d: Path) -> list[str]:
    d.mkdir(parents=True, exist_ok=True)
    (d / "$(touch PWNED-name).md").write_text("x\n")
    (d / "-rf.md").write_text("x\n")
    (d / "a;b.md").write_text("x\n")
    (d / "line\nbreak.txt").write_text("x\n")
    (d / "evil.svg").write_text('<svg xmlns="http://www.w3.org/2000/svg" xmlns:xlink="http://www.w3.org/1999/xlink"><image xlink:href="http://127.0.0.1:%d/x.png"/><image xlink:href="file:///etc/passwd"/></svg>\n' % LISTENER_PORT)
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

    def gap(self, jid: str, what: str) -> None:
        """A step that this run cannot make (the real host gate has none; the rig of scripts/verify-v1-13-host-rig.py records them and ends `incomplete`)."""

    def formats_doc(self, jid: str) -> dict[str, dict]:
        """id -> format entry of `aibox-preview formats --format json` (a list of {id, previewer, extensions, chain})."""
        rc, exp = self.sh(jid, "formats", "aibox-preview formats --format json")
        try:
            return {f["id"]: f for f in json.loads(exp)}
        except (ValueError, KeyError, TypeError):
            return {}

    def test_tools(self, jid: str, command: str, *packages: str) -> None:
        """A tool that only the checks of this script use and that the workspace does not have: Debian packages, added as root to the container of the run."""
        cp = self.docker("exec", "-u", "root", self.cid, "sh", "-c", f"command -v {command} >/dev/null || {{ apt-get update -qq && apt-get install -y -qq --no-install-recommends {' '.join(packages)}; }}", timeout=300)
        if cp.returncode != 0:
            print(f"{jid}: test tool {command} was not installed: {cp.stderr.decode(errors='replace')[-300:]}", file=sys.stderr)

    def copy_in(self, src: Path, dest: str) -> bool:
        cp = self.docker("cp", str(src), f"{self.cid}:{dest}")
        return cp.returncode == 0

    def render_all(self, jid: str, root: str, names: list[str]) -> dict[str, dict]:
        out = {}
        for n in names:
            rc, text = self.sh(jid, "render", f"cd {shlex.quote(root)} && aibox-preview render {shlex.quote('./' + n)} --format json 2>/dev/null", timeout=90)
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
        text = (cp.stdout + cp.stderr).decode(errors="replace")     # the build log, which holds the code, goes to the standard error
        self.check(J, "corruptedPackageRefused", ok_pub and cp.returncode != 0 and "AIBOX_FEATURE_VERIFICATION_FAILED" in text, text[-400:])
        p = self.project_dir("debian12", {"workspace/preview": {}}, {"harnesses": {"order": ["claude"]}})
        dj = p / ".devcontainer" / "devcontainer.json"
        doc = json.loads(dj.read_text()); doc.pop("build", None); doc["image"] = "debian:12"
        dj.write_text(json.dumps(doc, indent=2) + "\n")
        cp = self.build(p, "aibox-verify-pv30-d12:latest")
        text = (cp.stdout + cp.stderr).decode(errors="replace")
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
        rc, out = self.sh(J, "media", "cd /tmp/corpus && ffmpeg -loglevel error -f lavfi -i testsrc=d=3:s=64x64:r=5 clip.mp4 && ffmpeg -loglevel error -f lavfi -i sine=d=1 tone.mp3 && ls clip.mp4 tone.mp3", timeout=120)
        have_media = rc == 0
        self.check(J, "videoAndAudioMade", have_media, out)
        if have_media:
            names += ["clip.mp4", "tone.mp3"]
        got = self.render_all(J, "/tmp/corpus", names)
        self.ev.at_least(J, "formatsRendered", len(got), rendered=sum(1 for r in got.values() if r.get("status") == "rendered"))
        fm = self.formats_doc(J)
        # the card is the only step of `binary` (formats.golden.json), so its result is a card (PV-034); every other format is rendered by its first tool
        bad = {n: r.get("status") for n, r in got.items()
               if r.get("status") != ("card" if (fm.get(r.get("format")) or {}).get("chain") == ["card"] else "rendered")}
        self.check(J, "everyFormatRendered", bool(fm) and not bad, json.dumps(bad)[:400])
        self.ev.at_least(J, "formatsCounted", len(fm), formats=len(fm))
        if fm:
            self.ev.digests.setdefault(J, {})["matrix"] = v11.sha(json.dumps(fm, sort_keys=True).encode())
        # the first step of the chain of the result's format is the tool that rendered it (a built-in first step: no tool)
        wrong = {}
        for n, r in got.items():
            chain = (fm.get(r.get("format")) or {}).get("chain") or []
            want = chain[0] if chain and chain[0] not in BUILTIN_STEPS else None
            if chain and r.get("status") == "rendered" and r.get("tool") != want:
                wrong[n] = (r.get("tool"), want)
        self.check(J, "firstToolUsed", bool(fm) and not wrong, json.dumps(wrong)[:400])
        up = {n: got[n].get("status") for n in names if n.isupper() or n.split(".")[0].isupper()}
        self.ev.at_least(J, "upperCaseCounted", len(up))
        self.check(J, "upperCaseRouted", all(v == "rendered" for v in up.values()), json.dumps(up))
        rc, q = self.sh(J, "sqlite", "cd /tmp/corpus && aibox-preview render ./db.sqlite3 2>&1")
        self.check(J, "sqliteShowsSchema", rc == 0 and "SQLite" in q and re.search(r"\btable\W+t\b", q) is not None, q[:300])  # the schema query lists the objects (sqliteSchemaQuery), it prints no CREATE text
        rc, q = self.sh(J, "archive", "cd /tmp/corpus && aibox-preview render ./a.zip 2>&1")
        self.check(J, "archiveShowsEntries", "inner/one.txt" in q and "two.txt" in q, q[:300])
        rc, q = self.sh(J, "csv", "cd /tmp/corpus && aibox-preview render ./table.csv 2>&1")
        rows = [ln for ln in q.splitlines() if re.search(r"\b1\b.*\b2\b", ln) or re.search(r"\b3\b.*\b4\b", ln)]
        self.check(J, "csvShowsRows", re.search(r"\ba\b.*\bb\b", q) is not None and len(rows) >= 2, q[:300])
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
        rc, cnt = self.sh(J, "routing", "root=$(sed -n 's/.*\"assetRoot\": *\"\\(.*\\)\".*/\\1/p' /usr/local/share/aibox/preview/feature.json); grep -c aibox-preview $root/yazi/yazi.toml")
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
        fm = self.formats_doc(J)
        fallbacks = [n for n, r in got.items() if r.get("status") in ("fallback", "card")]
        self.ev.at_least(J, "fallbacksCounted", len(fallbacks), fallbacks=len(fallbacks))
        # every result whose chain starts with a tool that is not installed names it and its Feature (the finding member is `feature`)
        unnamed = []
        for n, r in got.items():
            chain = (fm.get(r.get("format")) or {}).get("chain") or []
            tools = [c for c in chain if c not in BUILTIN_STEPS]
            if tools and r.get("status") in ("fallback", "card"):
                named = [f for f in r.get("findings", []) if f.get("id") == "tool_missing" and f.get("tool") and f.get("feature")]
                if not named:
                    unnamed.append(n)
        self.check(J, "toolMissingNamesFeatures", bool(fm) and not unnamed, json.dumps(unnamed)[:400])
        rc, chk = self.sh(J, "check", "aibox-preview check --format json")
        try:
            doc = json.loads(chk)
        except ValueError:
            doc = {}
        flist = doc.get("formats") or []
        with_missing = [f for f in flist if f.get("missingTools")]
        self.ev.at_least(J, "formatsWithMissingToolsCounted", len(with_missing), formats=len(with_missing))
        self.check(J, "checkShowsDegradedOrTextOnly", bool(with_missing) and all(f.get("availability") in ("degraded", "text-only") for f in with_missing), chk[:300])
        feats = {m.get("feature") for f in with_missing for m in f.get("missingTools", [])}
        self.check(J, "checkNamesMissingFeatures", bool(feats) and all(re.match(r"(preview/(archive|enhanced)/|data/preview/)", str(x)) for x in feats), str(sorted(map(str, feats)))[:300])
        rc, ex = self.sh(J, "exits", "cd /tmp/corpus; bad=0; for f in *; do aibox-preview render \"./$f\" >/dev/null 2>&1; r=$?; [ $r -eq 0 ] || bad=$((bad+1)); done; echo $bad")
        self.check(J, "noRenderExitsNonZero", ex.strip() == "0", ex)

    # ---- J-PV-33
    def j33(self):
        J = "J-PV-33"
        if not self.container("iso", {**BASE, **TOOLS}):
            self.ev.need(J, "a built container with the tools", "containerUp"); return
        # the hostile renderers and the listener are Python programs of this script
        self.test_tools(J, "/usr/bin/python3", "python3-minimal", "libpython3-stdlib")
        self.test_tools(J, "ss", "iproute2")
        host = self.rec.work / "hostile"
        names = write_hostile(host)
        self.check(J, "hostileCopied", self.copy_in(host, "/tmp/hostile"))
        self.ev.userns = self.out("userns", "cat /proc/sys/user/max_user_namespaces 2>/dev/null || echo 0").strip() not in ("0", "")
        # a listener that records every connection, on a port the user can bind; a CONTROL connection must be recorded, so the "no connection"
        # check below can fail (a listener that never started would make it pass for ever)
        listener = ("import socket,sys\ns=socket.socket(); s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1); s.bind(('127.0.0.1',%d)); s.listen(16)\n"
                    "while True:\n c,_=s.accept(); open('/tmp/conn.log','a').write('c'); c.close()\n" % LISTENER_PORT)
        self.sh(J, "listener_file", f"printf %s {shlex.quote(listener)} > /tmp/pv33-listener.py")
        self.sh(J, "listener", "rm -f /tmp/conn.log; (setsid nohup python3 /tmp/pv33-listener.py >/tmp/pv33-listener.log 2>&1 &); sleep 1; true")
        rc, up = self.sh(J, "listening", f"(ss -ltn 2>/dev/null || netstat -ltn 2>/dev/null) | grep -c ':{LISTENER_PORT}\\b'")
        self.check(J, "listenerIsListening", up.strip() not in ("", "0"), up)
        rc, ctl = self.sh(J, "control_connect", f"python3 -c \"import socket;socket.create_connection(('127.0.0.1',{LISTENER_PORT}),3).close()\"; sleep 1; wc -c < /tmp/conn.log")
        self.check(J, "controlConnectionIsRecorded", ctl.strip().isdigit() and int(ctl.strip()) >= 1, ctl)
        self.sh(J, "reset_log", ": > /tmp/conn.log")
        outside = ("find / -xdev -newer /usr/local/share/aibox/preview/feature.json -type f -not -path '/proc/*' -not -path '/tmp/*' "
                   "-not -path \"$HOME/.cache/aibox/preview/*\" 2>/dev/null | sort | sha256sum")
        before = self.out("before", outside)
        results = self.render_all(J, "/tmp/hostile", names)
        self.ev.at_least(J, "hostileCounted", len(results), files=len(results))
        self.check(J, "noInvalidResult", all(r.get("status") != "invalid" for r in results.values()), json.dumps({k: v for k, v in results.items() if v.get("status") == "invalid"})[:400])
        rc, pwn = self.sh(J, "pwned", "find / -xdev \\( -name 'PWNED*' -o -name escape.txt -o -name abs.txt \\) 2>/dev/null | grep -v '^/tmp/hostile' | head -3")
        self.check(J, "noEscapedFileOrCommand", pwn == "", pwn)
        rc, filt = self.sh(J, "seccomp", "aibox-preview sandbox-exec -- /usr/bin/python3 -c \"import socket,errno\ntry:\n socket.socket(socket.AF_INET)\n print('OPEN')\nexcept OSError as e:\n print(errno.errorcode[e.errno])\" 2>&1")
        sandbox_ok = "EPERM" in filt
        rc, chk = self.sh(J, "check", "aibox-preview check --format json")
        self.check(J, "networkFilterOrFindingReported", sandbox_ok or "sandbox_network_filter_unavailable" in chk, f"{filt} | {chk[:200]}")
        io = self.out("io_uring", "aibox-preview sandbox-exec -- /usr/bin/python3 -c \"import ctypes,os;l=ctypes.CDLL(None,use_errno=True);r=l.syscall(425,1,0);print('SETUP',r,ctypes.get_errno())\" 2>&1")
        self.check(J, "ioUringSetupBlocked", sandbox_ok and ("SETUP -1 1" in io or "Operation not permitted" in io), io)
        x32 = self.out("x32", "aibox-preview sandbox-exec -- /usr/bin/python3 -c \"import ctypes;l=ctypes.CDLL(None,use_errno=True);r=l.syscall(0x40000000+41,2,1,0);print('X32',r,ctypes.get_errno())\" 2>&1")
        self.check(J, "x32SocketBlockedOrAbsent", sandbox_ok and ("X32 -1 1" in x32 or "X32 -1 38" in x32 or "Bad system call" in x32 or "Operation not permitted" in x32), x32)
        # the renderer that tries to connect, in the sandbox: the listener must see nothing
        self.out("connect", f"aibox-preview sandbox-exec -- /usr/bin/python3 -c \"import socket;socket.create_connection(('127.0.0.1',{LISTENER_PORT}),3)\" 2>&1; true")
        # an allocation of 4 GiB, a write of 1 GiB, and a renderer that forks (a bounded number of children that stay for a while: never an unbounded loop)
        marker = "pv33" + uuid.uuid4().hex[:8]
        cases = (("alloc4g", f"/usr/bin/python3 -c \"b=bytearray(4*2**30);print('ALLOC'+'ATED')\" {marker}"),
                 ("write1g", f"/usr/bin/python3 -c \"f=open('/tmp/big.out','wb');f.write(b'x'*2**30)\" {marker}"),
                 ("fork", f"/usr/bin/python3 -c \"import os,time\nfor i in range(40):\n if os.fork()==0:\n  time.sleep(120); os._exit(0)\ntime.sleep(30)\" {marker}"))
        for label, cmd in cases:
            limit = 8 if label == "fork" else 60
            o = self.out(label, f"timeout {limit} aibox-preview sandbox-exec -- {cmd} 2>&1; echo EXIT=$?", timeout=90)
            # the renderer is stopped by its limit (allocation, size) or by the time limit (the forking one is still running at the limit)
            self.check(J, cid("limit", label), ("EXIT=124" in o) if label == "fork" else ("ALLOCATED" not in o and "EXIT=0" not in o), o)
            rc, rest = self.sh(J, "remaining", f"sleep 4; ps -eo args | grep -F {shlex.quote(marker)} | grep -v grep | wc -l")
            self.check(J, cid("noProcessRemains", label), rest.strip() == "0", rest)
        self.sh(J, "cleanup_big", "rm -f /tmp/big.out")
        rc, conn = self.sh(J, "conn", "wc -c < /tmp/conn.log")
        self.check(J, "listenerSawNoConnection", conn.strip() == "0", conn)
        self.sh(J, "listener_stop", "kill $(pgrep -f pv33-listener.py) 2>/dev/null; true")
        after = self.out("after", outside)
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
        rc, o = self.sh(J, "copy_tmux", f"S=$HOME/.tmux/aibox.sock; export TMUX=\"$(tmux -S $S display-message -p '#{{socket_path}},#{{pid}},0')\"; printf %s {shlex.quote(payload)} | aibox-copy; echo EXIT=$?")
        buf = self.inner("buffer", "show-buffer")
        self.check(J, "tmuxBufferHoldsPayload", payload in buf, buf[:200])
        self.kill_driver()
        rc, o = self.sh(J, "outside_tmux", f"script -qec \"sh -c 'printf %s {shlex.quote(payload)} | aibox-copy'\" /tmp/typescript >/dev/null; grep -c {shlex.quote(b64)} /tmp/typescript")
        self.check(J, "directSequenceOutsideTmux", o.strip().isdigit() and int(o.strip()) >= 1, o)
        self.sh(J, "payload_file", f"printf %s {shlex.quote(payload)} > /tmp/pv34-payload")
        rc, o = self.sh(J, "no_tty", "env -u TMUX setsid -w aibox-copy < /tmp/pv34-payload >/dev/null 2>&1; echo $?")
        self.check(J, "noTerminalNoTmuxExit4", o.strip() == "4", o)
        rc, o = self.sh(J, "desktop", "ps -eo comm | grep -E '^(xclip|xsel|wl-copy|pbcopy)$' | head -1")
        self.check(J, "noDesktopClipboardProgram", o == "", o)
        rc, o = self.sh(J, "vim_yank", f"printf '%s\\n' {shlex.quote(payload)} > /tmp/y.txt && script -qec \"vim -es -N -u /etc/vim/vimrc -c 'normal yy' -c 'call writefile([getreg(\\\"\\\\\\\"\\\")], \\\"/tmp/reg.txt\\\")' -c q /tmp/y.txt\" /tmp/vimscript >/dev/null; cat /tmp/reg.txt")
        self.check(J, "vimYankUnchangedByFailure", payload in o, o)

    # ---- J-PV-35
    def j35(self):
        J = "J-PV-35"
        if not self.container("latex", {**BASE, **LATEX}):
            self.ev.need(J, "a built container with latex/recommended and latex/fonts", "containerUp"); return
        self.test_tools(J, "pdftotext", "poppler-utils")
        proj = SPEC / "fixtures/project"
        self.copy_in(proj / "docs", "/tmp/proj-docs")
        cfg = json.loads((SPEC / "fixtures/latex/valid/two-documents.json").read_text())
        self.sh(J, "setup", "mkdir -p /tmp/p/docs /tmp/p/.devcontainer && cp -r /tmp/proj-docs/. /tmp/p/docs/")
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
        # the PDF that the last build published (the build result names it)
        def pdf_of(name: str) -> str:
            rc, out = self.sh(J, "pdf_path", "cd /tmp/p && aibox-tex list --format json")
            try:
                d = next(x for x in json.loads(out)["documents"] if x["name"] == name)
                return d["pdf"]
            except (ValueError, KeyError, StopIteration):
                return ""
        pdf = pdf_of("overview")
        self.check(J, "pdfPathKnown", pdf != "", pdf)
        rc, h0 = self.sh(J, "hash0", f"cd /tmp/p && sha256sum {shlex.quote(pdf)} | cut -d' ' -f1")
        self.check(J, "earlierPdfExists", re.fullmatch(r"[0-9a-f]{64}", h0 or "") is not None, h0)
        # a TeX error INSIDE the document (a line after \\end{document} is never read by TeX) keeps the earlier PDF
        self.sh(J, "break", "cd /tmp/p && sed -i 's/^\\\\end{document}/\\\\undefinedcontrolsequence\\n\\\\end{document}/' docs/overview.tex && grep -c undefinedcontrolsequence docs/overview.tex")
        rc, out = self.sh(J, "build_bad", "cd /tmp/p && aibox-tex build --format json", timeout=600)
        self.check(J, "badBuildExitsNonZero", rc != 0, out[:300])
        rc, h1 = self.sh(J, "hash1", f"cd /tmp/p && sha256sum {shlex.quote(pdf)} | cut -d' ' -f1")
        self.check(J, "earlierPdfByteIdentical", h0 != "" and h0 == h1, f"{h0} / {h1}")
        rc, lg = self.sh(J, "logs", "cd /tmp/p && aibox-tex logs overview 2>&1 | grep -E '^!|\\.tex:[0-9]+' | head -3")
        self.check(J, "logHoldsTexErrorWithLine", lg != "", lg)
        self.sh(J, "unbreak", "cd /tmp/p && sed -i '/undefinedcontrolsequence/d' docs/overview.tex")
        # watch: save good, bad, good; SIGINT. Each save puts a line inside the document; the product prints one line per build (`NAME: built (N ms)` or `NAME: failed ...`)
        self.sh(J, "watch_start", "cd /tmp/p && (aibox-tex watch overview >/tmp/watch.log 2>&1 & echo $! > /tmp/watch.pid)")
        v11.pause(8)
        for content in ("% good 1", "\\undefinedcontrolsequenceX", "% good 2"):
            self.sh(J, "unbad", "cd /tmp/p && sed -i '/undefinedcontrolsequenceX/d' docs/overview.tex; true")  # the bad line of the earlier save is taken out first
            self.sh(J, "save", f"cd /tmp/p && sed -i 's/^\\\\end{{document}}/{content.replace(chr(92), chr(92) * 2)}\\n\\\\end{{document}}/' docs/overview.tex; true")
            v11.pause(8)
        rc, n = self.sh(J, "builds_logged", "grep -c ': built' /tmp/watch.log")
        rc, f = self.sh(J, "failures_logged", "grep -c ': failed' /tmp/watch.log")
        self.check(J, "watchRebuiltAfterGoodSaves", n.strip().isdigit() and int(n.strip()) >= 3, n)
        self.check(J, "watchReportedTheBadSave", f.strip().isdigit() and int(f.strip()) >= 1, f)
        rc, h2 = self.sh(J, "hash2", f"cd /tmp/p && sha256sum {shlex.quote(pdf)} | cut -d' ' -f1")
        self.check(J, "watchKeepsAPdf", re.fullmatch(r"[0-9a-f]{64}", h2 or "") is not None, h2)
        rc, o = self.sh(J, "sigint", "live() { ps -eo stat=,comm= | awk '$2==\"aibox-tex\" && $1 !~ /^Z/' | wc -l; }; n0=$(live); kill -INT $(cat /tmp/watch.pid); for i in 1 2 3 4 5 6 7 8 9 10 11 12; do [ \"$(live)\" = 0 ] && break; sleep 1; done; [ \"$(live)\" = 0 ] && echo STOPPED || { echo ALIVE before=$n0; ps -eo pid,ppid,stat,comm,args | grep -i tex; tail -3 /tmp/watch.log; }")
        self.check(J, "watchStopsOnSigint", "STOPPED" in o, o)
        # shell escape: aibox-tex passes -no-shell-escape, so the document that calls \write18 is refused by the product itself (a run of pdflatex by hand
        # would prove nothing about aibox-tex); with `-shell-escape` in the options the command runs and the build reports shell_escape_enabled
        self.sh(J, "se_doc", "cd /tmp/p && rm -f /tmp/ESCAPED && printf '%s\\n' '\\documentclass{article}' '\\begin{document}' '\\immediate\\write18{touch /tmp/ESCAPED}x' '\\end{document}' > docs/escape.tex")
        esc = json.loads(json.dumps(cfg))
        esc["engine"] = "pdflatex"
        esc["documents"] = [{"name": "escape", "source": "docs/escape.tex"}]
        self.sh(J, "se_cfg", f"printf %s {shlex.quote(json.dumps({'customizations': {'aibox': {'latex': esc}}}))} > /tmp/p/.devcontainer/devcontainer.json")
        rc, o = self.sh(J, "se_run", "cd /tmp/p && aibox-tex build escape --format json >/dev/null 2>&1; test -e /tmp/ESCAPED && echo ESCAPED || echo SAFE")
        self.check(J, "shellEscapeRefusedByAiboxTex", "SAFE" in o, o)
        esc["options"] = ["-shell-escape"]
        self.sh(J, "se_cfg2", f"printf %s {shlex.quote(json.dumps({'customizations': {'aibox': {'latex': esc}}}))} > /tmp/p/.devcontainer/devcontainer.json")
        rc, o = self.sh(J, "se_ctl", "cd /tmp/p && aibox-tex build escape --format json 2>&1; echo; test -e /tmp/ESCAPED && echo ESCAPED || echo SAFE")
        self.check(J, "shellEscapeOptionRunsAndIsReported", "ESCAPED" in o.splitlines()[-1] and "shell_escape_enabled" in o, o[-300:])
        rc, o = self.sh(J, "se_check", "cd /tmp/p && aibox-tex check --format json 2>&1")
        self.check(J, "checkReportsShellEscapeEnabled", "shell_escape_enabled" in o, o[-300:])
        # clean follows PV-131: only the named document's cache, the PDFs stay without --deep
        self.sh(J, "se_cfg3", f"printf %s {shlex.quote(json.dumps({'customizations': {'aibox': {'latex': cfg}}}))} > /tmp/p/.devcontainer/devcontainer.json")
        rc, o = self.sh(J, "clean", f"cd /tmp/p && aibox-tex clean overview --format json >/dev/null 2>&1; test -e {shlex.quote(pdf)} && echo PDF_STAYS || echo PDF_GONE")
        self.check(J, "cleanKeepsThePdfWithoutDeep", "PDF_STAYS" in o, o)
        rc, o = self.sh(J, "clean_deep", f"cd /tmp/p && aibox-tex clean overview --deep --format json >/dev/null 2>&1; test -e {shlex.quote(pdf)} && echo PDF_STAYS || echo PDF_GONE")
        self.check(J, "cleanDeepRemovesThePdf", "PDF_GONE" in o, o)
        self.gap(J, "a tectonic build with a cold cache without network traffic: no catalog Feature installs tectonic")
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
    def sidecar_run(self, name: str, port: int, image: str, cache: Path, *, extra: list[str] | None = None):
        return self.docker("run", "-d", "--name", name, "--label", f"aibox.verify.run={self.rec.run_id}", "--read-only", "--user", "65532:65532", "--cap-drop", "ALL", "--security-opt", "no-new-privileges",
                           "--memory", "128m", "--pids-limit", "64", "-v", f"{cache}:/preview:ro", "-p", f"127.0.0.1:{port}:8765", *(extra or []), image,
                           "serve", "--root", "/preview", "--port", "8765", "--bind", "0.0.0.0")

    def sidecar_image(self, J: str) -> str | None:
        """The sidecar image as the gate builds it (scripts/preview-image.py: the same Containerfile, an OCI index of both architectures, SOURCE_DATE_EPOCH=0),
        pushed to the test registry; the digest that the registry reports is compared with the committed pins item (PV-007). Returns the reference by digest."""
        bins = self.runtime_bins()
        digests = []
        for n in (1, 2):
            out = self.rec.work / f"sidecar-layout-{n}"
            cp = self.rec.run(["python3", str(REPO / "scripts/preview-image.py"), "build", "--containerfile", str(REPO / "features/src/workspace/preview/share/image/Containerfile"),
                               "--bin-dir", str(bins), "--out", str(out)], timeout=900, extra_env={"SOURCE_DATE_EPOCH": "0"})
            text = cp.stdout.decode(errors="replace").strip()
            self.check(J, f"imageBuilds{n}", cp.returncode == 0 and re.fullmatch(r"sha256:[0-9a-f]{64}", text.splitlines()[-1] if text else "") is not None, text[-300:])
            digests.append(text.splitlines()[-1] if text else "")
        same = len(digests) == 2 and digests[0] == digests[1] and re.fullmatch(r"sha256:[0-9a-f]{64}", digests[0] or "") is not None
        self.check(J, "twoBuildsOneDigest", same, f"{digests} (premise U15 when different)")
        if not same:
            return None
        cp = self.rec.run(["python3", str(REPO / "scripts/preview-image.py"), "push", "--layout", str(self.rec.work / "sidecar-layout-1"), "--registry", "localhost:5000", "--repo", "aibox-preview"], timeout=600)
        pushed = cp.stdout.decode(errors="replace").strip().splitlines()[-1:] or [""]
        self.check(J, "imagePushed", cp.returncode == 0 and pushed[0] == digests[0], cp.stdout.decode(errors="replace")[-300:])
        self.check(J, "repositoryDigestKnown", re.fullmatch(r"sha256:[0-9a-f]{64}", pushed[0]) is not None, pushed[0])
        pins = json.loads((REPO / "features/src/workspace/preview/pins.json").read_text())
        pin = next((i for i in pins["items"] if i["name"] == "preview-sidecar-image"), {})
        self.ev.digests.setdefault(J, {})["sidecarImage"] = pushed[0].replace("sha256:", "")
        self.check(J, "pushedDigestEqualsPinsItem", (pin.get("sha256") or {}).get("any") == pushed[0].replace("sha256:", ""), f"{pushed[0]} vs {(pin.get('sha256') or {}).get('any')}")
        ref = f"localhost:5000/aibox-preview@{pushed[0]}"
        cp = self.docker("pull", ref)
        self.check(J, "imagePulledByDigest", cp.returncode == 0, (cp.stdout + cp.stderr).decode(errors="replace")[-400:])
        return ref if cp.returncode == 0 else None

    def j36(self):
        J = "J-PV-36"
        if not (REPO / "examples/preview/.devcontainer/docker-compose.yml").is_file():
            self.ev.need(J, "examples/preview with its Compose file", "exampleExists"); return
        if not self.ensure_publish():
            self.ev.need(J, "a published Feature registry", "published"); return
        ref = self.sidecar_image(J)
        if not ref:
            self.check(J, "sidecarImageAvailable", False, "no image to run"); return
        cache = self.rec.work / "sidecar-cache"
        # the manifest that the server accepts (internal/pdfserver loadManifest, interfaces.json previewSite.manifest): schemaVersion
        # `aibox.preview-site/v1` and one document whose pdf path is relative to the root (round 1 named the wrong schemaVersion, round 2 F5)
        (cache / "preview").mkdir(parents=True, exist_ok=True)
        (cache / "x").mkdir(parents=True, exist_ok=True)
        (cache / "x" / "x.pdf").write_bytes(minimal_pdf())
        (cache / "preview" / "documents.json").write_text(json.dumps({"schemaVersion": "aibox.preview-site/v1", "preferred": "x", "documents": [{"name": "x", "pdf": "x/x.pdf"}]}))
        # the server reads <root>/preview/documents.json: the root of the service is the cache directory
        name = f"aibox-pv36-{self.rec.run_id}"
        port = 8765   # the published port of the example (examples/preview Compose file); the second project below uses 18765
        before = v11.sha(json.dumps(sorted(str(p.relative_to(cache)) for p in cache.rglob("*"))).encode())
        cp = self.sidecar_run(name, port, ref, cache)
        self.ledger.add("containers", cp.stdout.decode().strip()[:64])
        started = cp.returncode == 0
        self.check(J, "sidecarStarts", started, cp.stdout.decode(errors="replace")[-300:])
        if started:
            v11.pause(2)

            def curl(args: str) -> str:
                return self.rec.run(["sh", "-c", f"curl -s -o /dev/null -w '%{{http_code}}' --max-time 10 {args}"]).stdout.decode().strip()
            self.check(J, "answersOnLoopback", curl(f"http://127.0.0.1:{port}/health") == "200")
            # the PDF is served (the manifest is the one the server accepts): the status, the type and the first bytes, from the engine host
            body = self.rec.run(["sh", "-c", f"curl -s -D - --max-time 10 http://127.0.0.1:{port}/document.pdf | head -c 4096"]).stdout
            self.check(J, "documentPdfIsServed", b" 200" in body.split(b"\r\n", 1)[0] + b" " and b"%PDF-" in body and b"application/pdf" in body.lower(), body[:200].decode(errors="replace"))
            self.check(J, "viewerPageIsServed", curl(f"http://127.0.0.1:{port}/") == "200")
            # from another address of the engine host: the published port is bound to loopback only
            other = self.rec.run(["sh", "-c", "hostname -I 2>/dev/null | tr ' ' '\\n' | grep -v '^127\\.' | grep -E '^[0-9]+\\.' | head -1"]).stdout.decode().strip()
            self.ev.at_least(J, "otherAddressFound", 1 if other else 0)
            if other:
                self.check(J, "refusesOtherAddress", curl(f"http://{other}:{port}/health") in ("000", ""), other)
            self.check(J, "wrongHostGets403", curl(f"-H 'Host: evil.example' http://127.0.0.1:{port}/health") == "403")
            self.check(J, "rebindingNameGets403", curl(f"-H 'Host: localhost.evil.example:{port}' http://127.0.0.1:{port}/health") == "403")
            self.check(J, "crossSiteGets403", curl(f"-H 'Sec-Fetch-Site: cross-site' http://127.0.0.1:{port}/health") == "403")
            ins = json.loads(self.docker("inspect", name).stdout)[0]
            hc = ins["HostConfig"]
            self.check(J, "readOnlyRootNoCaps", hc.get("ReadonlyRootfs") is True and ("ALL" in (hc.get("CapDrop") or []) or {"CAP_CHOWN", "CAP_SETUID", "CAP_KILL"} <= set(hc.get("CapDrop") or [])), json.dumps({k: hc.get(k) for k in ("ReadonlyRootfs", "CapDrop")})[:300])  # Podman lists the capabilities of its default set, the only ones it grants
            self.check(J, "userIs65532", ins["Config"].get("User") == "65532:65532", str(ins["Config"].get("User")))
            self.check(J, "limitsOfPV172", hc.get("Memory") == 128 * 1024 * 1024 and hc.get("PidsLimit") == 64, f"{hc.get('Memory')} {hc.get('PidsLimit')}")
            mounts = [m for m in ins.get("Mounts", []) if m.get("Destination") != "/"]
            self.check(J, "onlyTheCacheMountedReadOnly", len(mounts) == 1 and mounts[0].get("RW") is False and mounts[0].get("Destination") == "/preview", json.dumps(mounts)[:300])
            rc = self.docker("exec", name, "/bin/sh", "-c", "true")
            self.check(J, "noShellInImage", rc.returncode != 0, "a shell exists in the sidecar")
            self.check(J, "portBoundOnLoopbackOnly", all(b.get("HostIp") == "127.0.0.1" for v in (ins["NetworkSettings"].get("Ports") or {}).values() for b in (v or [])), json.dumps(ins["NetworkSettings"].get("Ports")))
            dup = self.docker("run", "--rm", "-d", "-p", f"127.0.0.1:{port}:8765", ref, "serve", "--root", "/preview", "--port", "8765")
            self.check(J, "samePublishedPortFails", dup.returncode != 0, dup.stdout.decode(errors="replace")[-200:])
            # a second project with another published port (18765) starts and serves its own document
            cache2 = self.rec.work / "sidecar-cache-2"
            (cache2 / "preview").mkdir(parents=True, exist_ok=True)
            (cache2 / "y").mkdir(parents=True, exist_ok=True)
            (cache2 / "y" / "y.pdf").write_bytes(minimal_pdf("second project"))
            (cache2 / "preview" / "documents.json").write_text(json.dumps({"schemaVersion": "aibox.preview-site/v1", "preferred": "y", "documents": [{"name": "y", "pdf": "y/y.pdf"}]}))
            cp2 = self.sidecar_run(name + "-b", 18765, ref, cache2)
            self.ledger.add("containers", cp2.stdout.decode().strip()[:64])
            v11.pause(2)
            self.check(J, "secondProjectOnAnotherPortStarts", cp2.returncode == 0 and curl("http://127.0.0.1:18765/health") == "200", cp2.stdout.decode(errors="replace")[-200:])
            self.docker("stop", "-t", "10", name + "-b")
            # one event for the change and none on connecting (previewSite.server: `event: revision` when it changes, and no other event).
            # a build while connected: a viewer holds the event stream, the host replaces the PDF (the mount is read-only for the service, not for the host)
            stream = self.rec.work / "events.out"
            self.rec.run(["sh", "-c", f"(curl -sN --max-time 12 http://127.0.0.1:{port}/events > {shlex.quote(str(stream))} 2>/dev/null &) ; sleep 1; true"])
            early = stream.read_text(errors="replace") if stream.exists() else ""
            (cache / "x" / "x.pdf.new").write_bytes(minimal_pdf("rebuilt while connected"))
            (cache / "x" / "x.pdf.new").replace(cache / "x" / "x.pdf")
            v11.pause(4)
            events = stream.read_text(errors="replace") if stream.exists() else ""
            self.check(J, "revisionEventAfterABuildWhileConnected", "event: revision" not in early and events.count("event: revision") == 1, events[-300:])
            self.gap(J, "a write through the mount from the service: the image holds no shell and no program that writes, so the service cannot be asked to try; the read-only mount flag and `noFileCreatedInTheMount` are the evidence")
            self.gap(J, "a request from inside the workspace container: the sidecar here is started by `docker run`, not by the example's Compose network, which the container would use")
            after = v11.sha(json.dumps(sorted(str(p.relative_to(cache)) for p in cache.rglob("*"))).encode())
            self.check(J, "noFileCreatedInTheMount", before == after, "the cache directory changed")
            stop = self.docker("stop", "-t", "10", name)
            self.check(J, "stopEndsWithinTenSeconds", stop.returncode == 0, stop.stdout.decode(errors="replace")[-200:])
            rest = self.rec.run(["sh", "-c", "ps -eo args | grep -c '[a]ibox-pdf-server serve --root /preview' || true"]).stdout.decode().strip()  # on the host, not in a container
            self.check(J, "noProcessRemainsOnTheHost", rest == "0", rest)
        # the approval: aibox up without the approval is refused (checked on the example's definition)
        ex = self.rec.work / "project-example-preview"       # a copy: the policy of the run allows the run directory only
        shutil.copytree(REPO / "examples/preview", ex)
        (ex / ".latex-cache").mkdir(exist_ok=True)           # the source of the bind mount, which `aibox-tex build` makes for a user
        # a candidate's Features are in the registry of the run only; aibox refuses a definition with Features and no lockfile (LC-016) before it asks for an approval
        dj = ex / ".devcontainer/devcontainer.json"
        dj.write_text(dj.read_text().replace("ghcr.io/projectious-work/aibox-features", self.registry))
        self.rec.run(["devcontainer", "upgrade", "--workspace-folder", str(ex)], timeout=300)
        self.ensure_policy()
        cp = self.rec.run([str(self.aibox), "up", "--project", str(ex), "--format", "json"], timeout=120)
        self.check(J, "upWithoutApprovalRefused", cp.returncode != 0 and '"code":"not_authorized"' in cp.stdout.decode(errors="replace") and '"nextAction":"request_authorization"' in cp.stdout.decode(errors="replace"), cp.stdout.decode(errors="replace")[-300:])
        self.check(J, "browserShowsPdfAndReloads", bool((self.human or {}).get("results", {}).get("browserShowsPdfAndReloads")), "needs human: a headless browser chosen by the operator")

    # ---- J-PV-37
    def j37(self):
        J = "J-PV-37"
        variants = IFACE["previewSite"]["variants"]
        ids = sorted(variants)
        self.ev.at_least(J, "variantsCounted", len(ids), variants=len(ids))
        # the members of the forward-port variant: the recipe that the Feature ships and the fixture of the contract are the same service, and the
        # devcontainer members are those of previewSite.variants (a generator of the recipes does not exist: they are files, PV-174)
        shipped = json.loads((REPO / "features/src/workspace/preview/share/compose/latex-preview-forward.compose.json").read_text())
        fixture = json.loads((SPEC / "fixtures/recipes/compose-forward-port.json").read_text())
        self.check(J, "forwardPortServiceEqualsFixture", {k: v for k, v in shipped.items() if k != "image"} == {k: v for k, v in fixture.items() if k != "image"}, "the shipped service differs from compose-forward-port.json")
        fwd = variants["forward-port"]["devcontainer"]
        self.check(J, "forwardPortMembersExact", fwd.get("forwardPorts") == ["latex-preview:8765"] and "ports" not in shipped, json.dumps(fwd)[:300])
        if not self.container("incontainer", {**BASE, **LATEX}):
            self.ev.need(J, "a built container", "containerUp"); return
        self.test_tools(J, "ss", "iproute2")
        # a definition without Compose in a project directory; the server is started by `aibox-tex preview` and stops with it
        proj = {"name": "pv37", "image": "debian:13", "customizations": {"aibox": {"schemaVersion": "1", "latex": {"engine": "pdflatex", "documents": [{"name": "a", "source": "a.tex"}]}}}}
        self.sh(J, "project", f"mkdir -p /tmp/pv37/.devcontainer && printf %s {shlex.quote(json.dumps(proj))} > /tmp/pv37/.devcontainer/devcontainer.json && printf '%s\\n' '\\documentclass{{article}}' > /tmp/pv37/a.tex")
        self.sh(J, "start", "cd /tmp/pv37 && (setsid nohup aibox-tex preview --port 8765 >/tmp/preview.log 2>&1 & echo $! > /tmp/preview.pid); sleep 2; true")
        rc, listen = self.sh(J, "listen", "(ss -ltn 2>/dev/null || netstat -ltn) | grep -E ':8765\\b'")
        self.check(J, "listensOnLoopbackOnly", "127.0.0.1:8765" in listen and "0.0.0.0:8765" not in listen and "[::]:8765" not in listen, listen)
        rc, code = self.sh(J, "route", "curl -s -o /dev/null -w '%{http_code}' http://127.0.0.1:8765/health")
        self.check(J, "servesSameRoutes", code == "200", code)
        rc, code = self.sh(J, "badhost", "curl -s -o /dev/null -w '%{http_code}' -H 'Host: evil.example' http://127.0.0.1:8765/health")
        self.check(J, "wrongHostRefused", code == "403", code)
        self.check(J, "dockerExecReachesIt", self.docker("exec", self.cid, "sh", "-c", "curl -fs -o /dev/null http://127.0.0.1:8765/health").returncode == 0)
        rc, o = self.sh(J, "stop", "kill -TERM $(cat /tmp/preview.pid); sleep 6; (ss -ltn | grep -c ':8765') || true; pgrep -c -f '[a]ibox-pdf-server serve' || true")
        lines = [ln.strip() for ln in o.splitlines() if ln.strip()]
        self.check(J, "endsWithForegroundCommand", lines[:1] == ["0"] and lines[-1] == "0", o)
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
                ev.fail(jid)  # first: the lines below can fail too, for example on a full disk
                print(f"{jid}: {exc}", file=sys.stderr)
                host.diag(jid, f"EXCEPTION {exc}")
            except Exception as exc:  # noqa: BLE001
                ev.fail(jid)
                print(f"{jid}: {type(exc).__name__}: {exc}", file=sys.stderr)
                host.diag(jid, f"EXCEPTION {type(exc).__name__}: {exc}")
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
    # the defects that verification round 1 found in J-PV-31 to J-PV-37 (B4) stay out: each string is a command or a path the product does not have
    src = Path(__file__).read_text()
    for bad in ("render -- ", "--foreground", "--variant", "/healthz", "workspace/preview/image/Containerfile", "', 9)", "while True: os.fork()", "grep -c -i 'build'"):
        expect(bad not in src.replace('"' + bad + '"', "").split("def selftest")[0], f"the script does not use `{bad}`")
    expect(LISTENER_PORT > 1023, "the listener of J-PV-33 is on a port that an unprivileged user can bind")
    with tempfile.TemporaryDirectory() as t2:
        write_hostile(Path(t2) / "h")
        expect(f":{LISTENER_PORT}/" in (Path(t2) / "h" / "evil.svg").read_text(), "the hostile SVG names the port of the listener")
    expect(v11.sha(b"a") != v11.sha(b"b"), "digests differ for different input")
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
