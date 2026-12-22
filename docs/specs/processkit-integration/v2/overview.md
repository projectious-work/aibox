# processkit integration: overview (version 2)

Non-normative. The requirements, `interfaces.json`, the schemas and the
journeys are the contract; this file gives context, the owner decisions and the
proposed roadmap wording. Status: **frozen** (2026-12-22). Version 2 adds one
exception to PK-150 for the v0 migration (see "Decisions (version 2)" and
`CHANGES.md`); everything else is version 1.

## Goal

Roadmap phase V1-15 restores the optional use of processkit in aibox v1. After
the owner's decision of 2026-12-12 it does so without any processkit-specific
code in aibox. The owner asked: "Are we coupling processkit too tight to aibox?
Shouldn't it be that aibox works completely alone and if someone wants to
install processkit, it's a custom feature for devcontainers?" The integration
owner accepted this.

So processkit, like any other content product, is an ordinary third-party Dev
Container Feature that its publisher builds and releases in its own repository.
A user adds it to `devcontainer.json` by reference, pinned by version or digest.
aibox does not build, fetch, verify or install it beyond what the Dev Container
CLI does for every Feature. V1-15 specifies only what aibox guarantees to any
such Feature, with processkit as the worked example.

An earlier draft (commits up to round 1 of the review) specified an
aibox-owned helper `aibox-processkit`, a Feature `process/processkit`, an
installer protocol, a pin and a lock. All of it is removed; the retired
identifiers are listed in `requirements.md`.

## What V1-15 makes observable

1. A Feature can register MCP servers and hooks through `aibox-harness merge`
   under its own owner name. A same-named personal entry is never replaced, and
   removing the Feature's entries never touches personal entries (PK-163,
   PK-164, J-PK-04, J-PK-06).
2. A harness-only workspace with no content Feature works unchanged, and a
   content Feature changes nothing in `inspect` (PK-002, PK-168).
3. aibox never writes `AGENTS.md`, `context/` or another file of a content
   product (PK-153).
4. A docs recipe, "Add processkit (or another content product) as a Dev
   Container Feature" (PK-131).
5. A small contract for a Feature: an owner name, one merge call from
   `postCreateCommand`, no writes to aibox-owned or personal entries (CF-1 to
   CF-10, PK-154 to PK-162).
6. A fixture Feature, `pkfix`, that the journeys use; the offline journeys need
   no Docker and no network (PK-170).

Not met in this version: `inspect` does not show the registered entries and
their owner (gap G1 below).

## The contract in short

| Rule | What the Feature does |
|---|---|
| CF-1 owner | one owner name, `^[a-z][a-z0-9-]{0,31}$`; `aibox` and `migration` are reserved, `processkit` is for processkit |
| CF-2 registration | `aibox-harness merge --source FILE ...` from `postCreateCommand`, never from `install.sh`; `installsAfter` `workspace/runtime` |
| CF-3 document | valid against `managed-entries.schema.json`; environment variable names only; no permission member; every entry has `harnesses` |
| CF-4 absent helper, refusal | no-op, exit 0; from `postCreateCommand` a refused merge is reported on stderr and exits 0, by hand the exit is passed on |
| CF-5 harnesses | no `--harness`: the merge targets the included harnesses; every entry carries `harnesses` without `cursor` |
| CF-6 no other writes | none of the files the merge owns except through the merge; no definition, `aibox.lock` or `devcontainer-lock.json`; no entry of another owner; other harness-directory files namespaced, never below `.cursor/` |
| CF-7 idempotent | a second run changes nothing |
| CF-8 detach | the same merge with an empty source of the owner |
| CF-9 status | the same merge with `--dry-run` (interim for G1) |
| CF-10 pin | version tag or digest in `devcontainer.json`, recorded in `devcontainer-lock.json`; a fork is another reference; aibox does not resolve it |
| CF-11 authority | no `privileged`, `capAdd`, `securityOpt`, `init`, `entrypoint`, runtime-socket or host-path mount, secret in `containerEnv`; the Feature runs publisher code with the user's authority |

## Gaps

Where the frozen specifications lack a needed capability (`interfaces.json`
`gaps`). No frozen specification is edited.

| Gap | Capability | Exists? | Frozen change needed? | Resolution |
|---|---|---|---|---|
| G1 | `inspect` shows a Feature's registered entries and owner | No | Yes: `harness-state@v3` | `harness-state@v2` makes inspect static (it reads the definition only, never a project file). V3 would add a read-only `aibox-harness entries` command and an inspect projection. Interim: the Feature's status call (`merge --dry-run`). Owner decision D-OWN-3: not in V1-15. |
| G2 | A Feature calls the merge from its lifecycle | Yes | No | The Dev Container specification allows `postCreateCommand` in a Feature; `tool-catalog@v1` TOOL-070 forbids lifecycle metadata for aibox-owned Features only. `install.sh` cannot call the merge: the project is not mounted at build time. |
| G3 | A third-party owner name | Yes | No | The owner pattern of `harness-state@v2` is open; reserved names and uniqueness by convention (CF-1). A registry would need v3 and is not proposed. |
| G4 | Removal when the user removes the Feature without detach | No | No | The Dev Container specification has no uninstall step; the entries stay valid and marked. The docs say: run detach first, or run the merge with an empty source later. |
| G5 | Hooks for harnesses without a hook target | Yes | No | The merge reports `unsupported` and `unsupported_event`. |

## v0 and the V1-20 handoff

v0 installed processkit itself (fetch, install mapping, rendering, three-way
diff, MCP merge, `reset`). `interfaces.json` `v0Mapping` lists each v0 item with
its disposition: **moved** to the publisher's Feature or to the Feature's merge
call, **kept** (personal MCP entries, user files, the diagnostics threshold) or
**dropped**. A v0 `[processkit]` configuration converts to a recommendation of
a Feature reference; aibox installs nothing and the converter invents no
reference or digest (`migrationHandoff`, PK-134).

## Decisions

| # | Decision | Effect |
|---|---|---|
| D-PK-1 | aibox has no processkit-specific code (owner, 2026-12-12). | PK-150, PK-151, PK-152; the first draft's helper, Feature, installer, pin and lock are removed. |
| D-PK-2 | The merge guarantees are those of `harness-state@v2`, shown with a third-party owner. | PK-163 to PK-166; fixtures `merge/`. |
| D-PK-3 | Registration runs from `postCreateCommand`. | CF-2; G2. |
| D-PK-4 | Inspect cannot list entries without a new harness-state version. | G1; R2-1. |
| D-PK-5 | The fixture product is `pkfix`; no example project is published. | PK-170; closes Q11 as moot. |
| D-PK-6 | The processkit reference in the docs is a placeholder until its publisher releases a Feature. | PK-131; `unverifiedPremises`. |
| D-PK-7 | Registration at container creation departs from the rationale of `harness-state@v2` D22 (the merge is explicit; no hidden writes into user-owned files). It is legitimate because adding the Feature is the user's act and the entries are marked; the docs say that they appear in `git status`. | CF-2, PK-176. |
| D-PK-8 | The knowledge topic `processkit` reserved by `operator-interface@v1` becomes the guide of the recipe; `processkit_mcp_python_warn` stays as frozen. | PK-150, PK-131; D-OWN-4. |
| D-PK-9 | A refused merge never fails the container creation. | CF-4, PK-174. |

## Owner decisions

The owner accepted the integration owner's recommendation on every question of
round 1 and the redesign of 2026-12-12. They are recorded in `SPEC.toml`
`decisions`.

| Question of round 1 | Status |
|---|---|
| Q1 default off | accepted; applies as: aibox has no processkit part, a Feature opts in |
| Q2, N3 upstream interface and completion gate | moot (no installer interface); the publisher of processkit decides its Feature |
| N1, N2, N4 adapters, installer sandbox, installer runtime | moot (aibox runs no installer) |
| Q3 to Q6 pin, forks, archive, upgrades | moot (the Feature reference and the Dev Container CLI own them) |
| Q7, N5, N6, N7 conflicts, deleted files, default packages, variables | moot (the publisher's Feature owns content files) |
| Q8 MCP modes and permissions | accepted in effect: stdio entries only, no permission member (HS-057); gateway arguments belong to the publisher's entries |
| Q9 Cursor | accepted (CF-5, PK-065, PK-114) |
| Q10 attestations | moot |
| Q11 example project | moot; the fixture project and the docs snippet serve |
| Q12 real-release qualification | moot (no real archive is fetched) |
| Q13, Q14 helper and lock location | moot |

### Round 2

| # | Question | Options | Recommendation and why |
|---|---|---|---|
| R2-1 | Decided A (2026-12-12, D-OWN-3). Question: should `inspect` show a Feature's registered entries and owner, which needs `harness-state@v3`? | **A.** No: accept the interim (the Feature's status call) and plan v3 later. **B.** Yes: write `harness-state@v3` now (a read-only `aibox-harness entries` and an inspect projection). | **A**. Nothing else in V1-15 depends on it, a frozen specification stays untouched, and the interim already answers the user's question; B can follow with the first real content Feature. |

## Roadmap wording

Applied to `roadmap.yaml` in this branch (D-OWN-5), so that the freeze pull request carries it. The V1-15 entry reads:

- **title:** "Support third-party content Features"
- **summary:** "Give any third-party content Feature, with processkit as the worked example, a small contract and guaranteed behaviour: it registers MCP entries and hooks through aibox-harness merge under its own owner, personal entries are never replaced or removed, aibox writes no content-product file, and a workspace without such a Feature stays a complete harness-only workspace."
- **docs:** "Publish how to add processkit or another content product as a Dev Container Feature, the contract a Feature follows, and the v0 differences; build the v1 site."
- **demo `run`:** `aibox inspect --context local --project spec/processkit-integration/v1/fixtures/project --format json`, with the expectation that its `data.harnessState` equals that of the harness-only project.
- **dependencies:** V1-10 only (V1-05 is no longer needed because aibox publishes no processkit Feature); **specs:** `processkit-integration@v1`; **demo `expect`:** a workspace with a third-party content Feature and a harness-only workspace give the same harness state and both remain runnable and independently documented.

## Product-description deltas

After D-OWN-1 some sentences of the product description and the ledger describe
the old design. They are amended in this branch, minimally and factually, and go
into the freeze pull request, which the owner approves (`interfaces.json`
`productDeltas`; J-PK-05 checks them). `AC-PK` and `delegate-processkit` stay as
identifiers.

| File | Place | New reading |
|---|---|---|
| `docs/product/v1/05-acceptance.md` | AC-PK | processkit is a third-party Feature; the Dev Container CLI resolves the reference (tag or digest; a fork is another reference); aibox guarantees what passes through `aibox-harness merge`; migration and doctor workflows belong to the publisher; there is no blocking integration result. |
| `docs/product/v1/11-workspace-experience.md` | paragraph "Processkit is optional" | a publisher's Feature referenced by tag or digest; aibox installs and verifies nothing; tests use a fixture content Feature and a no-Feature fixture. |
| `docs/product/v1/08-native-artifacts.md` | row "Processkit source/version/packages" | the Feature reference in `devcontainer.json` and `.devcontainer/devcontainer-lock.json`, owned by the Dev Container CLI and the publisher's Feature. |
| `docs/product/v1/19-configuration-realization.md` | rows `processkit.*`, `skills.*`, `agents.*` | not read by aibox v1; the conversion is a recommendation and installs nothing. |
| `ledger/v0-parity/configuration.json`, `.md` (from `scripts/spec/inventory.mjs`) | target text of `delegate-processkit` | optional third-party processkit Feature, publisher-owned; no aibox code. |
| `roadmap.yaml` | V1-15 | the wording above. |

## Boundaries with other phases

- **V1-10** (harness state): supplies the merge, markers and owner rules; not changed.
- **V1-05** (tool catalog): supplies `workspace/runtime`; no processkit Feature is added.
- **V1-16** (doctor): may read the diagnostics threshold; no processkit finding is added here.
- **V1-20** (migration): executes the conversion of `migrationHandoff`.
- **V1-21** (trust boundary): attack-based proofs; this version states the guarantees.

## Unverified premises

See `interfaces.json` `unverifiedPremises`: the publisher of processkit
releases a Feature that follows the contract (the docs show a placeholder until
then), and the Dev Container CLI runs a Feature `postCreateCommand` (J-PK-06
records it).

## Sources

`docs/product/v1/01`, `08`, `11`, `12`, `13`, `19`, `05-acceptance.md`;
`spec/harness-state/v2` (merge, owner, markers, inspection, cursorHostNote, D22); `spec/operator-interface/v1` (store.reserved);
`spec/tool-catalog/v1` (TOOL-070); `ledger/v0-parity/configuration.json`; the
owner's decision of 2026-12-12.

## Decisions (version 2)

- **One exception for the v0 migration.** PK-150 of version 1 let no file of `cmd/`, `internal/` or `features/` name processkit apart from three exceptions, while the frozen `v0-migration@v1` (MG-020, MG-040, MG-051, MG-065, its `interfaces.json` and the member `processkitFeature` of `schemas/decisions.schema.json`) requires the v0 migration to recognise the v0 sections and lock entries of processkit and to report `processkit_recommendation`. Both cannot hold. The integration owner decided under the owner's delegated approval of 2026-12-04 to keep the decoupling and to add the narrow exception (4). This is **not an answer of the owner**, who may veto it.
- **Narrow.** The exception names files, not the whole package: a further file of `internal/migrate/` that needs the name needs a new version. No file of `cmd/` needs it, although `aibox migrate` prints the report. It allows reading and reporting only; the single write is the reference that the operator's decisions file supplies.
- **Roadmap.** V1-15 keeps `processkit-integration@v1`, against which it was built; V1-20 names version 2 beside `v0-migration@v1`.

## Approval

- **Version 2:** frozen 2026-12-22 by the integration owner under the owner's delegated approval of 2026-12-04. The owner has not answered this question and may veto it.
- Frozen 2026-12-12 for V1-15 under the owner's delegated approval (2026-12-04), after sage review rounds 1 and 2 and the integration owner's check of the round-2 fixes at `95e42778`. Owner answers of 2026-12-12 are recorded in SPEC.toml `decisions`. The owner's redesign of 2026-12-12 (aibox holds no processkit code) replaces the round-1 design.
