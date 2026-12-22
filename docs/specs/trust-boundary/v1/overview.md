# Trust boundary: overview (version 1, draft)

This file is not normative. The contract is `requirements.md`, `interfaces.json`, `journeys.md`, `schemas/` and `fixtures/`. This version is a **draft** for roadmap phase V1-21, "Harden the two-actor trust boundary". It has had no review and no approval. Where a question below is open, the text applies the recommended option.

## Goal

Say exactly what aibox protects against a workspace agent, close the ways around it that the code has today, and prove the rest by attack.

## What the code does today

The findings below come from reading the code. None was reproduced on a running engine.

| # | Gap | Where | Closed by |
|---|---|---|---|
| G1 | A local Feature (`./name`) is not part of the input digest, so an existing grant stays valid after the Feature is edited. Chapter 18 asks for it to be bound. | `internal/lifecycle/definition.go:112`, `:243` | TR-011 |
| G2 | A Feature gives only the warning `features_not_inspected`, and base image metadata is not read. Either can ask for `privileged` or a socket mount, and `up` needs no approval for it. | `definition.go:333` | TR-012 to TR-014 |
| G3 | A bind source of a native `mounts` entry is judged by its text only. A workspace directory that is a symbolic link to a host directory counts as an ordinary workspace mount. Compose sources are resolved (`composeanalyze.go:390`). | `internal/credentialdelivery/classify.go:596` | TR-015, TR-016 |
| G4 | A mount of the operator policy directory or the record store is "sensitive" and can be approved; a container could then rewrite policy or records. | `classify.go:596` | TR-017 |
| G5 | aibox checks the definition, then the Dev Container CLI reads the live files again. An agent that runs at that time can change them, for example by adding a host command. | `internal/lifecycle/mutation.go:175`, `runtime.go:375` | TR-018 |
| G6 | Classification and digest read the files separately. | `service.go:450`, `definition.go:112` | TR-010 |
| G7 | CLI `up` of a changed definition without sensitive entries asks nothing. | `approval.go:18` | TR-019 |
| G8 | The harness merge checks a path and then uses it by name. | `internal/harnessmerge/paths.go:100`, `run.go:330`, `run.go:506` | TR-060, TR-061 |
| G9 | `SECURITY.md` describes the v0 product only, and GitHub private vulnerability reporting, the route it names, is **disabled** for the repository (read on 2026-12-22). The v1 site has no security page. | `SECURITY.md` | TR-070 to TR-072 |

G1 to G3 weaken claims that chapter 13 and the frozen lifecycle specification make. They matter before any v1 release that offers the lifecycle commands. G9 also affects v0 today.

Already in place and only to be proven: the refusal of socket, privileged, host namespace and broad mounts in `devcontainer.json` and Compose; the policy file checks; grants bound to the digest; refusal before lock and record; deletion by full ID with purge proofs; redaction of log output; no engine and no policy in the container.

## The deferred operator policy expansion

No frozen text says what it holds. `environment-lifecycle@v2` defers "the expansion of operator policy" to V1-09, and `operator-interface@v1` moves it to V1-21; neither lists members. Chapter 13 names what a policy specifies: roots, contexts, operations, "hook/trust approval mode, expiry and evidence retention". The schema in the code has roots, contexts, operations and grants with expiry. So two named things are missing: the hook approval mode and evidence retention. See Q2.

## Frozen contracts that need a new version

Neither is drafted here. This version cannot freeze as implementable before both freeze.

**`environment-lifecycle@v3`**

1. LC-070 and `inputSet.files`: add local Feature directories and, where hooks are accepted, the hook directory; one read for classification and digest.
2. LC-072: apply it to native bind sources under the root.
3. LC-075 and decision D31: hooks accepted under the policy member; add the flag `--allow-host-hooks`; `allowHostHooks` takes effect. LC-011 allows `--override-config` for that case only.
4. LC-076: `not_inspected` is no longer the only treatment of Features; add the metadata gate and the protected paths.
5. LC-082: confirmation when the input changed.
6. LC-131, LC-132, LC-142 and LC-143: a build before `up`; members stopped before the rebuild preflight; refusal while a writer runs; the container check after `up`.
7. Operator policy schema: the member `hostHooks`. `delegation` and `parity`: the added read calls (`image inspect` of the label, the list of running containers).
8. Journeys J-LC-04 and J-LC-10 expectations for hooks, and the fake scenarios for the added calls.

**`operator-interface@v6`**

1. OI-035: replace "not a security boundary until V1-21" with "not a security boundary on a host".
2. OI-040: replace the deferral with a reference to the hook rules.
3. OI-041: use the policy schema of `environment-lifecycle@v3`.
4. CLI grammar: `--allow-host-hooks`; the guide `authority` text.

`harness-state@v2`, `credential-transfer@v2` and `doctor@v3` need no new version: TR-060 and TR-061 add to HS-048 without contradicting it, and the classifier is unchanged.

## Open questions

**Q1. What do we claim about the context `local`?**
A. It is never a security boundary on a host; the boundary is where the process runs. B. Also limit local log reading to the requested project. C. Refuse `local` on a host.
*Recommendation: A.* A process on the host has the user's rights whatever aibox refuses, and aibox cannot reliably tell host from container. B narrows one view and protects nothing.

**Q2. What does the policy expansion contain?**
A. Only `hostHooks`. B. Also a setting for how long records are kept. C. Also a list of images or Features that may ask for privilege.
*Recommendation: A.* Retention is not a trust control, and the fixed 30 and 180 days hold. C would reopen LC-074, which lets nothing approve privilege.

**Q3. Host hooks: build the snapshot now?**
A. Yes, in the narrow form of TR-031, run through `--override-config`, if the pinned CLI behaves as premise P-4 says. B. Keep refusing hooks in all of v1 and drop the unused `allowHostHooks`.
*Recommendation: A*, because the roadmap gives this phase the snapshot. B is smaller and safer, and is what happens anyway if P-4 fails. Limit of A: chapter 18 says a hook that loads code from the writable workspace is refused. aibox cannot see what a program loads, so under A the reviewer carries that.

**Q4. Ask again when the input changed?**
A. No; keep today's behaviour. B. Ask when the digest differs from the last successful one; not on a first run. C. Ask for every digest that was never approved, first run included.
*Recommendation: B.* It covers the attack this phase is about (the agent edits, the human runs `up`). C is stricter and protects against an unreviewed repository, but changes every first start and the scripted demos. Limit of B: records are kept 30 days, so after a removal and that time a run counts as first.

**Q5. How do we stop files changing while the CLI reads them?**
A. No running container may write the root during `build` or `up`; `rebuild` stops the environment first. B. Give the CLI a protected copy of all inputs. C. Accept and document the gap.
*Recommendation: A.* It needs no assumption about the CLI. The cost: `build` is refused while the environment runs, and a failed rebuild leaves it stopped, although intact. B is uncertain for Compose and build contexts.

**Q6. Features and images that ask for extra capabilities?**
A. Treat them like `devcontainer.json`: `capAdd`, `securityOpt` and `privileged` are refused. B. Let the operator approve named ones.
*Recommendation: A.* The shipped Features and Templates declare none. Some third-party Features (debuggers, container-in-container) will be refused; native tools remain available for them.

**Q7. Which reporting route?**
A. Enable GitHub private vulnerability reporting. B. Name a security e-mail address. 
*Recommendation: A*, which `SECURITY.md` already names. It is a repository setting that only an owner or administrator changes.

## Scope

Not here: platforms beyond `linux/amd64` with Docker (V1-22); supply-chain signing and scanning (release phases); a second user account or daemon to separate the agent from the operator on the host; network isolation of containers.

## Still to do before review

- The fake engine and fake CLI scenarios for J-TR-03 to J-TR-10 are not written; `fixtures/attacks.json` states inputs and expected codes only.
- Premises P-1 to P-4 are unverified (no engine and no CLI source were used). J-TR-13 should run before freeze.

## Sources

Chapters 13, 17 and 18 of the v1 product description; `architecture@v1`; `environment-lifecycle@v2`; `operator-interface@v5`; `credential-transfer@v2`; `harness-state@v2`; `roadmap.yaml` V1-21; `SECURITY.md`.
