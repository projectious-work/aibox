---
title: "Prompts"
description: "The eight Starship prompt presets of the theme Feature, their font class, the Nerd Font note and how to choose one."
weight: 63
---

# Prompts

The Feature `workspace/theme` installs [Starship](https://starship.rs) and generates its configuration from the selected theme. The preset sets the shape of the prompt; the theme sets its colours. Choose it with `customizations.aibox.workspace.prompt` in the Dev Container definition (default `default`), then run `aibox refresh`; the next prompt of a shell that runs the init uses it ([live versus rebuild](live-versus-rebuild.md)).

## The eight presets {#presets}

<!-- presets:begin -->
| Preset | Lines | Font class | What it shows |
|---|---|---|---|
| `default` | 2 | `unicode` | Two-line prompt: directory, git branch and status, language versions, command duration. |
| `plain` | 2 | `unicode` | The same information with ASCII symbols only. |
| `minimal` | 2 | `unicode` | Directory and Git branch only. |
| `nerd-font` | 2 | `nerd-font` | Nerd Font icons for operating system, languages, Git and Docker context. |
| `pastel` | 1 | `powerline` | One-line pastel powerline prompt; byte-identical to powerline-pastel in v0. |
| `powerline-pastel` | 1 | `powerline` | The explicit name of the one-line pastel powerline prompt. |
| `bracketed` | 2 | `unicode` | Every segment in square brackets. |
| `arrow` | 2 | `unicode` | Airline-style hard chevron separators. |
<!-- presets:end -->

`pastel` and `powerline-pastel` produce the same file. The pre-v1 name `pastel-powerline` is accepted only by the converter of the migration, not by the definition.

## Font class and the Nerd Font note {#font-class}

The font class says which characters the prompt needs from your terminal font: `ascii` (code points below U+0080), `unicode` (no private use area), `powerline` (the Powerline symbols U+E0A0 to U+E0D4) and `nerd-font` (other private use code points). `aibox-theme status` reports the font class of the selected preset as `promptFontClass`.

**Nerd Font.** The presets `nerd-font`, `pastel` and `powerline-pastel` show symbols that exist only in a Nerd Font or a Powerline font. The Nerd Font is a font of your host terminal, not of the container: aibox installs none. Where your terminal font lacks the symbols, the prompt shows empty boxes; choose the preset `plain`, `minimal`, `bracketed` or `arrow`, which need no special font, or install a Nerd Font on the host and select it in the terminal. `default` and `bracketed` use the symbols of Starship's own modules.

## Samples {#samples}

<!-- samples:begin -->
### `default` {#default}

Font class `unicode`, 2 line(s). Two-line prompt: directory, git branch and status, language versions, command duration. The start of its Starship template (the `{{slot}}` names are replaced by the colours of the selected theme):

```toml
# aibox starship config — default preset
palette = "aibox"

format = "$directory$git_branch$git_status$python$rust$nodejs$golang$cmd_duration$line_break$character"

[directory]
style = "bold fg:{{accent}}"
truncation_length = 3

[git_branch]
style = "fg:{{green}}"

[git_status]
style = "fg:{{accent}}"
```

### `plain` {#plain}

Font class `unicode`, 2 line(s). The same information with ASCII symbols only. The start of its Starship template (the `{{slot}}` names are replaced by the colours of the selected theme):

```toml
# aibox starship config — plain preset (no Nerd Font needed)
format = "$directory$git_branch$git_status$cmd_duration$line_break$character"

[directory]
style = "bold fg:{{accent}}"

[git_branch]
symbol = ""
style = "fg:{{green}}"

[git_status]
style = "fg:{{accent}}"

[character]
```

### `minimal` {#minimal}

Font class `unicode`, 2 line(s). Directory and Git branch only. The start of its Starship template (the `{{slot}}` names are replaced by the colours of the selected theme):

```toml
# aibox starship config — minimal preset
format = "$directory$git_branch$line_break$character"

[directory]
style = "bold fg:{{accent}}"
truncation_length = 2

[git_branch]
style = "fg:{{green}}"
format = " [$branch]($style)"

[character]
success_symbol = "[❯](fg:{{accent}})"
error_symbol = "[❯](bold fg:{{red}})"
```

### `nerd-font` {#nerd-font}

Font class `nerd-font`, 2 line(s). Nerd Font icons for operating system, languages, Git and Docker context. The start of its Starship template (the `{{slot}}` names are replaced by the colours of the selected theme):

```toml
# aibox starship config — nerd-font preset
palette = "aibox"

format = "$os$directory$git_branch$git_status$python$rust$nodejs$golang$docker_context$cmd_duration$line_break$character"

[os]
disabled = false
style = "fg:{{fg}}"

[directory]
style = "bold fg:{{accent}}"
read_only = " 󰌾"

[git_branch]
```

### `pastel` {#pastel}

Font class `powerline`, 1 line(s). One-line pastel powerline prompt; byte-identical to powerline-pastel in v0. The start of its Starship template (the `{{slot}}` names are replaced by the colours of the selected theme):

```toml
# aibox starship config — pastel powerline preset
# One-line prompt inspired by https://starship.rs/presets/#pastel-powerline.
palette = "aibox"

format = """
[](fg:{{accent_fill}})\
$directory\
[](fg:{{accent}} bg:{{green}})\
$git_branch\
$git_status\
[](fg:{{green}} bg:{{orange}})\
$python\
$rust\
$nodejs\
```

### `powerline-pastel` {#powerline-pastel}

Font class `powerline`, 1 line(s). The explicit name of the one-line pastel powerline prompt. The start of its Starship template (the `{{slot}}` names are replaced by the colours of the selected theme):

```toml
# aibox starship config — pastel powerline preset
# One-line prompt inspired by https://starship.rs/presets/#pastel-powerline.
palette = "aibox"

format = """
[](fg:{{accent_fill}})\
$directory\
[](fg:{{accent}} bg:{{green}})\
$git_branch\
$git_status\
[](fg:{{green}} bg:{{orange}})\
$python\
$rust\
$nodejs\
```

### `bracketed` {#bracketed}

Font class `unicode`, 2 line(s). Every segment in square brackets. The start of its Starship template (the `{{slot}}` names are replaced by the colours of the selected theme):

```toml
# aibox starship config — bracketed segments preset
format = "$directory$git_branch$git_status$python$rust$nodejs$golang$cmd_duration$line_break$character"

[directory]
style = "fg:{{accent}}"
format = "[$path]($style)[$read_only]($read_only_style) "

[git_branch]
style = "fg:{{green}}"
format = "[\\[$branch\\]]($style) "

[git_status]
style = "fg:{{accent}}"
format = "[\\[$all_status$ahead_behind\\]]($style) "
```

### `arrow` {#arrow}

Font class `unicode`, 2 line(s). Airline-style hard chevron separators. The start of its Starship template (the `{{slot}}` names are replaced by the colours of the selected theme):

```toml
# aibox starship config — arrow preset (powerline chevron/airline style)
# Requires a Nerd Font or Powerline-patched font for the arrow separators (e0b0/e0b2).
palette = "aibox"

format = """
[](fg:{{accent_fill}})\
$directory\
[](fg:{{accent}} bg:{{green}})\
$git_branch\
$git_status\
[](fg:{{green}} bg:{{bg}})\
 $cmd_duration\
$line_break\
$character"""
```

<!-- samples:end -->

## Your own Starship file {#native}

A file `$XDG_CONFIG_HOME/starship.toml` of your own replaces the generated one: the shell init then leaves `STARSHIP_CONFIG` unset and Starship reads your file alone. See [native overrides](native-overrides.md).
