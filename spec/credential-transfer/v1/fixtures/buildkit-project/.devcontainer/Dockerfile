# syntax=docker/dockerfile:1
# Fixture for credential-transfer@v1. The secret id is a placeholder; the
# harness supplies a per-run canary at build time through the native build
# invocation and never through ARG, ENV or COPY. The step writes nothing from
# the secret to the image.
FROM docker.io/library/debian:trixie-slim
RUN --mount=type=secret,id=fixture_token test -s /run/secrets/fixture_token
