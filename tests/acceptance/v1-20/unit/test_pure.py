"""Controls of the pure parts of the suite: the arithmetic of the plan digest, the journal frames, the secret patterns and the
coverage table. Every control also runs on a deliberately wrong input and has to fail (negative control)."""
import copy
import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from mg20 import coverage, model as M, schema as S  # noqa: E402
from mg20.core import Contract, REGISTRY  # noqa: E402
import runner  # noqa: E402,F401  (registers every journey)
from unit.support import REPO  # noqa: E402

CONTRACT = Contract(REPO)


def golden(name):
    return json.loads((CONTRACT.fx / "plans" / (name + ".plan.json")).read_text())


class Digest(unittest.TestCase):
    def test_golden_digest_is_reproduced(self):
        for name in ("c01-minimal", "c02-full", "c23-root-user-and-layers", "c31-real-init-rich"):
            plan = golden(name)
            self.assertEqual(M.plan_digest(plan), plan["confirmation"]["digest"], name)
            self.assertEqual(M.plan_id_of(plan["confirmation"]["digest"]), plan["planId"], name)

    def test_wrong_input_is_detected(self):
        plan = golden("c01-minimal")
        bad = copy.deepcopy(plan)
        bad["source"]["root"] = "/elsewhere"
        self.assertNotEqual(M.plan_digest(bad), plan["confirmation"]["digest"])
        bad = copy.deepcopy(plan)
        bad["confirmation"]["digest"] = "sha256:" + "0" * 64
        self.assertEqual(M.plan_digest(bad), plan["confirmation"]["digest"], "the digest member is excluded from its own hash")
        bad = copy.deepcopy(plan)
        bad["planId"] = "mg-" + "0" * 20
        self.assertEqual(M.plan_digest(bad), plan["confirmation"]["digest"], "the plan id is excluded from the hash")

    def test_canonical_json(self):
        self.assertEqual(M.canon({"b": 1, "a": [True, None, "é"]}), '{"a":[true,null,"é"],"b":1}')
        with self.assertRaises(Exception):
            M.canon({"a": 1.5})


class Journal(unittest.TestCase):
    def frame(self, seq, event="begin"):
        import zlib
        doc = {"seq": seq, "event": event, "at": "2026-12-20T12:00:00Z"}
        doc.update({"begin": {"planDigest": "sha256:" + "0" * 64}, "tmp": {"path": ".devcontainer/x", "scope": "project"}}[event])
        body = json.dumps(doc, separators=(",", ":"), sort_keys=True).encode()
        return b"%d %08x %s\n" % (len(body), zlib.crc32(body), body)

    def test_valid_frames(self):
        recs, problems = M.parse_journal(self.frame(1) + self.frame(2, "tmp"))
        self.assertEqual([r["seq"] for r in recs], [1, 2])
        self.assertFalse(problems)

    def test_damage_is_found(self):
        good = self.frame(1) + self.frame(2, "tmp")
        for label, data in (("bad crc", good.replace(b" ", b" 0", 1)), ("torn tail", good + b"12 1234"), ("seq gap", self.frame(1) + self.frame(3))):
            recs, problems = M.parse_journal(data)
            self.assertTrue(problems, label)


class Secrets(unittest.TestCase):
    def test_patterns(self):
        _name, value = M.secret_regexes(CONTRACT.interfaces)
        self.assertTrue(M.secret_matches("token = ghp_" + "a1B2c3D4e5F6g7H8i9J0k1L2m3N4o5P6q7R8", value))
        self.assertFalse(M.secret_matches("name = Example Author", value))


class Schema(unittest.TestCase):
    def test_envelope_schema_rejects_garbage(self):
        schema = CONTRACT.foreign_schema("operation-core/v1/schemas/operation-result.schema.json")
        self.assertTrue(S.validate({"schemaVersion": "nope"}, schema))
        self.assertTrue(S.validate([], schema))


class Coverage(unittest.TestCase):
    def test_every_requirement_is_covered(self):
        text, problems = coverage.table(CONTRACT)
        self.assertEqual(problems, [])
        self.assertNotIn("NOT COVERED", text)

    def test_a_gap_is_found(self):
        saved = dict(REGISTRY)
        try:
            for jid in [j for j, v in REGISTRY.items() if "MG-047" in v.covers]:
                REGISTRY.pop(jid)
            _, problems = coverage.table(CONTRACT)
            self.assertTrue(any("MG-047" in p for p in problems))
        finally:
            REGISTRY.clear()
            REGISTRY.update(saved)

    def test_pending_and_host_are_never_offline(self):
        self.assertEqual({j for j, v in REGISTRY.items() if v.kind == "host"}, {"J-MG-30", "J-MG-31", "J-MG-32", "J-MG-33", "J-MG-34"})
        self.assertTrue(all(REGISTRY[j].waits for j, v in REGISTRY.items() if v.kind == "pending"))


class HostEvidence(unittest.TestCase):
    def test_the_expected_shape_is_not_evidence_and_a_filled_copy_is(self):
        import tempfile
        from mg20 import j_host
        with tempfile.TemporaryDirectory() as d:
            d = Path(d)
            for jid in j_host.HOST:
                (d / (jid + ".json")).write_text((CONTRACT.fx / "host" / (jid + ".expected.json")).read_text())
            self.assertTrue([p for p in j_host.check_evidence(CONTRACT, d) if "zero" in p], "zero digests are refused")
            n = 0
            for jid in j_host.HOST:
                doc = json.loads((d / (jid + ".json")).read_text())
                def fill(o):
                    nonlocal n
                    for k, v in o.items():
                        if isinstance(v, str) and v == "0" * 64:
                            n += 1
                            o[k] = "%064x" % n
                        elif isinstance(v, dict):
                            fill(v)
                        elif isinstance(v, list):
                            [fill(x) for x in v if isinstance(x, dict)]
                fill(doc)
                if jid == "J-MG-32":
                    doc["steps"][1]["treeSha256After"] = doc["project"]["treeSha256Before"]
                (d / (jid + ".json")).write_text(json.dumps(doc))
            self.assertEqual(j_host.check_evidence(CONTRACT, d), [])
            doc = json.loads((d / "J-MG-31.json").read_text())
            doc["assertions"][0]["holds"] = False
            (d / "J-MG-31.json").write_text(json.dumps(doc))
            self.assertTrue(j_host.check_evidence(CONTRACT, d), "a failed assertion is found")


if __name__ == "__main__":
    unittest.main()
