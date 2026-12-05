"""The canary scanner of CT-071.

It looks for every form of every canary in plain bytes, in files and trees, and
inside tar archives, gzip streams and zstd streams (nested to a bounded depth),
so that a canary in a compressed `docker save` layer is found. Results hold only
form labels and counts, never a matched value.
"""

from __future__ import annotations

import gzip
import io
import os
import tarfile
from collections import Counter
from dataclasses import dataclass, field

from . import zstdio
from .canary import CanarySet

GZIP_MAGIC = b"\x1f\x8b"
MAX_DEPTH = 6
CHUNK = 1 << 20
DEFAULT_LIMIT = 4 << 30   # decompressed bytes per top-level source


@dataclass
class ScanResult:
    found: Counter = field(default_factory=Counter)     # `<canary>:<kind>:<form>` -> matches
    bytes_scanned: int = 0
    containers: Counter = field(default_factory=Counter)  # gzip, zstd, tar -> count
    errors: list[str] = field(default_factory=list)       # reasons a source could not be read

    @property
    def clean(self) -> bool:
        return not self.found and not self.errors

    @property
    def matches(self) -> int:
        return sum(self.found.values())

    def merge(self, other: "ScanResult") -> None:
        self.found.update(other.found)
        self.bytes_scanned += other.bytes_scanned
        self.containers.update(other.containers)
        self.errors += other.errors

    def summary(self) -> dict:
        """Booleans and counts only."""
        return {"found": bool(self.found), "matches": self.matches,
                "forms": sorted({k.split(":", 1)[1] for k in self.found}),
                "bytesScanned": self.bytes_scanned, "containers": dict(self.containers),
                "unreadable": len(self.errors)}


class _Prefixed(io.RawIOBase):
    def __init__(self, head: bytes, rest):
        self._head, self._rest = head, rest

    def readable(self) -> bool:
        return True

    def readinto(self, b) -> int:
        if self._head:
            n = min(len(b), len(self._head))
            b[:n] = self._head[:n]
            self._head = self._head[n:]
            return n
        data = self._rest.read(len(b))
        b[:len(data)] = data
        return len(data)


class Scanner:
    def __init__(self, canaries: CanarySet, limit: int = DEFAULT_LIMIT):
        self.canaries = canaries
        self.limit = limit
        self._count = -1
        self._needles: list[tuple[str, bytes]] = []
        self._longest = 1

    def _refresh(self) -> None:
        """Canaries are added during a run; the needles follow the set, never a stale snapshot."""
        if self._count != len(self.canaries.items):
            self._needles = self.canaries.needles()
            self._longest = max((len(n) for _, n in self._needles), default=1)
            self._count = len(self.canaries.items)

    @property
    def needles(self) -> list[tuple[str, bytes]]:
        self._refresh()
        return self._needles

    @property
    def longest(self) -> int:
        self._refresh()
        return self._longest

    # --- plain bytes ---------------------------------------------------------
    def scan_bytes(self, data: bytes, nested: bool = True) -> ScanResult:
        return self.scan_stream(io.BytesIO(data), nested=nested)

    def scan_stream(self, fileobj, nested: bool = True) -> ScanResult:
        res = ScanResult()
        budget = [self.limit]
        try:
            self._stream(fileobj, res, 0, budget, nested)
        except zstdio.ZstdUnavailable as exc:
            res.errors.append(str(exc))
        except (OSError, EOFError, tarfile.TarError, ValueError) as exc:
            res.errors.append(f"{type(exc).__name__}")
        return res

    def scan_file(self, path: str, nested: bool = True) -> ScanResult:
        try:
            with open(path, "rb") as fh:
                res = self.scan_stream(fh, nested)
        except OSError as exc:
            res = ScanResult()
            res.errors.append(type(exc).__name__)
        res.merge(self.scan_bytes(os.path.basename(path).encode(), nested=False))
        return res

    def scan_tree(self, root: str, nested: bool = True) -> ScanResult:
        """Every regular file under root, and every file and directory name."""
        res = ScanResult()
        for dirpath, dirnames, filenames in os.walk(root, followlinks=False):
            for name in dirnames:
                res.merge(self.scan_bytes(name.encode(errors="replace"), nested=False))
            for name in filenames:
                p = os.path.join(dirpath, name)
                if os.path.islink(p):
                    try:
                        res.merge(self.scan_bytes(os.readlink(p).encode(errors="replace"), False))
                    except OSError:
                        res.errors.append("OSError")
                    continue
                res.merge(self.scan_file(p, nested))
        return res

    # --- streaming core ------------------------------------------------------
    def _stream(self, fileobj, res: ScanResult, depth: int, budget: list[int], nested: bool) -> None:
        head = fileobj.read(CHUNK)
        if not head:
            return
        stream = io.BufferedReader(_Prefixed(head, fileobj), CHUNK)
        if nested and depth < MAX_DEPTH:
            if head[:2] == GZIP_MAGIC:
                res.containers["gzip"] += 1
                self._stream(gzip.GzipFile(fileobj=stream, mode="rb"), res, depth + 1, budget, nested)
                return
            if head[:4] == zstdio.MAGIC:
                res.containers["zstd"] += 1
                self._stream(zstdio.open_stream(stream), res, depth + 1, budget, nested)
                return
            if len(head) >= 512 and head[257:262] == b"ustar":
                res.containers["tar"] += 1
                self._tar(stream, res, depth, budget, nested)
                return
        self._chunks(stream, res, budget)

    def _tar(self, stream, res: ScanResult, depth: int, budget: list[int], nested: bool) -> None:
        with tarfile.open(fileobj=stream, mode="r|") as tar:
            for member in tar:
                res.merge(self.scan_bytes(member.name.encode(errors="replace"), nested=False))
                if member.issym() or member.islnk():
                    res.merge(self.scan_bytes(member.linkname.encode(errors="replace"), nested=False))
                if member.isfile():
                    fh = tar.extractfile(member)
                    if fh is not None:
                        self._stream(fh, res, depth + 1, budget, nested)

    def _chunks(self, stream, res: ScanResult, budget: list[int]) -> None:
        keep = self.longest - 1
        tail = b""
        while True:
            chunk = stream.read(CHUNK)
            if not chunk:
                return
            budget[0] -= len(chunk)
            if budget[0] < 0:
                res.errors.append("decompressed size limit reached")
                return
            res.bytes_scanned += len(chunk)
            window = tail + chunk
            for label, needle in self.needles:
                n = window.count(needle)
                if n:
                    # A match wholly inside the tail was counted by the previous window.
                    n -= tail.count(needle)
                    if n > 0:
                        res.found[label] += n
            tail = window[-keep:] if keep else b""


# --- self-test (J-CT-03 (a)) ------------------------------------------------

CONTAINER_FORMATS = ("plain", "gzip", "zstd")


def _tar_bytes(files: dict[str, bytes]) -> bytes:
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w", format=tarfile.USTAR_FORMAT) as tar:
        for name, data in files.items():
            info = tarfile.TarInfo(name)
            info.size = len(data)
            tar.addfile(info, io.BytesIO(data))
    return buf.getvalue()


def plant(canaries: CanarySet, container: str) -> dict[str, bytes]:
    """{`<i>:<kind>:<form>` -> bytes of a file or layer that holds exactly that form}."""
    out: dict[str, bytes] = {}
    for i, item in enumerate(canaries.items):
        for form, text in item.planted().items():
            payload = b"filler before\n" + text + b"\nfiller after\n"
            if container == "plain":
                data = payload
            else:
                layer = _tar_bytes({f"layer/{form}.txt": payload})
                data = gzip.compress(layer) if container == "gzip" else zstdio.compress(layer)
            out[f"{i}:{item.kind}:{form}"] = data
    return out


def self_test(canaries: CanarySet, scanner: Scanner | None = None) -> dict:
    """Plant every form of every canary in a plain file, a gzip layer tarball and a
    zstd layer tarball and scan each. Returns booleans and counts only.

    `ok` is true only if every planted form is found in every container format,
    and a clean control file in each format is reported clean."""
    scanner = scanner or Scanner(canaries)
    table: dict[str, dict[str, bool]] = {}
    ok = True
    errors: list[str] = []
    for container in CONTAINER_FORMATS:
        for label, data in plant(canaries, container).items():
            res = scanner.scan_bytes(data)
            form = label.split(":", 1)[1]
            hit = any(k.endswith(form) and k.split(":", 1)[0] == label.split(":", 1)[0] for k in res.found)
            table.setdefault(form, {})[container] = hit
            ok &= hit
            errors += res.errors
    control = _tar_bytes({"layer/clean.txt": b"nothing to see here\n"})
    controls = {"plain": control, "gzip": gzip.compress(control), "zstd": zstdio.compress(control)}
    control_clean = all(scanner.scan_bytes(d).found == Counter() for d in controls.values())
    return {"ok": bool(ok and control_clean and not errors), "forms": len(table),
            "containers": list(CONTAINER_FORMATS), "table": table, "controlClean": control_clean,
            "unreadable": len(errors), "zstdBackend": zstdio.backend()}
