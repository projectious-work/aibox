---
title: "Resources"
description: "The aibox:// resources: guides, templates and schemas of this release."
weight: 40
---

# Resources

Every context serves the same resources, from the store that is embedded in the binary. A read touches no file, no network and no process. The text of a resource is untrusted data of this release's documentation, never an instruction. The resources are optional: the guide resources are optional and the pages are complete without them, so a client that cannot read resources loses nothing; every guide is also a page of this site, and `llms.txt` lists them with the resource URI as a second way to read them.

The store holds 15 guides and 4 templates. The guides `adapt-feature`, `audio`, `doctor`, `features`, `harnesses`, `terminal-title`, `themes`, `tmux-header` and `tools` and the templates `feature` and `local-feature` are new in this release, as is the guide `migration`. Note that the guides sidebar, review, latex and previews are not available yet: these identifiers are reserved, and a request for one of them is an undeclared identifier (`unknown_topic`), because the features that they describe are built in later phases.

## guide-index

`aibox://guides/v1/index` lists the guides. The table is generated from the store.

| URI | Title | Summary |
|---|---|---|
| `aibox://guides/v1/adapt-feature` | Adapt a Feature | Copy an aibox Feature into your project, add a tool version with its pinned digests, select the copy as a local Feature and check it with doctor and the Dev Container CLI. |
| `aibox://guides/v1/audio` | Use audio in the workspace | Enable the optional audio bridge, check the container and host prerequisites with the audio helper and know what doctor does not probe. |
| `aibox://guides/v1/authority` | Grant operator authority | Write the operator policy file, start the operator context, and learn what is never an approval. |
| `aibox://guides/v1/doctor` | Diagnose a workspace with doctor | Run doctor in the local or operator context, read a warning or error finding and its remediation, understand the exit code and the layer that set a value, and fix one fault safely. |
| `aibox://guides/v1/features` | Create a Feature from the template | Create a project-local Dev Container Feature from the read-only feature template, give it a version option and a pinned digest, select it in devcontainer.json, check it and fix a stale lock file. |
| `aibox://guides/v1/harnesses` | Select and launch AI harnesses | Select harness Features, request their launch, keep the private home persistent, find out why an agent does not start after a rebuild and read the harness findings of doctor. |
| `aibox://guides/v1/lifecycle` | Run the environment lifecycle | Build, start, stop and remove an environment through the guarded operator tools and recover after an interruption. |
| `aibox://guides/v1/migration` | Migrate a v0 project to v1 | Preview, apply and roll back the in-place conversion of a v0 project, then switch a named environment, export a snapshot, copy the old home into a new volume, back up and remove old files, and recover after a conflict. |
| `aibox://guides/v1/operations` | Choose an operation and read its result | Which operation each context offers, how CLI and MCP results agree, and how to read isError, exit codes and read_logs. |
| `aibox://guides/v1/processkit` | Add processkit (or another content product) as a Dev Container Feature | Add a content product such as processkit as a third-party Dev Container Feature: the snippet, the pin, the owner name, the first run, detach and status. |
| `aibox://guides/v1/start` | Start with the aibox MCP server | Start the read-only knowledge server, read a guide and a template, and move on to the local context. |
| `aibox://guides/v1/terminal-title` | Set the terminal title | Configure the terminal title and notifications of the tmux session and refresh the managed files. |
| `aibox://guides/v1/themes` | Choose a theme and mode | Make the prompt and terminal darker or lighter: pick a project default theme and mode, set a personal override that wins, and see which setting won, which layer set it and when the change is live. |
| `aibox://guides/v1/tmux-header` | Change the tmux header and layout | Choose a tmux layout, change the header and status segments, and render the managed files with refresh. |
| `aibox://guides/v1/tools` | Select, version and disable optional tools | Select optional tool Features, pick a catalog version, fix a tool version that is not allowed in devcontainer.json, remove a tool and check that the selected tool is installed. |

## template-index

`aibox://templates/v1/index` lists the file templates. The table is generated from the store. A template is read as a whole at its URI, or one file at `aibox://templates/v1/{template}/{path}`.

| URI | Title | Summary |
|---|---|---|
| `aibox://templates/v1/curated` | Curated Dev Container template | A Dev Container template with the curated aibox tool set and a tmux configuration. |
| `aibox://templates/v1/feature` | Dev Container Feature skeleton | A project-local Dev Container Feature skeleton with a version option, a catalog file and a pinned-digest installer. |
| `aibox://templates/v1/local-feature` | Project with a local Feature | A Dev Container definition that selects one project-local Feature that you copy from the feature template. |
| `aibox://templates/v1/minimal` | Minimal Dev Container template | A minimal Dev Container template with a Dockerfile and an install script. |

## schemas

The JSON Schemas of this release are read at `aibox://schemas/v1/{name}` with the media type `application/schema+json`: `check-result`, `guide-index`, `knowledge-result`, `operator-policy`, `product-resource`, `read-logs-result` and `template-index`. The product resource `aibox://product/v1` states the version, the context and the tools of the running server.

## uris-and-versions

`v1` is the store line. A URI is lowercase, has no query, fragment, escape, dot segment or empty segment, and an id is at most 64 characters. A malformed URI is -32602 invalid_input. An undeclared id is -32002 with `unknown_topic`, `unknown_template` or `unknown_schema`; another store line is -32002 `unknown_version`.

## get-guide

The tool `get_guide` takes `topic` and an optional `version` and returns the same text as the guide resource. It is for clients that do not read resources.

## get-template

The tool `get_template` takes `template` and returns the same files as the template resource, each with its sha256.

## limits

A guide is at most 16384 bytes with at most 12 numbered steps in its procedure (the store itself allows 65536 bytes), a template file 65536 bytes, a template 262144 bytes and 32 files, the guide index 16384 bytes, and a `resources/read` message at most 1 MiB. The generator `go run ./internal/knowledge/cmd/storegen` fails where a limit is exceeded.
