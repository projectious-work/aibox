# aibox workspace/terminal: entry into the tmux workspace (terminal-workspace@v1 TW-021).
# profile.d is read by login shells only, so the bash that `aibox attach` runs is never affected.
# Opt out with AIBOX_TMUX_AUTOSTART=0. Does and prints nothing unless the shell is interactive,
# has standard input and output on a terminal, runs outside tmux and finds aibox-tmux.
case "$-" in
  *i*)
    if [ -t 0 ] && [ -t 1 ] && [ -z "${TMUX-}" ] && [ "${AIBOX_TMUX_AUTOSTART-}" != 0 ] \
      && command -v aibox-tmux >/dev/null 2>&1; then
      exec aibox-tmux session
    fi
    ;;
esac
