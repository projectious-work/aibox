"""zstd decompression and compression, isolated in one module.

The standard library of Python 3.14 has `compression.zstd`. Older interpreters
need either the third-party `zstandard` package (optional, never required) or
the `zstd` executable. If none is available `decompress_stream` raises
ZstdUnavailable and the scanner self-test of J-CT-03 fails the run, as the
contract demands: a zstd layer that cannot be read must never count as clean.
`raw_frame` writes a valid zstd frame of Raw blocks with no dependency, so the
self-test can plant a zstd stream even where no compressor exists.
"""

from __future__ import annotations

import importlib
import io
import shutil
import struct
import subprocess

MAGIC = b"\x28\xb5\x2f\xfd"
BLOCK_MAX = 128 * 1024


class ZstdUnavailable(RuntimeError):
    pass


def _std():
    try:
        return importlib.import_module("compression.zstd")
    except ImportError:
        return None


def _zstandard():
    try:
        return importlib.import_module("zstandard")
    except ImportError:
        return None


def backend() -> str | None:
    """Name of the first usable decompression backend, or None."""
    if _std() is not None:
        return "compression.zstd"
    if _zstandard() is not None:
        return "zstandard"
    if shutil.which("zstd"):
        return "zstd-cli"
    return None


def compress(data: bytes) -> bytes:
    """A zstd stream of `data` from the best compressor; a Raw-block frame as fallback."""
    std = _std()
    if std is not None:
        return std.compress(data)
    mod = _zstandard()
    if mod is not None:
        return mod.ZstdCompressor().compress(data)
    exe = shutil.which("zstd")
    if exe:
        cp = subprocess.run([exe, "-q", "-c"], input=data, capture_output=True, timeout=60, check=True)
        return cp.stdout
    return raw_frame(data)


def raw_frame(data: bytes) -> bytes:
    """A valid zstd frame whose blocks are all Raw (RFC 8878). No compression."""
    out = bytearray(MAGIC)
    out.append(0xA0)                      # single segment, 4-byte content size, no checksum
    out += struct.pack("<I", len(data))   # Frame_Content_Size
    chunks = [data[i:i + BLOCK_MAX] for i in range(0, len(data), BLOCK_MAX)] or [b""]
    for i, chunk in enumerate(chunks):
        last = 1 if i == len(chunks) - 1 else 0
        header = last | (0 << 1) | (len(chunk) << 3)   # block type 0 = Raw
        out += struct.pack("<I", header)[:3]
        out += chunk
    return bytes(out)


def open_stream(fileobj) -> io.BufferedIOBase:
    """A readable binary stream of the decompressed content of `fileobj`.

    Raises ZstdUnavailable when no backend exists. The caller bounds the number
    of bytes it reads; this function does not buffer the whole stream."""
    std = _std()
    if std is not None:
        return std.ZstdFile(fileobj, "rb")
    mod = _zstandard()
    if mod is not None:
        return mod.ZstdDecompressor().stream_reader(fileobj, read_across_frames=True)
    exe = shutil.which("zstd")
    if exe:
        return _CliStream(exe, fileobj)
    raise ZstdUnavailable("no zstd decompressor: use Python 3.14, the zstandard package or the zstd executable")


class _CliStream(io.RawIOBase):
    """`zstd -dc` fed from a file object by a thread-free copy through a temporary file."""

    def __init__(self, exe: str, fileobj):
        import tempfile
        self._tmp = tempfile.TemporaryFile()
        for chunk in iter(lambda: fileobj.read(1 << 20), b""):
            self._tmp.write(chunk)
        self._tmp.seek(0)
        self._proc = subprocess.Popen([exe, "-dc", "-q"], stdin=self._tmp, stdout=subprocess.PIPE,
                                      stderr=subprocess.DEVNULL)

    def readable(self) -> bool:
        return True

    def readinto(self, b) -> int:
        data = self._proc.stdout.read(len(b))
        b[:len(data)] = data
        return len(data)

    def close(self) -> None:
        try:
            self._proc.kill()
            self._proc.wait(timeout=10)
        except Exception:  # noqa: BLE001 - cleanup only
            pass
        self._tmp.close()
        super().close()
