"""J-CT-03: the scanner self-test, the repository scan and the evidence writer."""

from __future__ import annotations

import os
import re
import tempfile
from pathlib import Path

from . import scanner as sc
from .canary import SHAPE, CanarySet, KeyCanary
from .contract import CONTRACT
from .evidence import ARMOUR, EvidenceLeak, EvidenceWriter, secret_shape_patterns
from .framework import T, journey
from .site import build

# Synthetic secret-shaped strings that the frozen fixtures contain on purpose (the
# classification fixture needs a value of a recognized shape; READINGS R-12).
SYNTHETIC_SHAPES = {"ghp_0123456789abcdefghijklmnopqrstuvwxyz"}
SKIP_SUFFIXES = {".png", ".jpg", ".jpeg", ".gif", ".ico", ".woff", ".woff2", ".ttf", ".webp", ".gz", ".zst", ".svgz"}
URL_HOST = re.compile(r"(?:https?|ssh|git|ftp)://(?:[^/\s@]+@)?([A-Za-z0-9.-]+)")
USER_AT_HOST = re.compile(r"\b[A-Za-z0-9._-]+@([A-Za-z][A-Za-z0-9-]*(?:\.[A-Za-z0-9-]+)+)\b")
RESERVED = re.compile(r"(?i)(^|\.)(example\.(com|org|net)|example|test|invalid|localhost|local)$|^localhost$|"
                      r"^(\d{1,3}\.){3}\d{1,3}$")


def text_files(root: Path):
    if not root.exists():
        return
    for p in sorted(root.rglob("*")):
        if p.is_file() and p.suffix.lower() not in SKIP_SUFFIXES and ".git" not in p.parts:
            try:
                data = p.read_bytes()
            except OSError:
                continue
            if b"\0" in data[:4096]:
                continue
            yield p, data.decode("utf-8", errors="replace")


def scan_tree_for_shapes(root: Path, *, allow_synthetic: bool) -> dict[str, int]:
    """File count and match counts for canary shapes, secret shapes and armour under root."""
    counts = {"files": 0, "canaryShape": 0, "secretShape": 0, "armour": 0}
    for _, text in text_files(root):
        counts["files"] += 1
        counts["canaryShape"] += len(SHAPE.findall(text))
        counts["armour"] += len(ARMOUR.findall(text))
        for pat in secret_shape_patterns():
            for m in pat.finditer(text):
                if pat.pattern.startswith("-----BEGIN"):
                    continue  # counted as armour
                if allow_synthetic and m.group(0) in SYNTHETIC_SHAPES:
                    continue
                counts["secretShape"] += 1
    return counts


def real_hosts(text: str) -> list[str]:
    """Host names in URLs and user@host forms that are not reserved or local."""
    hosts = URL_HOST.findall(text) + USER_AT_HOST.findall(text)
    return sorted({h.lower().rstrip(".") for h in hosts if not RESERVED.search(h.rstrip("."))})


@journey("J-CT-03", CONTRACT.covers("J-CT-03"))
def j_ct_03(t: T) -> None:
    repo = t.ctx.repo
    # (a) the scanner self-test, with canaries of its own
    with t.case("(a) scanner self-test"):
        cs = CanarySet()
        cs.new_string("self-test")
        cs.add(KeyCanary.from_seed(os.urandom(32), "self-test-key"))
        report = sc.self_test(cs)
        t.check(report["ok"], "every form is found in a plain file, a gzip layer and a zstd layer", actual={
            k: report[k] for k in ("forms", "controlClean", "unreadable", "zstdBackend")})
        for form, row in report["table"].items():
            for container, hit in row.items():
                t.check(hit, f"form {form} is found in the {container} container")
    # (b) the repository scan
    with t.case("(b) repository scan"):
        roots = [("docs", repo / "docs", False), ("docs-site/content", repo / "docs-site" / "content", False),
                 ("examples", repo / "examples", False),
                 ("fixtures", CONTRACT.spec / "fixtures", True)]
        for label, root, synthetic in roots:
            with t.case(label):
                if not t.require_dir(root):
                    continue
                c = scan_tree_for_shapes(root, allow_synthetic=synthetic)
                t.eq((c["canaryShape"], c["secretShape"], c["armour"]), (0, 0, 0),
                     "no canary-shaped string, secret shape or private-key armour")
        with t.case("no real domain for a credential or host in the credential pages"):
            pages = repo / "docs-site" / "content" / "docs" / "credentials"
            if t.require_dir(pages, "docs-site/content/docs/credentials"):
                from . import docs as docs_mod
                bad: dict[str, list[str]] = {}
                for p, text in text_files(pages):
                    code = "\n".join("\n".join(b.lines) for b in docs_mod.blocks(text.split("\n")))
                    code += "\n" + "\n".join(re.findall(r"`([^`\n]+)`", docs_mod.parse(text).prose()))
                    hosts = real_hosts(code)
                    if hosts:
                        bad[str(p.relative_to(pages))] = hosts
                t.eq(bad, {}, "code and inline code use reserved domains only (documentation links are not hosts)")
        with t.case("built Hugo site"):
            site = ensure_site(t)
            if site is not None:
                c = scan_tree_for_shapes(Path(site), allow_synthetic=False)
                t.check(c["files"] > 0, "the built site has files")
                t.eq((c["canaryShape"], c["secretShape"], c["armour"]), (0, 0, 0),
                     "no canary-shaped string, secret shape or private-key armour in the built site")
    # (c) the evidence writer
    with t.case("(c) evidence writer"):
        cs = CanarySet()
        canary = cs.new_string("transcript")
        key = cs.add(KeyCanary.from_seed(os.urandom(32), "transcript-key"))
        w = EvidenceWriter(cs)
        transcript = f"step 1\ntoken={canary.value}\nkey follows\n{key.pem}\nstep 2\n"
        rec = w.transcript(transcript)
        t.eq(sorted(rec), ["bytes", "canaryFound", "kinds", "matches", "sha256"],
             "the transcript record has only a size, a hash, a boolean, a count and kind names")
        t.check(rec["canaryFound"] is True and rec["matches"] >= 2, "the record says a canary was found, with a count")
        t.check(canary.value not in repr(rec) and key.body not in repr(rec), "the record holds no canary form")
        with tempfile.TemporaryDirectory() as d:
            target = Path(d) / "evidence.json"
            try:
                w.write_json(target, {"transcript": transcript})
                refused = False
            except EvidenceLeak:
                refused = True
            t.check(refused, "the writer refuses a file in which the scan finds a canary")
            t.check(not target.exists(), "no file is left behind by a refused write")
            w.write_json(target, {"record": rec})
            t.check(target.is_file() and canary.value not in target.read_text(), "the clean record is written")


def ensure_site(t: T):
    """The built Hugo site (a prebuilt one, or built once per run); records a failed check
    and returns None when it cannot be had."""
    cache = t.ctx.__dict__.setdefault("_site", {})
    if "path" in cache:
        return cache["path"] if t.check(cache["path"] is not None, "the Hugo site is built") else None
    if t.ctx.site:
        cache["path"] = t.ctx.site if os.path.isdir(t.ctx.site) else None
        return ensure_site(t)
    dest = tempfile.mkdtemp(prefix="site-", dir=t.ctx.work)
    ok, res, how = build(t.ctx.repo, dest, t.ctx.hugo_timeout)
    t.note(f"site build: {how}, exit {None if res is None else res.exit}")
    t.check(ok, f"the v1 Hugo site builds ({how})", result=res)
    cache["path"] = dest if ok else None
    cache["how"] = how
    return cache["path"]
