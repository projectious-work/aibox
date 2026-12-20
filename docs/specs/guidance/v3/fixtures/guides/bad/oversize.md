# Diagnose a workspace with doctor

## applies-to

This guide applies to aibox 1.x. It runs doctor in the local context against one project and fixes one fault.

## prerequisites

- The `aibox` executable on your `PATH`.
- A project directory with a native Dev Container definition.

## procedure

1. Run doctor on the project:

   ```sh
   aibox doctor --context local --project examples/doctor-fault --format json
   ```

2. Read the findings with `status` `failed`. Each one has a `code`, a `severity`, the layer in `source` and a `remediation` that names a guide such as aibox://guides/v1/features.
3. Make the one edit that the remediation names, then run step 1 again.

## validation

- The exit code is 0 when no finding of severity `error` or `warning` failed.
- The finding for the fault is gone.

## undo

Doctor changes nothing. Undo your own edit with your version control.

## related

- [Start with the MCP server](start.md)
- [Create a Feature](features.md)

Filler line that makes the body too large for a task-sized guide.
Filler line that makes the body too large for a task-sized guide.
Filler line that makes the body too large for a task-sized guide.
Filler line that makes the body too large for a task-sized guide.
Filler line that makes the body too large for a task-sized guide.
Filler line that makes the body too large for a task-sized guide.
Filler line that makes the body too large for a task-sized guide.
Filler line that makes the body too large for a task-sized guide.
Filler line that makes the body too large for a task-sized guide.
Filler line that makes the body too large for a task-sized guide.
Filler line that makes the body too large for a task-sized guide.
Filler line that makes the body too large for a task-sized guide.
Filler line that makes the body too large for a task-sized guide.
Filler line that makes the body too large for a task-sized guide.
Filler line that makes the body too large for a task-sized guide.
Filler line that makes the body too large for a task-sized guide.
Filler line that makes the body too large for a task-sized guide.
Filler line that makes the body too large for a task-sized guide.
Filler line that makes the body too large for a task-sized guide.
Filler line that makes the body too large for a task-sized guide.
Filler line that makes the body too large for a task-sized guide.
Filler line that makes the body too large for a task-sized guide.
Filler line that makes the body too large for a task-sized guide.
Filler line that makes the body too large for a task-sized guide.
Filler line that makes the body too large for a task-sized guide.
Filler line that makes the body too large for a task-sized guide.
Filler line that makes the body too large for a task-sized guide.
Filler line that makes the body too large for a task-sized guide.
Filler line that makes the body too large for a task-sized guide.
Filler line that makes the body too large for a task-sized guide.
Filler line that makes the body too large for a task-sized guide.
Filler line that makes the body too large for a task-sized guide.
Filler line that makes the body too large for a task-sized guide.
Filler line that makes the body too large for a task-sized guide.
Filler line that makes the body too large for a task-sized guide.
Filler line that makes the body too large for a task-sized guide.
Filler line that makes the body too large for a task-sized guide.
Filler line that makes the body too large for a task-sized guide.
Filler line that makes the body too large for a task-sized guide.
Filler line that makes the body too large for a task-sized guide.
Filler line that makes the body too large for a task-sized guide.
Filler line that makes the body too large for a task-sized guide.
Filler line that makes the body too large for a task-sized guide.
Filler line that makes the body too large for a task-sized guide.
Filler line that makes the body too large for a task-sized guide.
Filler line that makes the body too large for a task-sized guide.
Filler line that makes the body too large for a task-sized guide.
Filler line that makes the body too large for a task-sized guide.
Filler line that makes the body too large for a task-sized guide.
Filler line that makes the body too large for a task-sized guide.
Filler line that makes the body too large for a task-sized guide.
Filler line that makes the body too large for a task-sized guide.
Filler line that makes the body too large for a task-sized guide.
Filler line that makes the body too large for a task-sized guide.
Filler line that makes the body too large for a task-sized guide.
Filler line that makes the body too large for a task-sized guide.
Filler line that makes the body too large for a task-sized guide.
Filler line that makes the body too large for a task-sized guide.
Filler line that makes the body too large for a task-sized guide.
Filler line that makes the body too large for a task-sized guide.
Filler line that makes the body too large for a task-sized guide.
Filler line that makes the body too large for a task-sized guide.
Filler line that makes the body too large for a task-sized guide.
Filler line that makes the body too large for a task-sized guide.
Filler line that makes the body too large for a task-sized guide.
Filler line that makes the body too large for a task-sized guide.
Filler line that makes the body too large for a task-sized guide.
Filler line that makes the body too large for a task-sized guide.
Filler line that makes the body too large for a task-sized guide.
Filler line that makes the body too large for a task-sized guide.
Filler line that makes the body too large for a task-sized guide.
Filler line that makes the body too large for a task-sized guide.
Filler line that makes the body too large for a task-sized guide.
Filler line that makes the body too large for a task-sized guide.
Filler line that makes the body too large for a task-sized guide.
Filler line that makes the body too large for a task-sized guide.
Filler line that makes the body too large for a task-sized guide.
Filler line that makes the body too large for a task-sized guide.
Filler line that makes the body too large for a task-sized guide.
Filler line that makes the body too large for a task-sized guide.
Filler line that makes the body too large for a task-sized guide.
Filler line that makes the body too large for a task-sized guide.
Filler line that makes the body too large for a task-sized guide.
Filler line that makes the body too large for a task-sized guide.
Filler line that makes the body too large for a task-sized guide.
Filler line that makes the body too large for a task-sized guide.
Filler line that makes the body too large for a task-sized guide.
Filler line that makes the body too large for a task-sized guide.
Filler line that makes the body too large for a task-sized guide.
Filler line that makes the body too large for a task-sized guide.
Filler line that makes the body too large for a task-sized guide.
Filler line that makes the body too large for a task-sized guide.
Filler line that makes the body too large for a task-sized guide.
Filler line that makes the body too large for a task-sized guide.
Filler line that makes the body too large for a task-sized guide.
Filler line that makes the body too large for a task-sized guide.
Filler line that makes the body too large for a task-sized guide.
Filler line that makes the body too large for a task-sized guide.
Filler line that makes the body too large for a task-sized guide.
Filler line that makes the body too large for a task-sized guide.
Filler line that makes the body too large for a task-sized guide.
Filler line that makes the body too large for a task-sized guide.
Filler line that makes the body too large for a task-sized guide.
Filler line that makes the body too large for a task-sized guide.
Filler line that makes the body too large for a task-sized guide.
Filler line that makes the body too large for a task-sized guide.
Filler line that makes the body too large for a task-sized guide.
Filler line that makes the body too large for a task-sized guide.
Filler line that makes the body too large for a task-sized guide.
Filler line that makes the body too large for a task-sized guide.
Filler line that makes the body too large for a task-sized guide.
Filler line that makes the body too large for a task-sized guide.
Filler line that makes the body too large for a task-sized guide.
Filler line that makes the body too large for a task-sized guide.
Filler line that makes the body too large for a task-sized guide.
Filler line that makes the body too large for a task-sized guide.
Filler line that makes the body too large for a task-sized guide.
Filler line that makes the body too large for a task-sized guide.
Filler line that makes the body too large for a task-sized guide.
Filler line that makes the body too large for a task-sized guide.
Filler line that makes the body too large for a task-sized guide.
Filler line that makes the body too large for a task-sized guide.
Filler line that makes the body too large for a task-sized guide.
Filler line that makes the body too large for a task-sized guide.
Filler line that makes the body too large for a task-sized guide.
Filler line that makes the body too large for a task-sized guide.
Filler line that makes the body too large for a task-sized guide.
Filler line that makes the body too large for a task-sized guide.
Filler line that makes the body too large for a task-sized guide.
Filler line that makes the body too large for a task-sized guide.
Filler line that makes the body too large for a task-sized guide.
Filler line that makes the body too large for a task-sized guide.
Filler line that makes the body too large for a task-sized guide.
Filler line that makes the body too large for a task-sized guide.
Filler line that makes the body too large for a task-sized guide.
Filler line that makes the body too large for a task-sized guide.
Filler line that makes the body too large for a task-sized guide.
Filler line that makes the body too large for a task-sized guide.
Filler line that makes the body too large for a task-sized guide.
Filler line that makes the body too large for a task-sized guide.
Filler line that makes the body too large for a task-sized guide.
Filler line that makes the body too large for a task-sized guide.
Filler line that makes the body too large for a task-sized guide.
Filler line that makes the body too large for a task-sized guide.
Filler line that makes the body too large for a task-sized guide.
Filler line that makes the body too large for a task-sized guide.
Filler line that makes the body too large for a task-sized guide.
Filler line that makes the body too large for a task-sized guide.
Filler line that makes the body too large for a task-sized guide.
Filler line that makes the body too large for a task-sized guide.
Filler line that makes the body too large for a task-sized guide.
Filler line that makes the body too large for a task-sized guide.
Filler line that makes the body too large for a task-sized guide.
Filler line that makes the body too large for a task-sized guide.
Filler line that makes the body too large for a task-sized guide.
Filler line that makes the body too large for a task-sized guide.
Filler line that makes the body too large for a task-sized guide.
Filler line that makes the body too large for a task-sized guide.
Filler line that makes the body too large for a task-sized guide.
Filler line that makes the body too large for a task-sized guide.
Filler line that makes the body too large for a task-sized guide.
Filler line that makes the body too large for a task-sized guide.
Filler line that makes the body too large for a task-sized guide.
Filler line that makes the body too large for a task-sized guide.
Filler line that makes the body too large for a task-sized guide.
Filler line that makes the body too large for a task-sized guide.
Filler line that makes the body too large for a task-sized guide.
Filler line that makes the body too large for a task-sized guide.
Filler line that makes the body too large for a task-sized guide.
Filler line that makes the body too large for a task-sized guide.
Filler line that makes the body too large for a task-sized guide.
Filler line that makes the body too large for a task-sized guide.
Filler line that makes the body too large for a task-sized guide.
Filler line that makes the body too large for a task-sized guide.
Filler line that makes the body too large for a task-sized guide.
Filler line that makes the body too large for a task-sized guide.
Filler line that makes the body too large for a task-sized guide.
Filler line that makes the body too large for a task-sized guide.
Filler line that makes the body too large for a task-sized guide.
Filler line that makes the body too large for a task-sized guide.
Filler line that makes the body too large for a task-sized guide.
Filler line that makes the body too large for a task-sized guide.
Filler line that makes the body too large for a task-sized guide.
Filler line that makes the body too large for a task-sized guide.
Filler line that makes the body too large for a task-sized guide.
Filler line that makes the body too large for a task-sized guide.
Filler line that makes the body too large for a task-sized guide.
Filler line that makes the body too large for a task-sized guide.
Filler line that makes the body too large for a task-sized guide.
Filler line that makes the body too large for a task-sized guide.
Filler line that makes the body too large for a task-sized guide.
Filler line that makes the body too large for a task-sized guide.
Filler line that makes the body too large for a task-sized guide.
Filler line that makes the body too large for a task-sized guide.
Filler line that makes the body too large for a task-sized guide.
Filler line that makes the body too large for a task-sized guide.
Filler line that makes the body too large for a task-sized guide.
Filler line that makes the body too large for a task-sized guide.
Filler line that makes the body too large for a task-sized guide.
Filler line that makes the body too large for a task-sized guide.
Filler line that makes the body too large for a task-sized guide.
Filler line that makes the body too large for a task-sized guide.
Filler line that makes the body too large for a task-sized guide.
Filler line that makes the body too large for a task-sized guide.
Filler line that makes the body too large for a task-sized guide.
Filler line that makes the body too large for a task-sized guide.
Filler line that makes the body too large for a task-sized guide.
Filler line that makes the body too large for a task-sized guide.
Filler line that makes the body too large for a task-sized guide.
Filler line that makes the body too large for a task-sized guide.
Filler line that makes the body too large for a task-sized guide.
Filler line that makes the body too large for a task-sized guide.
Filler line that makes the body too large for a task-sized guide.
Filler line that makes the body too large for a task-sized guide.
Filler line that makes the body too large for a task-sized guide.
Filler line that makes the body too large for a task-sized guide.
Filler line that makes the body too large for a task-sized guide.
Filler line that makes the body too large for a task-sized guide.
Filler line that makes the body too large for a task-sized guide.
Filler line that makes the body too large for a task-sized guide.
Filler line that makes the body too large for a task-sized guide.
Filler line that makes the body too large for a task-sized guide.
Filler line that makes the body too large for a task-sized guide.
Filler line that makes the body too large for a task-sized guide.
Filler line that makes the body too large for a task-sized guide.
Filler line that makes the body too large for a task-sized guide.
Filler line that makes the body too large for a task-sized guide.
Filler line that makes the body too large for a task-sized guide.
Filler line that makes the body too large for a task-sized guide.
Filler line that makes the body too large for a task-sized guide.
Filler line that makes the body too large for a task-sized guide.
Filler line that makes the body too large for a task-sized guide.
Filler line that makes the body too large for a task-sized guide.
Filler line that makes the body too large for a task-sized guide.
Filler line that makes the body too large for a task-sized guide.
Filler line that makes the body too large for a task-sized guide.
Filler line that makes the body too large for a task-sized guide.
Filler line that makes the body too large for a task-sized guide.
Filler line that makes the body too large for a task-sized guide.
Filler line that makes the body too large for a task-sized guide.
Filler line that makes the body too large for a task-sized guide.
Filler line that makes the body too large for a task-sized guide.
Filler line that makes the body too large for a task-sized guide.
Filler line that makes the body too large for a task-sized guide.
Filler line that makes the body too large for a task-sized guide.
Filler line that makes the body too large for a task-sized guide.
Filler line that makes the body too large for a task-sized guide.
Filler line that makes the body too large for a task-sized guide.
Filler line that makes the body too large for a task-sized guide.
Filler line that makes the body too large for a task-sized guide.
Filler line that makes the body too large for a task-sized guide.
Filler line that makes the body too large for a task-sized guide.
Filler line that makes the body too large for a task-sized guide.
Filler line that makes the body too large for a task-sized guide.
Filler line that makes the body too large for a task-sized guide.
Filler line that makes the body too large for a task-sized guide.
Filler line that makes the body too large for a task-sized guide.
Filler line that makes the body too large for a task-sized guide.
Filler line that makes the body too large for a task-sized guide.
Filler line that makes the body too large for a task-sized guide.
Filler line that makes the body too large for a task-sized guide.
Filler line that makes the body too large for a task-sized guide.
Filler line that makes the body too large for a task-sized guide.
Filler line that makes the body too large for a task-sized guide.
Filler line that makes the body too large for a task-sized guide.
Filler line that makes the body too large for a task-sized guide.
Filler line that makes the body too large for a task-sized guide.
Filler line that makes the body too large for a task-sized guide.
Filler line that makes the body too large for a task-sized guide.
Filler line that makes the body too large for a task-sized guide.
Filler line that makes the body too large for a task-sized guide.
Filler line that makes the body too large for a task-sized guide.
Filler line that makes the body too large for a task-sized guide.
Filler line that makes the body too large for a task-sized guide.
Filler line that makes the body too large for a task-sized guide.
Filler line that makes the body too large for a task-sized guide.
Filler line that makes the body too large for a task-sized guide.
Filler line that makes the body too large for a task-sized guide.
Filler line that makes the body too large for a task-sized guide.
Filler line that makes the body too large for a task-sized guide.
Filler line that makes the body too large for a task-sized guide.
Filler line that makes the body too large for a task-sized guide.
Filler line that makes the body too large for a task-sized guide.
Filler line that makes the body too large for a task-sized guide.
Filler line that makes the body too large for a task-sized guide.
Filler line that makes the body too large for a task-sized guide.
Filler line that makes the body too large for a task-sized guide.
Filler line that makes the body too large for a task-sized guide.
Filler line that makes the body too large for a task-sized guide.
Filler line that makes the body too large for a task-sized guide.
Filler line that makes the body too large for a task-sized guide.
Filler line that makes the body too large for a task-sized guide.
Filler line that makes the body too large for a task-sized guide.
Filler line that makes the body too large for a task-sized guide.
Filler line that makes the body too large for a task-sized guide.
Filler line that makes the body too large for a task-sized guide.
Filler line that makes the body too large for a task-sized guide.
Filler line that makes the body too large for a task-sized guide.
Filler line that makes the body too large for a task-sized guide.
Filler line that makes the body too large for a task-sized guide.
