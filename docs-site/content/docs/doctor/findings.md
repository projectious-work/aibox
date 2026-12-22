---
title: "Findings and remediation reference"
description: "The closed registry of doctor findings: code, severity, context, exit class and guide, the reasons and statuses of every check, and the exit code that each finding gives."
weight: 20
---

# Findings and remediation reference

A finding has the members `code`, `severity`, `status`, `message`, `source`, `path`, `observedAt` and `remediation`. The registry is closed: 45 codes, each with a fixed severity, the contexts in which it runs, the exit class when it fails and the guide that its remediation names. The tables of this page are generated from the registry, and the build fails where they differ. The finding is data, not an instruction: its text is built from a fixed sentence and a subject that matches `^[A-Za-z0-9._/:@~,-]{1,200}$`, and a value is never echoed.

## Registry table {#registry-table}

<!-- registry-table:begin -->
| Code | Severity | Context | Exit when failed | Guide |
|---|---|---|---|---|
| `project.definition` | error | local, operator | 2 | `doctor` |
| `project.build-inputs` | error | local, operator | 2 | `doctor` |
| `project.legacy-v0` | info | local, operator | none | `doctor` |
| `settings.resolve` | error | local, operator | 2 | `doctor` |
| `settings.shadowed` | info | local, operator | none | `doctor` |
| `customization.schema` | error | local, operator | 2 | `doctor` |
| `feature.reference` | error | local, operator | 2 | `features` |
| `feature.manifest` | error | local, operator | 2 | `features` |
| `feature.options` | error | local, operator | 2 | `tools` |
| `feature.dependencies` | error | local, operator | 2 | `adapt-feature` |
| `feature.adaptation` | error | local, operator | 2 | `adapt-feature` |
| `feature.ownership` | info | local, operator | none | `adapt-feature` |
| `feature.lock` | warning | local, operator | 6 | `features` |
| `feature.lock-current` | warning | local, operator | 6 | `features` |
| `assets.mount-sources` | warning | local, operator | 6 | `doctor` |
| `audio.delegated` | info | local, operator | none | `audio` |
| `harness.launch_config_invalid` | warning | local, operator | 6 | `harnesses` |
| `harness.harness_invalid_id` | warning | local, operator | 6 | `harnesses` |
| `harness.harness_not_in_catalog` | warning | local, operator | 6 | `harnesses` |
| `harness.launch_requested_not_installed` | warning | local, operator | 6 | `harnesses` |
| `harness.installed_not_launched` | info | local, operator | none | `harnesses` |
| `harness.order_entry_disabled` | info | local, operator | none | `harnesses` |
| `harness.host_only_no_pane` | info | local, operator | none | `harnesses` |
| `harness.version_unsupported` | warning | local, operator | 6 | `harnesses` |
| `harness.home_user_unknown` | info | local, operator | none | `harnesses` |
| `harness.home_not_persistent` | warning | local, operator | 6 | `harnesses` |
| `harness.home_not_inspected` | info | local, operator | none | `harnesses` |
| `harness.home_read_only` | warning | local, operator | 6 | `harnesses` |
| `harness.sensitive_request_present` | warning | local, operator | 6 | `harnesses` |
| `harness.binary_missing` | warning | local | 6 | `harnesses` |
| `harness.binary_not_executable` | warning | local | 6 | `harnesses` |
| `harness.binary_version_mismatch` | warning | local | 6 | `harnesses` |
| `harness.home_copy_present` | info | local | none | `harnesses` |
| `harness.runtime_endpoint_visible` | warning | local | 6 | `harnesses` |
| `workspace.markers` | warning | local | 6 | `tmux-header` |
| `workspace.refresh-pending` | warning | local | 6 | `tmux-header` |
| `feature.installed` | warning | local | 6 | `tools` |
| `diagnostics.resource-pressure` | warning | local | 6 | `doctor` |
| `runtime.devcontainer-cli` | error | operator | 4 | `lifecycle` |
| `runtime.engine` | error | operator | 4 | `lifecycle` |
| `runtime.endpoint` | error | operator | 3 | `authority` |
| `environment.state` | error | operator | 2 | `lifecycle` |
| `environment.drift` | warning | operator | 6 | `lifecycle` |
| `operation.records` | warning | operator | 6 | `lifecycle` |
| `credential.source` | warning | operator | 6 | `authority` |
<!-- registry-table:end -->

The column Context says where the check runs: `local` is `check_workspace` and `aibox doctor --context local`, `operator` is `check_environment` and `aibox doctor --context operator`. The column Guide names the guide whose steps fix the finding; read it with the tool `get_guide` or from the page of the same name under [guides](../guides/doctor.md).

## Statuses and reasons {#statuses-and-reasons}

The status `passed` has the fixed message `[ok] The check found no problem.` Every other message is `[reason] sentence`. The statuses are `failed` (the check ran and found a problem), `skipped` (the check was not run for a stated reason), `unavailable` (the check could not determine the fact) and `not_authorized` (the context or the policy forbids the probe). The reasons that any check can give are `not_applicable`, `not_configured`, `offline`, `prerequisite_failed` and `delegated` (skipped), `not_in_container`, `probe_failed`, `not_visible` and `truncated` (unavailable) and `network_not_allowed` (not authorized). At most 16 failed findings of one code are returned; the next finding of that code is `unavailable` with the reason `truncated` and the run is incomplete.

<!-- reasons-table:begin -->
| Code | Reason | Status | Sentence |
|---|---|---|---|
| `project.definition` | `missing` | failed | The definition file {d} does not exist. |
| `project.definition` | `unreadable` | failed | The definition file {d} cannot be read. |
| `project.definition` | `malformed` | failed | The definition file {d} is not valid JSON with comments. |
| `project.definition` | `not_object` | failed | The definition file {d} does not hold one object. |
| `project.build-inputs` | `missing_dockerfile` | failed | The Dockerfile {d} does not exist. |
| `project.build-inputs` | `missing_compose` | failed | The Compose file {d} does not exist. |
| `project.build-inputs` | `missing_context` | failed | The build context {d} does not exist or leaves the project. |
| `project.legacy-v0` | `present` | failed | The v0 file {d} is present and is not read by aibox v1. |
| `settings.resolve` | `malformed` | failed | The settings cannot be resolved: malformed at {d}. |
| `settings.resolve` | `unreadable` | failed | The settings cannot be resolved: unreadable at {d}. |
| `settings.resolve` | `missing_selected_file` | failed | The settings cannot be resolved: missing_selected_file at {d}. |
| `settings.resolve` | `not_regular_file` | failed | The settings cannot be resolved: not_regular_file at {d}. |
| `settings.resolve` | `duplicate_key` | failed | The settings cannot be resolved: duplicate_key at {d}. |
| `settings.resolve` | `unknown_key` | failed | The settings cannot be resolved: unknown_key at {d}. |
| `settings.resolve` | `unsupported_version` | failed | The settings cannot be resolved: unsupported_version at {d}. |
| `settings.resolve` | `null_value` | failed | The settings cannot be resolved: null_value at {d}. |
| `settings.resolve` | `invalid_value` | failed | The settings cannot be resolved: invalid_value at {d}. |
| `settings.resolve` | `unauthorized_source` | failed | The settings cannot be resolved: unauthorized_source at {d}. |
| `settings.resolve` | `unknown_environment_name` | failed | The settings cannot be resolved: unknown_environment_name at {d}. |
| `settings.resolve` | `relative_env_file` | failed | The settings cannot be resolved: relative_env_file at {d}. |
| `settings.resolve` | `path_escape` | failed | The settings cannot be resolved: path_escape at {d}. |
| `settings.resolve` | `no_home` | failed | The settings cannot be resolved: no_home at {d}. |
| `settings.resolve` | `usage_error` | failed | The settings cannot be resolved: usage_error at {d}. |
| `customization.schema` | `invalid` | failed | customizations.aibox does not match the schema at {d}. |
| `feature.reference` | `invalid_reference` | failed | The Feature reference {d} is not valid. |
| `feature.reference` | `local_missing` | failed | The local Feature {d} does not exist. |
| `feature.reference` | `local_escape` | failed | The local Feature {d} leaves the .devcontainer directory. |
| `feature.manifest` | `manifest_missing` | failed | The local Feature {d} has no devcontainer-feature.json. |
| `feature.manifest` | `manifest_invalid` | failed | The manifest of {d} is not valid. |
| `feature.manifest` | `id_mismatch` | failed | The id in the manifest of {d} differs from its directory name. |
| `feature.manifest` | `default_outside_enum` | failed | An option default of {d} is outside its enum. |
| `feature.options` | `unknown_option` | failed | The Feature {d} does not declare an option that the definition sets. |
| `feature.options` | `wrong_type` | failed | An option of {d} has the wrong type. |
| `feature.options` | `value_outside_enum` | failed | An option of {d} is outside its enum. |
| `feature.dependencies` | `invalid_reference` | failed | A dependsOn entry of {d} is not a valid reference. |
| `feature.dependencies` | `local_missing` | failed | A local dependency of {d} does not exist. |
| `feature.dependencies` | `cycle` | failed | The local dependencies of {d} form a cycle. |
| `feature.adaptation` | `catalog_enum_mismatch` | failed | The versions in lib/catalog.sh and in the manifest of {d} differ, or the manifest has no version enum. |
| `feature.adaptation` | `default_not_listed` | failed | The default version of {d} is not in its version list or differs from the default of lib/catalog.sh. |
| `feature.adaptation` | `digest_missing` | failed | A version of {d} has no pinned digest for an architecture, or lib/catalog.sh names no target. |
| `feature.adaptation` | `digest_malformed` | failed | A pinned digest of {d} is not 64 hexadecimal digits or is the all-zero placeholder. |
| `feature.ownership` | `generated_header` | failed | The copy {d} still carries a generated-file header. |
| `feature.lock` | `lock_missing` | failed | There is no lock file for the registry Features. |
| `feature.lock` | `lock_malformed` | failed | The lock file {d} is not valid. |
| `feature.lock` | `entry_missing` | failed | The lock file has no entry for {d}. |
| `feature.lock` | `entry_stale` | failed | The lock file has an entry for {d} that no Feature selects. |
| `feature.lock` | `digest_mismatch` | failed | The lock entry of {d} differs from the pinned digest. |
| `feature.lock-current` | `digest_changed` | failed | The registry digest of {d} differs from the lock file. |
| `feature.lock-current` | `registry_unreachable` | unavailable | The registry of {d} did not answer. |
| `feature.lock-current` | `registry_auth_required` | unavailable | The registry of {d} needs authentication, which doctor never uses. |
| `assets.mount-sources` | `source_missing` | failed | The mount source {d} does not exist. |
| `audio.delegated` | `delegated` | failed | The audio Feature {d} is selected; audio checks belong to the audio helper. |
| `harness.launch_config_invalid` | `reported` | failed | The harness state reports launch_config_invalid. |
| `harness.harness_invalid_id` | `reported` | failed | The harness state reports harness_invalid_id. |
| `harness.harness_not_in_catalog` | `reported` | failed | The harness state reports harness_not_in_catalog. |
| `harness.launch_requested_not_installed` | `reported` | failed | The harness state reports launch_requested_not_installed. |
| `harness.installed_not_launched` | `reported` | failed | The harness state reports installed_not_launched. |
| `harness.order_entry_disabled` | `reported` | failed | The harness state reports order_entry_disabled. |
| `harness.host_only_no_pane` | `reported` | failed | The harness state reports host_only_no_pane. |
| `harness.version_unsupported` | `reported` | failed | The harness state reports version_unsupported. |
| `harness.home_user_unknown` | `reported` | failed | The harness state reports home_user_unknown. |
| `harness.home_not_persistent` | `reported` | failed | The harness state reports home_not_persistent. |
| `harness.home_not_inspected` | `reported` | failed | The harness state reports home_not_inspected. |
| `harness.home_read_only` | `reported` | failed | The harness state reports home_read_only. |
| `harness.sensitive_request_present` | `reported` | failed | The harness state reports sensitive_request_present. |
| `harness.binary_missing` | `reported` | failed | The harness state reports binary_missing. |
| `harness.binary_not_executable` | `reported` | failed | The harness state reports binary_not_executable. |
| `harness.binary_version_mismatch` | `reported` | failed | The harness state reports binary_version_mismatch. |
| `harness.home_copy_present` | `reported` | failed | The harness state reports home_copy_present. |
| `harness.runtime_endpoint_visible` | `reported` | failed | The harness state reports runtime_endpoint_visible. |
| `workspace.markers` | `marker_missing` | failed | The marker of the Feature {d} is missing. |
| `workspace.markers` | `marker_incompatible` | failed | The marker of the Feature {d} names an incompatible version. |
| `workspace.refresh-pending` | `not_rendered` | failed | The managed files have not been rendered. |
| `feature.installed` | `not_installed` | failed | The selected Feature {d} has no install marker. |
| `diagnostics.resource-pressure` | `threshold_exceeded` | failed | A resource threshold is exceeded: {d}. |
| `runtime.devcontainer-cli` | `missing` | failed | The Dev Container CLI launcher is missing. |
| `runtime.devcontainer-cli` | `version_mismatch` | failed | The Dev Container CLI is not the pinned version. |
| `runtime.engine` | `engine_unreachable` | failed | The container engine does not answer. |
| `runtime.endpoint` | `fingerprint_changed` | failed | The engine endpoint differs from the policy fingerprint. |
| `environment.state` | `ambiguous` | failed | More than one environment matches the project. |
| `environment.drift` | `input_changed` | failed | The environment was built from other inputs than the current definition. |
| `operation.records` | `interrupted` | failed | An interrupted operation {d} is recorded. |
| `credential.source` | `missing` | failed | The credential source {d} does not exist. |
| `credential.source` | `unreadable` | failed | The credential source {d} exists but this user cannot read it. |
| `credential.source` | `unknown` | unavailable | The credential source {d} cannot be seen from here. |
<!-- reasons-table:end -->

## Exit by finding {#exit-by-finding}

The exit code of `aibox doctor` is derived from the findings: the first class that applies in the order 3, 2, 4, 5, 6 wins, and 0 applies where no finding of severity `error` or `warning` failed. A failed error gives the class of its row in the registry table; the reason `unauthorized_source` of `settings.resolve` gives 3. A failed warning gives 6, and so does an explicit selection with `--check` whose result is incomplete. A failed information finding, a skipped finding and, without `--check`, an unavailable or not authorized finding never change the exit code. A timeout gives 124 and an interrupt 130. The tool `check_workspace` or `check_environment` returns the same findings with the outcome `succeeded` and `isError` false.
