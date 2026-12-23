"""Tests of the credential-transfer@v2 changes: wrong types, the read-configuration probe, equivalence."""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from . import support
from .test_host import FakeRunner, make_t
from .test_journeys import Base
from v107 import host_journeys as hj, host_run as hr
from v107.canary import CanarySet
from v107.contract import CONTRACT
from v107.evidence import EvidenceWriter


class SpecVersion(unittest.TestCase):
    def test_the_suite_reads_v3(self):
        from v107.contract import SPEC_ID
        self.assertEqual(SPEC_ID, "credential-transfer@v3")
        self.assertEqual(CONTRACT.spec.name, "v3")
        self.assertEqual(CONTRACT.interfaces["catalogVersion"], "credential-transfer@v3")
        self.assertTrue({"CT-105", "CT-106", "CT-107"} <= CONTRACT.requirement_ids)
        self.assertIn("CT-105", CONTRACT.covers("J-CT-06"))
        self.assertIn("CT-107", CONTRACT.covers("J-CT-16"))


class WrongTypesJourney(Base):
    def test_all_cases_run_and_pass_with_a_conforming_fake(self):
        r = self.run_j("J-CT-06")
        self.assertEqual(r["outcome"], "passed", r["failures"][:2])
        cases = len(json.loads((CONTRACT.spec / "fixtures/classification/wrong-types.json").read_text()))
        self.assertGreaterEqual(cases, 54)
        self.assertGreaterEqual(r["checksPassed"], cases * 3)

    def test_a_wrong_answer_for_one_case_fails(self):
        bad = self.tmp / "wrong-case"
        text = Path(self.fake).read_text().replace("def classify(doc):\n", 'def classify(doc):\n    if doc.get("privileged") == "yes": return [], False\n', 1)
        bad.write_text(text)
        bad.chmod(0o755)
        r = self.run_j("J-CT-06", binary=str(bad))
        self.assertEqual(r["outcome"], "failed")
        self.assertTrue(any("privileged-string-yes" in f["case"] for f in r["failures"]))

    def test_each_case_has_its_own_workspace_folder(self):
        cases = __import__("v107.journeys_inspect", fromlist=["x"]).wrong_type_cases()
        names = {__import__("v107.journeys_inspect", fromlist=["x"]).case_dir_name(i) for i in range(len(cases))}
        self.assertEqual(len(names), len(cases))


class DerivedCases(unittest.TestCase):
    def test_derived_cases_are_unrecognized_in_all_three_places(self):
        from v107 import journeys_inspect as ji
        cases = ji.derived_cases()
        names = [c["name"] for c in cases]
        self.assertEqual(len(names), len(set(names)))
        for place in ("mounts", "workspaceMount", "runArgs-mount", "runArgs-mount-equals"):
            self.assertTrue([n for n in names if n.startswith(f"derived-{place}-repeated")], place)
        self.assertTrue([n for n in names if "object-readOnly-dollar-brace" in n])
        self.assertTrue([n for n in names if "object-readOnly-comma" in n])
        for c in cases:
            self.assertEqual(len(c["expected"]), 1)
            self.assertEqual((c["expected"][0]["kind"], c["expected"][0]["class"]), ("unrecognized", "sensitive"))
        # a repeated volume-opt is the one allowed repeat, so it is not among the cases
        self.assertFalse([c for c in cases if "volume-opt" in json.dumps(c["definition"])])



class DerivedCasesJourney(Base):
    def test_a_product_that_calls_a_repeat_ordinary_fails_j06(self):
        bad = self.tmp / "ordinary-repeat"
        bad.write_text(Path(self.fake).read_text().replace(
            "def classify(doc):\n", 'def classify(doc):\n    if "consistency=a,consistency=b" in json.dumps(doc): return [], False\n', 1))
        bad.chmod(0o755)
        r = self.run_j("J-CT-06", binary=str(bad))
        self.assertEqual(r["outcome"], "failed")
        self.assertTrue(any("repeated-consistency" in f["case"] for f in r["failures"]))


class ProbeTests(unittest.TestCase):
    def test_probe_projects_are_exactly_the_contract_list(self):
        labels = [l for l, _ in hj.probe_projects()]
        self.assertEqual(labels[:4], [ex["root"] for ex in CONTRACT.credential_examples.values()])
        self.assertEqual(labels[4:], ["fixtures/type-probe", "fixtures/type-probe-mounts", "fixtures/buildkit-project", "fixtures/canary-project"])
        self.assertFalse([l for l in labels if "malicious" in l or "classification" in l])

    def test_record_holds_types_and_counts_never_values(self):
        merged = {"mounts": ["type=bind,source=/very/secret/path,target=${containerWorkspaceFolder}/x",
                             {"type": "bind", "source": "/another/secret", "target": "/t"}, 5],
                  "privileged": "yes", "capAdd": ["SYS_ADMIN"], "containerEnv": {"A": "value-1", "B": "value-2"},
                  "runArgs": ["--env-file=${containerWorkspaceFolder}/e", "--rm"]}
        rec = hj.probe_record("fixtures/x", 0, merged)
        text = json.dumps(rec)
        for value in ("/very/secret/path", "/another/secret", "value-1", "SYS_ADMIN", "yes"):
            self.assertNotIn(value, text)
        self.assertEqual(rec["members"]["mounts"], {"type": "array", "count": 3})
        self.assertEqual(rec["members"]["privileged"], {"type": "string", "count": None})
        self.assertEqual(rec["members"]["containerEnv"], {"type": "object", "count": 2})
        self.assertNotIn("securityOpt", rec["members"])
        self.assertEqual([m["type"] for m in rec["mountElements"]], ["string", "object", "number"])
        self.assertEqual(rec["mountElements"][1]["members"], {"type": "string", "source": "string", "target": "string"})
        self.assertEqual(rec["containsContainerWorkspaceFolder"], {"mounts": [True], "runArgs": [True, False]})
        self.assertEqual(sorted(rec), ["containsContainerWorkspaceFolder", "exitCode", "members", "mountElements", "project"])

    def test_the_probe_runs_the_cli_without_the_token_and_writes_no_stdout(self):
        with tempfile.TemporaryDirectory() as tmp:
            repo = support.build_repo(Path(tmp) / "repo")
            payload = json.dumps({"mergedConfiguration": {"mounts": ["a"], "privileged": True}}).encode()
            runner = FakeRunner(lambda argv, env: (0, payload) if "read-configuration" in argv else None)
            cs = CanarySet()
            run = hr.HostRun(runner, cs, EvidenceWriter(cs), "/bin/true", ["/dc"], repo=repo)
            runner.shim, runner.log = run.shim, run.recorder_log
            try:
                t = make_t(run)
                rec = hj.read_configuration_probe(t, run)
                self.assertEqual(t.failures, [])
                probes = [c for c in runner.calls if "read-configuration" in c["argv"]]
                self.assertTrue(all("--include-merged-configuration" in c["argv"] for c in probes))
                self.assertTrue(all("EXAMPLE_FIXTURE_TOKEN" not in c["env"] for c in probes))
                self.assertEqual(len(rec["projects"]), 8)
                found = [p for p in rec["projects"] if p["exitCode"] == 0]
                self.assertGreaterEqual(len(found), 4)
                self.assertEqual(found[0]["members"]["privileged"], {"type": "boolean", "count": None})
                self.assertEqual(list(run.artifacts.files), [])          # stdout was not captured anywhere
                EvidenceWriter(cs).write_json(Path(tmp) / "r.json", rec)
            finally:
                run.cleanup()

    def test_the_probe_precedes_the_buildkit_probe(self):
        text = Path(hj.__file__).read_text()
        self.assertLess(text.index("read_configuration_probe(t, run)"), text.index('run.docker(["buildx", "version"]'))

    def test_the_cli_writes_the_probe_file(self):
        from v107 import host_cli
        self.assertIn("read-configuration-probe.json", Path(host_cli.__file__).read_text())


if __name__ == "__main__":
    unittest.main()
