"""Unit tests of the evidence writer and of redaction (CT-075, J-CT-03 (c))."""

from __future__ import annotations

import json
import os
import tempfile
import unittest
from pathlib import Path

from . import support  # noqa: F401
from v107.canary import CanarySet, KeyCanary, LiteralNeedle
from v107.evidence import EvidenceLeak, EvidenceWriter, sha256_hex, write_record
from v107.proc import Result


class WriterTests(unittest.TestCase):
    def setUp(self):
        self.cs = CanarySet()
        self.c = self.cs.new_string()
        self.key = self.cs.add(KeyCanary.from_seed(os.urandom(32)))
        self.w = EvidenceWriter(self.cs)
        self.dir = tempfile.TemporaryDirectory()
        self.path = Path(self.dir.name) / "out" / "record.json"

    def tearDown(self):
        self.dir.cleanup()

    def test_a_clean_record_is_written(self):
        self.w.write_json(self.path, {"journey": "J-CT-10", "ok": True, "count": 3, "sha256": sha256_hex("x")})
        self.assertEqual(json.loads(self.path.read_text())["count"], 3)

    def test_every_canary_form_is_refused_and_nothing_is_written(self):
        samples = [self.c.value, self.c.value.encode().hex(), self.key.body, self.key.pem,
                   self.key.seed.hex(), "AIBOX-CANARY-" + "e" * 32, "-----BEGIN OPENSSH PRIVATE KEY-----",
                   "ghp_" + "a" * 36, "AGE-SECRET-KEY-1" + "Q" * 40]
        import base64
        samples += [base64.b64encode(self.c.value.encode()).decode(), base64.b64encode(b"\0" + self.c.value.encode()).decode()[2:-1]]
        for sample in samples:
            with self.assertRaises(EvidenceLeak, msg=sample[:12]):
                self.w.write_json(self.path, {"note": "x " + sample + " y"})
            self.assertFalse(self.path.exists())
        self.assertEqual(self.w.refused, len(samples))

    def test_the_refusal_message_holds_counts_and_kinds_only(self):
        with self.assertRaises(EvidenceLeak) as cm:
            self.w.write_json(self.path, {"a": self.c.value})
        self.assertNotIn(self.c.value, str(cm.exception))
        self.assertIsInstance(cm.exception.count, int)

    def test_a_literal_needle_is_refused_too(self):
        self.cs.add(LiteralNeedle("AGE-SECRET-KEY-1" + "Z" * 50))
        with self.assertRaises(EvidenceLeak):
            self.w.write_json(self.path, {"k": "AGE-SECRET-KEY-1" + "Z" * 50})

    def test_transcript_keeps_booleans_hashes_and_counts(self):
        transcript = f"line\nsecret={self.c.value}\nagain {self.c.value}\n"
        rec = self.w.transcript(transcript)
        self.assertEqual(sorted(rec), ["bytes", "canaryFound", "kinds", "matches", "sha256"])
        self.assertIs(rec["canaryFound"], True)
        self.assertGreaterEqual(rec["matches"], 2)
        self.assertEqual(rec["sha256"], sha256_hex(transcript))
        self.assertNotIn(self.c.value, json.dumps(rec))
        self.w.write_json(self.path, rec)          # the record itself may be written

    def test_a_clean_transcript_says_so(self):
        self.assertIs(self.w.transcript(b"nothing").get("canaryFound"), False)

    def test_scrub_makes_an_excerpt_writable(self):
        text = f"command failed: {self.c.value} {self.key.body} ghp_{'b' * 36}"
        self.w.write_json(self.path, {"excerpt": self.w.scrub(text)})

    def test_write_record_replaces_a_leaking_record_by_a_refusal(self):
        rec = write_record(self.w, self.path, {"journey": "J-CT-11", "covers": ["CT-044"], "x": self.c.value})
        self.assertIs(rec["evidenceRefused"], True)
        self.assertEqual(rec["outcome"], "failed")
        on_disk = json.loads(self.path.read_text())
        self.assertNotIn(self.c.value, json.dumps(on_disk))
        self.assertEqual(on_disk["journey"], "J-CT-11")

    def test_result_describe_holds_names_sizes_and_hashes_not_values(self):
        res = Result(["aibox", "inspect"], "/work", {"EXAMPLE_API_TOKEN": self.c.value, "PATH": "/bin"}, 0,
                     f"out {self.c.value}".encode(), b"err", False)
        d = res.describe(self.cs.scrub)
        self.assertEqual(d["envNames"], ["EXAMPLE_API_TOKEN", "PATH"])
        self.assertNotIn(self.c.value, json.dumps(d))
        self.assertEqual(d["stdout"]["bytes"], len(res.stdout))
        self.w.write_json(self.path, d)

    def test_the_writer_is_atomic(self):
        self.w.write_json(self.path, {"a": 1})
        self.assertEqual([p.name for p in self.path.parent.iterdir()], ["record.json"])


class HashTests(unittest.TestCase):
    def test_sha256_of_text_and_bytes_agree(self):
        self.assertEqual(sha256_hex("abc"), sha256_hex(b"abc"))
        self.assertEqual(sha256_hex("abc"), "ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad")


if __name__ == "__main__":
    unittest.main()
