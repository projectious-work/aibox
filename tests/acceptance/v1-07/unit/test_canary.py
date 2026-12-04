"""Unit tests of the canary generator and its forms (CT-071, interfaces.json `canary`)."""

from __future__ import annotations

import base64
import os
import re
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from . import support  # noqa: F401  (puts the suite on sys.path)
from v107.canary import (PEM_BEGIN, SHAPE, CanarySet, KeyCanary, LiteralNeedle, StringCanary, b64_forms,
                         new_string_canary, string_forms)


def _ed25519_public(seed: bytes) -> bytes:
    """Ed25519 public key of a seed (RFC 8032), for the test only."""
    import hashlib
    p, d = 2**255 - 19, -121665 * pow(121666, -1, 2**255 - 19) % (2**255 - 19)
    q = 2**252 + 27742317777372353535851937790883648493
    g = (15112221349535400772501151409588531511454012693041857206046113283949847762202,
         46316835694926478169428394003475163141307993866256225615783033603165251855960)

    def add(a, b):
        x1, y1 = a
        x2, y2 = b
        x = (x1 * y2 + x2 * y1) * pow(1 + d * x1 * x2 * y1 * y2, -1, p) % p
        y = (y1 * y2 + x1 * x2) * pow(1 - d * x1 * x2 * y1 * y2, -1, p) % p
        return x, y
    h = bytearray(hashlib.sha512(seed).digest()[:32])
    h[0] &= 248
    h[31] &= 127
    h[31] |= 64
    a, point, result = int.from_bytes(h, "little"), g, (0, 1)
    while a:
        if a & 1:
            result = add(result, point)
        point = add(point, point)
        a >>= 1
    x, y = result
    return (y | ((x & 1) << 255)).to_bytes(32, "little")


class StringCanaryTests(unittest.TestCase):
    def test_format_is_prefix_and_32_lowercase_hex(self):
        for _ in range(50):
            c = new_string_canary()
            self.assertRegex(c, r"^AIBOX-CANARY-[0-9a-f]{32}$")
            self.assertIsNotNone(SHAPE.fullmatch(c))

    def test_canaries_are_not_reused(self):
        self.assertEqual(len({new_string_canary() for _ in range(200)}), 200)

    def test_generator_uses_the_injected_source(self):
        self.assertEqual(new_string_canary(lambda n: "ab" * n), "AIBOX-CANARY-" + "ab" * 16)

    def test_forms_cover_raw_hex_and_three_base64_alignments(self):
        forms = string_forms(new_string_canary())
        self.assertEqual(sorted(forms), ["base64-offset-0", "base64-offset-1", "base64-offset-2", "hex", "raw"])

    def test_every_base64_alignment_is_found_inside_a_larger_stream(self):
        value = new_string_canary().encode()
        for pad in range(0, 6):                       # every alignment, twice
            for tail in range(0, 4):
                stream = base64.b64encode(os.urandom(pad) + value + os.urandom(tail))
                hits = [n for n in b64_forms(value).values() if n in stream]
                self.assertEqual(len(hits), 1, f"pad {pad} tail {tail}")

    def test_hex_form_is_lowercase_and_uppercase(self):
        c = StringCanary(new_string_canary())
        needles = c.forms()["hex"]
        self.assertIn(c.value.encode().hex().encode(), needles)
        self.assertIn(c.value.encode().hex().upper().encode(), needles)

    def test_scrub_removes_raw_hex_and_shape(self):
        cs = CanarySet()
        c = cs.new_string()
        text = f"a {c.value} b {c.value.encode().hex()} c AIBOX-CANARY-{'0' * 32}"
        out = cs.scrub(text)
        self.assertNotIn(c.value, out)
        self.assertNotIn(c.value.encode().hex(), out)
        self.assertNotIn("AIBOX-CANARY-", out)


class KeyCanaryTests(unittest.TestCase):
    def test_from_seed_has_the_forms_the_contract_lists(self):
        k = KeyCanary.from_seed(bytes(range(32)))
        forms = k.forms()
        self.assertEqual(sorted(forms), ["key-body", "key-body-line", "key-seed-base64-offset-0",
                                         "key-seed-base64-offset-1", "key-seed-base64-offset-2", "key-seed-hex"])
        self.assertIn(bytes(range(32)).hex().encode(), forms["key-seed-hex"])
        self.assertEqual(forms["key-body"], [k.body.encode()])

    def test_the_seed_is_the_last_32_bytes_of_the_decoded_body(self):
        seed = os.urandom(32)
        k = KeyCanary.from_seed(seed)
        self.assertEqual(base64.b64decode(k.body)[-32:], seed)
        self.assertTrue(k.pem.startswith(PEM_BEGIN))

    def test_from_pem_round_trips(self):
        seed = os.urandom(32)
        k = KeyCanary.from_seed(seed)
        self.assertEqual(KeyCanary.from_pem(k.pem).seed, seed)

    def test_from_pem_rejects_other_keys(self):
        with self.assertRaises(ValueError):
            KeyCanary.from_pem("-----BEGIN RSA PRIVATE KEY-----\nAAAA\n-----END RSA PRIVATE KEY-----\n")
        with self.assertRaises(Exception):
            KeyCanary.from_pem("-----BEGIN OPENSSH PRIVATE KEY-----\nAAAA\n-----END OPENSSH PRIVATE KEY-----\n")

    @unittest.skipUnless(shutil.which("ssh-keygen"), "ssh-keygen is not installed")
    def test_a_real_ssh_keygen_pkcs8_key_is_understood(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "k"
            subprocess.run(["ssh-keygen", "-q", "-t", "ed25519", "-m", "PKCS8", "-N", "", "-f", str(path)],
                           check=True, capture_output=True, timeout=30)
            k = KeyCanary.from_pem(path.read_text())
            self.assertEqual(len(k.seed), 32)
            self.assertIn(k.body.encode(), path.read_bytes().replace(b"\n", b""))
            # the seed signs: the public key derived from it is the one ssh-keygen wrote
            pub = base64.b64decode(path.with_suffix(".pub").read_text().split()[1])
            self.assertEqual(pub[-32:], _ed25519_public(k.seed))

    def test_body_lines_shorter_than_16_are_not_needles(self):
        k = KeyCanary("-----BEGIN PRIVATE KEY-----\nshort\nAAAAAAAAAAAAAAAAAAAAAAAA\n-----END PRIVATE KEY-----\n", seed=b"x" * 32)
        self.assertEqual(k.forms()["key-body-line"], [b"AAAAAAAAAAAAAAAAAAAAAAAA"])


class CanarySetTests(unittest.TestCase):
    def test_labels_hold_no_value(self):
        cs = CanarySet()
        c = cs.new_string()
        cs.add(KeyCanary.from_seed(os.urandom(32)))
        cs.add(LiteralNeedle("AGE-SECRET-KEY-1" + "Q" * 40))
        for label, _ in cs.needles():
            self.assertRegex(label, r"^\d+:(string|key|literal):[a-z0-9-]+$")
            self.assertNotIn(c.value, label)

    def test_contains_finds_the_shape_of_an_unknown_canary(self):
        cs = CanarySet()
        self.assertTrue(cs.contains("x AIBOX-CANARY-" + "a" * 32))
        self.assertFalse(cs.contains("nothing"))


if __name__ == "__main__":
    unittest.main()
