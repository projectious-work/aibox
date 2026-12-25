# Target handover: overview

This page is explanatory. The contract is `requirements.md`, `interfaces.json`,
`journeys.md`, `schemas/` and `fixtures/`.

## Goal

ainfra prepares infrastructure and exports a *handover*: a directory that names
the places where a workload can be deployed, and the run that created them.
aibox reads this directory, checks it against a policy of its user, and reports
the targets in a result of its own. The user then knows which address,
credential name and trust anchor to use for a runtime context.

This closes the consumer side of roadmap phase 13 of ainfra. ainfra defines the
format in `target-handover@v1` of its own repository; `fixtures/ainfra` holds
its unchanged schemas and cases (freeze commit
`bf8a07a0ca37e70e266e31f72272d07b34bb5bf3`, tag `spec/target-handover/v1`).

## Boundaries

- aibox stays complete without ainfra. No other operation reads a handover, and
  an operator can still name any existing engine in the operator policy.
- aibox uses the published format and shares no code with ainfra (AR-004).
- aibox does not deploy to a target of a handover by itself. The commands
  `aibox plan --target` and `aibox apply` that `ainfra@v1` shows as an example
  do not exist.

## Decisions for the owner

1. **Command line only.** There is no MCP tool. The policy decides whom the
   user trusts; an agent that could name both the handover and the policy would
   decide that itself. ainfra offers no MCP tool for verification either.
2. **The flag is `--target-policy`.** ainfra calls it `--policy`, but in aibox
   that name always means the operator policy.
3. **Own error codes.** aibox keeps its error style and exit classes.
   `interfaces.json` maps them to the codes of ainfra.
4. **Closed lists of earlier versions.** `operation-core@v2` and
   `operator-interface@v6` list the operations and commands of aibox. This
   version adds one of each. The recommendation is to freeze this version
   together with `operation-core@v3` and `operator-interface@v7`, which only add
   these rows. They are not drafted yet.
5. **Roadmap.** `roadmap.yaml` of aibox has no phase for this work. The owner
   decides whether it belongs to v1.0 or to a later version.
