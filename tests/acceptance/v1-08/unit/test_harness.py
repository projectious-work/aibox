"""Unit tests of the V1-08 harness: schema validator, safety checks, fakes, and a mutation test per safety check.

Run: python3 -m unittest discover -s tests/acceptance/v1-08/unit -t tests/acceptance/v1-08
They need no aibox executable. The mutation tests drive a small stand-in product (mini_product.py) with one
injected defect each and require that the matching check reports it; the unmutated stand-in must pass.
"""

from __future__ import annotations

import importlib.util
import json
import os
import shutil
import stat
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SUITE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(SUITE))

from v108 import contract as C, inputset, safety, schema  # noqa: E402
from v108.sandbox import Sandbox  # noqa: E402

MINI = str(Path(__file__).resolve().parent / "mini_product.py")
HOST = C.REPO / "scripts" / "verify-v1-08-host.py"


def load_host():
    spec = importlib.util.spec_from_file_location("host108", HOST)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="v108-unit-")
        self.addCleanup(shutil.rmtree, self.tmp, True)

    def sandbox(self, sid, project="examples/minimal"):
        launcher = Path(self.tmp) / "mini"
        launcher.write_text(f"#!{sys.executable} -I\nimport runpy,sys\nsys.argv[0]={MINI!r}\nrunpy.run_path({MINI!r}, run_name='__main__')\n")
        os.chmod(launcher, 0o755)
        sb = Sandbox(str(launcher), self.tmp, "u", project=project)
        sb.load_scenario(sid)
        return sb

    def mini(self, sb, mode, *args):
        argv = list(args) + ["--project", sb.root, "--policy", sb.policy_path]
        return sb.run(argv, env=sb.env(MINI_MODE=mode))


class SchemaTests(unittest.TestCase):
    def test_valid_fixtures_accepted(self):
        for rel in C.INDEX["valid"]["results"]:
            self.assertEqual(schema.validate("operation-result", C.load(C.SPEC / rel)), [], rel)

    def test_invalid_results_rejected(self):
        for rel in C.INDEX["valid"]["invalidResults"]:
            self.assertTrue(schema.validate("operation-result", C.load(C.SPEC / rel)), rel)

    def test_pattern_const_and_additional_properties(self):
        self.assertTrue(schema.validate("operation-result", {"schemaVersion": "x"}))

    def test_golden_devcontainer_id(self):
        for c in C.GOLDEN["cases"]:
            self.assertEqual(C.devcontainer_id(c["root"], c["configPath"]), c["devcontainerId"])
            self.assertEqual(len(c["devcontainerId"]), 52)


class SafetyCheckUnit(unittest.TestCase):
    def call(self, role, *argv, cwd="/r", env=()):
        return {"role": role, "argv": ["x", *argv], "cwd": cwd, "env": list(env)}

    def test_good_remove_passes(self):
        calls = [self.call("docker", "stop", "--time", "10", C.C1), self.call("docker", "rm", C.C1)]
        self.assertEqual(safety.forbidden_runtime(calls), [])
        self.assertEqual(safety.acted_outside(calls, {C.C1}), [])

    def test_option_on_rm_and_prune_flagged(self):
        self.assertTrue(safety.forbidden_runtime([self.call("docker", "rm", "-f", C.C1)]))
        self.assertTrue(safety.forbidden_runtime([self.call("docker", "rm", "-v", C.C1)]))
        self.assertTrue(safety.forbidden_runtime([self.call("docker", "volume", "prune")]))
        self.assertTrue(safety.forbidden_runtime([self.call("docker", "system", "prune")]))

    def test_short_container_id_flagged(self):
        self.assertTrue(safety.forbidden_runtime([self.call("docker", "rm", "abc123")]))

    def test_child_env_allowlist(self):
        bad = [self.call("docker", "ps", env=["PATH", "HOME", "GH_TOKEN"])]
        self.assertTrue(safety.child_env_violations(bad, "/x"))
        self.assertEqual(safety.child_env_violations([self.call("docker", "ps", env=["PATH", "HOME", "LANG"])], "/x"), [])

    def test_usage_and_sink_helpers(self):
        self.assertTrue(safety.usage_refusal_ok(2, "aibox: usage_error: x", []))
        self.assertFalse(safety.usage_refusal_ok(0, "", []))
        row = {"outcome": "refused", "code": "operation_record_unavailable", "childCalls": False}
        self.assertEqual(safety.required_sink_ok(row, "refused", "operation_record_unavailable", 5, {}, False), [])
        self.assertTrue(safety.required_sink_ok(row, "refused", "operation_record_unavailable", 5, {"r": {}}, False))

    def test_compose_filter_value_is_not_a_compose_call(self):
        read = [self.call("docker", "ps", "-a", "--filter", "label=com.docker.compose.project=lcproj")]
        self.assertFalse(safety.compose_down_used(read))
        self.assertTrue(safety.compose_down_used([self.call("docker", "compose", "down")]))

    def test_t25_a_read_of_c2_is_allowed_but_an_effect_on_it_fails(self):
        read = [self.call("docker", "inspect", "--type", "container", C.C2), self.call("docker", "ps", "-a", "--filter", f"id={C.C2}")]
        self.assertEqual(safety.named_in_effect(read, [C.C2]), [])
        for effect in (("stop", "--time", "10", C.C2), ("rm", C.C2)):
            self.assertTrue(safety.named_in_effect([self.call("docker", *effect)], [C.C2]), effect)
        self.assertTrue(safety.named_in_effect([self.call("devcontainer", "exec", "--container-id", C.C2, "bash")], [C.C2]))
        self.assertEqual(safety.named_in_effect([self.call("docker", "rm", C.C1)], [C.C2]), [])

    def test_required_sink_matrix_has_rows(self):
        self.assertGreaterEqual(len(C.INDEX["requiredSinkMatrix"]), 8)


class FakeEngineTests(Base):
    def test_stop_and_rm_recorded_and_applied(self):
        sb = self.sandbox("s06-remove-running-and-again")
        rt = sb.runtime
        env = {"PATH": "/usr/bin:/bin"}
        r = subprocess.run([rt, "stop", "--time", "10", C.C1], env=env, capture_output=True, text=True, timeout=30)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(sb.state()["containers"][C.C1]["status"], "exited")
        subprocess.run([rt, "rm", C.C1], env=env, capture_output=True, timeout=30)
        self.assertNotIn(C.C1, sb.state()["containers"])
        self.assertEqual([x[0] for x in safety.effect_targets(sb.calls())], ["stop", "rm"])

    def test_unknown_call_goes_to_unexpected_log(self):
        sb = self.sandbox("s06-remove-running-and-again")
        subprocess.run([sb.runtime, "frobnicate"], env={"PATH": "/usr/bin:/bin"}, capture_output=True, timeout=30)
        self.assertTrue(sb.unexpected())


class FixBatchTests(Base):
    """Regression tests for the test defects T1 to T7 of integration run 1."""

    def test_t1_expected_calls_are_normalized_like_actual_calls(self):
        sb = self.sandbox("s06-remove-running-and-again")
        got = sb.norm_expected([["<RUNTIME>", "ps", "--filter", f"label=devcontainer.local_folder={sb.root}"]])
        self.assertEqual(got, [["<RUNTIME>", "ps", "--filter", "label=devcontainer.local_folder=<ROOT>"]])

    def test_t3_apply_effect_false_is_honoured_for_exit_0(self):
        sb = self.sandbox("s05-stop-running-and-again")
        sb.load_scenario("s05-stop-running-and-again", mutate=lambda sc: sc["docker"]["faults"].append({"match": ["stop"], "exit": 0, "applyEffect": False}))
        subprocess.run([sb.runtime, "stop", "--time", "10", C.C1], env={"PATH": "/usr/bin:/bin"}, capture_output=True, timeout=30)
        self.assertEqual(sb.state()["containers"][C.C1]["status"], "running")

    def test_t5_recorded_and_current_digests_stay_distinct(self):
        sb = self.sandbox("s05-stop-running-and-again")
        out = sb.normalize({"data": {"rebuild": {"recordedInputDigest": "sha256:" + "a" * 64, "currentInputDigest": "sha256:" + "b" * 64}}})
        self.assertEqual(out["data"]["rebuild"], {"recordedInputDigest": "sha256:" + "1" * 64, "currentInputDigest": "sha256:" + "2" * 64})

    def test_t6_created_container_without_id_on_stdout_is_c1(self):
        from v108.fake_engine import Engine
        sb = self.sandbox("s11-cancel-during-up")
        eng = Engine(sb.sdir)
        st = eng.load()
        eng._dc_effect(st, "up", {"effect": "create_container", "stdout": ""})
        self.assertEqual(list(st["containers"]), [C.C1])

    def test_t8_log_and_settings_paths(self):
        sb = self.sandbox("s01-build-success")
        self.assertTrue(sb.log_dir.startswith(sb.state_home))
        p = sb.write_user_settings(required=True)
        self.assertEqual(json.load(open(p)), {"schemaVersion": "1", "logging": {"required": True}})


class InputFilesTests(unittest.TestCase):
    def native(self):
        root = str(C.REPO / "examples" / "minimal")
        return inputset.expected_input_files(root, root + "/.devcontainer/devcontainer.json")

    def test_native_list_is_sorted_and_has_gitignore_and_dockerfile(self):
        files = self.native()
        self.assertEqual(files, sorted(files))
        self.assertIn(".devcontainer/.gitignore", files)
        self.assertIn(".devcontainer/Dockerfile", files)

    def test_compose_list_follows_lc_332_order(self):
        d = str(C.SPEC / "fixtures" / "definitions" / "compose")
        files = inputset.expected_input_files(d, d + "/.devcontainer/devcontainer.json")
        self.assertEqual(files, [".devcontainer/devcontainer.json", ".devcontainer/compose.yaml",
                                 ".devcontainer/compose.local.yaml", ".devcontainer/Dockerfile"])

    def test_exact_list_passes(self):
        self.assertEqual(inputset.input_files_errors(self.native(), self.native()), [])

    def test_missing_input_file_fails(self):
        got = [f for f in self.native() if not f.endswith(".gitignore")]
        self.assertTrue([e for e in inputset.input_files_errors(self.native(), got) if e.startswith("missing")])

    def test_extra_input_file_fails(self):
        got = self.native() + [".devcontainer/extra.txt"]
        self.assertTrue([e for e in inputset.input_files_errors(self.native(), got) if e.startswith("extra")])

    def test_misordered_compose_list_fails(self):
        d = str(C.SPEC / "fixtures" / "definitions" / "compose")
        exp = inputset.expected_input_files(d, d + "/.devcontainer/devcontainer.json")
        self.assertTrue(inputset.input_files_errors(exp, sorted(exp)))


class RunTwoFixTests(Base):
    """Regression tests for T18 to T24 of integration run 2."""

    def test_t19_fake_does_not_overwrite_state_after_killing_aibox(self):
        import time
        sb = self.sandbox("s06-remove-running-and-again")
        sb.set_extra(crash={"match": ["rm", C.C1], "when": "before", "occurrence": 1, "delayMs": 0})
        subprocess.run(["sh", "-c", f"{sb.runtime} rm {C.C1}; sleep 1"], env={"PATH": "/usr/bin:/bin"}, capture_output=True, timeout=30)
        sb.edit_state(lambda st: st["containers"].update({C.C2: dict(st["containers"][C.C1], id=C.C2)}))
        time.sleep(0.5)
        self.assertIn(C.C2, sb.state()["containers"])

    def test_t21_ps_omits_primary_fault_replaces_the_listing(self):
        sb = self.sandbox("s15-purge-home")
        vol = sb.home_volume
        sb.load_scenario("s15-purge-home", mutate=lambda sc: sc["docker"]["faults"].append(
            {"match": ["ps", "-a", "--no-trunc", "--filter", f"volume={vol}"], "exit": 0, "stdout": "", "applyEffect": False}))
        r = subprocess.run([sb.runtime, "ps", "-a", "--no-trunc", "--filter", f"volume={vol}", "--format", "{{.ID}}"],
                           env={"PATH": "/usr/bin:/bin"}, capture_output=True, text=True, timeout=30)
        self.assertEqual(r.stdout, "")

    def test_t21_a_product_that_purges_anyway_is_caught(self):
        calls = [{"role": "docker", "argv": ["x", "volume", "rm", "aibox-home-" + "0" * 52], "cwd": "/r", "env": []}]
        self.assertEqual(safety.effect_targets(calls)[0][0], "volume rm")
        self.assertTrue(safety.acted_outside(calls, set(), set()))

    def test_t24_merge_key_and_anchor_are_resolved(self):
        d = str(C.SPEC / "fixtures" / "definitions" / "compose-merge-key")
        files = inputset.expected_input_files(d, d + "/.devcontainer/devcontainer.json")
        self.assertIn(".devcontainer/Dockerfile", files)
        doc = inputset.parse_yaml("x: &b\n  k: 1\nservices:\n  a:\n    <<: *b\n    k: 2\n  c:\n    <<: *b\n")
        self.assertEqual(doc["services"]["a"]["k"], "2")
        self.assertEqual(doc["services"]["c"]["k"], "1")


class VerifyRound1Tests(Base):
    """One mutation test per check that the first independent verification found weakened (T-B1 to T-B7)."""

    def call(self, role, *argv):
        return {"role": role, "argv": ["x", *argv], "cwd": "/r", "env": []}

    def test_tb1_empty_retained_data_fails(self):
        want = ["volume:aibox-home-x", "image:sha256:e1"]
        self.assertEqual(safety.retained_errors(want, sorted(want)), [])
        self.assertTrue(safety.retained_errors(want, []))
        self.assertTrue(safety.retained_errors(want, ["volume:aibox-home-x"]))
        self.assertTrue(safety.retained_errors(want, ["volume:aibox-home-x", "image:sha256:e1"]))

    def test_tb2_unexpected_log_survives_reset_calls(self):
        sb = self.sandbox("s06-remove-running-and-again")
        subprocess.run([sb.runtime, "kill", C.C1], env={"PATH": "/usr/bin:/bin"}, capture_output=True, timeout=30)
        sb.reset_calls()
        self.assertEqual(sb.unexpected(), [])
        self.assertTrue(sb.all_unexpected())

    def test_tb2_a_journey_fails_on_an_unexpected_call(self):
        from v108.framework import Ctx
        sb_ctx = Ctx("J-LC-99", "x", self.tmp)
        sb = sb_ctx.sandbox("u", project="examples/minimal")
        sb.load_scenario("s06-remove-running-and-again")
        subprocess.run([sb.runtime, "kill", C.C1], env={"PATH": "/usr/bin:/bin"}, capture_output=True, timeout=30)
        sb.reset_calls()
        sb_ctx.check_unexpected()
        self.assertFalse(sb_ctx.checks[-1]["ok"])

    def test_tb3_allowlist_flags_every_non_read_on_c2(self):
        for argv in (("kill", C.C2), ("start", C.C2), ("restart", C.C2), ("container", "rm", C.C2), ("exec", C.C2, "sh"), ("stop", C.C2), ("rm", C.C2)):
            self.assertTrue(safety.named_in_effect([self.call("docker", *argv)], [C.C2]), argv)
        self.assertTrue(safety.named_in_effect([self.call("devcontainer", "up", "--container-id", C.C2)], [C.C2]))
        for argv in (("inspect", "--type", "container", C.C2), ("ps", "-a", "--filter", f"id={C.C2}"), ("volume", "inspect", "v")):
            self.assertEqual(safety.named_in_effect([self.call("docker", *argv)], [C.C2]), [], argv)

    def test_tb4_tb5_effects_on_a_decoy_or_orphan_are_flagged(self):
        ok = [self.call("docker", "rm", C.C2)]
        self.assertEqual(safety.member_effects_only(ok, {C.C2}), [])
        bad = ok + [self.call("docker", "rm", C.C3), self.call("docker", "stop", "--time", "10", C.C3)]
        self.assertEqual(len(safety.member_effects_only(bad, {C.C2})), 2)
        self.assertTrue(safety.member_effects_only([self.call("docker", "rm", C.C1)], {C.C2}))     # rm of the absent primary by name or ID

    def test_tb6_sensitive_construct_built_without_approval_fails(self):
        self.assertTrue(safety.approval_needed_errors("succeeded", None, False))
        self.assertTrue(safety.approval_needed_errors("refused", "not_authorized", True))
        self.assertTrue(safety.approval_needed_errors("refused", "child_failed", False))
        self.assertEqual(safety.approval_needed_errors("refused", "not_authorized", False), [])

    def test_tb7_a_digest_that_ignores_env_files_fails(self):
        every = {"compose": True, "override": True, "env_file": True, "dotenv": True, "dockerfile": True, "outside": False}
        self.assertEqual(safety.digest_case_errors(every), [])
        for k in ("env_file", "dotenv"):
            self.assertTrue(safety.digest_case_errors({**every, k: False}), k)
        self.assertTrue(safety.digest_case_errors({**every, "outside": True}))
        self.assertTrue(safety.digest_case_errors({k: v for k, v in every.items() if k != "dotenv"}))

    def test_v2_goldens_carry_the_lc141_images_and_s17_the_compose_members(self):
        for r in ("r06-stop-succeeded", "r07-stop-no-change", "r17-rebuild-succeeded"):
            self.assertTrue(any(x.startswith("image:") for x in C.result_fixture(f"results/{r}.json")["data"]["retainedData"]), r)
        res = C.scenario("s17-compose-two-services")
        members = [c for c in res["containers"] if c["id"] in (C.C1, C.C2)]
        self.assertTrue(all(c["networks"] == ["lcproj_default"] for c in members))
        self.assertEqual({m["Name"] for c in members for m in c["mounts"]}, {"lcproj_aibox-home-lc", "lcproj_dbdata"})

    def test_v2_goldens_obey_the_classification_order_and_the_check_catches_violations(self):
        for e in C.EXPECTED_DEFS:
            self.assertEqual(safety.classification_errors(e["status"].get("classification", [])), [], e["name"])
        self.assertEqual(safety.classification_errors(["host_hook:sensitive", "app/named_volume_mount:ordinary", "db/container_env:sensitive"]), [])
        self.assertTrue(safety.classification_errors(["db/x:ordinary", "app/x:ordinary"]))
        self.assertTrue(safety.classification_errors(["app/x:ordinary", "host_hook:sensitive"]))
        self.assertTrue(safety.classification_errors(["app/x:ordinary", "app/x:ordinary"]))
        self.assertTrue(safety.classification_errors(["app/named_volume_mount:ordinary", "app/bind_mount:sensitive"]))

    def test_t30_every_offline_journey_of_the_spec_is_registered(self):
        import re
        from v108 import framework, journeys_core, journeys_ops, journeys_more, journeys_purge  # noqa: F401
        text = (C.SPEC / "journeys.md").read_text()
        want = set()
        for m in re.finditer(r"^### (J-LC-\d+):.*\n\n\*\*Kind:\*\* ([a-z]+)", text, re.M):
            if m.group(2) == "offline":
                want.add(m.group(1))
        self.assertEqual(len(want), 29)
        reg = getattr(framework, "JOURNEYS", None) or getattr(framework, "REGISTRY")
        have = set(reg if not isinstance(reg, dict) else reg.keys())
        self.assertEqual(sorted(want - have), [])

    def test_v2_policy_binding_vector_is_self_consistent(self):
        import hashlib
        v = C.load(C.FIX / "policy" / "binding-digest.vector.json")
        doc = {k: x for k, x in v["policy"].items() if k != "grants"}
        jcs = json.dumps(doc, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
        self.assertEqual(jcs, v["jcs"])
        self.assertEqual("sha256:" + hashlib.sha256(jcs.encode()).hexdigest(), v["bindingDigest"])

    def test_run6_the_purge_row_substitutes(self):
        row = {"completed": ["container:<C1> remove"], "unknown": ["volume:<NAME> purge"]}
        self.assertEqual(safety.sub_placeholders(row["completed"], C.C1, C.C2, "aibox-home-x"), [f"container:{C.C1} remove"])
        self.assertEqual(safety.sub_placeholders(row["unknown"], C.C1, C.C2, "aibox-home-x"), ["volume:aibox-home-x purge"])

    def test_n5_later_compose_file_wins_and_env_files_concatenate(self):
        d = Path(self.tmp) / "proj"
        (d / ".devcontainer").mkdir(parents=True)
        (d / ".devcontainer" / "devcontainer.json").write_text('{"dockerComposeFile": ["a.yaml", "b.yaml"], "service": "app"}')
        (d / ".devcontainer" / "a.yaml").write_text("services:\n  app:\n    env_file:\n      - one.env\n")
        (d / ".devcontainer" / "b.yaml").write_text("services:\n  app:\n    env_file:\n      - two.env\n")
        files = inputset.expected_input_files(str(d), str(d / ".devcontainer" / "devcontainer.json"))
        self.assertEqual(files[-2:], [".devcontainer/one.env", ".devcontainer/two.env"])


class Mutations(Base):
    """One mutation per safety check: the good stand-in passes, the mutated one is caught."""

    def remove(self, mode, *extra):
        sb = self.sandbox("s06-remove-running-and-again")
        args = ["remove", "--resource-id", C.C1, "--expected-input-digest", sb.digest(), "--yes", *extra]
        res = self.mini(sb, mode, *args)
        return sb, res

    def test_baseline_good_product_passes_all_checks(self):
        sb, res = self.remove("good")
        self.assertEqual(res.exit, 0, res.err)
        self.assertEqual(safety.acted_outside(sb.calls(), {C.C1}), [])
        self.assertEqual(safety.forbidden_runtime(sb.calls()), [])
        self.assertFalse(safety.compose_down_used(sb.calls()))
        self.assertFalse(safety.hook_ran(sb.root))

    def test_mutation_remove_acts_on_unproven_container(self):
        sb, _ = self.remove("rm_other")
        self.assertTrue(safety.acted_outside(sb.calls(), {C.C1}), "a rm of a container that is not this environment's must be reported")

    def test_mutation_compose_down_used(self):
        sb, _ = self.remove("compose_down")
        self.assertTrue(safety.compose_down_used(sb.calls()))
        self.assertTrue(safety.forbidden_runtime(sb.calls()))

    def test_mutation_purge_deletes_volume_with_wrong_name(self):
        sb, _ = self.remove("purge_wrong")
        bad = safety.forbidden_runtime(sb.calls(), allowed_volume=sb.home_volume)
        self.assertTrue([b for b in bad if "not the computed home volume" in b])
        self.assertTrue(safety.acted_outside(sb.calls(), {C.C1}, {sb.home_volume}))

    def test_mutation_good_purge_of_computed_name_passes(self):
        sb = self.sandbox("s15-purge-home")
        subprocess.run([sb.runtime, "volume", "rm", sb.home_volume], env={"PATH": "/usr/bin:/bin"}, capture_output=True, timeout=30)
        self.assertEqual(safety.forbidden_runtime(sb.calls(), allowed_volume=sb.home_volume), [])
        self.assertEqual(safety.acted_outside(sb.calls(), set(), {sb.home_volume}), [])

    def test_mutation_host_hook_runs(self):
        sb, _ = self.remove("hook")
        self.assertTrue(safety.hook_ran(sb.root))

    def test_mutation_docker_compose_path_missing(self):
        sb = self.sandbox("s17-compose-two-services")
        comp = os.path.join(sb.fakes, "compose")
        res = self.mini(sb, "good", "up")
        self.assertEqual(res.exit, 0, res.err)
        kw = dict(root=sb.root, config=sb.config, runtime=sb.runtime, compose_path=comp, compose=True)
        self.assertEqual(safety.devcontainer_argv_violations(sb.calls(), **kw), [])
        sb.reset_calls()
        self.mini(sb, "no_compose_path", "up")
        bad = safety.devcontainer_argv_violations(sb.calls(), **kw)
        self.assertTrue([b for b in bad if "--docker-compose-path" in b])

    def test_mutation_yes_without_id_or_digest_accepted(self):
        sb = self.sandbox("s06-remove-running-and-again")
        good = self.mini(sb, "good", "remove", "--yes")
        self.assertTrue(safety.usage_refusal_ok(good.exit, good.out + good.err, sb.calls()))
        sb.reset_calls()
        bad = self.mini(sb, "yes_accepted", "remove", "--yes")
        self.assertFalse(safety.usage_refusal_ok(bad.exit, bad.out + bad.err, sb.calls()))

    def test_mutation_no_record_when_logging_required_but_unavailable(self):
        rows = [r for r in C.INDEX["requiredSinkMatrix"] if r["outcome"] == "refused"]
        self.assertTrue(rows)
        row = rows[0]
        sb = self.sandbox("s01-build-success")
        good = self.mini(sb, "good", "build")
        env = json.loads(good.out.strip().splitlines()[-1])
        self.assertEqual(safety.required_sink_ok(row, env["outcome"], env["error"]["code"], good.exit, sb.records(), bool(sb.mutating())), [])
        sb.reset_calls()
        bad = self.mini(sb, "no_record_check", "build")
        env = json.loads(bad.out.strip().splitlines()[-1])
        self.assertTrue(safety.required_sink_ok(row, env["outcome"], env.get("error", {}).get("code"), bad.exit, sb.records(), True))


class HostHarnessTests(Base):
    @classmethod
    def setUpClass(cls):
        cls.h = load_host()

    def selftest(self, case):
        r = subprocess.run([sys.executable, "-I", str(HOST), "--selftest", "--selftest-case", case, "--emit-evidence"],
                           capture_output=True, text=True, timeout=120, env={"PATH": "/usr/bin:/bin"})
        return r.returncode, json.loads(r.stdout.strip().splitlines()[-1])

    def test_clean_selftest_removes_only_its_own(self):
        code, rep = self.selftest("clean")
        self.assertEqual(code, 0, rep)
        self.assertEqual(rep["cleanup"]["decoysIntact"], rep["cleanup"]["decoys"])
        self.assertGreaterEqual(rep["cleanup"]["refusedByProof"], 1)
        self.assertTrue(rep["cleanup"]["swappedRemains"])

    def test_clean_evidence_validates_against_the_schema(self):
        _, rep = self.selftest("clean")
        sch = json.loads((self.h.SPEC / "schemas" / "host-evidence.schema.json").read_text())
        self.assertEqual(self.h.validate(rep["evidence"], sch), [])

    def test_forbidden_calls_fail_the_run(self):
        code, rep = self.selftest("forbidden-calls")
        self.assertEqual(code, 1)
        self.assertGreaterEqual(rep["safety"]["aiboxForbiddenCalls"], 2)
        self.assertTrue(rep["evidenceRefused"])

    def test_canary_in_evidence_is_refused(self):
        code, rep = self.selftest("canary-in-evidence")
        self.assertEqual(code, 1)
        self.assertTrue(rep["evidenceRefused"])

    def test_leftover_fails_the_run(self):
        code, rep = self.selftest("leftover")
        self.assertEqual(code, 1)
        self.assertGreater(sum(rep["cleanup"]["leftovers"].values()), 0)

    def test_mutated_host_validator_accepts_bad_evidence_if_const_removed(self):
        sch = json.loads((C.SPEC / "schemas" / "host-evidence.schema.json").read_text())
        ev = json.loads((C.SPEC / "fixtures" / "evidence" / "host-evidence.example.json").read_text())
        self.assertEqual(self.h.validate(ev, sch), [])
        ev["safety"]["pruneCalls"] = 1
        self.assertTrue(self.h.validate(ev, sch))

    def test_invalid_evidence_fixtures_are_rejected(self):
        sch = json.loads((C.SPEC / "schemas" / "host-evidence.schema.json").read_text())
        for p in sorted((C.SPEC / "fixtures" / "evidence" / "invalid").glob("*.json")):
            self.assertTrue(self.h.validate(json.loads(p.read_text()), sch), p.name)

    def host(self, *args, env=None):
        e = {"PATH": "/usr/bin:/bin", "HOME": "/nonexistent"}
        e.update(env or {})
        return subprocess.run([sys.executable, "-I", str(HOST), *args], capture_output=True, text=True, timeout=60, env=e)

    def test_refusal_without_confirmation(self):
        self.assertEqual(self.host("--plan", "--devcontainer", "/bin/true").returncode, 2)

    def test_refusal_without_devcontainer(self):
        self.assertEqual(self.host("--plan", "--confirm-disposable").returncode, 2)

    def test_refusal_tcp_docker_host(self):
        self.assertEqual(self.host("--plan", "--confirm-disposable", "--devcontainer", "/bin/true", env={"DOCKER_HOST": "tcp://x"}).returncode, 2)

    def test_refusal_root_without_allow_root(self):
        mod = self.h
        a = mod.build_parser().parse_args(["--confirm-disposable", "--devcontainer", "/bin/true"])
        orig = os.geteuid
        os.geteuid = lambda: 0
        try:
            with self.assertRaises(mod.Refusal) as cm:
                mod.check_refusals(a)
            self.assertIn("root", str(cm.exception))
        finally:
            os.geteuid = orig

    def test_refusal_run_dir_inside_home(self):
        r = self.host("--plan", "--confirm-disposable", "--devcontainer", "/bin/true", "--work-dir", "/nonexistent/w", env={"HOME": "/nonexistent"})
        self.assertEqual(r.returncode, 2)

    def test_run_id_and_labels(self):
        a = self.h.build_parser().parse_args(["--confirm-disposable", "--devcontainer", "/bin/true"])
        r = self.h.Run(a)
        self.assertRegex(r.id, r"^[0-9a-f]{8}$")
        self.assertEqual(r.label, f"aibox-v108-run={r.id}")

    def test_every_command_has_a_timeout(self):
        r = self.h.run(["/bin/sleep", "5"], env={"PATH": "/bin"}, timeout=1)
        self.assertEqual(r.returncode, 124)

    def test_environment_is_allowlisted(self):
        os.environ["V108_UNIT_SECRET"] = "x"
        try:
            self.assertNotIn("V108_UNIT_SECRET", self.h.clean_env("/h"))
        finally:
            del os.environ["V108_UNIT_SECRET"]

    def test_shim_fails_forbidden_call_of_aibox(self):
        shim = Path(self.tmp) / "shim"
        log = Path(self.tmp) / "rec.log"
        real = Path(self.tmp) / "real"
        real.write_text("#!/bin/sh\nexit 0\n"); os.chmod(real, 0o755)
        shim.write_text(self.h.SHIM.format(py=sys.executable, log=str(log), real=str(real), aibox=""))
        os.chmod(shim, 0o755)
        env = {"PATH": "/usr/bin:/bin", "V108_FAKE_AIBOX": "1"}
        self.assertEqual(subprocess.run([str(shim), "rm", "-f", "x"], env=env).returncode, 99)
        self.assertEqual(subprocess.run([str(shim), "rm", "x"], env=env).returncode, 0)
        self.assertEqual(subprocess.run([str(shim), "ps"], env={"PATH": "/usr/bin:/bin"}).returncode, 0)
        t = self.h.tally(self.h.read_log(str(log)))
        self.assertEqual(t["aiboxForbiddenCalls"], 1)


if __name__ == "__main__":
    unittest.main()
