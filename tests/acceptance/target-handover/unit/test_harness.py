"""Self-tests of the harness: python3 -m unittest discover -s tests/acceptance/target-handover/unit

A fake `aibox` that answers right must pass every check except the documentation page, and each defect must be found by a check.
"""
from __future__ import annotations

import base64
import copy
import json
import os
import subprocess
import sys
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
import runner  # noqa: E402
from th import forge, judge, trace  # noqa: E402
from th.contract import Contract  # noqa: E402

REPO = HERE.parents[3]
CONTRACT = Contract(REPO)
# Ambiguous places that only the finished product or its documentation can satisfy.
NOT_IN_FAKE = "a page of the documentation"


def fake(folder: Path, defect: str = "") -> Path:
    path = folder / f"fake-{defect or 'right'}"
    text = (HERE / "fake_aibox.py").read_text()
    path.write_text(text.replace("@PYTHON@", sys.executable).replace("@REPO@", str(REPO)).replace("@DEFECT@", defect))
    path.chmod(0o755)
    return path


class Forge(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.folder = Path(self.temp.name)
        self.addCleanup(self.temp.cleanup)

    def test_documents_are_valid_against_the_contract(self):
        signer = forge.Signer()
        for name, data in forge.Handover([signer]).files().items():
            self.assertEqual([e.message for e in CONTRACT.input_schemas[name].iter_errors(json.loads(data))], [], name)
        self.assertEqual(list(CONTRACT.policy_schema.iter_errors(forge.policy(["zqx-development"], [signer.entry()]))), [])

    def test_digests_and_signature(self):
        signer = forge.Signer()
        files = forge.Handover([signer]).files()
        statement, env = json.loads(files["provenance.json"]), json.loads(files["provenance.dsse.json"])
        self.assertEqual([s["digest"]["sha256"] for s in statement["subject"]], [forge.sha256(files["result.json"]), forge.sha256(files["target.json"])])
        self.assertEqual(json.loads(files["target.json"])["result"]["digest"], "sha256:" + forge.sha256(files["result.json"]))
        self.assertEqual(base64.b64decode(env["payload"]), files["provenance.json"])
        signer.key.public_key().verify(base64.b64decode(env["signatures"][0]["sig"]), forge.pae(forge.PAYLOAD_TYPE, files["provenance.json"]))

    def test_encoding_agrees_with_the_signature_and_keyid_of_ainfra(self):
        from cryptography.hazmat.primitives.serialization import load_der_public_key
        env = json.loads((CONTRACT.ainfra / "examples/handover/provenance.dsse.json").read_text())
        key = base64.b64decode("MCowBQYDK2VwAyEAU9B33ULPEvWghMwOPnafhNQvzNqu9UmkRqz6XNdq+8Y=")
        load_der_public_key(key).verify(base64.b64decode(env["signatures"][0]["sig"]), forge.pae(env["payloadType"], base64.b64decode(env["payload"])))
        self.assertEqual(env["signatures"][0]["keyid"], "sha256:" + forge.sha256(key))
        self.assertEqual(forge.pae("a", b"bc"), b"DSSEv1 1 a 2 bc")

    def test_a_change_moves_the_digests_but_a_late_change_does_not(self):
        h = forge.Handover([forge.Signer()])
        h.late_target = lambda t: t["run"].update(appliedAt="2026-01-01T00:00:00Z")
        files = h.files()
        self.assertEqual(json.loads(files["provenance.json"])["subject"][1]["digest"]["sha256"], forge.sha256(files["target.json"]))
        h.late_statement = lambda s: s["subject"][1]["digest"].update(sha256="0" * 64)
        self.assertNotEqual(json.loads(h.files()["provenance.json"])["subject"][1]["digest"]["sha256"], forge.sha256(files["target.json"]))

    def test_input_digest_equals_sha256sum(self):
        for signers in ([forge.Signer()], []):
            directory = forge.Handover(signers).write(self.folder / f"h{len(signers)}")
            policy = self.folder / "policy"
            policy.write_bytes(b"x: 1\n")
            names = [n for n in forge.HANDOVER_FILES if (directory / n).exists()]
            self.assertEqual(len(names), 4 if signers else 3)
            lines = subprocess.run(["sha256sum", *names], cwd=directory, capture_output=True, check=True).stdout
            lines += subprocess.run(["sha256sum", "policy"], cwd=self.folder, capture_output=True, check=True).stdout
            self.assertEqual(forge.input_digest(directory, policy), "sha256:" + forge.sha256(lines))

    def test_no_private_key_is_written(self):
        forge.Handover([forge.Signer()]).write(self.folder / "h")
        self.assertFalse([p for p in self.folder.rglob("*") if p.is_file() and b"PRIVATE" in p.read_bytes()])


class Judge(unittest.TestCase):
    """A right answer passes; each single change of it fails."""

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.files = forge.Handover([forge.Signer()]).write(Path(self.temp.name) / "h")
        target = json.loads((self.files / "target.json").read_text())
        self.digest = "sha256:" + "1" * 64
        envelope = {"schemaVersion": "aibox.operation-result/v1", "operation": "verify_target", "requestId": "r-1", "actors": {"initiator": "u", "executor": "a"},
                    "changedResources": [], "warnings": [], "evidence": [], "inputDigest": self.digest, "target": {"scope": "local", "workspaceRoot": "/p"}}
        self.good = {**envelope, "outcome": "succeeded", "data": {
            "infrastructure": {"uri": target["uri"], "deployment": target["deployment"]["name"], "runId": target["run"]["id"], "completedAt": target["run"]["completedAt"],
                               "resultDigest": target["result"]["digest"]},
            "trust": "signed", "signers": ["zqx-platform"], "targets": target["targets"], "observedAt": "2026-12-24T21:00:00Z"}}
        row = CONTRACT.errors["handover_untrusted"]
        self.bad = {**envelope, "outcome": "refused", "error": {"code": "handover_untrusted", "category": row["category"], "message": "Refused.", "retryable": False, "nextAction": "none"}}

    def accepted(self, doc, code=0):
        return judge.accepted(judge.Answer(code, json.dumps(doc).encode() + b"\n", b""), CONTRACT, "signed", {"zqx-platform"}, self.files, self.digest, Path("/p"), "r-1")

    def refused(self, doc, code=3, stderr=b""):
        return judge.refused(judge.Answer(code, json.dumps(doc).encode() + b"\n", stderr), CONTRACT, ("handover_untrusted",), self.digest, ["zqx"])

    def test_accepted(self):
        self.assertEqual(self.accepted(self.good), [])
        self.assertTrue(self.accepted(self.good, 3))
        self.assertTrue(self.accepted(self.bad, 3))

        def edit(*path, value):
            doc = copy.deepcopy(self.good)
            place = doc
            for key in path[:-1]:
                place = place[key]
            place[path[-1]] = value
            return doc
        runner_name = "zqx-runner"
        for doc in (edit("data", "trust", value="unsigned"), edit("data", "signers", value=[]), edit("warnings", value=["x"]), edit("requestId", value="r-2"),
                    edit("requestId", value=self.good["data"]["infrastructure"]["runId"]), edit("inputDigest", value="sha256:" + "2" * 64),
                    edit("data", "infrastructure", "resultDigest", value="sha256:" + "2" * 64), edit("data", "targets", runner_name, "endpoints", 0, "port", value=23),
                    edit("data", "observedAt", value="yesterday"), edit("operation", value="other"), edit("target", "workspaceRoot", value="/q"), edit("extra", value=1)):
            self.assertTrue(self.accepted(doc))

    def test_refused(self):
        self.assertEqual(self.refused(self.bad), [])
        self.assertTrue(self.refused(self.bad, 2))
        self.assertTrue(self.refused(self.good, 0))
        self.assertTrue(self.refused(self.bad, stderr=b"read ZQX-node"))
        for change in ({"code": "handover_invalid"}, {"category": "incompatible"}, {"message": "zqx-runner is wrong"}, {"nextAction": "retry_read"}, {"retryable": True}):
            self.assertTrue(self.refused({**self.bad, "error": {**self.bad["error"], **change}}), change)
        self.assertTrue(self.refused({**self.bad, "data": self.good["data"]}))
        self.assertTrue(self.refused({k: v for k, v in self.bad.items() if k != "inputDigest"}))
        self.assertTrue(judge.refused(judge.Answer(None, b"", b""), CONTRACT, ("handover_untrusted",)))
        self.assertTrue(judge.refused(judge.Answer(3, json.dumps(self.bad).encode() * 2 + b"\n", b""), CONTRACT, ("handover_untrusted",)))

    def test_usage_error(self):
        right = b"event\naibox: invalid_input: usage_error: text\n"
        self.assertEqual(judge.usage_error(judge.Answer(2, b"", right)), [])
        for answer in (judge.Answer(1, b"", right), judge.Answer(2, b"{}", right), judge.Answer(2, b"", b"error\n"), judge.Answer(2, b"", right.replace(b"usage_error", b"unreadable"))):
            self.assertTrue(judge.usage_error(answer))

    def test_statement(self):
        parts = ["Success confirms what the producer recorded.", "It does not prove that the infrastructure still exists unchanged.", "It gives no permission."]
        self.assertEqual(judge.statement("\n".join(parts)), [])
        for left_out in range(3):
            self.assertEqual(len(judge.statement(" ".join(p for i, p in enumerate(parts) if i != left_out))), 1)


class Trace(unittest.TestCase):
    CLEAN = ('10 execve("/bin/aibox", ["aibox"], 0x1 /* 3 vars */) = 0\n10 clone(child_stack=0x1, flags=CLONE_VM|CLONE_THREAD <unfinished ...>\n'
             '11 openat(AT_FDCWD</p>, "/h/result.json", O_RDONLY|O_CLOEXEC) = 3</h/result.json>\n10 <... clone resumed>, parent_tid=[11]) = 11\n'
             '11 read(3</h/result.json>, "ab"..., 512) = 10\n11 read(3</h/result.json>, "", 512) = 0\n10 openat(AT_FDCWD</p>, "/x", O_RDWR|O_CREAT) = -1 EACCES (Denied)\n'
             '10 openat(AT_FDCWD</p>, "/dev/null", O_RDWR) = 4</dev/null>\n10 exit_group(0) = ?\n')

    def test_clean(self):
        seen = trace.analyse(self.CLEAN, "/p")
        self.assertEqual((seen["processes"], seen["connections"], seen["changes"], seen["read"]), ([], [], [], {"/h/result.json": 10}))

    def test_effects(self):
        for line, key in (('10 execve("/bin/sh", ["sh"], 0x1) = 0', "processes"), ("10 clone(child_stack=NULL, flags=CLONE_CHILD_SETTID|SIGCHLD) = 12", "processes"),
                          ("10 vfork() = 12", "processes"), ("10 socket(AF_INET, SOCK_STREAM, IPPROTO_IP) = 5<TCP:[1]>", "connections"),
                          ('10 connect(5<UNIX>, {sa_family=AF_UNIX, sun_path="/var/run/docker.sock"}, 23) = 0', "connections"),
                          ('10 openat(AT_FDCWD</p>, "new", O_WRONLY|O_CREAT, 0600) = 5</p/new>', "changes"), ('10 unlink("old") = 0', "changes"),
                          ('10 rename("/h/a", "/h/b") = 0', "changes"), ("10 ftruncate(5</h/a>, 0) = 0", "changes")):
            self.assertTrue(trace.analyse(self.CLEAN + line + "\n", "/p")[key], line)
        self.assertEqual(trace.analyse(self.CLEAN + '10 mkdir("/s/aibox/logs", 0700) = 0\n', "/p", ("/s/aibox",))["changes"], [])
        self.assertEqual(trace.analyse(self.CLEAN + '10 read(6</h/result.json>, "ab"..., 512) = 10\n', "/p")["read"], {"/h/result.json": 20})


class Runner(unittest.TestCase):
    def test_exit_code(self):
        of = lambda *outcomes, skips=False: runner.exit_code([{"outcome": o} for o in outcomes], skips)  # noqa: E731
        self.assertEqual([of("passed"), of("passed", "failed"), of("failed", "error"), of("passed", "incomplete"), of("incomplete", skips=True), of()], [0, 1, 2, 3, 0, 2])

    def test_a_journey_without_a_check_or_with_a_skip_is_no_pass(self):
        rec = runner.Recorder("J")
        self.assertEqual(rec.record()["outcome"], "failed")
        rec.check("TH-1", "a", [])
        self.assertEqual(rec.record()["outcome"], "passed")
        rec.skip("TH-1", "b", "reason")
        self.assertEqual(rec.record()["outcome"], "incomplete")
        rec.check("TH-1", "c", ["wrong"])
        self.assertEqual(rec.record()["outcome"], "failed")

    def test_wrong_usage(self):
        for args in (["J-TH-99", "--aibox", "/bin/true"], [], ["--aibox", "/nonexistent"]):
            env = {k: v for k, v in os.environ.items() if k != "AIBOX_BIN"}
            self.assertEqual(subprocess.run([str(HERE.parent / "run.sh"), *args], capture_output=True, env=env).returncode, 2)


# Defect of the fake, the journey that has to find it, and a part of the name of a check that has to fail.
DEFECTS = {
    "exit": ("J-TH-01", "ainfra case 5"), "warning": ("J-TH-01", "ainfra case 3"), "digest": ("J-TH-04", "sha256sum gives inputDigest"), "unsigned": ("J-TH-01", "ainfra case 5"),
    "count": ("J-TH-01", "ainfra case 11"), "age": ("J-TH-01", "ainfra case 15"), "order": ("J-TH-01", "the deployment before the age"), "statement": ("J-TH-02", "human output"),
    "tool": ("J-TH-02", "MCP context"), "extra": ("J-TH-03", "an additional file"), "duplicates": ("J-TH-03", "a member twice"), "secrets": ("J-TH-03", "secret-shaped"),
    "unused": ("J-TH-03", "an unused credential"), "agreement": ("J-TH-03", "another digest of the deployment"), "leak": ("J-TH-03", "unknown member"), "mode": ("J-TH-03", "the mode 0664"),
    "effects": ("J-TH-04", "starts no process"), "twice": ("J-TH-04", "exactly once"),
}


class EndToEnd(unittest.TestCase):
    """Runs the journeys against the fake. The fake is started by the ordinary user, so the repository must be readable for that user."""

    @classmethod
    def setUpClass(cls):
        cls.temp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(cls.temp.cleanup)

    def go(self, journey: str, defect: str = "") -> dict:
        return runner.run_journey(journey, fake(Path(self.temp.name), defect), CONTRACT, "tester", None, 60)

    def test_right_answers_pass(self):
        for journey in runner.JOURNEYS:
            with self.subTest(journey):
                record = self.go(journey)
                self.assertNotIn("error", record, record.get("traceback"))
                failed = [(c["check"], c["problems"]) for c in record["checks"] if c["status"] == "failed" and not c["check"].startswith(NOT_IN_FAKE)]
                self.assertEqual(failed, [])
                self.assertGreater(record["passed"], 5)

    def test_the_other_reading_of_the_signer_period_passes(self):
        record = self.go("J-TH-03", "signer-time")
        self.assertEqual([c["check"] for c in record["checks"] if c["status"] == "failed"], [])
        self.assertTrue([c for c in record["checks"] if "notAfter equals completedAt" in c["check"]])

    def test_each_defect_is_found(self):
        def found(item):
            defect, (journey, part) = item
            record = self.go(journey, defect)
            return defect, record.get("error"), [c["status"] for c in record["checks"] if part in c["check"]]
        with ThreadPoolExecutor(max_workers=min(8, os.cpu_count() or 1)) as pool:
            for defect, error, statuses in pool.map(found, DEFECTS.items()):
                with self.subTest(defect):
                    self.assertIsNone(error)
                    if set(statuses) == {"skipped"}:
                        self.skipTest("strace cannot run here")
                    self.assertIn("failed", statuses)


if __name__ == "__main__":
    unittest.main()
