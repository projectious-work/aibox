"""The `twtest` seams of the products under test, in ONE place.

SPEC DEFECT TS-1 (READINGS.md): journeys.md names the seams (a fake /proc root, an injected clock, a failing
reload, a kill point, a marker root directory) and interfaces.json `delivery.feature.marker.testSeam` says only
that the marker root is "a directory given by the test". Neither states how a test gives it, and the other
seams have no names. This suite follows the convention that the merged V1-09 suite already uses for the build
tag `aibox_testseams` (tests/acceptance/v1-09/v109/seams.py): environment names `AIBOX_TEST_*`, read only by a
binary built with the tag `twtest`, passed only to the process under test, and ignored by the release binary
(J-TW-20 checks that with the optional --aibox-release). Environment names (and not options) are chosen
because the helpers start each other (`aibox-tmux session` runs `aibox refresh`; a tmux hook runs
`aibox-agent-signal`) and the environment is the only channel that reaches the child. Change this file, and
only this file, when the implementation names them differently.
"""

from __future__ import annotations

BUILD_TAG = "twtest"
MARKER_ROOT = "AIBOX_TEST_TW_MARKER_ROOT"    # DIR replacing /usr/local/share/aibox        (aibox, aibox-tmux)
PROC_ROOT = "AIBOX_TEST_TW_PROC_ROOT"        # DIR with proc/ and sys/fs/cgroup/            (aibox-status)
NOW = "AIBOX_TEST_TW_NOW"                    # EPOCH SECONDS, the injected clock            (aibox, aibox-agent-signal, aibox-tmux)
FAIL_RELOAD = "AIBOX_TEST_TW_FAIL_RELOAD"    # "1": the reload into the running server fails after the pointer switch (aibox)
FAIL_RESTORE = "AIBOX_TEST_TW_FAIL_RESTORE"  # "1": ... and the restore of the previous generation fails too            (aibox)
KILL_AFTER = "AIBOX_TEST_TW_KILL_AFTER"      # STEP: SIGKILL the process after the step is confirmed                    (aibox)
TRACE = "AIBOX_TEST_TW_TRACE"                # FILE: one JSON line per child process and network call                   (helpers)

ALL_NAMES = [MARKER_ROOT, PROC_ROOT, NOW, FAIL_RELOAD, FAIL_RESTORE, KILL_AFTER, TRACE]
STEPS = ["validated", "authorized", "staged", "selected", "reset", "reloaded", "restored"]


def env(**kw) -> dict[str, str]:
    """The seam environment. Keys: marker_root, proc_root, now, fail_reload, fail_restore, kill_after, trace."""
    out: dict[str, str] = {}
    for key, name in (("marker_root", MARKER_ROOT), ("proc_root", PROC_ROOT), ("now", NOW), ("kill_after", KILL_AFTER),
                      ("trace", TRACE)):
        if kw.get(key) is not None:
            out[name] = str(kw[key])
    if kw.get("tmux"):
        out["AIBOX_TEST_TW_TMUX"] = str(kw["tmux"])
    for key, name in (("fail_reload", FAIL_RELOAD), ("fail_restore", FAIL_RESTORE)):
        if kw.get(key):
            out[name] = "1"
    return out
