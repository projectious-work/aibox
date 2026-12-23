#!/usr/bin/env bash
# =============================================================================
# Mock podman binary for E2E testing
# =============================================================================
# Logs all invocations to $MOCK_LOG_FILE and returns canned responses.
# Place on PATH before the real podman binary to intercept calls.
#
# Environment variables:
#   MOCK_LOG_FILE          — Path to log file (required)
#   MOCK_FAIL_COMMAND      — If set, fail when this subcommand is invoked
#   MOCK_CONTAINER_STATE   — State to return for status inspect (default: "running")
#   MOCK_CONTAINER_VERSION — Value to return for aibox.version label inspect (default: "")
#   MOCK_CONTAINER_PROJECT — Value to return for compose project label inspect (default: "")
#   MOCK_PROJECT_CONTAINERS — Newline-delimited container names returned by ps
#   MOCK_CONTAINERS_DIR    — If set, only the containers described there exist:
#                            one directory each with the files labels (JSON),
#                            mounts (JSON) and project; a container's id is
#                            "id-" and its name
#   MOCK_ON_DOWN           — With the above: script to run on `compose down`
# =============================================================================

set -euo pipefail

LOG="${MOCK_LOG_FILE:?MOCK_LOG_FILE must be set}"
FAIL_CMD="${MOCK_FAIL_COMMAND:-}"
STATE="${MOCK_CONTAINER_STATE:-running}"

# Log the full invocation
echo "podman $*" >> "$LOG"

# Check if this command should fail
if [[ -n "$FAIL_CMD" ]]; then
    JOINED="$*"
    if [[ "$JOINED" == *"$FAIL_CMD"* ]]; then
        echo "mock-podman: simulated failure for '$FAIL_CMD'" >&2
        exit 1
    fi
fi

# A described set of containers, each with its own facts.
if [[ -n "${MOCK_CONTAINERS_DIR:-}" ]]; then
    case "${1:-}" in
        inspect)
            wanted="${!#}"
            wanted="${wanted#id-}"
            target="$MOCK_CONTAINERS_DIR/$wanted"
            [[ -d "$target" ]] || { echo "Error: No such object: $wanted" >&2; exit 1; }
            case "$3" in
                *"json .Config.Labels"*)
                    [[ "$3" != *".Id"* ]] || printf 'id-%s\t' "$wanted"
                    cat "$target/labels"
                    echo
                    ;;
                *".Mounts"*) cat "$target/mounts" ;;
                *"com.docker.compose.project"*) cat "$target/project" ;;
                *"Labels"*) echo "" ;;
                *) echo "$STATE" ;;
            esac
            exit 0
            ;;
        compose)
            if [[ -n "${MOCK_ON_DOWN:-}" && "$* " == *" down "* ]]; then
                bash "$MOCK_ON_DOWN"
            fi
            ;;
        ps)
            for target in "$MOCK_CONTAINERS_DIR"/*/; do
                if [[ -f "$target/project" && "$* " == *"com.docker.compose.project=$(cat "$target/project") "* ]]; then
                    basename "$target"
                fi
            done
            exit 0
            ;;
    esac
fi

# Route by subcommand
case "${1:-}" in
    info)
        echo '{"version":{"Version":"mock-5.0.0"}}'
        exit 0
        ;;
    inspect)
        shift
        TARGET="${!#}"
        # Parse --format <value> properly so we can route by format string.
        FORMAT=""
        while [[ $# -gt 0 ]]; do
            case "${1:-}" in
                --format)
                    FORMAT="${2:-}"
                    shift 2
                    ;;
                --*)
                    shift
                    ;;
                *)
                    # Container name — mock ignores it (responds to all names)
                    shift
                    ;;
            esac
        done

        if [[ "$STATE" == "missing" ]]; then
            echo "Error: no such container unknown" >&2
            exit 1
        fi

        # Route by format: label queries return their specific mocked label;
        # state queries return MOCK_CONTAINER_STATE.
        if [[ "$FORMAT" == *"json .Config.Labels"* ]]; then
            # A container of the project in the current directory.
            printf '%s\t{"com.docker.compose.project":"%s","com.docker.compose.project.working_dir":"%s/.devcontainer"}\n' \
                "$TARGET" "${MOCK_CONTAINER_PROJECT:-}" "$PWD"
        elif [[ "$FORMAT" == *"com.docker.compose.project"* ]]; then
            echo "${MOCK_CONTAINER_PROJECT:-}"
        elif [[ "$FORMAT" == *"aibox.version"* ]]; then
            echo "${MOCK_CONTAINER_VERSION:-}"
        else
            echo "$STATE"
        fi
        exit 0
        ;;
    ps)
        if [[ -n "${MOCK_PROJECT_CONTAINERS:-}" ]]; then
            printf '%s\n' "${MOCK_PROJECT_CONTAINERS}"
        fi
        exit 0
        ;;
    compose)
        shift
        case "${1:-}" in
            build)
                echo "mock-podman: compose build completed"
                exit 0
                ;;
            up)
                echo "mock-podman: compose up completed"
                exit 0
                ;;
            stop)
                echo "mock-podman: compose stop completed"
                exit 0
                ;;
            down)
                echo "mock-podman: compose down completed"
                exit 0
                ;;
            *)
                echo "mock-podman: compose $* (unhandled)" >&2
                exit 0
                ;;
        esac
        ;;
    exec)
        echo "mock-podman: exec (noop)"
        exit 0
        ;;
    rm)
        echo "mock-podman: rm completed"
        exit 0
        ;;
    stop)
        echo "mock-podman: stop completed"
        exit 0
        ;;
    *)
        echo "mock-podman: $* (unhandled)" >&2
        exit 0
        ;;
esac
