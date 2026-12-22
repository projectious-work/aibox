"""The contract's arithmetic, written from requirements.md and interfaces.json alone (not from the reference model of
the specification): canonical JSON and the plan digest (MG-012), the journal frame (MG-082), tree hashes, the credential
patterns (MG-060). The suite computes expected answers with these and compares them with what the product produces."""

from __future__ import annotations

import hashlib
import json
import os
import re
import stat
import zlib
from pathlib import Path


def canon(obj) -> str:
    """MG-012: keys sorted by Unicode code point, no insignificant whitespace, integers only, UTF-8; the only escapes are
    \\\" \\\\ \\b \\f \\n \\r \\t and \\u00xx (lower case) for other control characters; < > & U+2028 U+2029 are written as themselves."""
    def enc(v) -> str:
        if v is None:
            return "null"
        if v is True:
            return "true"
        if v is False:
            return "false"
        if isinstance(v, int):
            return str(v)
        if isinstance(v, float):
            raise ValueError("canonical JSON has integers only")
        if isinstance(v, str):
            out = ['"']
            for ch in v:
                o = ord(ch)
                if ch == '"':
                    out.append('\\"')
                elif ch == "\\":
                    out.append("\\\\")
                elif ch == "\b":
                    out.append("\\b")
                elif ch == "\f":
                    out.append("\\f")
                elif ch == "\n":
                    out.append("\\n")
                elif ch == "\r":
                    out.append("\\r")
                elif ch == "\t":
                    out.append("\\t")
                elif o < 0x20:
                    out.append("\\u%04x" % o)
                else:
                    out.append(ch)
            out.append('"')
            return "".join(out)
        if isinstance(v, list):
            return "[" + ",".join(enc(x) for x in v) + "]"
        if isinstance(v, dict):
            return "{" + ",".join(enc(k) + ":" + enc(v[k]) for k in sorted(v)) + "}"
        raise TypeError(type(v))
    return enc(obj)


def sha256_hex(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest()


def plan_digest(plan: dict) -> str:
    """The digest of a plan: sha256 of the canonical plan without `planId` and `confirmation.digest` and nothing else out."""
    p = json.loads(json.dumps(plan))
    p.pop("planId", None)
    if isinstance(p.get("confirmation"), dict):
        p["confirmation"].pop("digest", None)
    return "sha256:" + sha256_hex(canon(p).encode("utf-8"))


def plan_id_of(digest: str) -> str:
    return "mg-" + digest[len("sha256:"):][:20]


def subst(obj, old: str, new: str):
    """Replace a path prefix in every string of a JSON value (the goldens use /ROOT and /STATE as symbols)."""
    if isinstance(obj, str):
        return obj.replace(old, new)
    if isinstance(obj, list):
        return [subst(x, old, new) for x in obj]
    if isinstance(obj, dict):
        return {k: subst(v, old, new) for k, v in obj.items()}
    return obj


# --------------------------------------------------------------------------- trees
def tree(root, skip=(), dirs: bool = True) -> dict:
    """{relative path: description} of every entry below root: type, permission bits (not for symlinks), content hash.
    Times are not part of it. A directory counts (a created empty directory is a change)."""
    root = Path(root)
    out: dict = {}
    if not os.path.lexists(root):
        return out
    for dirpath, dirnames, filenames in os.walk(root, followlinks=False):
        dirnames.sort()
        for name in dirnames + sorted(filenames):
            p = Path(dirpath) / name
            rel = p.relative_to(root).as_posix()
            if any(rel == s or rel.startswith(s + "/") for s in skip):
                continue
            st = os.lstat(p)
            if stat.S_ISLNK(st.st_mode):
                out[rel] = "link->" + os.readlink(p)
            elif stat.S_ISDIR(st.st_mode):
                if dirs:
                    out[rel] = "dir %o" % stat.S_IMODE(st.st_mode)
            elif stat.S_ISREG(st.st_mode):
                out[rel] = "file %o %s" % (stat.S_IMODE(st.st_mode), sha256_hex(p.read_bytes()))
            else:
                out[rel] = "special"
    return out


def tree_hash(root, skip=(), dirs: bool = True) -> str:
    return sha256_hex(json.dumps(tree(root, skip, dirs), sort_keys=True).encode())


def files_tree(root, skip=()) -> dict:
    """Files and links only (the migration removes no directory, so an empty one that it made may remain, MG-105)."""
    return tree(root, skip, dirs=False)


def diff_trees(a: dict, b: dict, limit: int = 8) -> list:
    out = []
    for k in sorted(set(a) | set(b)):
        if a.get(k) != b.get(k):
            out.append("%s: %s -> %s" % (k, a.get(k, "absent"), b.get(k, "absent")))
            if len(out) >= limit:
                break
    return out


def files_of(root) -> dict:
    """{relative path: bytes} of the regular files below root."""
    root = Path(root)
    out = {}
    for dirpath, _d, filenames in os.walk(root, followlinks=False):
        for name in filenames:
            p = Path(dirpath) / name
            if p.is_symlink() or not p.is_file():
                continue
            out[p.relative_to(root).as_posix()] = p.read_bytes()
    return out


# --------------------------------------------------------------------------- journal (MG-082, interfaces.json journal)
JOURNAL_FIELDS = {
    "begin": ["planDigest"], "tmp": ["path", "scope"], "backup": ["path", "sha256", "mode"], "staged": ["path", "sha256"],
    "validated": [], "activated": ["path", "sha256"], "verified": [], "committed": [],
    "rollback_begin": ["folder"], "rb_kept": ["path", "to", "sha256"], "rb_moved": ["path"], "rb_restored": ["path", "sha256"],
    "rollback_done": [],
}
_DATE = re.compile(r"^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(\.\d+)?(Z|[+-]\d\d:\d\d)$")


def parse_journal(data: bytes):
    """-> (records, problems). Each line is `<byte length> <crc32 hex> <json>` + LF; the length and the checksum cover the JSON
    only. Problems list every deviation from the frame, the members, the event names and the sequence."""
    recs, problems = [], []
    if not data:
        return recs, problems
    lines = data.split(b"\n")
    if lines and lines[-1] == b"":
        lines.pop()
    elif lines:
        problems.append("the last line has no LF")
    for i, line in enumerate(lines, 1):
        m = re.match(rb"^(\d+) ([0-9a-f]{8}) (.*)$", line, re.S)
        if not m:
            problems.append("line %d: not `<length> <crc32> <json>`" % i)
            continue
        body = m.group(3)
        if int(m.group(1)) != len(body):
            problems.append("line %d: the length %s is not the byte length %d of the JSON" % (i, m.group(1).decode(), len(body)))
            continue
        if int(m.group(2), 16) != zlib.crc32(body) & 0xFFFFFFFF:
            problems.append("line %d: the CRC-32 does not match the JSON" % i)
            continue
        try:
            rec = json.loads(body.decode("utf-8"))
        except ValueError:
            problems.append("line %d: the JSON does not parse" % i)
            continue
        recs.append(rec)
    for n, rec in enumerate(recs, 1):
        ev = rec.get("event")
        if ev not in JOURNAL_FIELDS:
            problems.append("record %d: unknown event %r" % (n, ev))
            continue
        want = {"seq", "event", "at"} | set(JOURNAL_FIELDS[ev])
        if set(rec) != want:
            problems.append("record %d (%s): members %s, expected %s" % (n, ev, sorted(rec), sorted(want)))
        if rec.get("seq") != n:
            problems.append("record %d: seq %r (the sequence runs over the whole file)" % (n, rec.get("seq")))
        if not isinstance(rec.get("at"), str) or not _DATE.match(rec["at"]):
            problems.append("record %d: `at` is not an RFC 3339 time" % n)
    return recs, problems


def journal_state(recs: list) -> str:
    """none | in_progress | committed | rolling_back | rolled_back, from the records since the last `begin`."""
    if not recs:
        return "none"
    seg = recs
    for i in range(len(recs) - 1, -1, -1):
        if recs[i]["event"] == "begin":
            seg = recs[i:]
            break
    last = seg[-1]["event"]
    if last == "committed":
        return "committed"
    if last == "rollback_done":
        return "rolled_back"
    if any(r["event"] == "rollback_begin" for r in seg):
        return "rolling_back"
    return "in_progress"


# --------------------------------------------------------------------------- credentials (MG-060)
def secret_regexes(interfaces: dict):
    sp = interfaces["secretPatterns"]
    return re.compile(sp["name"]), re.compile(sp["value"])


def secret_matches(text: str, value_re) -> list:
    """The substrings of text that the normative value pattern finds (whole matches of at least 8 characters)."""
    out = []
    for m in value_re.finditer(text):
        s = m.group(0)
        if len(s) >= 8:
            out.append(s)
    return out
