"""The offline journeys against a synthetic conforming repository and a fake aibox, and
mutations of each that must make a journey fail (the checks can fail)."""

from __future__ import annotations

import shutil
import tempfile
import unittest
from pathlib import Path

from . import support
from v107 import journeys_docs, journeys_inspect, journeys_scan, journeys_static  # noqa: F401  (register)
from v107.canary import CanarySet
from v107.contract import CONTRACT
from v107.evidence import EvidenceWriter
from v107.framework import REGISTRY, RunContext, run_journey


class Base(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = Path(tempfile.mkdtemp())
        cls.repo = support.build_repo(cls.tmp / "repo")
        cls.fake = support.write_fake_aibox(cls.tmp / "aibox")

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def run_j(self, jid, repo=None, binary=None, env=None):
        cs = CanarySet()
        site = self.tmp / "nosite"
        site.mkdir(exist_ok=True)
        ctx = RunContext(binary or self.fake, str(self.tmp), cs, EvidenceWriter(cs), repo or self.repo, site=str(site))
        return run_journey(REGISTRY[jid], ctx)


class RegistryTests(Base):
    def test_the_registry_equals_the_contract(self):
        self.assertEqual(sorted(REGISTRY), sorted(CONTRACT.offline_journeys))


class StaticTests(Base):
    def test_j01_passes_on_the_repository(self):
        self.assertEqual(self.run_j("J-CT-01")["outcome"], "passed")

    def test_j01_allows_tls_only_to_the_files_of_the_doctor(self):
        repo = support.build_repo(self.tmp / "imports")
        (repo / "internal").unlink()      # a link to the real sources
        (repo / "internal").mkdir()
        def found(name, package):
            file = repo / "internal" / name
            file.parent.mkdir(parents=True, exist_ok=True)
            file.write_text(f'package x\n\nimport "{package}"\n')
            r = self.run_j("J-CT-01", repo=repo)
            file.unlink()
            return [a for f in r["failures"] if "no Go file imports" in f["check"] for a in f["actual"]]
        self.assertEqual(found("doctorfacts/registry.go", "crypto/tls"), [])
        for name, package in (("doctorfacts/registry.go", "crypto/aes"), ("doctorfacts/other.go", "crypto/tls"), ("lifecycle/x.go", "crypto/x509")):
            self.assertEqual(found(name, package), [f"internal/{name}: {package}"])

    def test_j02_passes_on_a_conforming_example_set(self):
        r = self.run_j("J-CT-02")
        self.assertEqual(r["outcome"], "passed", r["failures"][:3])

    def test_j02_missing_examples_fail_with_input_missing(self):
        repo = support.build_repo(self.tmp / "noex", with_examples=False)
        r = self.run_j("J-CT-02", repo=repo)
        self.assertEqual(r["outcome"], "failed")
        self.assertGreaterEqual(r["inputsMissing"], 1)

    def test_j02_a_second_mount_fails(self):
        repo = support.build_repo(self.tmp / "mut-mount")
        ex = CONTRACT.credential_examples["credential-file-bind"]
        p = repo / ex["root"] / ".devcontainer" / "devcontainer.json"
        p.write_text(p.read_text().replace('"mounts": [', '"mounts": ["type=bind,source=${localEnv:HOME}/.ssh,target=/h",', 1))
        self.assertEqual(self.run_j("J-CT-02", repo=repo)["outcome"], "failed")

    def test_j02_a_missing_gitignore_entry_fails(self):
        repo = support.build_repo(self.tmp / "mut-ignore")
        ex = CONTRACT.credential_examples["credential-file-bind"]
        (repo / ex["root"] / ".devcontainer" / ".gitignore").write_text("")
        self.assertEqual(self.run_j("J-CT-02", repo=repo)["outcome"], "failed")


class ScanTests(Base):
    def test_j03_inputs_missing_without_a_site_is_a_failure_not_a_skip(self):
        r = self.run_j("J-CT-03")
        self.assertEqual(r["outcome"], "failed")
        self.assertTrue(any("site" in f["case"] or "site" in f["check"] for f in r["failures"]))

    def test_j03_a_credential_shaped_string_in_a_page_fails(self):
        repo = support.build_repo(self.tmp / "mut-shape")
        page = repo / CONTRACT.modes["file-bind"]["recipePath"]
        page.write_text(page.read_text() + "\nghp_" + "a" * 36 + "\n")
        r = self.run_j("J-CT-03", repo=repo)
        self.assertTrue(any("shape" in f["check"] or "credential" in f["check"] for f in r["failures"]), r["failures"])


class DocsTests(Base):
    def only_built_page_failures(self, r):
        return [f for f in r["failures"] if "built" not in f["case"] and "built" not in f["check"]]

    def test_j04_passes_on_conforming_pages_except_the_site_build(self):
        r = self.run_j("J-CT-04")
        self.assertEqual(self.only_built_page_failures(r), [], self.only_built_page_failures(r)[:3])

    def test_j04_a_missing_section_fails(self):
        repo = support.build_repo(self.tmp / "mut-section")
        page = repo / CONTRACT.modes["file-bind"]["recipePath"]
        page.write_text(page.read_text().replace("## Rotation", "## Something else"))
        self.assertTrue(self.only_built_page_failures(self.run_j("J-CT-04", repo=repo)))

    def test_j04_a_mediation_claim_fails_and_a_hedged_one_does_not(self):
        repo = support.build_repo(self.tmp / "mut-claim")
        page = repo / CONTRACT.modes["no-secret"]["recipePath"]
        page.write_text(page.read_text() + "\naibox policy mediates the native devcontainer tool.\n")
        r = self.run_j("J-CT-04", repo=repo)
        self.assertTrue(any("CT-032" in f["check"] for f in r["failures"]))
        self.assertTrue(journeys_docs.claims_mediation("aibox mediates a native docker call."))
        self.assertFalse(journeys_docs.claims_mediation("Until V1-08 aibox does not mediate the native docker call."))


class InspectTests(Base):
    def test_j05_and_j06_pass_with_a_conforming_fake(self):
        for jid in ("J-CT-05", "J-CT-06"):
            r = self.run_j(jid)
            self.assertEqual(r["outcome"], "passed", (jid, r["failures"][:3]))

    def test_a_nonexistent_binary_fails_without_a_traceback(self):
        for jid in ("J-CT-05", "J-CT-06"):
            self.assertEqual(self.run_j(jid, binary="/nonexistent/aibox")["outcome"], "failed")

    def test_a_canary_leak_on_stdout_fails_j05(self):
        leaky = self.tmp / "leaky"
        leaky.write_text(Path(self.fake).read_text().replace('MODE = os.environ.get("FAKE_MODE", "")', 'MODE = "leak-stdout"'))
        leaky.chmod(0o755)
        r = self.run_j("J-CT-05", binary=str(leaky))
        self.assertEqual(r["outcome"], "failed")
        self.assertNotIn("AIBOX-CANARY-", str(r))

    def test_a_canary_leak_in_the_log_fails_j05(self):
        leaky = self.tmp / "leaky-log"
        leaky.write_text(Path(self.fake).read_text().replace('MODE = os.environ.get("FAKE_MODE", "")', 'MODE = "leak-log"'))
        leaky.chmod(0o755)
        self.assertEqual(self.run_j("J-CT-05", binary=str(leaky))["outcome"], "failed")

    def test_a_host_side_effect_fails_j05(self):
        bad = self.tmp / "hook"
        bad.write_text(Path(self.fake).read_text().replace('MODE = os.environ.get("FAKE_MODE", "")', 'MODE = "run-hook"'))
        bad.chmod(0o755)
        self.assertEqual(self.run_j("J-CT-05", binary=str(bad))["outcome"], "failed")

    def test_a_wrong_classification_fails_j06(self):
        bad = self.tmp / "wrong"
        src = Path(self.fake).read_text().replace("entries, truncated = classify(doc)",
                                                  "entries, truncated = classify(doc); entries = entries[:-1]")
        bad.write_text(src)
        bad.chmod(0o755)
        self.assertEqual(self.run_j("J-CT-06", binary=str(bad))["outcome"], "failed")


if __name__ == "__main__":
    unittest.main()
