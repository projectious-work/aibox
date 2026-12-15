#!/usr/bin/env bash
# PowerKit plugin: aibox_log segment (terminal-workspace@v1 TW-112).
#
# Renders the value of `aibox-status --plugin-json aibox_log` as one PowerKit
# segment. The helper prints one JSON object with the members name, value,
# health, icon and degraded; every value is a string and a value that cannot
# be read is the string "unavailable", never a guessed number (TW-113).
# The plugin runs no other program and opens no network connection.
# Installed read-only below <assetRoot>/tmux/powerkit-plugins/.

POWERKIT_ROOT="${POWERKIT_ROOT:-$(cd "$(dirname "${BASH_SOURCE[0]}")/../plugins/tmux-powerkit" && pwd)}"
. "${POWERKIT_ROOT}/src/contract/plugin_contract.sh"

plugin_get_metadata() {
    metadata_set "id" "aibox_log"
    metadata_set "name" "aibox_log"
    metadata_set "description" "aibox log metric: error and warning events of aibox.log and session.log"
}

plugin_declare_options() {
    declare_option "label" "string" "" "Segment label (empty: the plugin default)"
    declare_option "cache_ttl" "number" "30" "Cache duration in seconds"
}

json_value() {
    sed -n "s/.*\"$1\":\"\([^\"]*\)\".*/\1/p"
}

plugin_collect() {
    local json
    json="$(aibox-status --plugin-json aibox_log 2>/dev/null)" || json=""
    plugin_data_set "value" "$(printf '%s' "${json}" | json_value value)"
    plugin_data_set "health" "$(printf '%s' "${json}" | json_value health)"
    plugin_data_set "icon" "$(printf '%s' "${json}" | json_value icon)"
}

plugin_get_content_type() { printf 'dynamic'; }
plugin_get_presence()     { printf 'always'; }
plugin_get_state()        { printf 'active'; }

plugin_get_health() {
    case "$(plugin_data_get health)" in
        ok|info|warning|error) plugin_data_get health ;;
        *) printf 'ok' ;;
    esac
}

plugin_get_context() { printf 'runtime'; }

plugin_get_icon() {
    local label
    label="$(get_option "label")"
    printf '%s' "${label:-$(plugin_data_get icon)}"
}

plugin_render() {
    local value
    value="$(plugin_data_get value)"
    printf '%s' "${value:-unavailable}"
}
