---
title: "Maintain the documentation site"
description: "How the release manifest, candidate records, stamps and the guarded deployment keep every published documentation tree intact."
weight: 90
---

# Maintain the documentation site

## applies-to

This section is for maintainers who publish the aibox documentation. It describes the documentation matrix contract (`docs/specs/docs-matrix/v1`) as implemented by `scripts/docs-matrix`, `scripts/build-docs.sh` and `scripts/deploy-docs.sh`. It does not apply to readers of the product documentation.

- [The documentation matrix](docs-matrix.md) explains the manifest, the candidate record, the site profile, the stamp, the archive layout, the immutability rule and the guard.
- [Publish, withdraw, migrate and recover](deploy.md) explains the deployment options, the dry run, the withdrawal, the migration and the recovery steps.
