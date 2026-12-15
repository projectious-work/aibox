display-menu -T "#[align=centre]Theme" -x C -y C \
  "red" r "run-shell -b 'aibox-theme choose --theme red'" \
  "rose pine" o "run-shell -b 'aibox-theme choose --theme rose-pine'" \
  "rose pine moon" s "run-shell -b 'aibox-theme choose --theme rose-pine-moon'" \
  "rose pine dawn" e "run-shell -b 'aibox-theme choose --theme rose-pine-dawn'" \
  "" \
  "Toggle light/dark" l "run-shell -b 'aibox-theme choose --toggle-mode'" \
  "" \
  "Restart open yazi and lnav" R "run-shell -b 'aibox-theme restart-tools --confirm true'" \
  "" \
  "Cancel" q ""
