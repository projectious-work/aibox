# aibox workspace/terminal: entry into the tmux workspace (terminal-workspace@v3 TW-021).
# profile.d is read by login shells only, so the bash that `aibox attach` runs is never affected.
# YAZI_CONFIG_HOME is exported before the exec (TW-291). Opt out with AIBOX_TMUX_AUTOSTART=0. Does and prints nothing unless the shell is interactive,
# has standard input and output on a terminal, runs outside tmux and finds aibox-tmux.
case "$-" in
  *i*)
    if [ -t 0 ] && [ -t 1 ] && [ -z "${TMUX-}" ] && [ "${AIBOX_TMUX_AUTOSTART-}" != 0 ] \
      && command -v aibox-tmux >/dev/null 2>&1; then
      # TW-291: Yazi reads the generation's yazi directory (theme and preview parts) unless the user keeps a
      # native directory of their own; the variable names the directory even before the generation exists.
      __aibox_cfg="${XDG_CONFIG_HOME:-$HOME/.config}"
      if [ ! -d "$__aibox_cfg/yazi" ]; then
        YAZI_CONFIG_HOME="$__aibox_cfg/aibox/generated/current/yazi"
        export YAZI_CONFIG_HOME
      fi
      unset __aibox_cfg
      exec aibox-tmux session
    fi
    ;;
esac
