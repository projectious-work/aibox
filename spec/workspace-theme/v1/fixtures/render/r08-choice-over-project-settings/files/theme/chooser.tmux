display-menu -T "#[align=centre]Theme" -x C -y C \
  "gruvbox dark" g "run-shell -b 'aibox-theme choose --theme gruvbox-dark'" \
  "catppuccin mocha" c "run-shell -b 'aibox-theme choose --theme catppuccin-mocha'" \
  "tokyo night" t "run-shell -b 'aibox-theme choose --theme tokyo-night'" \
  "dracula" d "run-shell -b 'aibox-theme choose --theme dracula'" \
  "projectious" p "run-shell -b 'aibox-theme choose --theme projectious'" \
  "" \
  "Toggle light/dark" l "run-shell -b 'aibox-theme choose --toggle-mode'" \
  "" \
  "Restart open yazi and lnav" R "run-shell -b 'aibox-theme restart-tools --confirm true'" \
  "" \
  "Cancel" q ""
