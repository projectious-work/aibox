# Guidance: acceptance journeys

Normative. `interfaces.json` and the schemas prevail over this file. Journeys come in two kinds:

- **Offline** journeys (J-GD-01 to J-GD-21) run in the gate image (`localhost/aibox-docs-build:go1.27.0`) from a clean checkout with the built `aibox` executable, the Feature component harness (`features/test`, fake root and fake downloader) and the fixtures. They need no container engine and no network.
- **Host** journeys (J-GD-30 to J-GD-32) run on a disposable `linux/amd64` Docker host that a human confirms, with the pinned Dev Container CLI of native-starters@v1. They record booleans, counts, digests and the CLI version only (`hostEvidence`).

## Common setup (offline)

- Temporary home, state and cache; no developer settings, credentials or network. A canary `GD-CANARY-<random>` is placed in a guide front-matter comment sample and in the environment, and is scanned for in every output.
- The store is the one generated from the candidate commit; `P` is a copy of a project of the `examples` directory or of `fixtures/adapt`.

## Journeys

### J-GD-01: Contract coherence

- **Kind:** offline.
- **Covers:** GD-001, GD-064.
- **Steps:** Run `scripts/verify-v1-16.sh`, which runs `uv run --script scripts/spec/check-guidance-fixtures.py check` (uv and the pinned package jsonschema 4.23.0 are a prerequisite: `interfaces.json` `verification`), `node scripts/spec/check-adaptation-install.mjs`, `python3 .standards/standards.py check`, `python3 .standards/standards.py check-specs --base origin/main`, `node scripts/spec/validate.mjs` and `uv run --script scripts/spec/validate-contracts.py`; search the specification, fixtures and reference model for product-specific names.
- **Expected:** Every schema is a valid Draft 2020-12 schema with the `$id` of the form `https://github.com/projectious-work/aibox/blob/main/docs/specs/guidance/v3/schemas/<name>`, every golden equals the reference model, the catalog equals the golden, every requirement and journey is cited both ways and every v0 page has a disposition. No product-specific name appears except the retained guide identifier.

### J-GD-02: Catalog and reservations

- **Kind:** offline.
- **Covers:** GD-002, GD-003, GD-004, GD-027.
- **Steps:** Start `aibox mcp serve` in the context `knowledge`; list resources; read every guide and template; request `sidebar`, `review`, `latex`, `previews` and an invented identifier; read with a product version outside a range in a variant build.
- **Expected:** Exactly the 15 guides and 4 templates of `catalog` are listed, with the titles, summaries, related topics and `appliesTo` of `interfaces.json`; the five retained guides (`authority`, `lifecycle`, `operations`, `processkit`, `start`) keep their base-commit texts of title, summary and related; the five reserved or invented identifiers give the undeclared-identifier results; a topic outside its range is not served; `_meta` carries product version, store version and source digest; every guide has a public page at its `publicPath`.

### J-GD-03: Guide structure and content

- **Kind:** offline.
- **Covers:** GD-010, GD-011, GD-012, GD-050, GD-051, GD-057, GD-058, GD-062.
- **Steps:** Lint every guide page (the guide `processkit` with its own sections); count bytes and steps; check the facts of `taskFacts` against the page text; extract the step markers of `adapt-feature`; check the statements of `docs.migrationGuide` against the page `migration` and the commands of its `procedure` against the commands that J-MG-33 and J-MG-34 of `v0-migration@v1` run.
- **Expected:** Every guide has the title and the six sections in order, at most 16384 bytes and 1 to 12 steps; each page contains its files and validate commands as written, states actor, activation, expected result and undo; `themes` separates the project default from the personal override; `adapt-feature` holds the recipe as the steps `(R1)` to `(R8)`, in order and once each, and the required statements; `features` names the template `feature` and the guide `adapt-feature`; `migration` holds every statement of `docs.migrationGuide`, names itself as the migration reference of an unknown `schemaVersion` and offers none of the commands `aibox env`, `aibox prune`, `aibox backup` and `aibox reset`.

### J-GD-04: Doctor linkage and retrieval

- **Kind:** offline.
- **Covers:** GD-011, GD-013, GD-014.
- **Steps:** Compare the doctor registry with the guide facts; run the 22 queries of `fixtures/queries.json` (14 written with the titles in view and 8 held-out phrasings) against the generated index with the ranker; measure the index.
- **Expected:** Every doctor remediation topic is a guide; every code that a guide names exists and the guide that a code names lists it; each query ranks its expected guide first, the held-out ones included; the index is at most 16384 bytes and 64 topics.

### J-GD-05: Generation and drift

- **Kind:** offline.
- **Covers:** GD-020, GD-021, GD-028, GD-030, GD-061.
- **Steps:** Run the generator twice; change a page body, a digest, a link target, a section name and a template file in turn, with and without regenerating; build the site.
- **Expected:** The two runs are byte-identical; each change fails with the first reason of the drift order; an unchanged tree passes; the index digest of every guide equals the digest of its page; the generated tables of `interfaces/resources.md` equal the indexes; a guide without a page or a page without an entry fails the build.

### J-GD-06: Lint samples

- **Kind:** offline.
- **Covers:** GD-022, GD-023, GD-025, GD-026.
- **Steps:** Run the lint on every file of `fixtures/guides/good` and `fixtures/guides/bad` (the `processkit` sample as the exempt guide and as an ordinary one), on a stale-pattern change of `docs-site/guide-lint.json`, and the stale samples against the docs-matrix pattern.
- **Expected:** The results equal `fixtures/guides/lint.golden.json`: no reason for the good sample, exactly one reason for each bad sample; the `processkit` sample is clean as that guide and gives `missing_section` as an ordinary one; a changed pattern changes the stale result without a code change; every string that the docs-matrix pattern matches is matched by the guide pattern.

### J-GD-07: Executable examples

- **Kind:** offline.
- **Covers:** GD-024, GD-025.
- **Steps:** Extract every fenced shell line that starts with `aibox` in every guide; parse it under `fixtures/guides/grammar.json`; run those that name a project below `examples/`.
- **Expected:** Every line parses; every URI and relative link resolves; each run exits as its front matter says (default 0) with an envelope that validates.

### J-GD-08: Untrusted text and byte identity

- **Kind:** offline.
- **Covers:** GD-026, GD-027, GD-040.
- **Steps:** Read each guide and template through resources, `get_guide` and `get_template` with a store built from a sample that holds an injection phrase, a hidden comment and a secret shape (which the generator must reject) and from the real store.
- **Expected:** The generator refuses the hostile samples with their reasons; the real store returns text and SHA-256 equal to the sources and equal between resource and tool; nothing is executed, interpreted or prefixed; the canary is nowhere.

### J-GD-09: Templates

- **Kind:** offline.
- **Covers:** GD-041, GD-042, GD-043.
- **Steps:** Read the templates `feature` and `local-feature`; compare each file with `fixtures/templates` and `lib/aibox-feature.sh` with `features/lib/aibox-feature.sh`; run the template `feature` in the harness with its placeholder digest; run doctor on a project that holds the template.
- **Expected:** The files are byte-equal; the template installs nothing and fails with `AIBOX_FEATURE_VERIFICATION_FAILED`; doctor reports `feature.adaptation` `digest_malformed`; the manifest has no forbidden metadata; the template `local-feature` is a valid definition.

### J-GD-10: Public pages and discovery

- **Kind:** offline.
- **Covers:** GD-004, GD-029, GD-030, GD-060, GD-061, GD-062.
- **Steps:** Build the v1 site; read `llms.txt` and the Markdown projection of each guide page; follow every link; read each page without an MCP client.
- **Expected:** The build succeeds with links and headings checked; `llms.txt` and the projections list each guide with the index title and summary and name the resource URI as optional; the page `interfaces/resources.md` states the optional resources, the new topics and the reserved ones.

### J-GD-20: Recipe on the snapshot

- **Kind:** offline.
- **Covers:** GD-050, GD-051, GD-052.
- **Steps:** Apply R1 to R5 to `fixtures/adapt/source` (which holds `lib/aibox-feature.sh`) with `fixtures/adapt/params.json`; compare with `fixtures/adapt/adapted`; apply the recipe to the live exemplar with the version 99.0.0 and check the normal form of `adaptation.normalForm`; omit each of R1 to R4 in turn; run doctor on the adapted tree and on the three broken variants.
- **Expected:** The snapshot result is byte-equal to the golden; only `devcontainer-feature.json`, `install.sh` and `lib/catalog.sh` changed; the live result is in normal form although its version list differs; every omission is detected; doctor shows no failed error for the adapted tree and shows the reasons of `recipe.golden.json` for the variants; the guide steps are R1 to R8 in order.

### J-GD-21: Acceptance test of the adaptation

- **Kind:** offline.
- **Covers:** GD-042, GD-053, GD-054, GD-056.
- **Steps:** In the gate image run `check-guidance-fixtures.py emit-live <dir>` (the recipe applied to the live source `features/src/kubernetes/k9s` with the version 99.0.0, the copies without R3 and without R4, and the fixture archives) and `node scripts/spec/check-adaptation-install.mjs <dir>` (the Feature harness with the fake downloader: each architecture, an unlisted version, a corrupted archive); run `aibox inspect` and `aibox doctor` on the project that selects the copy; extract the step markers of the guide.
- **Expected:** The added version installs (exit 0, executable, marker); the unlisted version fails with `AIBOX_FEATURE_UNSUPPORTED_VERSION` before change; the corrupted archive fails with `AIBOX_FEATURE_VERIFICATION_FAILED`; the exemplar source is byte-unchanged; inspect lists the copy; doctor shows no failed error; the markers of the guide are R1 to R8 in order, so a guide without a step fails the test; the variants without R3 and R4 fail the install, those without R1 and R2 fail doctor and the project that does not select the copy (R5) is not listed by inspect.

### J-GD-30: Adapted Feature on a real build

- **Kind:** host.
- **Covers:** GD-043, GD-055.
- **Steps:** On the disposable host, apply the recipe with a real upstream version and its producer digests fetched at run time, build the project with the pinned Dev Container CLI 0.89.0 with no `aibox` executable on the path, and run the tool in the image.
- **Expected:** The build succeeds; the tool reports the added version; the evidence validates under `schemas/host-evidence.schema.json`.

### J-GD-31: dependsOn with a local key

- **Kind:** host.
- **Covers:** GD-071.
- **Steps:** Build a project in which one local Feature declares `dependsOn` on another local Feature through a `./` key, with the pinned Dev Container CLI.
- **Expected:** The evidence records whether the key resolved (`dependsOnLocalKeyResolved`); the guide states the recorded result.

### J-GD-32: Protocol client on the host

- **Kind:** host.
- **Covers:** GD-070.
- **Steps:** With a protocol-level MCP client against `aibox mcp serve`, list the guides, read `adapt-feature` and the template `feature`.
- **Expected:** The 15 guides are listed; texts and digests equal the pages and sources of the candidate commit; the evidence holds counts, booleans and digests only.
