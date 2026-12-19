# aibox workspace/review: profile hook of workspace-review@v2 (RV-087, RV-126).
# Interactive login shells only. It renders a stale generation with a limit of 2 seconds (timeout -k 0.5 2) first, then exports
# LG_CONFIG_FILE unless the variable is set: the generated lazygit file, then the native path, each listed only where it is a
# regular file or a link to one now (lazygit 0.66.2 exits 1 for a listed file that is missing, a directory or a dangling
# link); the variable stays unset where neither qualifies. A native file created later applies from the next login shell or
# through `aibox-review lazygit`; a listed native file that is deleted later makes a plain lazygit fail until the next login
# shell. The hook prints nothing, never fails the shell (also where the render hangs or fails) and sets no other variable
# (no BROWSER, decision D5). Its file name sorts before aibox-tmux.sh, which runs `exec aibox-tmux session`, so the tmux
# server and every pane inherit the variable.
case "$-" in
  *i*)
    # The hook is read by login shells; where a bash that is not a login shell sources it (the recovery shell) it does nothing.
    if [ -n "${BASH_VERSION-}" ] && ! shopt -q login_shell 2>/dev/null; then
      :
    elif [ -n "${HOME-}" ] && command -v aibox-review >/dev/null 2>&1; then
      if command -v timeout >/dev/null 2>&1; then
        timeout -k 0.5 2 aibox-review render --if-stale </dev/null >/dev/null 2>&1 || :
      fi
      if [ -z "${LG_CONFIG_FILE-}" ]; then
        _aibox_lg=""
        for _aibox_f in "$HOME/.config/aibox/review/current/lazygit.yml" "${XDG_CONFIG_HOME:-$HOME/.config}/lazygit/config.yml"; do
          if [ -f "$_aibox_f" ]; then
            _aibox_lg="${_aibox_lg:+$_aibox_lg,}$_aibox_f"
          fi
        done
        if [ -n "$_aibox_lg" ]; then
          LG_CONFIG_FILE="$_aibox_lg"
          export LG_CONFIG_FILE
        fi
        unset _aibox_lg _aibox_f
      fi
    fi
    ;;
esac
