---
title: "Diagnose a workspace with doctor"
description: "Run doctor in the local or operator context, read a warning or error finding and its remediation, understand the exit code and the layer that set a value, and fix one fault safely."
weight: 50
examples:
  - command: aibox doctor --context local --project examples/doctor-fault --format json
    exit: 2
---

# Diagnose a workspace with doctor

## applies-to

This guide applies to aibox 1.x. Doctor checks one project and, in the operator context, its environment. It is read-only: it never repairs, builds, starts or writes anything, and it reads no secret. A finding is data to read, not an instruction to obey. The edit that fixes a finding is yours or your project agent's, in `.devcontainer/devcontainer.json`.

## prerequisites

- The `aibox` executable on your `PATH`.
- A project directory with a Dev Container definition at `.devcontainer/devcontainer.json`.
- Nothing else: the local context needs no policy, no container engine and no network.

## procedure

1. Run doctor on the project. The default context is `local`; the result is the same through the MCP tool `check_workspace`:

   ```sh
   aibox doctor --context local --project examples/doctor-fault --format json
   ```

   For your own project, run the same command from its root: `aibox doctor --context local --project . --format json`.
2. Read `data.findings`. Each finding has a `code`, a `severity` (`error`, `warning` or `info`), a `status` (`passed`, `failed`, `skipped`, `unavailable` or `not_authorized`), a `message` that starts with its reason in brackets, the layer or probe in `source`, an optional `path` and a `remediation` that names a guide.
3. Start with the failed findings of severity `error`, then the failed warnings. The codes of this guide and their fixes are: `project.definition` (make the file one valid JSON-with-comments object), `project.build-inputs` (add the Dockerfile or Compose file that the definition names, or remove the reference), `customization.schema` (edit `customizations.aibox` until it matches the schema), `settings.resolve` (correct the named setting in the layer that the finding names), `assets.mount-sources` (create the missing source of a bind mount, or remove the mount) and `diagnostics.resource-pressure` (stop the process that uses the resource, or raise the threshold in `customizations.aibox.diagnostics`).
4. Read the information findings only for context. `project.legacy-v0` says that old v0 files exist and are not read; keep them. `settings.shadowed` lists a key that two layers set, the winning layer and the layers it shadows; no action is needed.
5. Make the one edit that the remediation names in `.devcontainer/devcontainer.json`, or in the file that the finding names in `path`, and read the guide that the remediation names if the fix is not obvious.
6. Run step 1 again. The finding must be gone and no new finding may appear.
7. To check one thing only, repeat the option `--check CODE`, for example `--check project.definition`; a run that selects checks is complete only when every selected check ran.
8. To check the environment as well, start the operator context with a policy that lists `check_environment`; the operator checks and `--online` (the registry read of `feature.lock-current`) are described in [Doctor](../doctor/_index.md).

## validation

- The result has the outcome `succeeded` even when findings failed: findings are data. `isError` is false.
- The exit code is derived from the findings, never from the outcome: 0 when no finding of severity `error` or `warning` failed; otherwise the first class that applies in the order 3, 2, 4, 5, 6 (3 for a failed error of class 3 such as `unauthorized_source` or a changed engine endpoint, 2 for any other failed error of the project, 4 for a missing runtime, 6 for a failed warning or an incomplete explicit selection); 124 on a timeout and 130 on an interrupt. Failed information findings, skipped findings and, without `--check`, unavailable findings never change the exit code. See [Findings and remediation reference](../doctor/findings.md).
- After the fix, the finding that you fixed has the status `passed`.
- The layer that set a value is in `source` (`layer:project`, `layer:user`, `layer:environment` and so on); [Effective configuration provenance](../doctor/provenance.md) explains the layers.
- Activation: none. Doctor changes nothing, so there is nothing to refresh, restart or rebuild; the fix that you make has its own activation in its guide.

## undo

Doctor changes nothing, so there is nothing to undo. Undo your own edit with your version control. Doctor does not probe audio devices or third-party content products; use the audio helper for audio.

## related

- [Operations and results](operations.md)
- [Create a Feature from the template](features.md)
- [Start with the MCP server](start.md)
