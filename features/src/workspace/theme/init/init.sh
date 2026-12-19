# aibox workspace/theme: the shell init (workspace-theme@v1 TH-054, TH-072, TH-103).
#
# Sourced by /etc/profile.d/aibox-theme.sh (login shells) and by the marked block of /etc/bash.bashrc (a bash pane of the
# aibox tmux server, where TMUX is set). It acts only in an interactive bash with a terminal on standard input and output,
# once per shell, prints nothing and starts neither tmux nor any network access. AIBOX_THEME_AUTOLOAD=0 turns it off.
# The guard AIBOX_THEME_INIT_DONE is a shell variable that is not exported, so children and panes do not inherit it.
case "$-" in
  *i*)
    if [ -n "${BASH_VERSION-}" ] && [ -t 0 ] && [ -t 1 ] && [ "${AIBOX_THEME_AUTOLOAD-}" != 0 ] && [ -z "${AIBOX_THEME_INIT_DONE-}" ]; then
      AIBOX_THEME_INIT_DONE=1
      # At each prompt: where generated/current points to another generation than at the last look, source theme/env.sh
      # once. A missing link or file does nothing; the exit status of the last command is kept; no key is sent to a pane.
      __aibox_theme_sync() {
        local rc=$? gen="${XDG_CONFIG_HOME:-$HOME/.config}/aibox/generated" seen
        seen=$(readlink "$gen/current" 2>/dev/null) || return $rc
        [ "$seen" = "${__aibox_theme_seen-}" ] && return $rc
        __aibox_theme_seen=$seen
        if [ -f "$gen/current/theme/env.sh" ] && [ -r "$gen/current/theme/env.sh" ]; then
          . "$gen/current/theme/env.sh" >/dev/null 2>&1 || :
        fi
        return $rc
      }
      __aibox_theme_sync
      case "$(declare -p PROMPT_COMMAND 2>/dev/null)" in
        "declare -a"*) PROMPT_COMMAND=(__aibox_theme_sync "${PROMPT_COMMAND[@]}") ;;
        *) PROMPT_COMMAND="__aibox_theme_sync${PROMPT_COMMAND:+;$PROMPT_COMMAND}" ;;
      esac
      # Starship's own prompt init: once per shell, where Starship runs and has a configuration (the generated file by
      # STARSHIP_CONFIG, or the native starship.toml). An error of the init is ignored.
      if command -v starship >/dev/null 2>&1 \
        && { [ -n "${STARSHIP_CONFIG-}" ] || [ -f "${XDG_CONFIG_HOME:-$HOME/.config}/starship.toml" ]; }; then
        eval "$(starship init bash 2>/dev/null)" 2>/dev/null || :
      fi
    fi
    ;;
esac
