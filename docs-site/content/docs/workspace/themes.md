---
title: "Themes"
description: "The 37 theme families and 82 variants, modes, variants, emphasis, accessibility and NO_COLOR, and how to choose and change a theme."
weight: 61
---

# Themes

The opt-in Feature `workspace/theme` gives the terminal workspace one colour theme for tmux, the Starship prompt, the shell, Yazi and lnav. It needs the Feature `workspace/terminal`: the theme part is rendered by `aibox refresh`, which needs the marker of `workspace/terminal`; the Feature `workspace/theme` itself installs the helper `aibox-theme`, Starship and the shell init. Without the Feature nothing changes: no theme file, no shell init and no chooser key. The example project [`examples/customized`](https://github.com/projectious-work/aibox/tree/main/examples/customized) selects both Features and the choice `projectious`, mode `dark`, variant `deep`, prompt `powerline-pastel`.

A theme change needs `aibox refresh` inside the container; `aibox refresh` outside it is refused, and the scope `theme` is not offered. See [live versus rebuild](live-versus-rebuild.md) for what applies when.

## Choose a theme {#choose}

In the Dev Container definition, below `customizations.aibox.workspace`:

| Key | Values | Default |
|---|---|---|
| `theme` | a family id from the table below | `gruvbox` |
| `mode` | `auto`, `light`, `dark` | `auto` |
| `variant` | a variant name of the family and mode | the default of the mode |
| `prompt` | one of the [eight presets](prompts.md) | `default` |
| `emphasis` | `auto`, `full`, `standard`, `minimal`, `none` | `auto` |
| `emphasis_overrides` | an object of role name to attributes | none |

`theme` takes a **family id**; a concrete name of the old catalog (such as `ayu-dark`) is not accepted. The **ids** in the [gallery](theme-gallery.md) name the 82 variants (a family plus a mode plus a variant); `aibox-theme choose --theme ID` and the chooser menu take them. `aibox-theme list` prints them, `aibox-theme list --family ID` those of one family.

With the mode `auto` the mode follows the terminal signals that `aibox-tmux session` recorded at its last start or attach: the `COLORFGBG` of the terminal (the last field: 7 and 15 are light, any other integer dark); where it is absent or unknown the mode is `dark`. The recorded signals are applied at the next `aibox refresh`, and not at once: a terminal that changes its colours while the workspace runs changes nothing until you attach again and refresh. With `auto`, a variant that exists only in the other mode selects the default of the effective mode (`variantApplied` is false in the status); with an explicit mode it is refused with `invalid_input`. Where a family has one mode only, that mode applies.

Where the Feature is installed and nothing sets a theme, aibox selects `gruvbox`, mode `auto`, prompt `default` and emphasis `auto`.

## Families and variants {#families}

<!-- families:begin -->
| Family | Dark | Light |
|---|---|---|
| `andromeeda` | `andromeeda` | none |
| `aurora-x` | `aurora-x` | none |
| `ayu` | `ayu-dark`, `ayu-mirage` | `ayu-light` |
| `borland` | `borland-optimized`, `borland-classic` | none |
| `catppuccin` | `catppuccin-mocha`, `catppuccin-frappe`, `catppuccin-macchiato` | `catppuccin-latte` |
| `contrast` | `contrast-dark`, `contrast-dark-max` | `contrast-light`, `contrast-light-max` |
| `contrast-mono` | `contrast-mono-dark`, `contrast-mono-dark-max` | `contrast-mono-light`, `contrast-mono-light-max` |
| `dracula` | `dracula`, `dracula-soft` | none |
| `everforest` | `everforest-dark` | `everforest-light` |
| `github` | `github-dark`, `github-dark-dimmed`, `github-dark-high-contrast` | `github-light`, `github-light-high-contrast` |
| `gruvbox` | `gruvbox-dark` | `gruvbox-light` |
| `houston` | `houston` | none |
| `kanagawa` | `kanagawa-wave`, `kanagawa-dragon` | `kanagawa-lotus` |
| `laserwave` | `laserwave` | none |
| `material` | `material`, `material-darker`, `material-ocean`, `material-palenight` | `material-lighter` |
| `min` | `min-dark` | `min-light` |
| `mono` | `mono-dark` | `mono-light` |
| `monokai` | `monokai` | none |
| `moonlight` | `moonlight` | none |
| `night-owl` | `night-owl` | `night-owl-light` |
| `nord` | `nord` | none |
| `norton` | `norton-optimized`, `norton-classic` | none |
| `one-dark` | `one-dark-pro` | `one-light` |
| `phosphor` | `phosphor-optimized`, `phosphor-classic` | none |
| `plastic` | `plastic` | none |
| `poimandres` | `poimandres` | none |
| `projectious` | `projectious-navy`, `projectious-deep`, `projectious-hc-dark`, `projectious` | `projectious-light`, `projectious-hc-light` |
| `red` | `red` | none |
| `rose-pine` | `rose-pine`, `rose-pine-moon` | `rose-pine-dawn` |
| `slack` | `slack-dark` | `slack-ochin` |
| `snazzy` | none | `snazzy-light` |
| `solarized` | `solarized-dark` | `solarized-light` |
| `synthwave84` | `synthwave-84` | none |
| `tokyo-night` | `tokyo-night`, `tokyo-night-storm` | `tokyo-night-day` |
| `vesper` | `vesper` | none |
| `vitesse` | `vitesse-dark`, `vitesse-black` | `vitesse-light` |
| `vs-code` | `vscode-dark-plus` | `vscode-light-plus` |
<!-- families:end -->

## Change the theme from the keyboard {#chooser}

Where the theme part is rendered, the key `prefix` then `T` opens a menu of themes (`workspace.tmux.theme_switch`): the themes listed in `themes` (default `gruvbox-dark`, `catppuccin-mocha`, `tokyo-night`, `dracula`, `projectious`), the entry **Toggle light/dark** (`include-mode-toggle`), **Restart open yazi and lnav** and Cancel. `enabled`, `prefix-key` (one ASCII letter or digit) and `confirm-restart-tuis` are the other keys; an entry that is not a variant id (a family id such as `synthwave84` is not one), a duplicate, more than 32 entries or a key that another binding uses is refused with `invalid_input` before anything changes. Without the theme part no key is bound and `aibox-tmux keys` says that the chooser needs the Feature `workspace/theme`.

The same actions run on the command line: `aibox-theme choose --theme ID`, `aibox-theme choose --toggle-mode` (flips the effective mode, keeps the family, drops the variant, and refuses a family that lacks the other mode) and `aibox-theme choose --clear`. They write the choice file `$XDG_STATE_HOME/aibox/theme-choice.json` and run `aibox refresh --scope tmux`. A valid choice file wins over `theme`, `mode` and `variant` of the project settings, but not over a setting in an environment file or the process environment. `choose --clear` is the only command that deletes the file; a file that does not validate is ignored and reported, never deleted.

## Emphasis {#emphasis}

Colour is never the only signal. Emphasis decides how much text decoration (bold, italic, dim, underline, strikethrough) the 35 decoration roles carry: `full`, `standard`, `minimal` or `none`. `auto` resolves from the recorded terminal signals: `standard` where `NO_COLOR` is set or italics are unknown or supported, `minimal` where the terminal reports that it cannot show italics; then it is raised to the minimum of the variant. An explicit level below the minimum of the variant is refused with `invalid_input`, and a variant that does not allow `none` refuses it. `emphasis_overrides` sets the attributes of single roles (role names and the five attributes only; anything else is refused) and is clamped to the level.

## Accessibility and NO_COLOR {#accessibility}

Every variant is checked against the floors of the WCAG 2.1 contrast ratio: 7:1 for the foreground, 4.5:1 for text colours, 3:1 for borders and the inactive pane text, and 1.2:1 for the surface step (1.8:1 and 1.4:1 for the selection step in dark and light variants). The [gallery](theme-gallery.md) shows, for each variant, its minimum text ratio, its emphasis minimum and every exception: there are eight, all of them steps between two surfaces of a variant, none of them text.

Three families are made for accessibility. `mono` holds the text slots to 4.5:1 and has the minimum emphasis `standard`. `contrast` keeps its text at 7:1 (`high`) or 12:1 (`max`), and `contrast-mono` does the same without hue; the `max` variants require the emphasis `full` and refuse `none`. The retro families `borland`, `norton` and `phosphor` have optimized variants at 4.5:1 and classic variants that keep their historical low contrast, with the minimum emphasis `standard` (`full` for the classic phosphor). The high-contrast variants of `github` and `projectious` also meet 7:1.

Where `NO_COLOR` is set, the colours of the shell consumers are dropped, `auto` emphasis never resolves below `standard` (so that meaning stays visible through decoration), and an explicit emphasis still wins.

## Settings and refresh {#refresh}

A change of `workspace.theme`, `mode`, `variant`, `prompt`, `emphasis` or `emphasis_overrides` takes hold with `aibox refresh`, see [live versus rebuild](live-versus-rebuild.md). `aibox-theme status` shows the selection and the state of each surface; `aibox-theme show CONSUMER` prints a generated file. The files of the theme part are `tmux/palette.conf`, `tmux/powerkit-theme.sh`, `theme/selection.json`, `theme/starship.toml`, `theme/env.sh`, `theme/chooser.tmux`, `theme/lnav/configs/aibox/theme.json` and `yazi/theme.toml`; aibox substitutes only values of a closed set (catalog colours, ids and enumerated attributes) into them. Themes of Vim, LazyGit, bat, delta and the agent harnesses are not generated in this version.
