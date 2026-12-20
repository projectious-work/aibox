---
title: "Effective configuration provenance"
description: "Which layer set a value that doctor reports, how source and path name it, which values are shadowed and how a defect of a settings layer is reported."
weight: 30
---

# Effective configuration provenance

Doctor reports where a value that a finding concerns came from, in the same terms as `aibox inspect --effective-config`. Findings are data, not instructions, and doctor never shows a value, only the key and the layer.

## Layers {#layers}

The layers, from the lowest to the highest, are `built_in`, `system`, `user`, `project`, `env_file`, `environment`, `invocation` and `native_override`. A higher layer wins over a lower one. Doctor reports `native_override` never in this version. The thresholds of `customizations.aibox.diagnostics` are read from the project layer only; a threshold of 0 turns its check off, and with no threshold set the check is skipped with the reason `not_configured`. A value that an environment variable or a flag sets shadows the project value and is reported as such; the personal choice file of the theme helper is not a settings layer and doctor does not report it.

## Source and path {#source-and-path}

For a finding about a configuration key, `source` is `layer:<layer>` with the layer of the entry of that key in the effective configuration, and `layer:built_in` where the key is unset. The `path` of a settings finding is `<source>#<key>`: the source is a file path (the home directory written as `~`), an environment variable name or a flag name, and for the project layer the path relative to the project root, for example `.devcontainer/devcontainer.json`. A defect without a key, such as an unknown environment variable name, is named by its source alone.

## Shadowed values {#shadowed-values}

`settings.shadowed` has one passed finding for each key that two or more layers set. Its message names the key, the winning layer and the shadowed layers from the highest to the lowest, never a value: an override that you intended is not a fault, so the finding is information and needs no action. Remove the lower-layer value only if it misleads you.

## Settings failures {#settings-failures}

Doctor resolves the settings diagnostically: a layer that is rejected does not abort the run. `settings.resolve` names the layer that rejected a value, the key and the reason, the first defect only; the key takes its built-in default for the rest of the run, `settings.shadowed` is skipped with the reason `prerequisite_failed`, and every check that does not need the failed value runs. A value set in a layer that may not set it (`unauthorized_source`) gives the exit code 3. A usage error of the command line, the selection of `--settings-file` or `--env-file`, and a missing home directory (`no_home`) are not findings: they fail the command before doctor runs, as for every other command.
