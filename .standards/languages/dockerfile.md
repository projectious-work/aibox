# Dockerfile language guide

## Purpose and scope

Rules for container build files (`Dockerfile`, `Containerfile`) in
repositories that declare `dockerfile` in `standards.toml`. The general
rules are in the [language guides standard](../language-guides.md). Runtime
hardening (capabilities, read-only filesystems, resource limits) is in the
[operations and deployment standard](../operations-and-deployment.md).

## Style sources and toolchain

| ID | Job | Choice |
|---|---|---|
| **LNG-DKR-001** | Style source | Docker's Dockerfile best practices documentation |
| **LNG-DKR-002** | Documentation | Comments on non-obvious steps; OCI image annotations (`org.opencontainers.image.*` labels) for source, version, and licence |
| **LNG-DKR-003** | Linter | hadolint with a committed `.hadolint.yaml`; BuildKit build checks (`docker build --check`) |
| **LNG-DKR-004** | Formatter | None established; hadolint and review cover layout |
| **LNG-DKR-005** | Tests | The image is built in the local-fast gate; the product's tests run against the built image where the profile requires it |

## Verification commands

**LNG-DKR-006** The local-fast gate runs:

```sh
hadolint Dockerfile
docker build --check .
docker build .
```

## Base images

| ID | Class | Images |
|---|---|---|
| **LNG-DKR-007** | Use | Official or vendor-maintained images: distroless or `scratch` for static binaries, the language's official slim image otherwise |
| **LNG-DKR-008** | Allowed | Other maintained images with a published source and update cadence, after supply-chain review |
| **LNG-DKR-009** | Avoid | `latest` tags, unmaintained or anonymous community images |

## Rules

- **LNG-DKR-010** Builds are multi-stage: build tools stay in build stages;
  the final stage contains only the runtime and the artifact.
- **LNG-DKR-011** Base images are pinned by digest (`OPS-007`) in the form
  `FROM image:tag@sha256:...`; the tag stays for readability. Digest updates
  follow the [software supply-chain standard](../software-supply-chain.md).
- **LNG-DKR-012** The final image runs as a non-root user (`OPS-003`) with a
  numeric UID set by `USER`.
- **LNG-DKR-013** The final image is minimal: a distroless, `scratch`, or
  slim base without shells or package managers unless the product needs
  them.
- **LNG-DKR-014** Secrets never enter build arguments, environment variables,
  or layers; builds use `RUN --mount=type=secret`. See the
  [secrets standard](../secrets-data-and-cryptography.md#secrets-and-sensitive-data).
- **LNG-DKR-015** A `.dockerignore` excludes everything the build does not
  need, including `.git` and local environment files.
- **LNG-DKR-016** Local files are copied with `COPY`, not `ADD`;
  `ENTRYPOINT` and `CMD` use the exec (JSON array) form.
- **LNG-DKR-017** Package installation and cache cleanup happen in the same
  `RUN` instruction.
- **LNG-DKR-018** The review, or a check program of the project (`VER-054`), SHOULD look
  for a base image without a digest (`LNG-DKR-011`) and for a final stage without `USER`
  (`LNG-DKR-012`): hadolint reports neither.

## Agent briefing

> Dockerfile: Docker best practices; hadolint and `docker build --check`
> clean. Multi-stage builds; base images pinned by digest; non-root numeric
> `USER`; minimal final image. No secrets in args, env, or layers (use
> secret mounts); `.dockerignore`; `COPY` not `ADD`; exec-form `ENTRYPOINT`.
> Runtime hardening is in `operations-and-deployment.md`.
