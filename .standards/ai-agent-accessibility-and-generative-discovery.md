# AI-agent accessibility and generative discovery

## Purpose and scope

This standard defines how public projectious.work products make their released
knowledge and capabilities accessible to AI agents. It complements the
[open-source documentation strategy](open-source-documentation-strategy.md)
with three supported access paths:

1. canonical AI-readable product documentation;
2. public generative-discovery surfaces; and
3. a readily usable Model Context Protocol (MCP) server.

Terms in *italics* are [Semantic Anchors](https://github.com/llm-coding/Semantic-Anchors/tree/b297e1b84b6d8f72db99700f8cde033fdb387d03); see
[README](README.md#conventions).

The standard applies to public software, libraries, themes, specifications,
design systems, and other released technical products. It governs product
consumption, not repository operation. Agent contribution instructions,
repository mutation, internal context, development governance, and provider
harness integration are outside this standard.

## Principles

1. **AIA-001** **One product truth, several projections.** Human
   documentation, Markdown, generative-discovery files, and MCP resources
   describe the same released contract (*SSOT*). Generated projections are
   preferred to manually duplicated facts.
2. **AIA-002** **Documentation remains independently useful.** An agent MUST
   NOT need an MCP client to install, understand, or use the product.
3. **AIA-003** **MCP adds structured access** through read-only resources;
   tools follow [Optional MCP product tools](#optional-mcp-product-tools).
4. **AIA-004** **Released facts only.** Maturity, versions, compatibility,
   limitations, security boundaries, and examples match the released
   implementation; no AI-facing material describes unreleased features as
   available (`RMP-006`).
5. **AIA-005** **Open formats and stable identifiers.** Prefer Markdown,
   semantic HTML, JSON Schema, and stable canonical URLs over JavaScript-only
   presentation or proprietary agent formats.
6. **AIA-006** **Version alignment is a release property.** AI-facing
   surfaces are checked and published with the product version they
   describe.

## Required access paths

**AIA-007** Every in-scope project MUST provide the AI-readable product
documentation and the public generative-discovery files below, and SHOULD
provide the MCP access path. The paths are complementary: users can read the product documentation directly,
discover it through public generative surfaces, or connect an MCP client.

### AI-readable product documentation

**AIA-008** The repository MUST contain a canonical, clutter-free Markdown
product guide. It MAY be split into linked pages when the product cannot be
explained clearly in one bounded document.

**AIA-009** The guide MUST cover, where applicable:

- product identity, purpose, intended users, maturity, and non-goals;
- current version and supported compatibility range;
- prerequisites, installation, and a minimal successful example;
- concepts needed to use the product correctly;
- configuration, inputs, outputs, defaults, and public machine contracts;
- supported components, APIs, commands, extension or override points;
- task-focused examples whose commands and expected results are current;
- limitations, trust boundaries, privacy behavior, and external dependencies;
- troubleshooting, diagnostics, and support routes;
- upgrades, deprecations, migrations, and release history; and
- licences, third-party attribution, and asset or dependency provenance.

**AIA-010** The guide MUST distinguish normative reference from tutorials and
examples.

**AIA-011** Facts that also appear in schemas, package metadata, or generated
reference SHOULD be derived from, or checked against, those authoritative
sources.

**AIA-012** The published documentation site MUST expose the same material
as semantic HTML and SHOULD make the canonical Markdown source or an
equivalent `.md` representation directly retrievable.

**AIA-013** Essential information MUST remain usable without client-side
JavaScript.

### Public generative discovery

**AIA-014** The published documentation root MUST provide `/llms.txt` as a
concise index to authoritative product material. It MUST:

- identify the product and its purpose;
- identify the current documented version;
- link to the canonical getting-started, reference, compatibility, security,
  release, licence, and provenance material that applies;
- prefer stable canonical URLs and concise descriptions; and
- exclude secrets, internal context, unpublished plans, duplicated navigation,
  and generated noise.

**AIA-015** Projects SHOULD provide `/llms-full.txt` when a bounded, coherent
compilation improves offline or single-request consumption. It MUST NOT
become an unbounded dump of repository files, histories, generated assets, or
internal process records.

**AIA-016** The documentation site MUST also provide:

- a sitemap containing canonical public pages;
- an explicit `robots.txt` crawl policy;
- canonical link metadata and stable, descriptive URLs;
- accurate titles, descriptions, headings, and link text, with accessibility
  as `UID-008` requires;
- structured data only when it matches visible content; and
- visible version, recency, ownership, and provenance signals.

**AIA-017** `llms.txt` is a discovery aid, not access control,
authorization, or a promise of inclusion in a generative system. `robots.txt`
controls compliant crawler access; it does not provide product instructions
or repository authority.

### MCP access

**AIA-018** Every in-scope project SHOULD provide a documented, readily
usable, read-only MCP resource server once a shared company implementation
exists; until then it MAY provide a project-local one that meets this
standard. A planned shared server would be configured by a small per-project
manifest of references, not copied prose (informative).

**AIA-020** The baseline server MUST expose resources for the applicable
product material:

- product identity, version, status, and documentation index;
- getting started and minimal usage;
- configuration and machine-readable schemas;
- compatibility, limitations, and external dependencies;
- examples and public reference material;
- changelog, release, and migration guidance; and
- licence, attribution, and provenance.

**AIA-021** The repository MUST document one copyable command that starts the
server locally over stdio.

**AIA-022** Runtime and package versions MUST be pinned or constrained, and
startup MUST NOT require secrets, repository write access, or an external
network connection after installation unless that dependency is an explicit
part of the product contract. A remotely hosted transport MAY additionally be
offered.

**AIA-023** The resource server MUST NOT expose private company context,
credentials, unpublished plans, repository-operations records,
maintainer-only operations, or arbitrary repository file access.

The server is built under
[Building an MCP server](agent-native-product-interfaces.md#building-an-mcp-server)
(`ANI-053` to `ANI-071`), which also owns its version reporting and startup
time.

## Optional MCP product tools

**AIA-024** Tools follow the *Principle of Least Privilege*: product access
does not grant permission to change a repository or external system.

**AIA-025** A project SHOULD expose MCP tools when they add safe, meaningful
product functionality, such as validating configuration, generating a starter
file, querying supported capabilities, or performing a bounded product
operation. Merely wrapping document retrieval in a tool is insufficient;
documents belong in MCP resources.

**AIA-027** A tool that creates content SHOULD return the proposed content to
the client rather than writing to the user's filesystem unless direct
mutation is the product's explicit purpose.

**AIA-029** Every tool follows the schema and outcome rule `ANI-020`.
Side-effect-free tools (validation, returning generated content) need
nothing more. Tools with side effects MUST also conform to
[Agent-native product interfaces](agent-native-product-interfaces.md), which
defines the shared application-core, CLI-parity, capability, authorization,
durable-operation, prompt/tool-safety, and recovery contract. The mandatory
read-only resource-server baseline in this document does not by itself make a
product operationally agent-native.

**AIA-030** Remote protected servers MUST follow the current MCP
authorization and transport requirements and the
[remote-transport rules](agent-native-product-interfaces.md#transport-and-deployment)
of Agent-native product interfaces.

**AIA-031** A project MUST NOT add a write-capable tool merely to satisfy
this standard; a mutating tool requires an explicit product need,
authorization design, and human control.

## Release and verification requirements

**AIA-035** The local verification suite MUST check, as applicable:

- canonical documentation and public schemas are internally consistent;
- documentation examples and declared startup commands work;
- all required `/llms.txt` links resolve to canonical public material;
- `/llms-full.txt`, when present, is bounded and contains no excluded content;
- sitemap, canonical metadata, and crawler directives are valid;
- the MCP server starts from the documented command;
- MCP resource discovery returns the declared resources;
- every declared resource can be read and identifies the applicable version;
- undeclared files and private/internal paths cannot be read through MCP;
- tool schemas, errors, timeouts, and side-effect boundaries are tested; and
- generated projections are clean or reproducibly regenerated.

**AIA-037** The GitHub release notes and documentation changelog SHOULD state
material changes to public schemas, MCP resources, tools, or discovery paths.

**AIA-038** The documentation site and, where provided, the local stdio MCP
server are release surfaces. A project without the documentation site is not
conformant and MUST document the gap visibly until it is resolved. A project
without an MCP server states that visibly in its README and documentation.

## Relationship to other standards

Owners elsewhere: human documentation (`DOC`), machine contracts (`CMP`),
supply chain (`SSC`), secrets (`SDC`), security (`SEC`), building any MCP server
and operational MCP tools (`ANI`), and release evidence (`VER`). Repository operability for AI
agents is outside this standard.

## References

- [The `llms.txt` proposal](https://llmstxt.org/)
- [Robots Exclusion Protocol, RFC 9309](https://www.rfc-editor.org/rfc/rfc9309.html)

## Retired rules

- AIA-026: retired in v3.0.0; see `ANI-020`
- AIA-028: retired in v3.0.0; see `AIA-029`
- AIA-036: retired in v3.0.0; see `AIA-004`
- AIA-019: retired in v3.0.0; see `AIA-018`
- AIA-032: retired in v3.0.0; shared-server design, not a repository rule; see `AIA-018`
- AIA-033: retired in v3.0.0; see `AIA-023`, `AIA-035`, `ANI-063`, `ANI-064`
- AIA-034: retired in v3.0.0; see `AIA-018`

## Agent briefing

> Every public product offers an AI-readable Markdown product guide and public
> generative-discovery files over one released truth, and SHOULD offer a
> read-only MCP resource server (MAY until the shared server exists). Documentation stays usable
> without MCP; MCP tools exist only for real product functionality; mutating
> tools need explicit authorization design. AI-facing surfaces are versioned
> and verified with the release.
