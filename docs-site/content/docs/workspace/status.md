---
title: "Header and status"
description: "The two-row header, its modes, the status segments, what each collector reads and which segments use the network."
weight: 20
---

# Header and status

## Modes {#modes}

`workspace.tmux.status.mode` selects `extended` (the default: two status rows), `plain` (one row: session, windows, clock) or `disabled` (`status off`, no plugin). In `extended` the first row shows the session name (the project) and the window list with the current window in reverse video and the attention symbol after each window name, then the segments of `line1-right`; the second row holds the segments of `line2-left` and `line2-right`. The default header shows the project, the active harness (the window name), the branch and status of the repository (the `git` segment, local only) and the attention state. In a client narrower than 100 columns the right sections are hidden, and below 60 columns only the first row shows; both thresholds are fixed.

The header sets no colour of its own, so it is legible in light, dark and low-colour terminals.

## Segments {#segments}

The lists `line1-left`, `line1-right`, `line2-left` and `line2-right` take names from this set; an unknown or duplicate name is refused with `invalid_input` and the list of valid names before anything changes. An explicit list replaces the default list of that line only.

- aibox: `session`, `windows`, `aibox_log`, `aibox_oom`, `aibox_proc`, `aibox_ai`, `aibox_mcp`, `aibox_mig`
- PowerKit: `weather`, `uptime`, `datetime`, `forge`, `git`, `github`, `kubernetes`, `terraform`, `cloud`, `cloudstatus`, `hostname`, `externalip`, `ssh`, `netspeed`, `ping`, `cpu`, `loadavg`, `memory`, `swap`, `disk`, `gpu`
- model providers: `modelstatus_openai`, `modelstatus_anthropic`, `modelstatus_google`, `modelstatus_mistral`, `modelstatus_deepseek`, `modelstatus_cohere`, `modelstatus_xai`, `modelstatus_alibaba`, `modelstatus_aws`, `modelstatus_meta`, `modelstatus_microsoft`, `modelstatus_minimax`, `modelstatus_moonshot`, `modelstatus_nvidia`, `modelstatus_xiaomi`, `modelstatus_zai`

The segments `aibox_mcp` and `aibox_mig` are in the default list only where the definition selects processkit.

## Collectors {#collectors}

The aibox segments show what `aibox-status --plugin-json NAME` prints: one JSON object with `name`, `value`, `health`, `icon` and `degraded`, built from bounded direct reads of the cgroup and `/proc` of this container and of the log files `aibox.log` and `session.log`. A value that cannot be read, including a log file that does not exist, is shown as `unavailable` and never as `0`. `aibox-status` finishes within 2 seconds, reads at most 4096 `/proc` entries and 64 KiB per file, runs no external program and writes only its output. A value taken from a file, a process name or a provider is stripped of control characters, cut at 64 characters and never read as tmux format text.

| Segment | Shows | Health |
|---|---|---|
| `aibox_log` | count of error and warning events of aibox.log and session.log since the session started (window: the shorter of uptime and 24 hours); unavailable where neither file exists | `ok`, `info`, `warning` or `error` |
| `aibox_oom` | container OOM kill count from memory.events | `ok`, `info`, `warning` or `error` |
| `aibox_proc` | process and thread counts from /proc | `ok`, `info`, `warning` or `error` |
| `aibox_ai` | count of agent process families (the harness binaries of the catalog) running in the container | `ok`, `info`, `warning` or `error` |
| `aibox_mcp` | processkit MCP server health (processkit only) | `ok`, `info`, `warning` or `error` |
| `aibox_mig` | pending migration count (processkit only) | `ok`, `info`, `warning` or `error` |

## Network segments {#network-segments}

Only these segments open a network connection. Each is off by default (the elements `weather`, `external-ip` and `ping` default to false in v1, a change from v0) and opens no connection while it is off. Every other default segment reads local state only.

| Segment | Opens a connection to |
|---|---|
| `weather` | external weather service |
| `externalip` | external IP service |
| `ping` | ping target |
| `github` | GitHub API |
| `cloudstatus` | cloud status pages |
| `modelstatus_*` | status-url of the provider |

## Model provider status {#model-provider-status}

Provider status is off by default (`model_providers.enabled` false). With it on, aibox polls only the `status-url` of each provider, at most once per `cache-ttl-seconds` (300) and `timeout-seconds` (3) per provider, and shows `unknown` for a provider whose poll failed, never `ok`. The default URLs are those of v0:

- `openai`: `https://status.openai.com/api/v2/summary.json`
- `anthropic`: `https://status.claude.com/api/v2/summary.json`
- `google`: `https://status.cloud.google.com/incidents.json`
- `mistral`: `https://status.mistral.ai/api/v2/summary.json`
- `deepseek`: `https://status.deepseek.com/api/v2/summary.json`
- `cohere`: `https://status.cohere.com/api/v2/summary.json`
- `xai`: no default URL (no poll; shows `unknown`)
- `alibaba`: no default URL (no poll; shows `unknown`)
- `aws`: no default URL (no poll; shows `unknown`)
- `meta`: no default URL (no poll; shows `unknown`)
- `microsoft`: no default URL (no poll; shows `unknown`)
- `minimax`: no default URL (no poll; shows `unknown`)
- `moonshot`: no default URL (no poll; shows `unknown`)
- `nvidia`: no default URL (no poll; shows `unknown`)
- `xiaomi`: no default URL (no poll; shows `unknown`)
- `zai`: no default URL (no poll; shows `unknown`)

Quota polling (`show-quota`) and admin-usage rollups (`show-admin-usage`, only with `admin-usage-enabled`) are off by default. They read a credential only from the environment variable that `quota-api-key-env` or `admin-api-key-env` names, never write the value anywhere and show `unavailable` with no number where the provider gives none.

## Settings {#settings}

The column **Effect** tells you when a change takes hold. **live**: `aibox refresh` (or the key `R`, which runs `aibox-tmux reload`) applies it to the running session without killing any pane. **new session**: it changes only what a newly created session is built from; `aibox refresh` reports `sessionRestartRequired` and the running session keeps its layout until you switch it yourself. **rebuild**: it needs a rebuild of the container; no setting of this version needs one. **not applied in v1**: the setting is validated and carried, and a later version uses it.

| Setting | Effect | Default | What it changes |
|---|---|---|---|
| `workspace.tmux.status.elements.aibox` | live | `true` | membership in @powerkit_plugins: aibox |
| `workspace.tmux.status.elements.aibox-metrics.ai` | live | `true` | membership in @powerkit_plugins: aibox_ai |
| `workspace.tmux.status.elements.aibox-metrics.log` | live | `true` | membership in @powerkit_plugins: aibox_log |
| `workspace.tmux.status.elements.aibox-metrics.mcp` | live | `true` | membership in @powerkit_plugins: aibox_mcp |
| `workspace.tmux.status.elements.aibox-metrics.mig` | live | `true` | membership in @powerkit_plugins: aibox_mig |
| `workspace.tmux.status.elements.aibox-metrics.oom` | live | `true` | membership in @powerkit_plugins: aibox_oom |
| `workspace.tmux.status.elements.aibox-metrics.proc` | live | `true` | membership in @powerkit_plugins: aibox_proc |
| `workspace.tmux.status.elements.cloud` | live | `true` | membership in @powerkit_plugins: cloud |
| `workspace.tmux.status.elements.cloudstatus` | live | `false` | membership in @powerkit_plugins: cloudstatus |
| `workspace.tmux.status.elements.cpu` | live | `true` | membership in @powerkit_plugins: cpu |
| `workspace.tmux.status.elements.datetime` | live | `true` | membership in @powerkit_plugins: datetime |
| `workspace.tmux.status.elements.disk` | live | `true` | membership in @powerkit_plugins: disk |
| `workspace.tmux.status.elements.external-ip` | live | `false` | membership in @powerkit_plugins: externalip |
| `workspace.tmux.status.elements.forge` | live | `true` | membership in @powerkit_plugins: forge |
| `workspace.tmux.status.elements.git` | live | `true` | membership in @powerkit_plugins: git |
| `workspace.tmux.status.elements.github` | live | `false` | membership in @powerkit_plugins: github |
| `workspace.tmux.status.elements.gpu` | live | `true` | membership in @powerkit_plugins: gpu |
| `workspace.tmux.status.elements.hostname` | live | `true` | membership in @powerkit_plugins: hostname |
| `workspace.tmux.status.elements.kubernetes` | live | `true` | membership in @powerkit_plugins: kubernetes |
| `workspace.tmux.status.elements.loadavg` | live | `true` | membership in @powerkit_plugins: loadavg |
| `workspace.tmux.status.elements.mem` | live | `true` | membership in @powerkit_plugins: memory |
| `workspace.tmux.status.elements.netspeed` | live | `true` | membership in @powerkit_plugins: netspeed |
| `workspace.tmux.status.elements.ping` | live | `false` | membership in @powerkit_plugins: ping |
| `workspace.tmux.status.elements.ssh` | live | `true` | membership in @powerkit_plugins: ssh |
| `workspace.tmux.status.elements.swap` | live | `true` | membership in @powerkit_plugins: swap |
| `workspace.tmux.status.elements.terraform` | live | `true` | membership in @powerkit_plugins: terraform |
| `workspace.tmux.status.elements.uptime` | live | `true` | membership in @powerkit_plugins: uptime |
| `workspace.tmux.status.elements.weather` | live | `false` | membership in @powerkit_plugins: weather |
| `workspace.tmux.status.forge.github-hosts` | live | `["github.com"]` | @powerkit_plugin_forge_github_hosts |
| `workspace.tmux.status.labels.aibox-ai` | live | plugin default | @powerkit_plugin_aibox_ai_label |
| `workspace.tmux.status.labels.aibox-log` | live | plugin default | @powerkit_plugin_aibox_log_label |
| `workspace.tmux.status.labels.aibox-mcp` | live | plugin default | @powerkit_plugin_aibox_mcp_label |
| `workspace.tmux.status.labels.aibox-mig` | live | plugin default | @powerkit_plugin_aibox_mig_label |
| `workspace.tmux.status.labels.aibox-oom` | live | plugin default | @powerkit_plugin_aibox_oom_label |
| `workspace.tmux.status.labels.aibox-proc` | live | plugin default | @powerkit_plugin_aibox_proc_label |
| `workspace.tmux.status.labels.cloud` | live | plugin default | @powerkit_plugin_cloud_icon |
| `workspace.tmux.status.labels.cloud-aws` | live | plugin default | @powerkit_plugin_cloud_icon_aws |
| `workspace.tmux.status.labels.cloud-azure` | live | plugin default | @powerkit_plugin_cloud_icon_azure |
| `workspace.tmux.status.labels.cloud-gcp` | live | plugin default | @powerkit_plugin_cloud_icon_gcp |
| `workspace.tmux.status.labels.cloud-multi` | live | plugin default | @powerkit_plugin_cloud_icon_multi |
| `workspace.tmux.status.labels.kubernetes` | live | plugin default | @powerkit_plugin_kubernetes_icon |
| `workspace.tmux.status.labels.netspeed` | live | plugin default | @powerkit_plugin_netspeed_icon |
| `workspace.tmux.status.labels.netspeed-download` | live | plugin default | @powerkit_plugin_netspeed_icon_download |
| `workspace.tmux.status.labels.netspeed-upload` | live | plugin default | @powerkit_plugin_netspeed_icon_upload |
| `workspace.tmux.status.labels.uptime` | live | plugin default | @powerkit_plugin_uptime_icon |
| `workspace.tmux.status.layout.line1-left` | live | default segment list | @powerkit_line1_left, status-format |
| `workspace.tmux.status.layout.line1-right` | live | default segment list | @powerkit_line1_right, status-format |
| `workspace.tmux.status.layout.line2-left` | live | default segment list | @powerkit_line2_left, status-format |
| `workspace.tmux.status.layout.line2-right` | live | default segment list | @powerkit_line2_right, status-format |
| `workspace.tmux.status.mode` | live | `"extended"` | status, status-interval, status-format |
| `workspace.tmux.status.model_providers.admin-usage-enabled` | live | `false` | admin usage rollup in aibox-status (TW-117) |
| `workspace.tmux.status.model_providers.cache-ttl-seconds` | live | `300` | @powerkit_plugin_modelstatus_<p>_cache_ttl |
| `workspace.tmux.status.model_providers.enabled` | live | `false` | segment membership modelstatus_<provider> |
| `workspace.tmux.status.model_providers.providers[].admin-api-key-env` | live | none | read by aibox-status: the name of the environment variable that holds the admin key; no fallback (TW-117, F48-b) |
| `workspace.tmux.status.model_providers.providers[].agent-binaries` | live | per provider: anthropic claude, openai codex, google gemini, mistral mistral, deepseek deepseek, cohere cohere, xai grok and xai, microsoft copilot, others none | @powerkit_plugin_modelstatus_<p>_agent_binaries: process names counted as running agents of the provider for the segment count |
| `workspace.tmux.status.model_providers.providers[].checks` | live | `["overall", "models", "harness"]` | @powerkit_plugin_modelstatus_<p>_checks: which of overall, models, harness are polled; the worst status wins (outage over degraded over unknown over ok) |
| `workspace.tmux.status.model_providers.providers[].harness-components` | live | per provider default of status.providers.defaults | @powerkit_plugin_modelstatus_<p>_harness_components: component-name filter of the harness check; empty means all |
| `workspace.tmux.status.model_providers.providers[].label` | live | per provider default of status.providers.defaults (v0 config.rs default_model_provider_status_providers) | @powerkit_plugin_modelstatus_<p>_label: the short header of the segment |
| `workspace.tmux.status.model_providers.providers[].model-components` | live | per provider default of status.providers.defaults | @powerkit_plugin_modelstatus_<p>_model_components: component-name filter of the models check; empty means all |
| `workspace.tmux.status.model_providers.providers[].overall-components` | live | `[]` | @powerkit_plugin_modelstatus_<p>_overall_components: component-name filter of the overall check; empty means all |
| `workspace.tmux.status.model_providers.providers[].provider` | live | none (required) | provider ID of the entry, one of the 16 of status.providers (TW-116); selects the segment modelstatus_<provider> and the suffix <p> of the options below; required, unique within the list |
| `workspace.tmux.status.model_providers.providers[].quota-api-key-env` | live | none | read by aibox-status: the name of the environment variable that holds the quota key; no fallback to a standard variable (TW-117, F48-b) |
| `workspace.tmux.status.model_providers.providers[].quota-window` | live | `"tokens"` | @powerkit_plugin_modelstatus_<p>_quota_window: the rate-limit dimension shown by aibox-status, tokens or requests |
| `workspace.tmux.status.model_providers.providers[].show-admin-usage` | live | `false` | read by aibox-status: the month's usage rollup; effective only with model_providers.admin-usage-enabled (TW-117) |
| `workspace.tmux.status.model_providers.providers[].show-agent-count` | live | `true` | @powerkit_plugin_modelstatus_<p>_show_agent_count: show the count of running agents next to the provider |
| `workspace.tmux.status.model_providers.providers[].show-quota` | live | `false` | read by aibox-status, no tmux option: poll the provider quota (TW-117); off unless true |
| `workspace.tmux.status.model_providers.providers[].status-url` | live | per provider default of status.providers.defaults (fixtures/status/provider-urls.json) | @powerkit_plugin_modelstatus_<p>_status_url: the JSON status endpoint polled (TW-116) |
| `workspace.tmux.status.model_providers.show-glyph-when-ok` | live | `false` | @powerkit_plugin_modelstatus_<p>_show_glyph_when_ok and _show_ok |
| `workspace.tmux.status.model_providers.show-ok` | live | `false` | @powerkit_plugin_modelstatus_<p>_show_ok and _show_glyph_when_ok (alias) |
| `workspace.tmux.status.model_providers.timeout-seconds` | live | `3` | @powerkit_plugin_modelstatus_<p>_timeout |
| `workspace.tmux.status.refresh.aibox-metrics-cache-ttl-seconds` | live | `30` | @powerkit_plugin_aibox_*_cache_ttl |
| `workspace.tmux.status.refresh.cloud-cache-ttl-seconds` | live | `120` | @powerkit_plugin_cloud_cache_ttl |
| `workspace.tmux.status.refresh.github-cache-ttl-seconds` | live | `120` | @powerkit_plugin_forge and github_cache_ttl |
| `workspace.tmux.status.refresh.interval-seconds` | live | `15` | status-interval, @powerkit_status_interval |
| `workspace.tmux.status.refresh.kubernetes-cache-ttl-seconds` | live | `120` | @powerkit_plugin_kubernetes_cache_ttl |
| `workspace.tmux.status.refresh.netspeed-cache-ttl-seconds` | live | `10` | @powerkit_plugin_netspeed_cache_ttl |
| `workspace.tmux.status.separators.edge-style` | live | `"rounded"` | @powerkit_edge_separator_style |
| `workspace.tmux.status.separators.elements-spacing` | live | `"both"` | @powerkit_elements_spacing |
| `workspace.tmux.status.separators.style` | live | `"rounded"` | @powerkit_separator_style |
