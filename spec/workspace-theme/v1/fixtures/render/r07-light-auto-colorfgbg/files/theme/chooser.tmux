display-menu -T "#[align=centre]Theme" -x C -y C \
  "nord" n "run-shell -b 'aibox-theme choose --theme nord'" \
  "solarized light" s "run-shell -b 'aibox-theme choose --theme solarized-light'" \
  "" \
  "Restart open yazi and lnav" R "run-shell -b 'aibox-theme restart-tools --confirm false'" \
  "" \
  "Cancel" q ""
