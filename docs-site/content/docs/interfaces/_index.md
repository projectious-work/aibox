---
title: "Interfaces"
description: "The CLI and MCP interfaces of aibox: three contexts, one set of operations."
weight: 30
---

# Interfaces

aibox v1 has two thin adapters over the same use cases: a command-line interface and an MCP server over standard input and output. Both return the same result for the same request. This section is the reference; the [guides](../guides/start.md) are the how-to pages, and the [lifecycle](../lifecycle/_index.md) section describes the environment commands.

## choose-a-context

The MCP server starts in one of three contexts, fixed when it starts.

- **knowledge** is the default. It is read-only: it reads no project, no runtime and no policy, and offers `get_guide` and `get_template` and the `aibox://` resources.
- **local** adds `inspect_workspace`, `inspect_operation` (the local record store), `read_logs` with the sources `aibox` and `session`, and `refresh_workspace` (scopes `tmux` and `all`; V1-11, `terminal-workspace@v1`). It is container-local and not a security boundary until V1-21: a host that starts it can read the aibox and session logs of its user.
- **operator** needs `--policy` and adds the lifecycle tools, the three migration tools and `read_logs` with the source `runtime`. It acts only under the operator policy file.

## quick-start

```sh
aibox mcp serve --context knowledge
```

Then read `aibox://guides/v1/index`. To inspect a project from the shell:

```sh
aibox inspect --context local --project examples/minimal --format json
```

The pages of this section: [operations](operations.md), [authorization](authorization.md), [responses](responses.md), [resources](resources.md) and [clients](clients.md).
