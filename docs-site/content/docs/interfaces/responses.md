---
title: "Responses"
description: "The result envelope of every operation, its outcomes and the knowledge errors."
weight: 30
---

# Responses

## envelope

Every operation returns one envelope: `schemaVersion`, `operation`, `requestId`, `actors`, `target`, `inputDigest`, `outcome`, `changedResources`, `warnings`, `evidence`, `data`, `error`. The CLI prints it with `--format json` or `yaml`; the MCP tool returns the same bytes as `structuredContent` and as the text content. A tool result has `isError` true exactly where the CLI exit code is not 0, except for `check_workspace` and `check_environment`, where `isError` is true exactly where the outcome is not `succeeded`: a doctor run with failed findings is `succeeded`, `isError` is false, and the command exit code is derived from the findings. The exit code is derived from the error category.

## succeeded

The postcondition was observed. `data` holds the operation data and `error` is absent.

```json
{
  "schemaVersion": "aibox.operation-result/v1",
  "operation": "read_logs",
  "requestId": "oi-r01",
  "actors": {
    "initiator": "cli",
    "executor": "aibox"
  },
  "outcome": "succeeded",
  "changedResources": [],
  "warnings": [],
  "evidence": [],
  "target": {
    "scope": "local",
    "workspaceRoot": "/ROOT"
  },
  "inputDigest": "sha256:0000000000000000000000000000000000000000000000000000000000000000",
  "data": {
    "source": "aibox",
    "entries": [
      {
        "text": "{\"schemaVersion\":\"aibox.log-event/v1\",\"timestamp\":\"2026-01-01T00:00:01Z\",\"severity\":\"info\",\"event\":\"operation.started\",\"component\":\"usecase\",\"requestId\":\"old-1\",\"sequence\":1}",
        "timestamp": "2026-01-01T00:00:01Z",
        "event": "operation.started"
      },
      {
        "text": "{\"schemaVersion\":\"aibox.log-event/v1\",\"timestamp\":\"2026-01-01T00:00:02Z\",\"severity\":\"info\",\"event\":\"operation.started\",\"component\":\"usecase\",\"requestId\":\"old-2\",\"sequence\":2}",
        "timestamp": "2026-01-01T00:00:02Z",
        "event": "operation.started"
      },
      {
        "text": "{\"schemaVersion\":\"aibox.log-event/v1\",\"timestamp\":\"2026-01-01T00:00:03Z\",\"severity\":\"info\",\"event\":\"operation.started\",\"component\":\"usecase\",\"requestId\":\"old-3\",\"sequence\":3}",
        "timestamp": "2026-01-01T00:00:03Z",
        "event": "operation.started"
      },
      {
        "text": "{\"schemaVersion\":\"aibox.log-event/v1\",\"timestamp\":\"2026-01-01T00:00:04Z\",\"severity\":\"info\",\"event\":\"operation.started\",\"component\":\"usecase\",\"requestId\":\"old-4\",\"sequence\":4}",
        "timestamp": "2026-01-01T00:00:04Z",
        "event": "operation.started"
      },
      {
        "text": "{\"schemaVersion\":\"aibox.log-event/v1\",\"timestamp\":\"2026-01-01T00:00:05Z\",\"severity\":\"info\",\"event\":\"operation.started\",\"component\":\"usecase\",\"requestId\":\"req-5\",\"sequence\":5}",
        "timestamp": "2026-01-01T00:00:05Z",
        "event": "operation.started"
      },
      {
        "text": "{\"schemaVersion\":\"aibox.log-event/v1\",\"timestamp\":\"2026-01-01T00:00:06Z\",\"severity\":\"info\",\"event\":\"operation.started\",\"component\":\"usecase\",\"requestId\":\"req-6\",\"sequence\":6}",
        "timestamp": "2026-01-01T00:00:06Z",
        "event": "operation.started"
      },
      {
        "text": "{\"schemaVersion\":\"aibox.log-event/v1\",\"timestamp\":\"2026-01-01T00:00:07Z\",\"severity\":\"info\",\"event\":\"operation.started\",\"component\":\"usecase\",\"requestId\":\"req-7\",\"sequence\":7,\"fields\":{\"note\":\"[redacted]\"}}",
        "timestamp": "2026-01-01T00:00:07Z",
        "event": "operation.started"
      },
      {
        "text": "{\"schemaVersion\":\"aibox.log-event/v1\",\"timestamp\":\"2026-01-01T00:00:08Z\",\"severity\":\"info\",\"event\":\"operation.started\",\"component\":\"usecase\",\"requestId\":\"req-8\",\"sequence\":8}",
        "timestamp": "2026-01-01T00:00:08Z",
        "event": "operation.started"
      },
      {
        "text": "{\"schemaVersion\":\"aibox.log-event/v1\",\"timestamp\":\"2026-01-01T00:00:09Z\",\"severity\":\"info\",\"event\":\"operation.started\",\"component\":\"usecase\",\"requestId\":\"req-9\",\"sequence\":9}",
        "timestamp": "2026-01-01T00:00:09Z",
        "event": "operation.started"
      },
      {
        "text": "{\"schemaVersion\":\"aibox.log-event/v1\",\"timestamp\":\"2026-01-01T00:00:10Z\",\"severity\":\"warn\",\"event\":\"logging.dropped\",\"component\":\"usecase\",\"requestId\":\"req-10\",\"sequence\":10,\"fields\":{\"count\":\"3\"}}",
        "timestamp": "2026-01-01T00:00:10Z",
        "event": "logging.dropped"
      }
    ],
    "returned": 10,
    "truncated": false,
    "truncatedBy": [],
    "skippedLines": 2,
    "untrusted": true,
    "observedAt": "2026-01-01T00:00:00Z"
  }
}
```

## refused

Authorization or a safety precondition denied the request; nothing was done.

```json
{
  "schemaVersion": "aibox.operation-result/v1",
  "operation": "read_logs",
  "requestId": "oi-r05",
  "actors": {
    "initiator": "cli",
    "executor": "aibox"
  },
  "outcome": "refused",
  "changedResources": [],
  "warnings": [],
  "evidence": [],
  "target": {
    "scope": "operator",
    "workspaceRoot": "/ROOT",
    "runtimeContext": "fake"
  },
  "error": {
    "code": "not_authorized",
    "category": "denied",
    "message": "The operator policy does not allow read_logs for this request; nothing was read.",
    "retryable": false,
    "nextAction": "request_authorization"
  }
}
```

## cancelled

A read that is cancelled has no effect and is never partial; read it again. The error is retryable with the next action `retry_read`.

```json
{
  "schemaVersion": "aibox.operation-result/v1",
  "operation": "read_logs",
  "requestId": "oi-r08",
  "actors": {
    "initiator": "cli",
    "executor": "aibox"
  },
  "outcome": "cancelled",
  "changedResources": [],
  "warnings": [],
  "evidence": [],
  "target": {
    "scope": "operator",
    "workspaceRoot": "/ROOT",
    "runtimeContext": "fake",
    "resourceId": "c1c1c1c1c1c1c1c1c1c1c1c1c1c1c1c1c1c1c1c1c1c1c1c1c1c1c1c1c1c1c1c1"
  },
  "inputDigest": "sha256:0000000000000000000000000000000000000000000000000000000000000000",
  "error": {
    "code": "operation_cancelled",
    "category": "interrupted",
    "message": "The read was cancelled; it has no effect to inspect.",
    "retryable": true,
    "nextAction": "retry_read"
  }
}
```

## timed-out

A read that exceeds its time limit is `timed_out`, never partial.

```json
{
  "schemaVersion": "aibox.operation-result/v1",
  "operation": "read_logs",
  "requestId": "oi-r09",
  "actors": {
    "initiator": "cli",
    "executor": "aibox"
  },
  "outcome": "timed_out",
  "changedResources": [],
  "warnings": [],
  "evidence": [],
  "target": {
    "scope": "operator",
    "workspaceRoot": "/ROOT",
    "runtimeContext": "fake",
    "resourceId": "c1c1c1c1c1c1c1c1c1c1c1c1c1c1c1c1c1c1c1c1c1c1c1c1c1c1c1c1c1c1c1c1"
  },
  "inputDigest": "sha256:0000000000000000000000000000000000000000000000000000000000000000",
  "error": {
    "code": "operation_timeout",
    "category": "timeout",
    "message": "The time limit ended during the read; it has no effect to inspect.",
    "retryable": true,
    "nextAction": "retry_read"
  }
}
```

## partial

A mutating call that was interrupted after an effect, or whose effect cannot be proved absent, is `partial` and lists `completedEffects` and `unknownEffects`. Use `inspect_operation` with the operation ID to read the record; a retry first reconciles the native state.

## read-logs

```json
{
  "schemaVersion": "aibox.operation-result/v1",
  "operation": "read_logs",
  "requestId": "oi-r04",
  "actors": {
    "initiator": "cli",
    "executor": "aibox"
  },
  "outcome": "succeeded",
  "changedResources": [],
  "warnings": [],
  "evidence": [],
  "target": {
    "scope": "operator",
    "workspaceRoot": "/ROOT",
    "runtimeContext": "fake",
    "resourceId": "c1c1c1c1c1c1c1c1c1c1c1c1c1c1c1c1c1c1c1c1c1c1c1c1c1c1c1c1c1c1c1c1"
  },
  "inputDigest": "sha256:0000000000000000000000000000000000000000000000000000000000000000",
  "data": {
    "source": "runtime",
    "entries": [
      {
        "text": "server started",
        "timestamp": "2026-01-01T00:00:02Z",
        "stream": "stdout"
      },
      {
        "text": "warning: slow disk",
        "timestamp": "2026-01-01T00:00:03Z",
        "stream": "stderr"
      }
    ],
    "returned": 2,
    "truncated": false,
    "truncatedBy": [],
    "skippedLines": 0,
    "untrusted": true,
    "observedAt": "2026-01-01T00:00:00Z",
    "container": "c1c1c1c1c1c1c1c1c1c1c1c1c1c1c1c1c1c1c1c1c1c1c1c1c1c1c1c1c1c1c1c1"
  }
}
```

`returned` equals the number of entries; `truncated` and `truncatedBy` (`lines`, `bytes`, `line_length`, `child_tail`) tell why the result is shorter than the log; `untrusted` is always true.

## knowledge-errors

`get_guide` and `get_template` return a knowledge result, not an operation envelope. An unknown topic, template or version is a failed result with the code `unknown_topic`, `unknown_template` or `unknown_version`, and `isError` is true.

```json
{
  "schemaVersion": "aibox.knowledge-result/v1",
  "kind": "guide",
  "outcome": "failed",
  "warnings": [],
  "error": {
    "code": "unknown_topic",
    "category": "invalid_input",
    "message": "No guide has the topic ID zeta in this release; read the guide index for the declared topics.",
    "retryable": false,
    "nextAction": "read_guide"
  }
}
```
