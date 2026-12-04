"""Unit tests of golden comparison: the fixtures, the schema validator and the expected
values the journeys construct (J-CT-05, J-CT-06)."""

from __future__ import annotations

import copy
import importlib.util
import json
import unittest

from . import support
from v107 import devcfg, jsonc
from v107.contract import CONTRACT, REPO
from v107.framework import strict_equal
from v107.journeys_inspect import (PROJECT_CANARIES, env_entry, insert_after_container_env, substitute_canaries)
from v107.schema import UnsupportedKeyword, validate

REF_PATH = REPO / "scripts" / "spec" / "credential_delivery_reference.py"


def reference():
    spec = importlib.util.spec_from_file_location("ref", REF_PATH)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


class SchemaTests(unittest.TestCase):
    def test_every_golden_validates_and_every_invalid_entry_fails(self):
        schema = CONTRACT.delivery_schema
        goldens = [CONTRACT.fixture_json("classification", "expected.json"),
                   CONTRACT.fixture_json("canary-project", "expected.json"),
                   CONTRACT.fixture_json("credential-delivery", "malicious-project.expected.json")]
        goldens += [CONTRACT.fixture_json("examples", f"{n}.expected.json") for n in CONTRACT.credential_examples]
        for g in goldens:
            self.assertEqual(validate(g, schema), [])
        for i, bad in enumerate(CONTRACT.fixture_json("credential-delivery", "invalid-entries.json")):
            self.assertNotEqual(validate([bad], schema), [], f"invalid entry {i}")

    def test_dependent_required_is_enforced(self):
        schema = CONTRACT.result_schema
        base = {"schemaVersion": "aibox.operation-result/v1", "operation": "inspect_workspace", "requestId": "r1",
                "actors": {"initiator": "u", "executor": "aibox"}, "outcome": "succeeded", "changedResources": [],
                "warnings": [], "evidence": [], "target": {"scope": "local", "workspaceRoot": "/p"},
                "inputDigest": "sha256:" + "0" * 64,
                "data": {"state": "absent", "resources": [], "configuration": [], "observedAt": "2026-12-04T10:00:00Z"}}
        self.assertEqual(validate(base, schema), [])
        with_delivery = copy.deepcopy(base)
        with_delivery["data"]["credentialDelivery"] = []
        self.assertTrue(any("requires" in e for e in validate(with_delivery, schema)))
        with_delivery["data"]["settingsSources"] = []
        self.assertEqual(validate(with_delivery, schema), [])
        trunc = copy.deepcopy(with_delivery)
        trunc["data"]["credentialDeliveryTruncated"] = False
        self.assertNotEqual(validate(trunc, schema), [])

    def test_an_unknown_keyword_is_an_error_not_a_pass(self):
        with self.assertRaises(UnsupportedKeyword):
            validate({}, {"type": "object", "unevaluatedProperties": False})

    def test_the_settings_and_logging_schema_rejects_the_new_members(self):
        base = {"schemaVersion": "aibox.operation-result/v1", "operation": "inspect_workspace", "requestId": "r1",
                "actors": {"initiator": "u", "executor": "aibox"}, "outcome": "succeeded", "changedResources": [],
                "warnings": [], "evidence": [], "target": {"scope": "local", "workspaceRoot": "/p"},
                "inputDigest": "sha256:" + "0" * 64,
                "data": {"state": "absent", "resources": [], "configuration": [], "observedAt": "2026-12-04T10:00:00Z",
                         "settingsSources": [], "credentialDelivery": []}}
        self.assertEqual(validate(base, CONTRACT.result_schema), [])
        self.assertNotEqual(validate(base, CONTRACT.sl_result_schema), [])


class PointerTests(unittest.TestCase):
    """The goldens' `input` pointers are the scope members the harness computes."""

    def check(self, cfg: dict, golden: list[dict]):
        pointers = [p for p, _ in devcfg.scope_members(cfg)]
        last = -1
        for e in golden:
            ptr = e["input"]
            self.assertIn(ptr, pointers, ptr)
            idx = pointers.index(ptr)
            self.assertGreaterEqual(idx, last, f"document order at {ptr}")
            last = idx

    def test_classification(self):
        self.check(devcfg.load(CONTRACT.fixture("classification", "devcontainer.json")),
                   CONTRACT.fixture_json("classification", "expected.json"))

    def test_malicious_project(self):
        self.check(devcfg.load(CONTRACT.fixture("malicious-project", ".devcontainer", "devcontainer.json")),
                   CONTRACT.fixture_json("credential-delivery", "malicious-project.expected.json"))

    def test_canary_project_after_substitution(self):
        import tempfile, shutil
        from pathlib import Path
        with tempfile.TemporaryDirectory() as d:
            shutil.copytree(CONTRACT.fixture("canary-project"), d + "/p")
            substitute_canaries(d + "/p", PROJECT_CANARIES)
            text = Path(d + "/p/.devcontainer/devcontainer.json").read_text()
            for n, c in enumerate(PROJECT_CANARIES, 1):
                self.assertEqual(c, "AIBOX-CANARY-" + str(n) * 32)
                self.assertIn(c, text)
            self.check(jsonc.loads(text), CONTRACT.fixture_json("canary-project", "expected.json"))

    def test_example_reference_sets(self):
        for name, ex in CONTRACT.credential_examples.items():
            cfg = devcfg.load(CONTRACT.spec / ex["referenceRequests"])
            golden = CONTRACT.fixture_json("examples", f"{name}.expected.json")
            self.check(cfg, golden)
            self.assertEqual(len(devcfg.scope_members(cfg)), len(golden), name)

    def test_pointer_escaping(self):
        cfg = {"features": {"ghcr.io/example/feature:1": {"opt": "v"}}}
        self.assertEqual([p for p, _ in devcfg.scope_members(cfg)],
                         ["/features/ghcr.io~1example~1feature:1", "/features/ghcr.io~1example~1feature:1/opt"])


@unittest.skipUnless(REF_PATH.is_file(), "the reference classifier is not in this checkout")
class ReferenceClassifierTests(unittest.TestCase):
    """The spec's non-normative reference classifier reproduces the goldens, so the
    expected values the journeys construct are derived the same way."""

    @classmethod
    def setUpClass(cls):
        cls.ref = reference()

    def test_goldens(self):
        for rel, golden in ((("classification", "devcontainer.json"), ("classification", "expected.json")),
                            (("malicious-project", ".devcontainer", "devcontainer.json"),
                             ("credential-delivery", "malicious-project.expected.json"))):
            entries, truncated = self.ref.classify(self.ref.load(CONTRACT.fixture(*rel)))
            self.assertFalse(truncated)
            self.assertTrue(strict_equal(entries, CONTRACT.fixture_json(*golden)), rel)

    def test_the_three_limit_cases_match_the_constructed_expectations(self):
        base = devcfg.load(CONTRACT.fixture("classification", "devcontainer.json"))
        want = CONTRACT.fixture_json("classification", "expected.json")
        many = copy.deepcopy(base)
        extra = {f"ZZ_EXTRA_{n:03d}": "v" for n in range(300)}
        many["containerEnv"] = {**many["containerEnv"], **extra}
        entries, truncated = self.ref.classify(many)
        self.assertTrue(truncated)
        self.assertEqual(entries, insert_after_container_env(want, [env_entry(k, k) for k in extra])[:256])
        long_key = "K" * 600
        cfg = copy.deepcopy(base)
        cfg["containerEnv"] = {**cfg["containerEnv"], long_key: "v"}
        entries, truncated = self.ref.classify(cfg)
        entry = env_entry(long_key, long_key)
        entry["target"] = long_key[:509] + "..."
        entry["input"] = ("/containerEnv/" + long_key)[:253] + "..."
        self.assertFalse(truncated)
        self.assertEqual(entries, insert_after_container_env(want, [entry]))
        self.assertEqual(validate(entries, CONTRACT.delivery_schema), [])
        cfg = copy.deepcopy(base)
        cfg["mounts"] = "type=bind,source=/etc,target=/x"
        entries, _ = self.ref.classify(cfg)
        self.assertEqual(entries, [e for e in want if not e["input"].startswith("/mounts")])

    def test_example_goldens(self):
        for name, ex in CONTRACT.credential_examples.items():
            entries, _ = self.ref.classify(devcfg.load(CONTRACT.spec / ex["referenceRequests"]))
            self.assertEqual(entries, CONTRACT.fixture_json("examples", f"{name}.expected.json"))


class StrictEqualTests(unittest.TestCase):
    def test_bool_is_not_an_integer(self):
        self.assertFalse(strict_equal(True, 1))
        self.assertFalse(strict_equal({"a": True}, {"a": 1}))
        self.assertTrue(strict_equal([{"a": 1}], [{"a": 1.0}]))
        self.assertFalse(strict_equal([1, 2], [2, 1]))


if __name__ == "__main__":
    unittest.main()
