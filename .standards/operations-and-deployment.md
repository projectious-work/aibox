# Operations and deployment standard

## Purpose and scope

This standard defines how projectious.work software runs once deployed:
health signals, container hardening, network exposure, production hygiene,
runbooks, test instances, and database migrations. It applies to the
[service or worker profile](application-profiles.md#service-or-worker-service), to
remote MCP servers, and to every deployed instance of any product.

Terms in *italics* are [Semantic Anchors](https://github.com/llm-coding/Semantic-Anchors/tree/b297e1b84b6d8f72db99700f8cde033fdb387d03); see
[README](README.md#conventions).

Related topics have their own owners: logs and evidence in
[output, logging, and evidence](application-output-logging-and-evidence.md);
configuration in [application configuration](application-configuration.md);
secrets, TLS, and retention in
[secrets, data, and cryptography](secrets-data-and-cryptography.md);
tests and gates in
[verification and release engineering](software-verification-and-release-engineering.md);
and threat modelling in [application security](application-security.md).

## Health and lifecycle

- **OPS-001** Every service MUST expose a liveness endpoint, which reports
  that the process can make progress, and a readiness endpoint, which
  reports that it can serve requests, including its required backing
  services.
- **OPS-002** Health endpoints MUST NOT expose secrets, versions, internal
  host names, or dependency details to unauthenticated callers.

## Containers

`OPS-003` to `OPS-009` apply the *Principle of Least Privilege* to
containers.

- **OPS-003** Containers MUST run as a non-root user.
- **OPS-004** Containers MUST use a read-only root filesystem; writable
  paths are explicit, minimal volumes.
- **OPS-005** Containers MUST drop all Linux capabilities and add back only
  those the workload needs, with a recorded reason.
- **OPS-006** Containers MUST NOT run in privileged mode or allow privilege
  escalation.
- **OPS-007** Container images MUST be pinned by digest, built from a
  maintained base image, and rebuilt when that base image receives security
  updates.
- **OPS-008** Every workload MUST declare a memory request and limit and a
  CPU request; a CPU limit SHOULD be set where noisy neighbours matter.
- **OPS-009** On platforms that mount service-account tokens, workloads MUST
  NOT automount one. A workload that calls the platform API mounts a token
  scoped to that need.

## Network and exposure

- **OPS-010** Ingress MUST default to deny; egress SHOULD default to deny
  where the platform supports network policy. Each allowed flow is explicit
  and documented.
- **OPS-011** Data stores, caches, queues, and admin interfaces MUST NOT be
  reachable from the public internet.
- **OPS-012** External endpoints MUST serve HTTPS only, using the TLS rules
  of `SDC-017`. Plain HTTP MAY only redirect to HTTPS.

## Production environment

- **OPS-013** Production MUST NOT expose debug endpoints, profilers,
  interactive consoles, or verbose error pages.

Production holds no seed, demo, sample, or test data (`VER-026`).

## Runbook

- **OPS-015** Every deployed instance MUST have a runbook kept with the
  product's operations documentation and updated with every change that
  affects operation.
- **OPS-016** The runbook MUST contain these sections:
  - **Incidents:** detection, severity, escalation contacts by role, first
    actions, and communication.
  - **Backup and restore:** what is backed up, frequency, location,
    encryption, and a restore procedure tested at a recorded date within
    the last 12 months (setting `operations.restore_test_months`,
    [layered settings](application-profiles.md#layered-settings)).
  - **Retention and deletion:** the retention period and deletion procedure
    of each data store, as required by `SDC-012`.
  - **Recovery targets:** the recovery point objective (RPO) and recovery
    time objective (RTO), and how the backup and restore procedure meets
    them.
  - **Monitoring and capacity:** health signals, alerts and their
    thresholds, dashboards, resource limits, and capacity limits with the
    action to take when they are reached.

## Test instances

- **OPS-017** Test, staging, and preview instances MUST hold synthetic data
  only (`SDC-007`).
- **OPS-018** Test instances MUST use their own secrets (`SDC-002`) and
  temporary test-access passwords (`SDC-005`).

## Database migrations

- **OPS-019** PostgreSQL SHOULD be the default relational data store. A
  different store needs a recorded reason.
- **OPS-020** Schema changes MUST be versioned migration files committed
  with the code and reviewed like code.
- **OPS-021** Migrations in production MUST be forward-only. A faulty
  migration is corrected by a new migration, not by a rollback script run
  against production.
- **OPS-022** Breaking schema changes MUST use expand and contract: add the
  new structure, deploy code that works with both, migrate the data, then
  remove the old structure in a later release.
- **OPS-023** Every migration MUST be tested on synthetic data before it is
  deployed, including a run against a copy of the previous schema version.

## Retired rules

- OPS-014: retired in v3.0.0; see `VER-026`

## Agent briefing

> Every service has liveness and readiness endpoints. Containers run
> non-root, read-only, with all capabilities dropped except those recorded,
> no privilege, pinned images, resource limits, and no automounted token.
> Default-deny ingress, no public data stores, HTTPS only; no debug endpoints
> or test data in production. Every instance has a runbook; test instances
> hold synthetic data. Migrations are versioned, forward-only, expand/contract.
