"""Tests of scripts/release-v1 and scripts/install-v1.sh, offline. Run: python3 -B scripts/release_v1/tests/test_release.py"""
from __future__ import annotations

import io
import json
import subprocess
import sys
import tarfile
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "scripts"))
from release_v1 import build, cli, core, notices, oci

INSTALLER = ROOT / "scripts/install-v1.sh"
MANIFEST = "application/vnd.oci.image.manifest.v1+json"


class Temporary(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)


class Installer(Temporary):
    """The installer against release directories with a small shell script as aibox."""

    def setUp(self):
        super().setUp()
        self.release = self.tmp / "release files"
        self.release.mkdir()
        self.prefix = self.tmp / "a prefix"
        self.versions = []

    def publish(self, *versions, prints=None):
        self.versions += versions
        for v in versions:
            name = build.archive_name(v, *build.native_target())
            files = {"bin/aibox": (f"#!/bin/sh\necho {prints or v}\n".encode(), 0o755), "LICENSE": (b"l", 0o644), "THIRD-PARTY-NOTICES.md": (b"n", 0o644),
                     "completions/aibox.bash": (b"b", 0o644), "completions/_aibox": (b"z", 0o644), "completions/aibox.fish": (b"f", 0o644)}
            build.tar_gz(self.release / name, name[:-len(".tar.gz")], files, 0)
        build.write_checksums(self.release)

    def call(self, *args, code=0):
        cp = subprocess.run(["bash", INSTALLER, *args, "--from", self.release, "--prefix", self.prefix], capture_output=True, text=True, check=False)
        self.assertEqual(cp.returncode, code, cp.stdout + cp.stderr)
        return cp.stdout + cp.stderr

    def installed(self):
        return subprocess.run([self.prefix / "bin/aibox"], capture_output=True, text=True, check=False).stdout.strip()

    def test_a_stable_release_wins_over_a_newer_prerelease(self):
        self.publish("1.0.0-beta.9", "1.0.0-beta.10", "1.0.0-rc.1")
        self.assertIn("newest:    1.0.0-rc.1", self.call("check"))
        self.publish("1.0.0", "1.0.10", "1.0.9", "1.1.0-alpha.1")
        self.assertIn("newest:    1.0.10", self.call("check"))

    def test_the_tenth_beta_is_newer_than_the_ninth(self):
        self.publish("1.0.0-beta.9", "1.0.0-beta.10")
        self.call("install")
        self.assertEqual(self.installed(), "1.0.0-beta.10")

    def test_update_moves_forward_and_goes_back_only_when_asked(self):
        self.publish("1.0.0-beta.1")
        self.call("install")
        self.publish("1.0.0-beta.2")
        self.assertIn("Would install aibox 1.0.0-beta.2", self.call("update", "--dry-run"))
        self.assertEqual(self.installed(), "1.0.0-beta.1")
        self.call("update")
        self.assertEqual(self.installed(), "1.0.0-beta.2")
        self.call("update", "--version", "1.0.0-beta.1")
        self.assertEqual(self.installed(), "1.0.0-beta.1")
        self.publish("1.1.0-alpha.1")
        self.call("update", "--version", "1.1.0-alpha.1")
        self.publish("1.0.0")
        self.assertIn("is newer than the newest release 1.0.0", self.call("update"))
        self.assertEqual(self.installed(), "1.1.0-alpha.1")

    def test_a_wrong_checksum_installs_nothing(self):
        self.publish("1.0.0")
        with open(self.release / build.archive_name("1.0.0", *build.native_target()), "ab") as f:
            f.write(b"x")
        self.assertIn("checksum mismatch", self.call("install", code=1))
        self.assertFalse(self.prefix.exists())

    def test_an_executable_with_another_version_installs_nothing(self):
        self.publish("1.0.0", prints="1.1.0")
        self.assertIn("prints version 1.1.0", self.call("install", code=1))
        self.assertFalse(self.prefix.exists())

    def test_uninstall_keeps_changed_and_foreign_files(self):
        self.publish("1.0.0")
        self.call("install")
        (self.prefix / "share/aibox/LICENSE").write_text("mine")
        (self.prefix / "bin/other").write_text("other")
        self.assertIn("Kept", self.call("uninstall"))
        self.assertTrue((self.prefix / "bin/other").exists() and (self.prefix / "share/aibox/LICENSE").exists())
        self.assertFalse((self.prefix / "bin/aibox").exists())
        self.assertIn("no aibox installed", self.call("uninstall", code=1))

    def test_a_receipt_cannot_name_a_file_outside_the_prefix(self):
        self.publish("1.0.0")
        self.call("install")
        victim = self.tmp / "victim"
        victim.write_text("")
        with open(self.prefix / "share/aibox/install-receipt", "a") as f:
            f.write(f"file {core.sha256(b'')} share/../../victim\n")
        self.assertIn("unexpected path", self.call("uninstall", code=1))
        self.assertTrue(victim.exists())

    def test_a_signature_is_checked_against_the_allowed_signers(self):
        self.publish("1.0.0")
        for name in ("owner", "stranger"):
            subprocess.run(["ssh-keygen", "-q", "-t", "ed25519", "-N", "", "-f", self.tmp / name], check=True)
        signers = self.tmp / "allowed"
        signers.write_text("owner " + (self.tmp / "owner.pub").read_text())
        for name, code in (("stranger", 1), ("owner", 0)):
            subprocess.run(["ssh-keygen", "-q", "-Y", "sign", "-f", self.tmp / name, "-n", cli.SIGNATURE_NAMESPACE, self.release / "SHA256SUMS"],
                           check=True, capture_output=True, input="y\n", text=True)
            self.call("install", "--allowed-signers", signers, code=code)
        (self.release / "SHA256SUMS").write_text((self.release / "SHA256SUMS").read_text() + "\n")
        self.call("install", "--allowed-signers", signers, code=1)


def package(bundle, repository, tag, files):
    """A package as the Dev Container CLI writes it."""
    raw = io.BytesIO()
    with tarfile.open(fileobj=raw, mode="w") as tar:
        for name, (data, mtime) in files.items():
            info = tarfile.TarInfo(name)
            info.size, info.mtime = len(data), mtime
            tar.addfile(info, io.BytesIO(data))
    config, layer = bundle.put(b"{}"), bundle.put(raw.getvalue())
    doc = {"schemaVersion": 2, "mediaType": MANIFEST, "config": {"mediaType": "application/vnd.devcontainers", "digest": config, "size": 2},
           "layers": [{"mediaType": "application/vnd.devcontainers.layer.v1+tar", "digest": layer, "size": len(raw.getvalue())}]}
    return bundle.put_manifest(repository, tag, MANIFEST, json.dumps(doc).encode())


class Registry(Temporary):
    def bundle(self, name, content=b"one", mtime=1):
        b = oci.Bundle(self.tmp / name)
        package(b, "o/f", "1.0.0", {"./b": (content, mtime), "./a": (b"a", mtime)})
        b.tags["o/f"]["1"] = b.tags["o/f"]["1.0.0"]
        b.normalise()
        return b

    def test_an_unchanged_package_keeps_its_digest(self):
        one, two = self.bundle("one", mtime=1), self.bundle("two", mtime=99)
        self.assertEqual(one.tags, two.tags)
        self.assertEqual(one.verify(), 1)
        self.assertEqual(len(list(one.blobs.iterdir())), 3)

    def test_publish_repeat_conflict_and_damage(self):
        with oci.LoopbackRegistry(oci.Bundle(self.tmp / "registry")) as host:
            client = oci.Client(host)
            one = self.bundle("one")
            self.assertEqual(oci.publish(client, one, oci.plan(client, one), log=lambda _: None), 2)
            self.assertEqual({r[3] for r in oci.plan(client, one)}, {"same"})
            self.assertEqual(oci.verify_published(client, one), {})
            two = self.bundle("two", content=b"two")
            rows = oci.plan(client, two)
            self.assertEqual({(r[1], r[3]) for r in rows}, {("1", "move"), ("1.0.0", "conflict")})
            with self.assertRaisesRegex(core.Refused, "immutable"):
                oci.publish(client, two, rows, log=lambda _: None)
            self.assertEqual({r[3] for r in oci.plan(client, one)}, {"same"})
            self.assertIn("o/f", oci.verify_published(client, two))
        layer = one.children(one.tags["o/f"]["1"])[1][1]
        one.path(layer).write_bytes(b"damaged")
        with self.assertRaisesRegex(core.Refused, "damaged"):
            one.verify()

    def test_credentials_go_only_to_the_token_service_of_the_registry(self):
        client = oci.Client("ghcr.io", ("user", "secret"))
        for realm in ("https://evil.example/token", "http://ghcr.io/token"):
            with self.assertRaisesRegex(core.Refused, "unexpected token service"):
                client._token("o/f", f'Bearer realm="{realm}",service="ghcr.io"', True)


class Rules(Temporary):
    def record(self, **steps):
        core.write_json(self.tmp / "release-record.json", {"steps": []})
        r = core.Record(self.tmp)
        for name, outcome in steps.items():
            r.step(name, outcome)
        return r

    def test_versions(self):
        self.assertEqual(core.version_of("v1.0.0-beta.1"), "1.0.0-beta.1")
        for bad in ("0.35.10", "1.0", "1.0.0-beta", "1.0.0-beta.01", "2.0.0", "1.0.0;x"):
            with self.assertRaises(core.Refused):
                core.version_of(bad)

    def test_an_open_gate_stops_the_publication_and_a_waiver_is_recorded(self):
        cli.require_gates(self.record(rehearse="passed", scan="passed", sign="passed"), None)
        r = self.record(rehearse="passed", scan="error")
        with self.assertRaisesRegex(core.Refused, "gate scan"):
            cli.require_gates(r, ["sign=no key today"])
        with self.assertRaisesRegex(core.Refused, "gate scan"):
            cli.require_gates(r, ["sign=no key today", "scan="])
        cli.require_gates(r, ["sign=no key today", "scan=host blocked"])
        self.assertEqual({(s["step"], s.get("reason"), s.get("state")) for s in core.Record(self.tmp).doc["steps"] if s["outcome"] == "waived"},
                         {("waive-sign", "no key today", "not run"), ("waive-scan", "host blocked", "error")})

    def test_completions_come_from_the_usage_text(self):
        usage = ("Usage: aibox inspect [--project PATH]\n                     [--format F]\n       aibox mcp serve [--context C]\n"
                 "       aibox stop [--resource-id ID] [SELECTORS]\n         SELECTORS: [--policy P]\n                    [--config C]\n       aibox version\n")
        self.assertEqual(build.commands_of(usage), {"inspect": ["--format", "--project"], "mcp serve": ["--context"],
                                                    "stop": ["--config", "--policy", "--resource-id"], "version": []})
        with self.assertRaises(core.Refused):
            build.commands_of("Usage: nothing\n")

    def test_an_unknown_licence_is_refused(self):
        self.assertEqual(notices.licence_expression(["Permission is hereby granted, free\nof charge"], "m"), "MIT")
        with self.assertRaisesRegex(core.Refused, "not recognised"):
            notices.licence_expression(["All rights reserved"], "m")


if __name__ == "__main__":
    unittest.main()
