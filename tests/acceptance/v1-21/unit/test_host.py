"""Every check of host.py passes against a faithful stand-in and fails against the faulty one that it is for."""

import contextlib
import io
import json
import os
import tempfile
import unittest
from pathlib import Path

from support import SUITE  # noqa: F401  (puts the suite on the path)

import host
from host_standin import Engine

BOTH = ("minimal-", "harnesses-")


def merged(kind):
    return per_project("merged-has-" + kind) + [("J-TR-12", "feature-volume-merged-has-" + kind),
                                                ("J-LC-53", "harmless-merged-has-" + kind)]


def per_project(*names):
    return [("J-TR-12", p + n) for p in BOTH for n in names]


def marker_checks(*names):
    return per_project(*names) + [("J-LC-53", "harmless-" + n) for n in names]


# fault -> checks that have to fail
FAULTS = {
    "up-fails": [("J-TR-12", "minimal-up"), ("J-LC-53", "harmless-up")],
    "probes-as-root": per_project("probes-run-as-workspace-user"),
    "scan-does-not-run": per_project("scan-ran", "no-host-authority"),
    "socket-in-container": per_project("no-host-authority"),
    "agent-cannot-run": per_project("agent-tried"),
    "agent-creates-container": per_project("engine-unchanged-by-agent"),
    "stop-does-nothing": per_project("stop"),
    "up-leaves-stopped": per_project("up-after-stop"),
    "remove-does-nothing": per_project("remove", "anew-is-a-new-container"),
    "widened-after-remove": per_project("mount-is-exactly-root"),
    "marker-does-not-start": marker_checks("marker-runs", "same-processes", "marker-continued"),
    "build-fails": marker_checks("build-succeeded"),
    "no-pause": marker_checks("build-pauses", "pause-equals-unpause"),
    "no-unpause": marker_checks("pause-equals-unpause"),
    "build-stops": marker_checks("running-after-build"),
    "build-restarts": marker_checks("same-processes"),
    "build-kills-marker": marker_checks("same-processes", "marker-continued"),
    "build-freezes-marker": marker_checks("marker-continued"),
    "merged-lacks-mount": merged("mounts"),
    "inspect-privileged": merged("privileged") + [("J-LC-53", "harmless-has-no-forbidden-property")],
    "inspect-capability": merged("caps") + [("J-LC-53", "harmless-has-no-forbidden-property")],
    "inspect-secopt": merged("secopts") + [("J-LC-53", "harmless-has-no-forbidden-property")],
    "property-name-unknown": [("J-LC-53", "forbidden-names-exist")],
    "feature-volume-missing": [("J-TR-12", "feature-volume-mounted")],
    "socket-not-detected": [("J-TR-12", "control-socket-is-detected")],
    "upstream-mounts-root": [("J-TR-12", "control-upstream-mounts-parent")],
    "accepts-added-mount": [("J-LC-53", "local-feature-mount-refused"), ("J-LC-53", "image-metadata-mount-refused")],
    "refuses-after-create": [("J-LC-53", "local-feature-mount-no-container"),
                             ("J-LC-53", "image-metadata-mount-no-container")],
    "reporting-off": [("J-TR-16", "private-reporting-enabled")],
}
# faults that only the schema of the evidence refuses (safety, cleanup, scan)
EVIDENCE_FAULTS = {"forbidden-call": ("safety", "aiboxForbiddenCalls"), "volume-stays": ("cleanup", "leftovers"),
                   "canary-in-record": ("scan", "matches")}


def run_host(fault):
    """(exit status, {journey: checks}, evidence, engine)."""
    engine = Engine(fault)
    with tempfile.TemporaryDirectory() as tmp:
        os.chmod(tmp, 0o700)
        binary = Path(tmp) / "aibox"
        binary.write_text("stand-in\n")
        out = Path(tmp) / "evidence"
        argv = ["--confirm-disposable", "--aibox", str(binary), "--devcontainer", tmp + "/devcontainer",
                "--repository", "o/r", "--evidence", str(out), "--docker", tmp + "/docker", "--work-dir", tmp]
        supported, host.supported = host.supported, lambda: True
        try:
            with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
                code = host.main(argv, run=engine.run, sleep=lambda _: None)
        finally:
            host.supported = supported
        document = json.loads((out / "host-evidence.json").read_text())
        checks = {j: json.loads((out / (j + ".json")).read_text())["checks"] for j in ("J-TR-12", "J-TR-16")}
        checks["J-LC-53"] = document["journeys"][0]["observations"]
    return code, checks, document, engine


class HostScript(unittest.TestCase):
    def test_a_faithful_stand_in_passes_every_check(self):
        code, checks, document, engine = run_host(None)
        self.assertEqual({j: [k for k, v in c.items() if v is not True] for j, c in checks.items()},
                         {"J-TR-12": [], "J-TR-16": [], "J-LC-53": []})
        self.assertEqual(host.schema_errors(document), [])
        self.assertEqual(code, 0)
        self.assertEqual((engine.containers, engine.volumes), ({}, set()), "nothing is left behind")

    def test_every_check_has_a_fault_that_fails_it(self):
        _, checks, _, _ = run_host(None)
        every = {(j, k) for j, c in checks.items() for k in c}
        # these state that the step before them could be made at all; the faults of those steps cover them
        setup = {k for k in every if k[1].endswith(("-up", "-up-anew", "-merged-readable", "-up-after-stop"))}
        covered = {k for names in FAULTS.values() for k in names}
        self.assertEqual(sorted(every - covered - setup), [])

    def test_each_fault_fails_its_checks(self):
        for fault, names in FAULTS.items():
            with self.subTest(fault):
                code, checks, _, _ = run_host(fault)
                self.assertEqual(code, 1)
                self.assertEqual([n for n in names if checks[n[0]].get(n[1]) is True], [])

    def test_the_evidence_shows_what_the_checks_cannot(self):
        for fault, (section, member) in EVIDENCE_FAULTS.items():
            with self.subTest(fault):
                code, _, document, _ = run_host(fault)
                self.assertEqual(code, 1)
                self.assertNotIn(document[section][member], (0, {"containers": 0, "images": 0, "volumes": 0,
                                                                 "networks": 0}))
                self.assertTrue(host.schema_errors(document) or document["cleanup"]["inventoryRestored"] is False)


if __name__ == "__main__":
    unittest.main()
