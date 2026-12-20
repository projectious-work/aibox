---
title: "Adapt a Feature"
description: "Copy an aibox Feature into your project, add a tool version with its pinned digests, select the copy as a local Feature and check it with doctor and the Dev Container CLI."
weight: 70
---

# Adapt a Feature

## applies-to

This guide applies to aibox 1.x and to every Feature that follows the Tool Feature interface: a directory with `devcontainer-feature.json`, `install.sh` and `lib/` that holds `catalog.sh` and `aibox-feature.sh`. The Feature `kubernetes/k9s` is only the worked example.

Three things to know first. First, a copy of a Feature belongs to the project, which maintains its pins and its security updates; the copy does not follow the aibox Feature. Second, a header that says do not edit describes the generated source of aibox, not the copy, and the recipe replaces it. Third, the recipe works because the recipe needs no aibox executable to build: the Dev Container CLI builds the copy alone. Actor: the user or the project agent edits the files named in this guide.

## prerequisites

- The source directory of the Feature to copy, for example `features/src/kubernetes/k9s` in a checkout of aibox, with its `lib/aibox-feature.sh`.
- The version to add, and the SHA-256 of the producer's release archive for amd64 and arm64, taken from the producer's published checksums.
- A project with `.devcontainer/devcontainer.json` and the pinned Dev Container CLI.

## procedure

1. (R1) Copy the directory of the Feature (manifest, `install.sh`, `lib/`) to `.devcontainer/features/<id>`; choose an `<id>` that differs from the original.
2. (R2) In `.devcontainer/features/<id>/devcontainer-feature.json` set `id` and `name` to `<id>` and add the new version to the `enum` of `options.version`, in ascending version order.
3. (R3) In `.devcontainer/features/<id>/lib/catalog.sh` replace the generated-file header by an ownership note, set `AIBOX_FEATURE_ID` to `local/<id>` and add the version to `AIBOX_FEATURE_VERSIONS`.
4. (R4) In `.devcontainer/features/<id>/install.sh` add one line per architecture for the version with the SHA-256 of the producer's archive, ascending by version, amd64 before arm64: `  <version>/amd64) sha256=<digest> ;;` and `  <version>/arm64) sha256=<digest> ;;`.
5. (R5) In `.devcontainer/devcontainer.json` select the copy as `./features/<id>` with the option `version`.
6. (R6) Rewrite a `dependsOn` reference to the copy where another Feature of the project depends on the original.
7. (R7) Run `aibox doctor --context local --project . --format json` and read the guide named by each remediation; the findings of this task are `feature.adaptation`, `feature.dependencies` and `feature.ownership`.
8. (R8) Build with the Dev Container CLI; the aibox executable is not needed.

## validation

- Doctor reports no failed finding of severity `error` for the copy. A missing copy gives `feature.reference` with the reason `local_missing`; a version that is in the manifest but not in `lib/catalog.sh` gives `feature.adaptation` with `catalog_enum_mismatch` (and `feature.options` with `value_outside_enum` when the option is outside the enum); a version without a pinned digest gives `feature.adaptation` with `digest_missing`.
- `aibox inspect --context local --project . --format json` lists `./features/<id>` as a Feature reference with its option.
- The build succeeds and the tool in the image reports the added version. An unlisted version fails the install with `AIBOX_FEATURE_UNSUPPORTED_VERSION` before any change; a wrong digest fails it with `AIBOX_FEATURE_VERIFICATION_FAILED`.
- The change is live only after a rebuild.
- Whether the pinned Dev Container CLI resolves a `./` key in `dependsOn` is recorded by the host evidence of the release; until it is recorded, keep the dependency on a registry reference.
- Expected result: the copy passes doctor, the build installs the added version of the tool and an unlisted version is refused before any change.

## undo

Remove the `./features/<id>` entry from `.devcontainer/devcontainer.json`, delete `.devcontainer/features/<id>` and rebuild. The original Feature and the aibox source tree are never changed by the recipe.

## related

- [Diagnose a workspace with doctor](doctor.md)
- [Create a Feature from the template](features.md)
- [Select, version and disable optional tools](tools.md)
