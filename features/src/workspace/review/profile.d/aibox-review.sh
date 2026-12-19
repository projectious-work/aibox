# aibox workspace/review: profile hook of workspace-review@v1 (RV-087).
# Interactive login shells only. It exports LG_CONFIG_FILE (the generated lazygit file, then the native path, which is
# always listed) unless the variable is set, and renders a stale generation with a limit of 2 seconds. It prints
# nothing, never fails the shell and sets no other variable (no BROWSER, decision D5). Its file name sorts before
# aibox-tmux.sh, which runs `exec aibox-tmux session`, so the tmux server and every pane inherit the variable.
case "$-" in
  *i*)
    # The hook is read by login shells; where a bash that is not a login shell sources it (the recovery shell) it does nothing.
    if [ -n "${BASH_VERSION-}" ] && ! shopt -q login_shell 2>/dev/null; then
      :
    elif [ -n "${HOME-}" ] && command -v aibox-review >/dev/null 2>&1; then
      if [ -z "${LG_CONFIG_FILE-}" ]; then
        LG_CONFIG_FILE="$HOME/.config/aibox/review/current/lazygit.yml,${XDG_CONFIG_HOME:-$HOME/.config}/lazygit/config.yml"
        export LG_CONFIG_FILE
      fi
      if command -v timeout >/dev/null 2>&1; then
        timeout 2 aibox-review render --if-stale </dev/null >/dev/null 2>&1 || :
      fi
    fi
    ;;
esac
