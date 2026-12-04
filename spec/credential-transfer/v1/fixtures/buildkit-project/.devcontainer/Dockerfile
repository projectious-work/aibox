# syntax=docker/dockerfile:1
# Fixture for credential-transfer@v1. The secret id is a placeholder; the
# harness supplies a per-run canary at build time through the native build
# invocation and never through ARG, ENV or COPY. The step writes nothing from
# the secret to the image. required=true makes the build fail, and produce no
# image, when the secret is not supplied.
FROM debian:trixie-slim@sha256:a99cfc517144bc59b1978475ec53b46ecabec7e43635402ee5b77cc54cd1b20a
RUN --mount=type=secret,id=fixture_token,required=true test -s /run/secrets/fixture_token
