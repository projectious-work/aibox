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
3. a
4. b
5. c
6. d
7. e
8. f
9. g
10. h
11. i
12. j
13. k

## validation

- The exit code is 0 when no finding of severity `error` or `warning` failed.
- The finding for the fault is gone.

## undo

Doctor changes nothing. Undo your own edit with your version control.

## related

- [Start with the MCP server](start.md)
- [Create a Feature](features.md)
