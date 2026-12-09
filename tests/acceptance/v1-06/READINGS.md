# V1-06 acceptance suite: readings

Changes made after V1-09 (operator-interface@v1), which changes two things that the frozen V1-06 journeys encoded.
Each journey keeps its steps and expected values except where stated.

| ID | Req | Reading |
|---|---|---|
| R-V109-1 | CFG-055 (J-CFG-19) | operator-interface@v1 makes `knowledge` the default context of `aibox mcp serve` (owner decision), and `knowledge` registers no `inspect_workspace`. J-CFG-19 calls `inspect_workspace`, a `local` tool, so it passes `--context local` explicitly. Every other step and expectation is unchanged; the old binary also accepts the option. |
| R-V109-2 | LOG-004, LOG-011, LOG-012 (J-LOG-04) | Under `mcp serve` operator-interface@v1 `logging.events` adds `session.initialized` and `process.shutdown`, both with the process correlation ID. Each event is validated against the union of settings-and-logging@v1 `logging.events` and operator-interface@v1 `logging.events`, both read from the frozen spec files at run time (`Contract.event_spec`, `operator_events`). For operator events the fixed members checked are `severity` and `component`; their fields are checked by the V1-09 suite. The process-ID events must carry consecutive sequence numbers from 0, start with `process.started` and `settings.resolved` and end with `process.finished`; every one must be in the union; stderr and `m.log` still hold the same events (LOG-012). LOG-004 is unchanged: the process ID differs from every operation request ID (a new explicit check). The two new events are allowed, not required, so the baseline binary still passes. |
