#!/usr/bin/env bash
# J-OI-32 / J-OI-33 helper, run INSIDE the disposable V1-09 host VM while the host run waits at the
# "a real client" step (start it from the Mac with tests/acceptance/v1-09/client-in-vm.sh codex|claude).
#
#   tests/acceptance/v1-09/host-client.sh codex|claude [--interactive]
#
# It installs the current client with the run's pinned Node into ~/.aibox-v109-clients (nothing system wide),
# logs in where the client is not logged in yet (you complete the login; the VM is deleted after the run),
# registers exactly the two documented MCP servers
#     aibox mcp serve --context knowledge
#     aibox mcp serve --context local
# and puts the run's recording relay first on PATH for the client process only. Then it sends the four prompts of
# the journey, one client invocation each, and prints the client version for the harness question. With
# --interactive it starts the client instead and you type the four prompts yourself (the fallback when a client's
# non-interactive flags changed). The relay records only booleans, counts and the protocol version.
set -euo pipefail

name="${1:-}"; mode="${2:-auto}"
case "$name" in codex|claude) ;; *) echo "usage: $0 codex|claude [--interactive]" >&2; exit 2 ;; esac
die() { echo "host-client: $*" >&2; exit 1; }

relay="${AIBOX_V109_RELAY:-$(ls -dt /tmp/aibox-v109-*/relay-bin 2>/dev/null | head -1 || true)}"
[ -n "$relay" ] && [ -x "$relay/aibox" ] || die "no relay found under /tmp/aibox-v109-*/relay-bin: wait until the run prints the J-OI-32/J-OI-33 instructions"
nodebin="${AIBOX_V109_NODE_BIN:-$(ls -dt "$HOME"/evidence/*/tools/node/bin 2>/dev/null | head -1 || true)}"
[ -n "$nodebin" ] && [ -x "$nodebin/node" ] || die "the run's pinned Node was not found under ~/evidence/*/tools/node/bin"

prefix="$HOME/.aibox-v109-clients"
export PATH="$prefix/bin:$nodebin:$PATH"
pkg=$([ "$name" = codex ] && echo "@openai/codex" || echo "@anthropic-ai/claude-code")
if ! command -v "$name" >/dev/null 2>&1; then
  echo "== installing $pkg (current release) into $prefix"
  npm install -g --prefix "$prefix" --no-fund --no-audit "$pkg" >/dev/null
fi
version=$("$name" --version 2>/dev/null | head -1 | grep -oE '[0-9]+\.[0-9]+[0-9A-Za-z.+-]*' | head -1 || true)
[ -z "${AIBOX_V109_VERSION_FILE:-}" ] || printf '%s\n' "$version" >"$AIBOX_V109_VERSION_FILE"

# The clients run from the repository clone, so that examples/minimal resolves.
cd "$HOME/aibox"
cfg=$(mktemp -d "${TMPDIR:-/tmp}/aibox-v109-client.XXXXXX")
P1="List the aibox guide topics."
P2="Read one guide."
P3="Read one template."
P4="Call inspect_workspace for examples/minimal."
hint="Use only the aibox MCP servers (their tools and resources) to answer; do not read files or run commands. "

if [ "$name" = claude ]; then
  cat >"$cfg/mcp.json" <<'EOF'
{"mcpServers": {
  "aibox_knowledge": {"command": "aibox", "args": ["mcp", "serve", "--context", "knowledge"]},
  "aibox_local": {"command": "aibox", "args": ["mcp", "serve", "--context", "local"]}}}
EOF
  if ! timeout --foreground 120 claude -p "Reply with the single word ok." </dev/null >/dev/null 2>&1; then
    echo
    echo "== Claude starts now. If it asks you to log in, type  /login  (with the slash) and finish the login in"
    echo "   your browser. Then type  /exit  (with the slash). If it is already logged in, just type  /exit ."
    claude || true
  fi
  run() {
    PATH="$relay:$PATH" timeout --foreground 600 claude -p "$hint$1" --mcp-config "$cfg/mcp.json" --strict-mcp-config \
      --allowedTools "mcp__aibox_knowledge" "mcp__aibox_local" "mcp__aibox_local__inspect_workspace" \
      "ListMcpResourcesTool" "ReadMcpResourceTool" "ToolSearch" </dev/null
  }
  interactive() { PATH="$relay:$PATH" claude --mcp-config "$cfg/mcp.json" --strict-mcp-config; }
else
  codex login status >/dev/null 2>&1 || { echo "== Codex is not logged in: complete the device login below."; codex login --device-auth; }
  copts=(-c 'mcp_servers.aibox_knowledge.command="aibox"' -c 'mcp_servers.aibox_knowledge.args=["mcp","serve","--context","knowledge"]'
         -c 'mcp_servers.aibox_local.command="aibox"' -c 'mcp_servers.aibox_local.args=["mcp","serve","--context","local"]')
  run() { PATH="$relay:$PATH" timeout --foreground 600 codex exec --skip-git-repo-check --sandbox read-only -c 'approval_policy="never"' "${copts[@]}" "$hint$1" </dev/null; }
  interactive() { PATH="$relay:$PATH" codex "${copts[@]}"; }
fi

if [ "$mode" = "--interactive" ]; then
  printf '== Type these four prompts, one after the other, then quit the client:\n  1. %s\n  2. %s\n  3. %s\n  4. %s\n' "$P1" "$P2" "$P3" "$P4"
  interactive
else
  n=0
  for p in "$P1" "$P2" "$P3" "$P4"; do
    n=$((n + 1)); echo; echo "== prompt $n: $p"
    run "$p" || echo "!! the client failed on prompt $n; rerun with --interactive and type the prompts yourself"
  done
fi
echo
if [ -n "${AIBOX_V109_VERSION_FILE:-}" ]; then
  echo "== $name finished (version ${version:-unknown}). The run continues."
else
  echo "== Done. Go back to the run's terminal, press ENTER, and answer:"
  echo "   version: ${version:-<see '$name --version'>}"
  echo "   started by you with the two documented commands: yes"
fi
