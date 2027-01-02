# Secrets, data, and cryptography standard

## Purpose and scope

This standard defines how projectious.work software handles secrets,
sensitive data, data classification, retention and deletion, and
cryptography. It applies to every repository, application, test suite, and
deployed instance. Projects add stronger controls according to their data
sensitivity and deployment model.

Terms in *italics* are [Semantic Anchors](https://github.com/llm-coding/Semantic-Anchors/tree/b297e1b84b6d8f72db99700f8cde033fdb387d03); see
[README](README.md#conventions).

Redaction mechanics are owned by the
[output, logging, and evidence standard](application-output-logging-and-evidence.md#redaction-and-data-handling);
configuration sources and authority by the
[configuration standard](application-configuration.md); the security model
and review by the [application security standard](application-security.md).

## Secrets and sensitive data

- **SDC-001** Secrets MUST NOT be committed or placed in any configuration
  file or layer. They are injected, referenced, or obtained from an approved
  secret store.
- **SDC-002** Every secret MUST be distinct per environment and per deployed
  instance (a tenant or installation; replicas of one deployment share it).
  Where the issuer allows it, the secret is generated for that environment;
  examples and templates contain placeholders only.
- **SDC-003** Plain variables MUST be used for switches and other
  non-sensitive settings; secret mechanisms MUST be used for credentials,
  keys, and tokens. A credential is never a plain variable, and a switch is
  never hidden as a secret.
- **SDC-004** Tokens and service credentials MUST follow *Principle of Least
  Privilege*: the narrowest scope, resource, and audience that the task
  needs, and an expiry. Long-lived tokens need a documented reason and a
  rotation date.
- **SDC-024** An agent that reads untrusted content SHOULD NOT be able to read
  the credentials it works with: they stay outside its environment, for
  example inserted by a gateway. Where the environment cannot do this, the
  credentials are short-lived and limited to the task, and the security model
  or the agent definition names the remaining risk. This applies to
  unattended agents and to agents on a developer's machine.
- **SDC-025** Outbound network access of an agent that reads untrusted
  content SHOULD be limited to named destinations.
- **SDC-005** Passwords for test access MUST be random, generated per use,
  and temporary; they are removed or expire when the test ends.
- **SDC-007** Test fixtures MUST use synthetic data: reserved domains (for
  example `example.com`), synthetic identities, and placeholders, never
  copies of real data.
- **SDC-009** Repositories and release artifacts MUST undergo secret
  scanning.
- **SDC-023** Every profile, including libraries and agents, MUST apply
  `LOG-010` (redaction before buffering, logging, telemetry, evidence
  export, test artifacts, or error rendering) and `LOG-011` (debug and raw
  modes) to anything it buffers, logs, exports, renders, or writes to test
  artifacts.

## Data classification, retention, and deletion

- **SDC-010** Every repository, data store, and dataset MUST carry a class
  from this scale and be handled according to it; an item inherits the class
  of its container unless it is marked otherwise. A repository declares its
  class in `repository.classification` of its `standards.toml`
  ([repository settings](application-profiles.md#repository-settings)); where
  the field is absent, a repository published under an open-source licence
  is `public`:

  | Class | Meaning | Handling |
  |---|---|---|
  | public | Approved for publication. | No restriction beyond integrity. |
  | internal | For the company and its contractors. | Not published; access by role. |
  | confidential | Customer data, personal data, private content, and business data whose disclosure causes harm. | Need-to-know access, encrypted in transit and at rest (`SDC-020`), redacted from logs and evidence. |
  | restricted | Secrets, keys, credentials, and data whose disclosure causes severe harm. | Secret store only, named holders, never in logs, evidence, tickets, or chat. |

- **SDC-011** Unclassified information MUST be treated as confidential until
  it is classified.
- **SDC-012** Every data store MUST have a defined retention period and
  deletion procedure, recorded in the specification and, where the store is
  deployed, in the instance's
  [runbook](operations-and-deployment.md#runbook). Backups, caches, logs, and
  exports count as data stores.
- **SDC-013** Retention MUST be the minimum the purpose needs, and the
  purpose is documented.
- **SDC-014** Deletion MUST reach every copy, including backups at their
  expiry, and is verifiable.
- **SDC-015** The specification standard requires a security and data
  section in every specification (see
  [specification layout and lifecycle](specification-layout-and-lifecycle.md)).
  That section MUST contain:
  - the external surfaces and trust boundaries, with a reference to the
    *STRIDE* threat model;
  - the data the feature creates, reads, or stores, with its class;
  - the retention period and deletion procedure for each data store;
  - the secrets and credentials needed, with scope and expiry;
  - the authentication and authorization model, including tenant
    boundaries;
  - the cryptography used, citing rows of the allow table; and
  - the rule IDs that do not apply, each with a reason (`PRF-036`).

## Data sent to AI services

These rules apply to agents that work in a repository and to products that call
a model of an external provider. Everything in a request counts as sent:
prompts, files, tool results, logs, and images.

- **SDC-026** Each AI service declared under `ABL-015` MUST name the highest data
  class (`SDC-010`) it may receive, in `agents.service_data_class` of
  `standards.toml`. Data of a higher class is not sent to it. A declared service
  without this entry receives at most `internal` data. No service receives
  `restricted` data.
- **SDC-027** Confidential data MUST go only to a service that the owner has
  approved for this class. The approval records the date and the answers to four
  questions: how long the provider keeps the data, whether it trains models with
  it, where it processes the data, and which contract covers it. Any other
  service receives the data only after masking (`SDC-028`).
- **SDC-028** Masking for an AI service MUST be done by a program before the data
  leaves the company, never by an instruction to the model. The documentation of
  the masking lists the kinds of data and the sources that it does not cover.
  Data from those sources keeps its class.

Example (informative):

```toml
[agents]
ai_services = ["<service A>", "<service B>"]
service_data_class = { "<service A>" = "confidential", "<service B>" = "public" }
```

## Cryptography

- **SDC-016** Software MUST NOT implement its own cryptographic algorithms,
  protocols, or constructions. It uses maintained, widely reviewed libraries
  through their high-level interfaces.
- **SDC-017** Network connections that leave the host or cross a trust
  boundary MUST use TLS 1.2 or newer, with certificate-chain and hostname
  verification enabled; TLS 1.3 is preferred. SSL and TLS 1.0 and 1.1 are
  disabled, and verification is never turned off outside a test fixture.
- **SDC-018** Software MUST use only the algorithms in this allow table. A
  change to the table is a standards change. The table governs the
  algorithms the software selects. Where an external protocol or peer
  requires another algorithm (X.509 chain validation, RS256 tokens from an
  identity provider, HMAC-SHA-1 in TOTP or HOTP, Git object IDs), the
  software MAY use it for that protocol only, and the security and data
  section (`SDC-015`) names it.

  | Purpose | Allowed |
  |---|---|
  | Symmetric encryption | AEAD only: AES-GCM (128 or 256 bit keys), ChaCha20-Poly1305 |
  | Hashing | SHA-256, SHA-384, SHA-512, SHA-3 family |
  | Message authentication | HMAC with SHA-256 or stronger |
  | Key derivation | HKDF with SHA-256 or stronger |
  | Password hashing | Argon2id (preferred), scrypt, bcrypt; PBKDF2-HMAC-SHA-256 with at least 600 000 iterations where FIPS or the framework requires it |
  | Signatures | Ed25519, ECDSA with P-256 or P-384, RSA-PSS with 3072 bit keys or larger |
  | Key exchange | X25519, ECDH with P-256 or P-384, their hybrids with ML-KEM |
  | Asymmetric encryption | RSA-OAEP with SHA-256 and 3072 bit keys or larger |

- **SDC-019** These MUST NOT be used for any security purpose: MD5 and SHA-1;
  DES and 3DES; RC4; Blowfish as a cipher; ECB mode; unauthenticated
  encryption modes; RSA PKCS#1 v1.5 encryption; new RSA keys under 3072
  bits; fixed or reused nonces and IVs; and plain or unsalted hashes for
  passwords. MD5 and SHA-1 MAY serve as non-security checksums, and
  protocol-required algorithms MAY be used as `SDC-018` allows.
- **SDC-020** Confidential and restricted data MUST be encrypted at rest.
- **SDC-021** Keys MUST live in a secret store, never in code, images,
  repositories, or ordinary configuration. Keys have an owner and a rotation
  procedure.
- **SDC-022** Randomness for keys, tokens, identifiers, nonces, and
  passwords MUST come from the operating system's cryptographically secure
  random number generator, directly or through a library that uses it.

## Retired rules

- SDC-006: retired in v3.0.0; see `SDC-023`, `LOG-010`
- SDC-008: retired in v3.0.0; see `SDC-023`, `LOG-011`

## Agent briefing

> Never commit secrets; keep them distinct per environment and instance; tokens
> least privilege with expiry. Fixtures are synthetic. Classify every repository
> and data store (public, internal, confidential, restricted); define retention
> and deletion. An AI service gets data only up to its declared class, never
> `restricted`. No own cryptography: verified TLS 1.2+, allow-table algorithms,
> confidential data encrypted at rest, keys in a secret store, OS randomness.
