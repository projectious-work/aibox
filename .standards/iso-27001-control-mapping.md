# ISO/IEC 27001:2022 control mapping

## Purpose and scope

This standard maps the company's engineering rules to the controls of
ISO/IEC 27001:2022 Annex A. It helps an organization that runs an information
security management system (ISMS) find which company rules contribute to a
control and which evidence they produce.

The mapping is informative. Following the company standards does not make a
product or an organization certified or conformant to ISO/IEC 27001. Only an
organization's own ISMS, its Statement of Applicability, and an audit can
establish that.

Annex A has 93 controls in four themes: 5 organizational (37), 6 people (8),
7 physical (14), and 8 technological (34). Controls for people, physical
security, and most organizational topics are outside these engineering
standards; they belong to the organization's ISMS.

Rule IDs follow [Rule IDs](README.md#rule-ids). Where no single rule ID
fits, a standard is cited by section link.

Terms in *italics* are [Semantic Anchors](https://github.com/llm-coding/Semantic-Anchors/tree/b297e1b84b6d8f72db99700f8cde033fdb387d03); see
[README](README.md#conventions).

## Mapping rules

- **ISO-001** This mapping, and any statement derived from it, MUST NOT
  claim ISO/IEC 27001 certification or conformity, and MUST NOT be presented
  as a Statement of Applicability.
- **ISO-002** A change that adds a rule a control depends on, or retires a
  mapped rule or changes its intent, MUST update this mapping in the same
  change.
- **ISO-004** A repository that uses this mapping as audit input MUST keep
  the evidence of each [conformity check](#conformity-checks) at the
  location the table names. A missing record counts as a failed check.
- **ISO-005** Control numbers and titles follow ISO/IEC 27001:2022. Adopting
  a later edition is a standards change.

## Conformity checks

Each check produces evidence in a fixed place, so a reviewer or auditor can
sample it without asking the team.

| Check | Rules | Evidence | Where |
|---|---|---|---|
| Static security analysis | `SSC-026` | Analyzer result for the exact revision | Pull request |
| Security review of a change | `SEC-019`, `SEC-021`, `SEC-023`, `SEC-024` | Complete findings list with rule ID, `file:line`, severity, and disposition | Pull request |
| Secret scanning | `SDC-009` | Scan result for the repository and the release artifacts | Pull request and release record |
| Software bill of materials (SBOM) | `SSC-014` | SBOM for every published package, image, binary, and archive | Release artifacts, listed in the release record (`VER-040`) |
| Licence scan | `SSC-012` | Scan result against the licence table | Release preparation evidence |
| Vulnerability handling and fix deadlines | `SSC-018`, `SSC-028` | Raw scanner output, normalized disposition, fix or `accepted` disposition with dates | Release record; findings with their `SEC-023` disposition |
| Runbook | `OPS-015`, `OPS-016` | Runbook with a dated restore test and recovery targets | Operations documentation of the instance |
| Access and approval records | `GIT-060`, `GIT-062`, `VER-040` | Approver, approval channel, approved revision; pre-approved class and check results | Pull request and release record |
| Security test run | `SCT-007`, `SCT-008`, `SCT-018`, `SCT-021` | Test plan, run record (`LOG-014`), findings with status, severity, and disposition | Release preparation evidence |
| Rule exceptions | `PRF-005`, `PRF-036` | Rule ID, reason, approving person, expiry | `standards.toml` |

## Document control

The company standards are controlled documents:

- **Versioned and tagged:** each release of the standards has a semantic
  version and an annotated tag `vX.Y.Z` (`GIT-036`, `GIT-039`).
- **Approved:** every change merges only with the approval its repository
  declares (`GIT-050`); standards changes are approved by the owner.
- **Changelogged:** every user-visible change is recorded in `CHANGELOG.md` under
  *Keep a Changelog* (`RDO-012`, `RDO-013`).
- **Distributed and pinned:** a consuming repository records the installed
  version and checks it for local edits and drift
  ([README](README.md)).
- **Citable:** rules have stable IDs that are never reused
  ([Rule IDs](README.md#rule-ids)).

## Annex A mapping

Coverage values: **mapped** means company rules address the control's
engineering part; **partial** means they contribute but the ISMS must add
more; **ISMS** means the control is outside these standards.

These controls are ISMS and are omitted from the tables below: 5.4, 5.5, 5.6,
5.10, 5.11, 5.13, 5.20, 5.35; 6.1, 6.2, 6.3, 6.4, 6.5, 6.6, 6.7; 7.1 to 7.14;
8.1, 8.17, 8.23.

### 5 Organizational controls

| Control | Title | Company rules | Coverage |
|---|---|---|---|
| 5.1 | Policies for information security | The standards as topic-specific engineering policies; [document control](#document-control) | partial |
| 5.2 | Information security roles and responsibilities | `ABL-007`, `ABL-012`, `GIT-050`, `VER-007` | partial |
| 5.3 | Segregation of duties | `GIT-052`, `ANI-038`, `VER-007`, `PRF-006` | partial |
| 5.7 | Threat intelligence | `SSC-027`, `SEC-002` | partial |
| 5.8 | Information security in project management | `SPL-029`, `SDC-015`, `SEC-019` | mapped |
| 5.9 | Inventory of information and other associated assets | `SEC-001`, `SDC-012`, `SSC-001`, `SSC-014`, `SSC-023`, `ABL-013` | partial |
| 5.12 | Classification of information | `SDC-010`, `SDC-011` | mapped |
| 5.14 | Information transfer | `SDC-017`, `OPS-012`, `ABL-015` | partial |
| 5.15 | Access control | `SEC-014`, `SEC-016`, `SEC-018`, `ANI-036`, `ANI-037` | mapped |
| 5.16 | Identity management | `ANI-032`, `ANI-033` | partial |
| 5.17 | Authentication information | `SDC-001`, `SDC-002`, `SDC-003`, `SDC-004`, `SDC-005` | mapped |
| 5.18 | Access rights | `SDC-004`, `OPS-009`, `GIT-070` | partial |
| 5.19 | Information security in supplier relationships | `SSC-001`, `SSC-002`, `ABL-015` | partial |
| 5.21 | Managing information security in the ICT supply chain | `SSC-003`, `SSC-013`, `SSC-014`, `SSC-015`, `SSC-025` | mapped |
| 5.22 | Monitoring, review and change management of supplier services | `SSC-004`, `SSC-027` | partial |
| 5.23 | Information security for use of cloud services | `OPS-010`, `OPS-011`; [operations and deployment](operations-and-deployment.md) | partial |
| 5.24 | Information security incident management planning and preparation | `OPS-016`, `SEC-001`, `DOC-047` | partial |
| 5.25 | Assessment and decision on information security events | `SEC-022`, `SEC-023`, `SCT-012`, `SCT-015` | partial |
| 5.26 | Response to information security incidents | `SSC-028`, `GIT-039`, `OPS-016` | partial |
| 5.27 | Learning from information security incidents | `SEC-025`, `VER-029` | mapped |
| 5.28 | Collection of evidence | `VER-040`, `SSC-018`; [evidence integrity](application-output-logging-and-evidence.md#evidence-integrity) | partial |
| 5.29 | Information security during disruption | `OPS-016` | partial |
| 5.30 | ICT readiness for business continuity | `OPS-016` | partial |
| 5.31 | Legal, statutory, regulatory and contractual requirements | `SSC-007`, `SDC-013` | partial |
| 5.32 | Intellectual property rights | `SSC-006`, `SSC-007`, `SSC-012`, `DOC-048` | mapped |
| 5.33 | Protection of records | `VER-040`, `VER-041`, `GIT-039`, `SPL-038` | partial |
| 5.34 | Privacy and protection of PII | `SDC-007`, `SDC-010`, `SDC-013`, `SDC-014`, `SEC-005` | partial |
| 5.36 | Compliance with policies, rules and standards for information security | `PRF-005`, `SEC-021`; [conformity checks](#conformity-checks) | mapped |
| 5.37 | Documented operating procedures | `OPS-015`, `OPS-016`, `DOC-066` | mapped |

### 6 People controls

| Control | Title | Company rules | Coverage |
|---|---|---|---|
| 6.8 | Information security event reporting | `SEC-001`, `DOC-047` | partial |

### 7 Physical controls

All 14 physical controls are ISMS.

### 8 Technological controls

| Control | Title | Company rules | Coverage |
|---|---|---|---|
| 8.2 | Privileged access rights | `OPS-006`, `SEC-028`, `SDC-004`, `GIT-065` | mapped |
| 8.3 | Information access restriction | `SEC-016`, `SEC-018`, `ANI-031`, `AIA-023` | mapped |
| 8.4 | Access to source code | `GIT-067`, `GIT-068`, `GIT-070`, `GIT-073` | partial |
| 8.5 | Secure authentication | `SEC-015`, `SEC-034`, `SDC-004`, `ANI-036` | partial |
| 8.6 | Capacity management | `OPS-008`, `OPS-016` | mapped |
| 8.7 | Protection against malware | `SSC-013`, `OPS-007` | partial |
| 8.8 | Management of technical vulnerabilities | `SSC-025`, `SSC-026`, `SSC-027`, `SSC-028`, `SSC-029`, `SEC-025` | mapped |
| 8.9 | Configuration management | `OPS-007`, `SDC-003`, `LNG-011`; [application configuration](application-configuration.md) | mapped |
| 8.10 | Information deletion | `SDC-012`, `SDC-014` | mapped |
| 8.11 | Data masking | `SDC-023`, `LOG-010`, `LOG-011` | mapped |
| 8.12 | Data leakage prevention | `SEC-005`, `SDC-009`, `ANI-039`, `AIA-023` | mapped |
| 8.13 | Information backup | `OPS-016` | mapped |
| 8.14 | Redundancy of information processing facilities | `OPS-016` | partial |
| 8.15 | Logging | [output, logging, and evidence](application-output-logging-and-evidence.md) | mapped |
| 8.16 | Monitoring activities | `OPS-001`, `OPS-016` | partial |
| 8.18 | Use of privileged utility programs | `SEC-028`, `OPS-013` | partial |
| 8.19 | Installation of software on operational systems | `OPS-007`, `VER-021`, `VER-028`; [host-phase execution](human-controlled-host-phase-execution.md) | mapped |
| 8.20 | Networks security | `OPS-010`, `OPS-011` | mapped |
| 8.21 | Security of network services | `OPS-012`, `SDC-017`, `SEC-012`, `SEC-013` | mapped |
| 8.22 | Segregation of networks | `OPS-010`, `OPS-011` | partial |
| 8.24 | Use of cryptography | `SDC-016`, `SDC-017`, `SDC-018`, `SDC-019`, `SDC-020`, `SDC-021`, `SDC-022` | mapped |
| 8.25 | Secure development life cycle | `SEC-019`; [spec-driven cycle](spec-driven-development-cycle.md), [Git](git-branching-and-releases.md), [verification](software-verification-and-release-engineering.md) | mapped |
| 8.26 | Application security requirements | `SEC-001`, `SEC-002`, `SPL-029` | mapped |
| 8.27 | Secure system architecture and engineering principles | `ARC-008`, `SEC-004`, `ANI-006`, `ANI-013` | mapped |
| 8.28 | Secure coding | `SEC-006`, `SEC-007`, `SEC-008`, `SEC-009`, `SEC-029`, `SEC-030`, `SEC-031`, `SEC-032`, `SEC-033`, `ARC-027`, `ARC-028`; [language guides](language-guides.md) | mapped |
| 8.29 | Security testing in development and acceptance | `SEC-003`, `SEC-025`, `SSC-026`, `ANI-050`, `ANI-052`, `SCT-007` to `SCT-014` | mapped |
| 8.30 | Outsourced development | `GIT-050`, `VER-015` | partial |
| 8.31 | Separation of development, test and production environments | `OPS-017`, `OPS-018`, `SSC-016`, `GIT-043` | mapped |
| 8.32 | Change management | `GIT-050`, `GIT-058`, `VER-014`, `VER-015`, `OPS-020`; [change classification](compatibility-and-machine-interfaces.md#change-classification) | mapped |
| 8.33 | Test information | `SDC-007`, `OPS-017`, `VER-026`, `SCT-019` | mapped |
| 8.34 | Protection of information systems during audit testing | `SCT-001`, `SCT-002`, `SCT-003`, `SCT-004` | partial |

## Retired rules

- ISO-003: retired in v3.0.0; the README rule-ID conventions require every reference to resolve

## Agent briefing

> Informative map from rule IDs to ISO/IEC 27001:2022 Annex A controls; never
> claim certification or conformity. People, physical, and most organizational
> controls belong to the organization's ISMS. Conformity checks leave evidence
> where listed: SAST, SBOM, licence scan, vulnerability deadlines, secret scan,
> security test runs, runbooks, approvals. Update the mapping in the same change as a mapped rule;
> every cited ID resolves.
