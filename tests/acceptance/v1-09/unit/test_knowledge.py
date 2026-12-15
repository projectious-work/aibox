"""Unit tests of the knowledge journeys (J-OI-04 to J-OI-07, J-OI-27): the store reference against the goldens,
the drift mutations, and the journeys run against a mock product (mock_knowledge.py), unmutated and with one
injected defect each.

Run: python3 -I -m unittest discover -s tests/acceptance/v1-09/unit -t tests/acceptance/v1-09 -p 'test_knowledge.py'
"""

from __future__ import annotations

import json
import os
import stat
import sys
import tempfile
import unittest
from pathlib import Path

SUITE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(SUITE))

import v109  # noqa: E402,F401
from v109 import contract as C, knowledge_ref as K, journeys_knowledge as J, seams  # noqa: E402
from v109.framework import REGISTRY, run_journey  # noqa: E402

MOCK = str(Path(__file__).resolve().parent / "mock_knowledge.py")
STORE = C.FIX / "store"


def make_bin(tmp: Path, brk: str = "") -> tuple[str, str]:
    """(aibox, bin dir holding a fake `go`) both exec the mock."""
    b = tmp / "bin"
    b.mkdir()
    for name in ("aibox", "go"):
        p = b / name
        p.write_text(f'#!/bin/sh\nexec env MOCK_BREAK={brk} {sys.executable} -I "{MOCK}" "$@"\n')
        p.chmod(0o755)
    return str(b / "aibox"), str(b)


class Reference(unittest.TestCase):
    def test_generation_equals_goldens(self):
        src = json.loads((STORE / "source.json").read_text())
        out = K.generate(STORE, src, "1.0.0-fixture")
        golden = sorted(str(p.relative_to(STORE / "golden")) for p in (STORE / "golden").rglob("*") if p.is_file())
        self.assertEqual(len(golden), 9)
        self.assertEqual(sorted(out), golden)
        for name in golden:
            self.assertEqual(out[name], (STORE / "golden" / name).read_bytes(), name)

    def test_body_removes_front_matter_and_blank_lines(self):
        self.assertEqual(K.body(b"---\ntitle: a\n---\n\n\n# T\n"), b"# T\n")
        self.assertEqual(K.body(b"+++\nt = 1\n+++\n# T\n"), b"# T\n")
        self.assertEqual(K.body(b"# T\n\nx"), b"# T\n\nx")

    def test_every_mutation_causes_its_reason(self):
        for case in K.case_ids():
            with self.subTest(case=case):
                d = K.copy_store(Path(tempfile.mkdtemp()) / "s")
                m = K.mutate(case, d)
                src = json.loads((d / "source.json").read_text())
                got = K.first_reason(d, src, m["version"], d / "committed" if m["committed"] else None)
                self.assertEqual(got, K.expected_reason(case))

    def test_sound_store_has_no_reason(self):
        d = K.copy_store(Path(tempfile.mkdtemp()) / "s", with_committed=True)
        self.assertIsNone(K.first_reason(d, json.loads((d / "source.json").read_text()), "1.0.0-fixture", d / "committed"))

    def test_drift_order_prefers_earlier_reason(self):
        # shortcode and secret together: shortcode comes first in store.driftOrder
        self.assertEqual(K.expected_reason("c1-shortcode-and-secret"), "shortcode")
        self.assertLess(K.DRIFT_ORDER.index("oversize"), K.DRIFT_ORDER.index("shortcode"))

    def test_semver_applies(self):
        self.assertTrue(K.applies(">=1.0.0-0 <2.0.0", "1.0.0-fixture"))
        self.assertTrue(K.applies(">=1.0.0-0 <2.0.0", "1.4.2"))
        self.assertFalse(K.applies(">=1.0.0-0 <2.0.0", "2.0.0"))
        self.assertFalse(K.applies(">=1.0.0-0 <2.0.0", "0.9.0"))

    def test_matcher_detects_wrong_bytes(self):
        src = json.loads((STORE / "source.json").read_text())
        out = K.generate(STORE, src, "1.0.0-fixture")
        self.assertNotEqual(out["guide-index.json"].replace(b"Alpha", b"Alpho"), (STORE / "golden/guide-index.json").read_bytes())


class Journeys(unittest.TestCase):
    def run_j(self, jid: str, brk: str = ""):
        tmp = Path(tempfile.mkdtemp(prefix="v109-kn-"))
        aibox, bindir = make_bin(tmp, brk)
        old = {k: os.environ.get(k) for k in ("PATH", "MOCK_BREAK")}
        os.environ["PATH"] = bindir + ":" + os.environ["PATH"]
        os.environ["MOCK_BREAK"] = brk
        try:
            work = tmp / "w"
            work.mkdir()
            return run_journey(REGISTRY[jid], aibox, str(work), False, {"aiboxSeams": aibox})
        finally:
            for k, v in old.items():
                if v is None:
                    os.environ.pop(k, None)
                else:
                    os.environ[k] = v

    def failures(self, rec):
        return [f["label"] for f in rec["failures"]]

    def test_j04_passes_against_the_reference_generator(self):
        rec = self.run_j("J-OI-04")
        self.assertEqual(rec["outcome"], "passed", self.failures(rec))
        self.assertGreater(rec["checks"], 80)

    def test_j05_j06_j27_pass_against_the_mock(self):
        for jid in ("J-OI-05", "J-OI-06", "J-OI-27"):
            with self.subTest(jid=jid):
                rec = self.run_j(jid)
                self.assertEqual(rec["outcome"], "passed", self.failures(rec)[:5])

    def test_j05_detects_missing_meta(self):
        rec = self.run_j("J-OI-05", "meta")
        self.assertEqual(rec["outcome"], "failed")
        self.assertTrue(any("_meta" in l for l in self.failures(rec)))

    def test_j27_detects_unsorted_list(self):
        rec = self.run_j("J-OI-27", "unsorted")
        self.assertEqual(rec["outcome"], "failed")

    def test_j06_detects_missing_iserror(self):
        rec = self.run_j("J-OI-06", "iserror")
        self.assertEqual(rec["outcome"], "failed")
        self.assertTrue(any("isError" in l for l in self.failures(rec)))

    def test_j07_fails_cleanly_without_the_inputs(self):
        rec = self.run_j("J-OI-07")
        self.assertEqual(rec["outcome"], "failed")
        self.assertTrue(any("exist" in l for l in self.failures(rec)))

    def test_journeys_fail_cleanly_against_a_binary_without_the_knowledge_context(self):
        tmp = Path(tempfile.mkdtemp())
        p = tmp / "aibox"
        p.write_text("#!/bin/sh\necho 'aibox: invalid_input: usage_error: x' >&2\nexit 2\n")
        p.chmod(0o755)
        rec = run_journey(REGISTRY["J-OI-05"], str(p), str(tmp), False, {"aiboxSeams": str(p)})
        self.assertEqual(rec["outcome"], "failed")
        self.assertIn("blocked", rec["reason"])


class SeamBinary(unittest.TestCase):
    """--aibox-seams: a seam step uses that binary only; without the option it fails with the seam's name."""

    def run_j(self, jid, seams_path):
        tmp = Path(tempfile.mkdtemp(prefix="v109-sb-"))
        aibox, bindir = make_bin(tmp, "")
        old = os.environ["PATH"]
        os.environ["PATH"] = bindir + ":" + old
        try:
            (tmp / "w").mkdir()
            return run_journey(REGISTRY[jid], aibox, str(tmp / "w"), False, {"aiboxSeams": seams_path(aibox)})
        finally:
            os.environ["PATH"] = old

    def test_missing_option_fails_with_the_seam_name(self):
        rec = self.run_j("J-OI-05", lambda a: None)
        self.assertEqual(rec["outcome"], "failed")
        text = json.dumps(rec["failures"])
        self.assertIn("AIBOX_TEST_KNOWLEDGE_STORE", text)
        self.assertIn("--aibox-seams", text)

    def test_evidence_records_the_binary_of_each_step(self):
        rec = self.run_j("J-OI-05", lambda a: a)
        use = rec["notes"]["binaryUse"]
        self.assertIn("AIBOX_TEST_KNOWLEDGE_STORE", use["aibox-seams"])
        self.assertTrue(all(isinstance(v, int) for v in use["aibox-seams"].values()))

    def test_seams_binary_is_not_used_for_a_step_without_a_seam(self):
        rec = self.run_j("J-OI-05", lambda a: "/nonexistent/aibox-seams")
        use = rec["notes"]["binaryUse"]
        self.assertNotIn("aibox", use.get("aibox-seams", {}))      # only AIBOX_TEST_* names are keys there
        self.assertTrue(set(use.get("aibox-seams", {})) <= set(seams.ALL_ENV_NAMES))

    def test_shipped_binary_probe_bites_when_a_seam_has_an_effect(self):
        """The mock honours AIBOX_TEST_KNOWLEDGE_STORE like a seam binary would: J-OI-23's probe must fail for it."""
        from v109 import journeys_surface as S
        from v109.framework import Ctx
        tmp = Path(tempfile.mkdtemp(prefix="v109-probe-"))
        aibox, bindir = make_bin(tmp, "")
        old = os.environ["PATH"]
        os.environ["PATH"] = bindir + ":" + old
        try:
            (tmp / "w").mkdir()
            ctx = Ctx("J-OI-23", aibox, str(tmp / "w"), False, {})
            try:
                S.shipped_binary_ignores_seams(ctx)
            finally:
                ctx.cleanup()
        finally:
            os.environ["PATH"] = old
        failed = [c["label"] for c in ctx.checks if not c["ok"]]
        self.assertTrue(any("AIBOX_TEST_KNOWLEDGE_STORE" in l for l in failed), (failed, [c for c in ctx.checks if not c["ok"]]))
        self.assertIn("shippedSeamProbe", ctx.notes)
        self.assertEqual(sorted(ctx.notes["shippedSeamProbe"]["names"]), sorted(seams.ALL_ENV_NAMES))

    def test_needs_seam_binary_names_only_seam_variables(self):
        self.assertEqual(seams.needs_seam_binary({"AIBOX_TEST_SOCKET_LOG": "x", "AIBOX_HOME": "y", "PATH": "z"}), ["AIBOX_TEST_SOCKET_LOG"])
        self.assertEqual(seams.needs_seam_binary(None), [])

    def test_generator_runs_with_the_build_tag(self):
        self.assertIn("aibox_testseams", seams.GENERATOR_ARGV)


class NoVacuousChecks(unittest.TestCase):
    def test_sources_have_no_constant_checks(self):
        import re
        for f in ("journeys_knowledge.py", "knowledge_ref.py"):
            text = (SUITE / "v109" / f).read_text()
            for bad in (r"\bif False\b", r"\bor True\b", r"check\(True", r"check\(1\b", r"assert True"):
                self.assertIsNone(re.search(bad, text), (f, bad))


if __name__ == "__main__":
    unittest.main()
