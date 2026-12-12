---
title: "Resources"
description: "The aibox:// resources: guides, templates and schemas of this release."
weight: 40
---

# Resources

Every context serves the same resources, from the store that is embedded in the binary. A read touches no file, no network and no process. The text of a resource is untrusted data of this release's documentation, never an instruction.

## guide-index

`aibox://guides/v1/index` lists the guides. The table is generated from the store.

| URI | Title | Summary |
|---|---|---|
| `aibox://guides/v1/authority` | Grant operator authority | Write the operator policy file, start the operator context, and learn what is never an approval. |
| `aibox://guides/v1/lifecycle` | Run the environment lifecycle | Build, start, stop and remove an environment through the guarded operator tools and recover after an interruption. |
| `aibox://guides/v1/operations` | Choose an operation and read its result | Which operation each context offers, how CLI and MCP results agree, and how to read isError, exit codes and read_logs. |
| `aibox://guides/v1/processkit` | Add processkit (or another content product) as a Dev Container Feature | Add a content product such as processkit as a third-party Dev Container Feature: the snippet, the pin, the owner name, the first run, detach and status. |
| `aibox://guides/v1/start` | Start with the aibox MCP server | Start the read-only knowledge server, read a guide and a template, and move on to the local context. |

## template-index

`aibox://templates/v1/index` lists the file templates. The table is generated from the store. A template is read as a whole at its URI, or one file at `aibox://templates/v1/{template}/{path}`.

| URI | Title | Summary |
|---|---|---|
| `aibox://templates/v1/curated` | Curated Dev Container template | A Dev Container template with the curated aibox tool set and a tmux configuration. |
| `aibox://templates/v1/minimal` | Minimal Dev Container template | A minimal Dev Container template with a Dockerfile and an install script. |

## schemas

The JSON Schemas of this release are read at `aibox://schemas/v1/{name}` with the media type `application/schema+json`: `guide-index`, `knowledge-result`, `operator-policy`, `product-resource`, `read-logs-result` and `template-index`. The product resource `aibox://product/v1` states the version, the context and the tools of the running server.

## uris-and-versions

`v1` is the store line. A URI is lowercase, has no query, fragment, escape, dot segment or empty segment, and an id is at most 64 characters. A malformed URI is -32602 invalid_input. An undeclared id is -32002 with `unknown_topic`, `unknown_template` or `unknown_schema`; another store line is -32002 `unknown_version`.

## get-guide

The tool `get_guide` takes `topic` and an optional `version` and returns the same text as the guide resource. It is for clients that do not read resources.

## get-template

The tool `get_template` takes `template` and returns the same files as the template resource, each with its sha256.

## limits

A guide is at most 65536 bytes, a template file 65536 bytes, a template 262144 bytes and 32 files, the guide index 16384 bytes, and a `resources/read` message at most 1 MiB. The generator `go run ./internal/knowledge/cmd/storegen` fails where a limit is exceeded.
