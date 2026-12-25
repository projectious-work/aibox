# Target handover: requirements

Normative. Requirements use *EARS* patterns. The schemas under `schemas/`
prevail over `interfaces.json`, which prevails over this file. The format of a
handover and of the target policy is that of `target-handover@v1` of ainfra;
its schemas and cases are in `fixtures/ainfra` and prevail over all of these.

Terms: a *handover* is the directory that `ainfra target export` writes. The
*target policy* is a file of kind `TargetPolicy`. The *producer* is whoever
created the handover.

## Command and result

| ID | Requirement | Verified by |
|---|---|---|
| TH-001 | aibox shall offer the command `aibox target verify DIRECTORY --target-policy FILE` with exactly the flags of `interfaces.json` `command`, and shall reject a missing directory, a missing policy and every other argument with `usage_error` and exit 2 before it reads either. With `--format json` or `yaml`, the result has `invalid_input` instead, as `settings-and-logging@v2` OUT-006 says. | J-TH-02 |
| TH-002 | aibox shall resolve a relative directory or policy path against the working directory. | J-TH-02 |
| TH-003 | aibox shall return the common operation result with the operation `verify_target`, valid against `schemas/verify-target-result.schema.json`, for every verification that starts. | J-TH-01 |
| TH-004 | When a handover is accepted, aibox shall report the exact infrastructure run under `data.infrastructure`, separate from its own `requestId`, and the targets exactly as the handover states them. `data` in JSON and YAML is not redacted, because TH-025 has refused secret shapes there. The human output passes the redaction of `settings-and-logging@v2` and may show an allowed name in part as `[redacted]`. `trust` is `signed` when TH-027 was satisfied; `signers` are then the names of all counted signers, sorted by name. `observedAt` is the time of the verification in UTC, the same that TH-027 and TH-029 use, cut to whole seconds. `target` has the `scope` `local` and as `workspaceRoot` the canonical directory of `--project`, which does not change the decision. | J-TH-01 |
| TH-005 | When a handover is accepted without a counted signature, aibox shall report `trust` as `unsigned`, no signer, and the warning `warnings.unsigned` of `interfaces.json`. | J-TH-01 |
| TH-006 | If a handover is refused, then aibox shall report the code of the first failed check, no `data`, and no text of the handover or the policy in the message, except a capability name of the policy. | J-TH-01, J-TH-03 |
| TH-007 | When aibox has read the policy and the handover, it shall report `inputDigest`, also for a refusal, as SHA-256 over the lines that `sha256sum` prints for the files in the order of `interfaces.json` `inputDigest`. The lines have the bare names given there, `policy` for the policy whatever its path, and no line for an absent envelope. A refusal with `handover_invalid` may leave `inputDigest` out. | J-TH-01, J-TH-04 |
| TH-008 | The human output of a success, the help of the command and the page `docs.page` of `interfaces.json` shall contain the text that `statements` gives for them, whatever the line breaks and the markup. The human output shall also have what `human` lists. | J-TH-02 |
| TH-009 | aibox shall not require a handover, ainfra or a target policy for any other operation. | J-TH-05 |

## Checks

| ID | Requirement | Verified by |
|---|---|---|
| TH-020 | aibox shall run the checks in the order of `interfaces.json` `checks`, and the first failed check shall decide the code. | J-TH-01 |
| TH-021 | aibox shall accept a handover directory only with the files of `interfaces.json` `files`, each a regular file of at most 16 MiB, and shall not follow a link inside the directory. A path that is not a readable directory is `handover_invalid`; so is a file inside that cannot be read. A link to a directory is allowed. | J-TH-03 |
| TH-022 | aibox shall refuse a document that is not one UTF-8 JSON value, that has a member twice, or that is not valid against its schema, and a time that does not exist. | J-TH-03 |
| TH-023 | aibox shall refuse a result of version 1, because it has no targets. | J-TH-03 |
| TH-024 | aibox shall refuse a target, in `result.json` or in `target.json`, with a reference that does not resolve, with an unused reference, with a capability that no endpoint of the target serves, with an endpoint whose protocol serves none of the capabilities of the target, or with an endpoint whose credential or trust reference has a type that `interfaces.json` `access` does not list for its protocol. References are the credentials, the trust entries and the providers. | J-TH-03 |
| TH-025 | aibox shall refuse a target, in `result.json` or in `target.json`, with a name or text that has a shape of `interfaces.json` `secretShapes`, and a deployment name or run ID with one, and shall not repeat that text. The shape of `notAfterLetterOrDigit` replaces the equal shape of the source: it counts only where no letter or digit stands before it, so that names such as `task-runner-production-east` are allowed. | J-TH-03 |
| TH-026 | aibox shall require that both digests of the statement match the files, that `target.json` has the targets and the digest of `result.json`, that it has the deployment, the run and the times of the statement, and that its `uri` names that deployment and run. | J-TH-01, J-TH-03 |
| TH-027 | While the policy has signers and the handover has an envelope, aibox shall require that the payload equals `provenance.json` and that at least `threshold` different signers (default 1) have a valid Ed25519 signature over the DSSE v1 encoding. A signer shall count once, and only when it is not revoked and the time of the verification, not that of the run, is within `notBefore` and `notAfter`, both included. `keyid` shall have no effect. | J-TH-01, J-TH-03 |
| TH-028 | If the policy has no signers or the handover has no envelope, then aibox shall refuse the handover unless the policy says `unsigned: allow`. Of an envelope that comes with a policy without signers, only the schema counts. | J-TH-01 |
| TH-029 | aibox shall refuse a deployment that the policy does not list, a completion time older than `maximumAge` or more than 5 minutes in the future, both `handover_stale`, and a handover without a target for one of the capabilities that the policy requires. Different targets may offer different ones. | J-TH-01, J-TH-03 |

## Target policy

| ID | Requirement | Verified by |
|---|---|---|
| TH-040 | aibox shall accept a policy only from a regular file, or a link to one, of at most 1 MiB that belongs to the current user or root, that neither group nor others can write, and that lies outside the handover directory. Type, size, owner and mode are those of the opened file. Both the given path and the path after all links are resolved shall lie outside the directory. Every other policy path, also one that names nothing, is `handover_invalid`. | J-TH-03 |
| TH-041 | aibox shall refuse a policy that is not one YAML document valid against its schema, that has a member twice, or that has more than 20000 values after its aliases are expanded. An unquoted time is text, `yes` and `no` are not booleans, and a merge key is refused. | J-TH-03 |
| TH-042 | aibox shall refuse a policy with a signer name or public key that occurs twice, a public key that is not Ed25519, a stated `threshold` above the number of signers (the default is not compared), a time that does not exist, or a `notBefore` that is not before `notAfter`. Public keys are compared by their decoded bytes. | J-TH-03 |
| TH-043 | aibox shall take the policy only from the command line. No setting, environment variable, project file or MCP request shall select it. | J-TH-02 |

## Effects

| ID | Requirement | Verified by |
|---|---|---|
| TH-060 | While it verifies, aibox shall start no process, open no network connection, resolve no credential and change no file, except the log sinks of `settings-and-logging@v2`. | J-TH-04 |
| TH-061 | aibox shall read each file once and shall decide only on the bytes that `inputDigest` covers. | J-TH-04 |

## Not supported in this version

Deployment to a target, resolving a credential or trust reference, checking the
live infrastructure, an MCP tool, and Windows. The documentation shall not claim
support for any of these.

## Security and data

| Data | Class | Handling |
|---|---|---|
| Handover | internal | Addresses, user names and digests of the operator. Read only; the result repeats the targets. |
| Target policy | internal | Not secret, but it decides about trust, so its owner and mode are checked (TH-040). |

A handover holds no secret: it names credentials. Cryptography is Ed25519 and
SHA-256 from the Go standard library.

| Threat | Control |
|---|---|
| Somebody else produces or changes a handover | TH-026, TH-027 |
| The signature is removed | TH-028. With `unsigned: allow` it is only reported, also where the policy has signers. |
| A handover of another deployment of the same signer is used | TH-029 |
| An old handover is used again | TH-029. A run that was replaced within `maximumAge` is not detected. |
| A project or an agent chooses the policy | TH-040, TH-043. An agent that runs commands as the user can choose any policy. The folders on the way to the policy are not examined: who can write to one can put another file of the user in its place. |
| A huge, deeply nested or blocking file | TH-021, TH-041 and the time limit of reads |
| A handover is taken as permission | TH-008; the operator policy still decides about every environment |
