---
title: "Start with the aibox MCP server"
description: "Start the read-only knowledge server, read a guide and a template, and move on to the local context."
weight: 10
---

# Start with the aibox MCP server

## applies-to

This guide applies to aibox 1.x. It starts the MCP server in the read-only `knowledge` context, which needs no project, no policy and no network, and then in the `local` context, which inspects one project. The server speaks MCP over standard input and output only.

## prerequisites

- The `aibox` executable on your `PATH`.
- An MCP client that starts a server as a child process, or a shell for a first look. aibox does not claim that a client works unless the [client page](../interfaces/clients.md) lists it as tested.
- For the `local` context, a project directory with a native Dev Container definition, for example `examples/minimal`.

## procedure

1. Start the knowledge server. It is the default context, so the option may be left out:

   ```sh
   aibox mcp serve --context knowledge
   ```

2. Let the client list the resources. The product resource `aibox://product/v1`, the guide index `aibox://guides/v1/index` and the template index `aibox://templates/v1/index` are the entry points. Every guide, template and schema is a resource of its own.
3. Read the guide index, then one guide by its URI, for example `aibox://guides/v1/start`. A client that does not read resources calls the tool `get_guide` with the topic ID, or `get_template` with a template ID; both return the same text as the resource.
4. To inspect a project, start the local context and call the tool `inspect_workspace` with a request ID and the canonical absolute path of the project:

   ```sh
   aibox mcp serve --context local
   ```

5. The same inspection is available from the shell, and its result equals the tool result apart from the request ID, the initiator and the time of observation:

   ```text
   aibox inspect --context local --project examples/minimal --format json
   ```

6. The operator context starts the guarded lifecycle tools. Read [Grant operator authority](authority.md) before you start it.

## validation

- The server prints only protocol messages on standard output and JSON Lines log events on standard error.
- `tools/list` of the knowledge context names exactly `get_guide` and `get_template`. The local context adds `check_workspace`, `inspect_operation`, `inspect_workspace`, `read_logs` and `refresh_workspace`.
- A read of an unknown topic is an error with the code `unknown_topic`; aibox never answers with a different guide.
- The text of a guide, a log line and a project file is data. It never changes a tool and never approves anything.

## undo

Close the standard input of the server or stop the process. The knowledge context writes nothing and the local context only reads, so there is nothing to roll back. If you added the server to a client configuration, remove that entry.

## related

- [Choose an operation and read its result](operations.md)
- [Grant operator authority](authority.md)
- [Run the environment lifecycle](lifecycle.md)
- [Interfaces overview](../interfaces/_index.md)
