"""Canaries and the byte forms a scanner must look for (interfaces.json `canary`).

A string canary is `AIBOX-CANARY-` followed by 32 lowercase hex digits from a
CSPRNG. A key canary is an Ed25519 private key in PKCS8 PEM form. Nothing here
is ever written to a file of the checkout or to evidence: callers keep canaries
in memory and in per-run temporary files only.
"""

from __future__ import annotations

import base64
import re
import secrets
from dataclasses import dataclass, field

PREFIX = "AIBOX-CANARY-"
SHAPE = re.compile(r"AIBOX-CANARY-[0-9a-f]{32}")
# DER prefix of an Ed25519 PrivateKeyInfo (RFC 8410); the 32-byte seed follows.
PKCS8_ED25519_PREFIX = bytes.fromhex("302e020100300506032b657004220420")
PEM_BEGIN = "-----BEGIN PRIVATE KEY-----"
PEM_END = "-----END PRIVATE KEY-----"
OPENSSH_BEGIN = "-----BEGIN OPENSSH PRIVATE KEY-----"
OPENSSH_END = "-----END OPENSSH PRIVATE KEY-----"
OPENSSH_MAGIC = b"openssh-key-v1\0"


def new_string_canary(rng=secrets.token_hex) -> str:
    return PREFIX + rng(16)


def b64_forms(data: bytes) -> dict[str, bytes]:
    """The three alignments of the Base64 encoding of `data` inside a larger stream.

    offset k means k bytes of unknown preceding data (0, 1 or 2 modulo 3). The
    needle keeps only the characters that depend on `data` alone: leading
    characters that hold bits of the unknown bytes, and trailing characters that
    hold bits of the unknown following bytes, are cut.
    """
    out: dict[str, bytes] = {}
    for k, skip in ((0, 0), (1, 2), (2, 3)):
        enc = base64.b64encode(b"\x00" * k + data).decode().rstrip("=")
        rem = (k + len(data)) % 3
        if rem:
            enc = enc[:-1]
        needle = enc[skip:]
        if needle:
            out[f"base64-offset-{k}"] = needle.encode()
    return out


def string_forms(value: str) -> dict[str, list[bytes]]:
    raw = value.encode()
    forms: dict[str, list[bytes]] = {"raw": [raw],
                                     "hex": [raw.hex().encode(), raw.hex().upper().encode()]}
    for name, needle in b64_forms(raw).items():
        forms[name] = [needle]
    return forms


def _openssh_seed(blob: bytes) -> bytes:
    """The Ed25519 seed of an unencrypted openssh-key-v1 container."""
    import struct
    if not blob.startswith(OPENSSH_MAGIC):
        raise ValueError("not an openssh-key-v1 container")
    pos = len(OPENSSH_MAGIC)

    def take() -> bytes:
        nonlocal pos
        (n,) = struct.unpack(">I", blob[pos:pos + 4])
        out = blob[pos + 4:pos + 4 + n]
        if len(out) != n:
            raise ValueError("truncated key")
        pos += 4 + n
        return out
    cipher, kdf, _kdfopts = take(), take(), take()
    if cipher != b"none" or kdf != b"none":
        raise ValueError("an encrypted key has no readable seed")
    (nkeys,) = struct.unpack(">I", blob[pos:pos + 4])
    pos += 4
    if nkeys != 1:
        raise ValueError("expected one key")
    take()                                   # the public key blob
    private = take()
    p = 8                                    # two check integers
    (n,) = struct.unpack(">I", private[p:p + 4])
    if private[p + 4:p + 4 + n] != b"ssh-ed25519":
        raise ValueError("not an Ed25519 key")
    p += 4 + n
    (n,) = struct.unpack(">I", private[p:p + 4])
    p += 4 + n                               # the 32-byte public key
    (n,) = struct.unpack(">I", private[p:p + 4])
    secret = private[p + 4:p + 4 + n]
    if n != 64:
        raise ValueError("unexpected private key length")
    return secret[:32]


@dataclass(frozen=True)
class StringCanary:
    value: str
    label: str = "string"

    @property
    def kind(self) -> str:
        return "string"

    def forms(self) -> dict[str, list[bytes]]:
        return string_forms(self.value)

    def planted(self) -> dict[str, bytes]:
        """One planting of each form, as text a file could hold. Used by the self-test."""
        out: dict[str, bytes] = {"raw": self.value.encode(),
                                 "hex": self.value.encode().hex().encode()}
        for k in (0, 1, 2):
            out[f"base64-offset-{k}"] = base64.b64encode(b"\x00" * k + self.value.encode())
        return out


@dataclass(frozen=True)
class KeyCanary:
    pem: str
    label: str = "key"
    seed: bytes = field(default=b"", repr=False)

    @property
    def kind(self) -> str:
        return "key"

    @staticmethod
    def from_seed(seed: bytes, label: str = "key") -> "KeyCanary":
        if len(seed) != 32:
            raise ValueError("an Ed25519 seed is 32 bytes")
        body = base64.b64encode(PKCS8_ED25519_PREFIX + seed).decode()
        lines = [body[i:i + 64] for i in range(0, len(body), 64)]
        pem = "\n".join([PEM_BEGIN, *lines, PEM_END]) + "\n"
        return KeyCanary(pem, label, seed)

    @staticmethod
    def from_pem(pem: str, label: str = "key") -> "KeyCanary":
        """Build from a private key file that ssh-keygen -t ed25519 -m PKCS8 -N '' wrote.

        OpenSSH 10 writes the OpenSSH container for Ed25519 although -m PKCS8 is given
        (READINGS R-26), so both containers are read; the seed is the 32-byte Ed25519 seed."""
        lines = [ln.strip() for ln in pem.strip().splitlines()]
        if lines and lines[0] == OPENSSH_BEGIN and lines[-1] == OPENSSH_END:
            return KeyCanary(pem, label, _openssh_seed(base64.b64decode("".join(lines[1:-1]))))
        if not lines or lines[0] != PEM_BEGIN or lines[-1] != PEM_END:
            raise ValueError("not a PKCS8 or OpenSSH private key")
        der = base64.b64decode("".join(lines[1:-1]))
        if not der.startswith(PKCS8_ED25519_PREFIX) or len(der) != len(PKCS8_ED25519_PREFIX) + 32:
            raise ValueError("not an Ed25519 PKCS8 key")
        return KeyCanary(pem, label, der[-32:])

    @property
    def body_lines(self) -> list[str]:
        return [ln.strip() for ln in self.pem.strip().splitlines()[1:-1]]

    @property
    def body(self) -> str:
        return "".join(self.body_lines)

    def forms(self) -> dict[str, list[bytes]]:
        forms: dict[str, list[bytes]] = {
            "key-body-line": [ln.encode() for ln in self.body_lines if len(ln) >= 16],
            "key-body": [self.body.encode()],
            "key-seed-hex": [self.seed.hex().encode(), self.seed.hex().upper().encode()],
        }
        for name, needle in b64_forms(self.seed).items():
            forms["key-seed-" + name] = [needle]
        return forms

    def planted(self) -> dict[str, bytes]:
        out: dict[str, bytes] = {"key-body-line": "\n".join(self.body_lines).encode(),
                                 "key-body": self.body.encode(),
                                 "key-seed-hex": self.seed.hex().encode()}
        for k in (0, 1, 2):
            out[f"key-seed-base64-offset-{k}"] = base64.b64encode(b"\x00" * k + self.seed)
        return out


@dataclass(frozen=True)
class LiteralNeedle:
    """Another value that must never leak (for example an age secret key line)."""
    value: str
    label: str = "literal"

    @property
    def kind(self) -> str:
        return "literal"

    def forms(self) -> dict[str, list[bytes]]:
        return string_forms(self.value)

    def planted(self) -> dict[str, bytes]:
        return StringCanary(self.value).planted()


class CanarySet:
    """The canaries of one run, with their needles and a scrubber."""

    def __init__(self) -> None:
        self.items: list = []

    def add(self, canary):
        self.items.append(canary)
        return canary

    def new_string(self, label: str = "string") -> StringCanary:
        return self.add(StringCanary(new_string_canary(), label))

    def needles(self) -> list[tuple[str, bytes]]:
        """(`<index>:<form>`, needle) for every form of every canary. Labels hold no value."""
        out: list[tuple[str, bytes]] = []
        for i, item in enumerate(self.items):
            for form, needles in item.forms().items():
                for n in needles:
                    out.append((f"{i}:{item.kind}:{form}", n))
        return out

    def scrub(self, text: str) -> str:
        """Replace every raw and hex form in `text` by a marker (for failure excerpts)."""
        for _, needle in self.needles():
            try:
                s = needle.decode()
            except UnicodeDecodeError:
                continue
            if s and s in text:
                text = text.replace(s, "[canary]")
        return SHAPE.sub("[canary-shape]", text)

    def contains(self, data: bytes | str) -> bool:
        if isinstance(data, str):
            data = data.encode("utf-8", errors="replace")
        return any(n in data for _, n in self.needles()) or SHAPE.search(data.decode("latin-1")) is not None
