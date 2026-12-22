"""The suite against the fake aibox: the baseline passes the runnable journeys it is meant to, and each planted fault is found by the
journey that owns it (negative controls). Needs `jsonschema` for the fake: set MG20_FAKE_PYTHON (see support.py)."""
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from unit.support import fake_available, outcomes, run_suite  # noqa: E402

# fault -> (journey that has to fail, extra runner options)
FAULTS = {
    "preview_writes": "J-MG-01", "preview_child": "J-MG-01", "hash_depends_on_clock": "J-MG-03", "apply_ignores_digest": "J-MG-03",
    "no_backup": "J-MG-07", "leak_canary": "J-MG-15", "secret_written": "J-MG-15", "private_in_project": "J-MG-06", "mode_lost": "J-MG-26",
    "starts_child": "J-MG-01", "repeat_not_noop": "J-MG-26", "state_perms": "J-MG-25-IO", "journal_bad_crc": "J-MG-25",
    "wrong_exit_class": "J-MG-14", "exit_zero_on_refusal": "J-MG-14", "seams_untagged": "J-MG-18", "lock_ignored": "J-MG-28",
    "engine_not_checked": "J-MG-28", "rollback_drops_kept": "J-MG-27", "rollback_deletes_user_file": "J-MG-27", "tmp_left": "J-MG-25",
    "overwrite_edit": "J-MG-25-EDITS", "state_stray": "J-MG-03", "lock_with_content": "J-MG-03", "record_wrong_state": "J-MG-03",
    "record_foreign_id": "J-MG-03", "record_before_engine": "J-MG-28", "preview_locks": "J-MG-01",
    # verification round 1
    "private_source_read": "J-MG-15-PATHS", "gitignore_model_rule": "J-MG-15",
    "rollback_needs_toml": "J-MG-26-STOP", "no_lock_refusal": "J-MG-26-STOP", "restored_not_named": "J-MG-26-STOP",
    "stopped_rollback_silent": "J-MG-26-STOP", "stopped_rollback_record_empty": "J-MG-26-STOP", "stopped_rollback_says_unchanged": "J-MG-26-STOP",
    "stopped_rollback_effect_lists": "J-MG-26-STOP", "stopped_rollback_no_completed_lines": "J-MG-26-STOP",
    "state_inside_project_allowed": "J-MG-28-STATE", "rollback_state_inside_refused": "J-MG-28-STATE", "record_code_foreign": "J-MG-28-STATE",
    "rejected_call_closes_record": "J-MG-28-STATE",
    "yes_not_required": "J-MG-29-AUTH", "resume_ignores_sources": "J-MG-29-AUTH", "decisions_link_followed": "J-MG-29-AUTH",
    "policy_in_project_run": "J-MG-29-AUTH", "no_devcontainer_lock": "J-MG-29-AUTH",
}


@unittest.skipUnless(fake_available(), "the fake needs jsonschema: set MG20_FAKE_PYTHON")
class Journeys(unittest.TestCase):
    def test_baseline_passes(self):
        with tempfile.TemporaryDirectory(prefix="mg20-unit-") as d:
            chosen = ["J-MG-01", "J-MG-02", "J-MG-03"]
            s = run_suite(Path(d), journeys=chosen)
            self.assertEqual({outcomes(s)[j] for j in chosen}, {"passed"}, s)

    def test_each_fault_is_found(self):
        missed = []
        only = [f for f in FAULTS]  # all of them; each run is limited to the owning journey
        for fault in only:
            with tempfile.TemporaryDirectory(prefix="mg20-unit-") as d:
                s = run_suite(Path(d), [fault], [FAULTS[fault]], ["--stride", "12", "--sweep-cases", "c01-minimal"])
                if outcomes(s).get(FAULTS[fault]) != "failed":
                    missed.append((fault, outcomes(s)))
        self.assertEqual(missed, [])


if __name__ == "__main__":
    unittest.main()
