"""Unit tests of the scanner and its self-test (J-CT-03 (a), CT-071)."""

from __future__ import annotations

import gzip
import io
import os
import tarfile
import tempfile
import unittest
from unittest import mock

from . import support  # noqa: F401
from v107 import scanner as sc
from v107 import zstdio
from v107.canary import CanarySet, KeyCanary


def sets() -> CanarySet:
    cs = CanarySet()
    cs.new_string()
    cs.add(KeyCanary.from_seed(os.urandom(32)))
    return cs


def put(path: str, data: bytes) -> None:
    with open(path, "wb") as fh:
        fh.write(data)


def layer(files: dict[str, bytes]) -> bytes:
    return sc._tar_bytes(files)


class SelfTestTests(unittest.TestCase):
    def test_every_form_is_found_plain_gzip_and_zstd(self):
        report = sc.self_test(sets())
        self.assertTrue(report["ok"], report)
        self.assertEqual(report["containers"], ["plain", "gzip", "zstd"])
        self.assertEqual(report["forms"], 11)
        for form, row in report["table"].items():
            for container, hit in row.items():
                self.assertTrue(hit, f"{form} in {container}")

    def test_the_report_has_booleans_and_counts_only(self):
        cs = sets()
        report = sc.self_test(cs)
        text = repr(report)
        for item in cs.items:
            for needles in item.forms().values():
                for n in needles:
                    self.assertNotIn(n.decode(), text)

    def test_a_blind_scanner_fails_the_self_test(self):
        class Blind(sc.Scanner):
            def scan_bytes(self, data, nested=True):
                return sc.ScanResult()
        cs = sets()
        self.assertFalse(sc.self_test(cs, Blind(cs))["ok"])

    def test_a_scanner_that_does_not_decompress_zstd_fails_the_self_test(self):
        cs = sets()
        with mock.patch.object(zstdio, "open_stream", lambda f: f):     # zstd bytes are scanned as they are
            report = sc.self_test(cs)
        self.assertFalse(report["ok"])
        self.assertTrue(all(row["gzip"] and row["plain"] for row in report["table"].values()))
        self.assertFalse(any(row["zstd"] for row in report["table"].values()))

    def test_without_a_zstd_backend_the_run_fails_instead_of_passing(self):
        cs = sets()
        with mock.patch.object(zstdio, "_std", return_value=None), mock.patch.object(zstdio, "_zstandard", return_value=None), \
                mock.patch.object(zstdio.shutil, "which", return_value=None):
            self.assertIsNone(zstdio.backend())
            report = sc.self_test(cs)
        self.assertFalse(report["ok"])
        self.assertGreater(report["unreadable"], 0)


class ScanTests(unittest.TestCase):
    def setUp(self):
        self.cs = CanarySet()
        self.c = self.cs.new_string()
        self.scanner = sc.Scanner(self.cs)
        self.raw = self.c.value.encode()

    def test_plain(self):
        res = self.scanner.scan_bytes(b"x" * 100 + self.raw + b"y")
        self.assertEqual(res.matches, 1)
        self.assertEqual(list(res.found), ["0:string:raw"])

    def test_clean(self):
        self.assertTrue(self.scanner.scan_bytes(b"nothing here").clean)

    def test_gzip_and_zstd_layers(self):
        data = layer({"etc/app": b"hello " + self.raw})
        for name, blob in (("gzip", gzip.compress(data)), ("zstd", zstdio.compress(data)),
                           ("zstd raw frame", zstdio.raw_frame(data))):
            res = self.scanner.scan_bytes(blob)
            self.assertEqual(res.matches, 1, name)
            self.assertGreaterEqual(sum(res.containers.values()), 2, name)

    def test_a_tar_inside_gzip_inside_zstd(self):
        blob = zstdio.compress(gzip.compress(layer({"a": self.raw})))
        self.assertEqual(self.scanner.scan_bytes(blob).matches, 1)

    def test_a_docker_save_shaped_archive(self):
        inner = gzip.compress(layer({"secret.txt": self.raw}))
        save = layer({"manifest.json": b"[]", "blobs/sha256/abc": inner, "blobs/sha256/def": zstdio.compress(layer({"x": b"clean"}))})
        res = self.scanner.scan_bytes(save)
        self.assertEqual(res.matches, 1)

    def test_member_names_are_scanned(self):
        res = self.scanner.scan_bytes(layer({self.c.value: b"x"}))
        self.assertEqual(res.matches, 1)

    def test_a_match_across_a_chunk_boundary_is_found_once(self):
        with mock.patch.object(sc, "CHUNK", 16):
            for off in range(0, 40):
                res = sc.Scanner(self.cs).scan_bytes(b"." * off + self.raw + b"." * 7)
                self.assertEqual(res.matches, 1, off)

    def test_a_corrupt_stream_is_an_error_not_a_clean_pass(self):
        res = self.scanner.scan_bytes(gzip.compress(b"x" * 1000)[:-10])
        self.assertFalse(res.clean)
        self.assertTrue(res.errors)

    def test_the_decompressed_size_limit_is_an_error(self):
        res = sc.Scanner(self.cs, limit=1000).scan_bytes(gzip.compress(b"\0" * 100000))
        self.assertTrue(res.errors)

    def test_nested_false_does_not_decompress(self):
        res = self.scanner.scan_bytes(gzip.compress(self.raw), nested=False)
        self.assertEqual(res.matches, 0)

    def test_files_and_trees_include_names_and_symlinks(self):
        with tempfile.TemporaryDirectory() as d:
            os.makedirs(os.path.join(d, "sub"))
            put(os.path.join(d, "sub", "a.txt"), b"clean")
            self.assertTrue(self.scanner.scan_tree(d).clean)
            put(os.path.join(d, "sub", f"{self.c.value}.txt"), b"x")
            os.symlink(self.c.value, os.path.join(d, "link"))
            put(os.path.join(d, "sub", "layer.tar.gz"), gzip.compress(layer({"f": self.raw})))
            self.assertEqual(self.scanner.scan_tree(d).matches, 3)

    def test_summary_is_booleans_and_counts(self):
        s = self.scanner.scan_bytes(self.raw).summary()
        self.assertEqual(sorted(s), ["bytesScanned", "containers", "forms", "found", "matches", "unreadable"])
        self.assertNotIn(self.c.value, repr(s))


class ZstdTests(unittest.TestCase):
    def test_raw_frame_is_valid_zstd(self):
        data = os.urandom(300000)
        self.assertEqual(zstdio.open_stream(io.BytesIO(zstdio.raw_frame(data))).read(), data)
        self.assertEqual(zstdio.open_stream(io.BytesIO(zstdio.raw_frame(b""))).read(), b"")

    def test_compress_round_trip(self):
        self.assertEqual(zstdio.open_stream(io.BytesIO(zstdio.compress(b"abc" * 1000))).read(), b"abc" * 1000)

    def test_backend_is_named(self):
        self.assertIn(zstdio.backend(), ("compression.zstd", "zstandard", "zstd-cli"))


if __name__ == "__main__":
    unittest.main()
