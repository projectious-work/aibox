---
title: "Clients"
description: "Start the server from a client, the protocol versions, and what is tested."
weight: 50
---

# Clients

## start-the-server

A client starts the server as a child process and speaks newline-delimited JSON-RPC on its standard input and output. Standard output carries protocol messages only; standard error carries JSON Lines log events.

```sh
aibox mcp serve --context knowledge
```

```sh
aibox mcp serve --context local
```

```sh
aibox mcp serve --context operator --policy /etc/aibox/operator-policy.json
```

The operator context reads a migration decisions file only if it was started with `--migration-decisions ABSOLUTE_PATH`; no tool takes a path to one.

Where only the user settings file is rejected (for example for an unknown key), the server starts without that layer and emits one `settings.rejected` event. It then serves the resources, `get_guide`, `get_template`, `check_workspace` or `check_environment`; every other tool answers with the settings error, and nothing is authorized. Run doctor to read the reason, correct the file and restart the server. A rejected system file, environment or flag, a missing file that you selected, and `logging.format` `plain` still fail the start.

## protocol-versions

aibox claims the protocol versions 2025-06-18 and 2025-11-25. An initialize for any other version, including 2026-07-28, is answered with 2025-11-25. The version 2026-07-28 is not supported. A request that carries the stateless `_meta` of 2026-07-28 or later is refused with -32022 and the list of supported versions. A message line over 1 MiB is answered with -32600 and an id of null, and the session continues.

## tested-clients

The Go SDK client is tested against every context in the offline gate. No other client is claimed.

## not-tested

Every other client is not tested: Claude Code, Claude Desktop, Cursor, VS Code and others may work and are not claimed until V1-22 records host evidence.

## cancellation-and-timeouts

A client cancels a call with `notifications/cancelled`; the server cancels the call and may drop its reply. A cancel of an unknown request or of initialize is ignored. A mutating call that is cancelled saves its record; read it with `inspect_operation`. When the standard input closes, the server cancels the calls in flight, waits for them, and exits 0; after SIGINT or SIGTERM it exits 130. Reads have a 30 second limit and mutating calls 3600 seconds; the time in the read queue counts.

## troubleshooting

Start the server in a terminal and send one initialize line to see its reply. If a client reports no tools, check the context: the knowledge context lists two tools. A start that fails with exit 5 and a bootstrap line names a registry problem. Read the log with the source `aibox` after setting `logging.file`.
