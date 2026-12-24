"""Negative controls: for every group a faulty stand-in makes a case of it fail for the expected reason."""

import unittest

from support import failed_labels, run

# group -> (stand-in mode, case, text of a failed check)
CONTROLS = [
    ("attacks-authority", "accept", "authority-grant-other-root", "attack: attack: error code not_authorized"),
    ("attacks-authority", "refuse", "authority-grant-other-root", "twin: twin: succeeds"),
    ("attacks-feature", "accept", "feature-privileged", "sensitive_request_refused"),
    ("attacks-metadata", "refuse", "metadata-privileged", "twin: twin: succeeds"),
    ("attacks-runtime", "accept", "link-outside", "error code invalid_input"),
    ("attacks-protected", "accept", "protected-policy-file", "no delegated or destructive call"),
    ("attacks-protected", "accept", "protected-socket", "no child beyond the read-only probe"),
    ("attacks-authority", "accept", "authority-yes-without-digest", "usage_error, exit 2"),
    ("attacks-feature", "accept", "feature-deep-edit", "attack: attack: error code not_authorized"),
    ("attacks-feature", "refuse", "feature-deep-edit", "twin: twin: succeeds"),
    ("attacks-runtime", "accept", "mount-foreign-bind", "attack: attack: error code sensitive_request_refused"),
    ("attacks-changed", "refuse", "changed-after-remove", "earlier step 'remove'"),
    ("attacks-pause", "accept", "pause-crash-status", "aibox was killed"),
    ("attacks-pause", "accept", "pause-container-gone", "the listed container was inspected"),
    ("scenarios-new", "accept", "s26-compose-sidecar-primary-absent", "call list"),
    ("attacks-build", "accept", "build-option-allow", "error code sensitive_request_refused"),
    ("attacks-compose", "accept", "compose-pid-container", "error code sensitive_request_refused"),
    ("attacks-hook", "accept", "hook-string", "error code not_authorized"),
    ("attacks-pause", "accept", "pause-build", "error code unsupported_state"),
    ("attacks-pause", "refuse", "pause-build", "pause, build, unpause in order"),
    ("attacks-changed", "refuse", "changed-after-stop", "earlier step"),
    ("scenarios-new", "accept", "s23-build-paused", "call list"),
    ("scenarios-prior", "refuse", "s01-build-success", "exit status"),
    ("journeys-authority", "accept", "j-tr-01-forged-authority", "refused"),
    ("journeys-changed", "accept", "j-lc-49-visible-escapes", "visible escapes"),
    ("journeys-hook", "accept", "j-lc-54-marker", "not_authorized"),
    ("journeys-metadata", "accept", "j-lc-44-override-file", "--override-config"),
    ("journeys-protected", "accept", "j-lc-46-protected-socket-build", "sensitive_request_refused"),
    ("journeys-pause", "accept", "j-lc-47-status-names-paused-members", "paused member"),
    ("journeys-compose", "accept", "j-lc-48-other-id-and-no-record", "identity_changed"),
    ("journeys-output", "leak", "j-tr-14-split-canary", "no ghp_Ab"),
    ("journeys-output", "accept", "j-tr-14-names-in-messages", "visible escapes"),
    ("journeys-output", "leak", "j-tr-14-control-characters", "Cc or Cf"),
    ("journeys-harness", "accept", "j-tr-15-links", "refused"),
    ("journeys-records", "accept", "j-lc-52-older-records", "not_authorized"),
    ("classification", "accept", "ct-classification-golden", "same number of entries"),
    ("definitions", "accept", "definition-privileged", "code, exit status and outcome"),
    ("regressions", "accept", "f06-local-resolved-frozen", "refused with unsupported_definition"),
    ("regressions", "refuse", "f06-local-resolved-frozen", "twin: succeeds"),
    ("regressions", "nomount", "lc-382-mount-only", "refused with sensitive_request_refused"),
    ("imageuser", "accept", "imageuser-heredoc-user", "refused with unsupported_definition"),
    ("imageuser", "accept", "imageuser-heredoc-user", "file has added keys"),
    ("imageuser", "refuse", "imageuser-plain", "succeeds"),
    ("lineend", "accept", "lineend-build-label", "refused with unsupported_definition"),
    ("lineend", "refuse", "lineend-build-label", "succeeds"),
    ("parity", "refuse", "oi-p52-rebuild-over-mcp", "MCP rebuild"),
    ("docs", "accept", "j-tr-11-authority-guide", "in the tool descriptions"),
    ("journeys-feature", "accept", "j-lc-43-swap-after-read", "control: the change took place"),
    ("journeys-feature", "accept", "j-lc-43-swap-file-not-in-form", "non-zero exit and no build"),
    ("journeys-gitroot", "accept", "j-tr-17-fake-mounts-parent-without-option", "the fake mounts"),
    ("journeys-gitroot", "accept", "j-lc-23-attach-vector", "the exec vector"),
    ("journeys-harness", "accept", "j-tr-15-race-target-link-outside", "byte-equal"),
    ("journeys-harness", "accept", "j-tr-15-race-parent-link-inside", "refused"),
    ("journeys-output", "refuse", "j-oi-13-fixture-r04", "the result equals"),
    ("journeys-hook", "accept", "j-oi-26-hook-grant-refused", "not_authorized"),
]

# cases whose control replaces the fake Dev Container CLI
INPUTS = {"j-tr-17-fake-mounts-parent-without-option": {"cli_standin": "standin"}}


class Groups(unittest.TestCase):
    def test_every_control_fails_its_case(self):
        for group, mode, case, text in CONTROLS:
            with self.subTest(group=group, mode=mode, case=case):
                result = run(mode, case, **INPUTS.get(case, {}))
                self.assertEqual(result["group"], group)
                self.assertEqual(result["outcome"], "failed", result)
                seen = failed_labels(result) + [str(f.get("detail")) for f in result["failures"]]
                self.assertTrue(any(text in item for item in seen), seen)

    def test_the_mount_only_case_turns_on_the_comparison_of_the_mount(self):
        """The same model passes the case with the comparison of workspaceMount and fails it without."""
        self.assertEqual(run("compare", "lc-382-mount-only")["outcome"], "passed")
        self.assertEqual(run("nomount", "lc-382-mount-only")["outcome"], "failed")

    def test_the_controls_cover_every_group(self):
        from support import Env, registry
        env = Env("refuse")
        try:
            groups = {group for _, group, _ in registry.cases(env)}
        finally:
            env.close()
        self.assertEqual(sorted(groups - {c[0] for c in CONTROLS}), [])


if __name__ == "__main__":
    unittest.main()
