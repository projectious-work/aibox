"""The evidence writer (CT-075): booleans, hashes and counts, scanned before writing.

`EvidenceWriter.write_json` serializes an object, scans the text for every form
of every canary of the run, for the canary shape, for private-key armour and for
the secret shapes of settings-and-logging@v1, and refuses to write when anything
matches. It never reports a matched value, only that a match exists and how many.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
from pathlib import Path

from .canary import SHAPE, CanarySet
from .contract import CONTRACT

ARMOUR = re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----|AGE-SECRET-KEY-1[0-9A-Z]{20,}")


class EvidenceLeak(Exception):
    """The text to be written holds a canary or a secret shape. The message has counts only."""

    def __init__(self, count: int, kinds: list[str]):
        super().__init__(f"evidence refused: {count} match(es) of {sorted(kinds)}")
        self.count = count
        self.kinds = sorted(kinds)


def sha256_hex(data: bytes | str) -> str:
    if isinstance(data, str):
        data = data.encode("utf-8", errors="replace")
    return hashlib.sha256(data).hexdigest()


def secret_shape_patterns() -> list[re.Pattern]:
    return [re.compile(p) for p in CONTRACT.secret_shapes]


class EvidenceWriter:
    def __init__(self, canaries: CanarySet, shapes: bool = True):
        self.canaries = canaries
        self.shapes = shapes
        self.refused = 0
        self.written = 0

    def findings(self, text: str) -> dict[str, int]:
        """kind -> count for text; empty when clean."""
        out: dict[str, int] = {}
        raw = text.encode("utf-8", errors="replace")
        n = 0
        for _, needle in self.canaries.needles():
            n += raw.count(needle)
        if n:
            out["canary"] = n
        shape = len(SHAPE.findall(text))
        if shape:
            out["canary-shape"] = shape
        armour = len(ARMOUR.findall(text))
        if armour:
            out["armour"] = armour
        if self.shapes:
            sh = sum(len(p.findall(text)) for p in secret_shape_patterns())
            # The armour pattern is also one of the secret shapes; count it once.
            sh -= armour if "armour" in out else 0
            if sh > 0:
                out["secret-shape"] = sh
        return out

    def check(self, text: str) -> None:
        found = self.findings(text)
        if found:
            self.refused += 1
            raise EvidenceLeak(sum(found.values()), list(found))

    def write_json(self, path: str | Path, obj) -> None:
        text = json.dumps(obj, indent=2, default=str) + "\n"
        self.check(text)
        self.write_text(path, text, checked=True)

    def write_text(self, path: str | Path, text: str, checked: bool = False) -> None:
        if not checked:
            self.check(text)
        path = Path(path)
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_name(path.name + ".tmp")
        with open(os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o644), "w") as fh:
            fh.write(text)
        os.replace(tmp, path)
        self.written += 1

    # --- findings about transcripts --------------------------------------
    def transcript(self, data: bytes | str) -> dict:
        """What the evidence may say about a transcript: size, hash, and whether and
        how often a canary or secret shape occurs. Never the transcript or a match."""
        if isinstance(data, bytes):
            text = data.decode("utf-8", errors="replace")
            size = len(data)
        else:
            text = data
            size = len(data.encode("utf-8", errors="replace"))
        found = self.findings(text)
        return {"bytes": size, "sha256": sha256_hex(data), "canaryFound": "canary" in found
                or "canary-shape" in found, "matches": sum(found.values()),
                "kinds": sorted(found)}

    def scrub(self, text: str) -> str:
        """Text that is safe to excerpt: canary forms replaced, armour and shapes cut."""
        text = self.canaries.scrub(text)
        text = ARMOUR.sub("[armour]", text)
        if self.shapes:
            for p in secret_shape_patterns():
                text = p.sub("[secret-shape]", text)
        return text


def write_record(writer: EvidenceWriter, path: str | Path, rec: dict) -> dict:
    """Scan a record, then write it. A record that holds a canary is not written: a
    refusal (counts and kind names only) is written in its place and returned."""
    try:
        writer.write_json(path, rec)
        return rec
    except EvidenceLeak as exc:
        refusal = {"journey": rec.get("journey"), "outcome": "failed", "evidenceRefused": True,
                   "matches": exc.count, "kinds": exc.kinds, "covers": rec.get("covers", [])}
        writer.write_json(path, refusal)
        return refusal
