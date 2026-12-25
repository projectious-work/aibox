# Target handover: acceptance journeys

Normative. Every journey runs offline with the built `aibox` and without ainfra.
The cases of ainfra are written for 2026-12-24T21:00:00Z and give the same answer
at every later time, so the built `aibox` needs no way to set a clock. Exact
limits of times are proven by tests inside the package.
Policies are copied to a private folder first (TH-040).

| ID | Journey | Covers |
|---|---|---|
| J-TH-01 | Run every `[[case]]` of `fixtures/ainfra/interfaces.toml` with `--format json`. An expected `signed` or `unsigned` exits 0 with that `trust`, the listed signers, two targets, the infrastructure run apart from the request ID, and a warning only for `unsigned`. A credential named `task-runner-production-east` is accepted and unchanged in `data`. An expected code gives the aibox code with that `producerCode`, its outcome and its exit, and no `data`. Every output is valid against the result schema. | TH-003 to TH-007, TH-020, TH-026 to TH-029 |
| J-TH-02 | Run the command without a directory, without a policy, with two directories, with `--policy` in place of `--target-policy`, and with an unknown subcommand: each exits 2 with `usage_error`. Relative paths work. Help, the human output and the documentation page have the statements of TH-008. No other command takes `--target-policy`, and no MCP context lists a tool for a handover. | TH-001, TH-002, TH-008, TH-043 |
| J-TH-03 | Refused although digests and signature are right: every `fixtures/invalid/result-*` and `fixtures/refused/*` of ainfra, a result of version 1, secret-shaped text in a target, a deployment name or a run ID, and each single difference between the documents. Refused as well: an additional or missing file, a link, a folder, a pipe, a file above 16 MiB, a member twice, trailing data, a time that does not exist, a time 5 minutes and 1 second in the future, every `fixtures/invalid/policy-*`, each violation of TH-042, one key in two Base64 spellings, and a policy that others can write, that lies inside the handover, or that is a link to a file inside it. | TH-006, TH-021 to TH-027, TH-029, TH-040 to TH-042 |
| J-TH-04 | A verification leaves the handover, the policy and the project unchanged, starts no process and opens no connection. `sha256sum` over the files gives `inputDigest`. | TH-007, TH-060, TH-061 |
| J-TH-05 | Without a handover, a policy or ainfra on the machine, the journeys of `inspect`, `doctor` and the environment lifecycle pass unchanged, including one with an engine that only the operator policy names. | TH-009 |
