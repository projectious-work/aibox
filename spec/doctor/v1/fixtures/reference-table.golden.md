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
| `feature.options` | error | local, operator | 2 | `features` |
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
