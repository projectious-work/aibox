---
title: "Compose environments"
description: "How the lifecycle treats a definition that uses dockerComposeFile."
weight: 50
---

# Compose environments

Where `devcontainer.json` names `dockerComposeFile`, the same commands work, with exact rules about which containers belong to the environment. aibox never runs compose down.

## Detection

aibox detects a Compose environment from `dockerComposeFile` in the selected definition. The policy needs `executables.compose`; without it aibox refuses with `dependency_missing` before any call, so that the native CLI never looks Compose up on a `PATH`. aibox reads the Compose files only to classify them. No key or value of them, of `.env` or of an `env_file` may hold a control character other than tab and line feed, U+2028, U+2029 or U+FEFF: Compose and the Dev Container CLI do not end a line at the same ones. The `build.target`, `image` and `user` of the primary service may not begin like a date (`2001-12-14`): the CLI would read a date. A definition it cannot inspect is refused with `unsupported_definition` that names the file, the service and the key, never a value.

### Image user

With Features and a `build`, aibox determines the image user from the
Dockerfile. A variable in `USER` or `FROM` counts only where every `ARG`,
`ENV`, build argument and, inside a stage, variable of the base image that
defines it gives the same value, and a stage declares an `ARG` of the preamble
before it uses it (`ARG NAME`). Otherwise write a literal `USER <name>`.

## Identity and members

The environment is the primary container of the Compose project and its members: the sidecars of the same project and this environment's files, found by their Compose labels and bound to the primary's ID. Every other container of the same project is an orphan, reported with `owned` false. A member shared with another environment is also not owned. `resourceId` is the full ID of the primary, and the confirmation lists every member's ID and service; `--resource-id` names the primary. If the set of members changes between your check and the effect, the result is `identity_changed`.

## Stop and remove

`stop` stops each running member of this environment, the primary first and then the sidecars, with one re-inspection per step. `remove` stops and then removes exactly those members by ID, and aibox never runs compose down; it removes no orphan, no other project's container, no network and no volume. Networks and volumes that Compose created are listed in the retained data. `--purge-home` is refused for a Compose environment with `purge_not_supported` before any effect: a Compose volume cannot be bound to the Dev Container labels the proof needs, and the exact scoped purge of Compose volumes is a follow-up in V1-20.

## Retained data

The retained data of a Compose operation is the union over the removed members, for example `network:<project>_default` and `volume:<project>_<name>`. aibox deletes none of them; clean them up with the native tools.

## Sensitive and uninspectable

Each service is classified like a `devcontainer.json`. A bind mount that reaches a parent of the project, a runtime socket, a privileged service, a host network and a device mapping are refused with `sensitive_request_refused`, even with `--yes`. Host hooks need the approval of [Approval](approval.md#host-hooks). A `$` that is not part of `$$` in a value that names a file, folder, service, image source or cache is `unsupported_definition`. `up` is refused while a running sidecar can write the project; stop the environment first. A top-level `include`, a key aibox does not know, an `extends` outside the root and a file that does not parse are uninspectable and refused for every mutating operation. Other sensitive entries need the confirmation or the grant.

## Override files

`compose.local.yaml` and any other override file is read only if the definition names it in `dockerComposeFile`. aibox never creates, edits or deletes it. A named file that is absent is `invalid_input`. A file that Compose would pick up by itself and that the definition does not name is not part of the input and not part of the digest.
