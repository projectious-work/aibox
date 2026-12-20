# Native starter: this file is project-owned after migration.
FROM debian:trixie-slim@sha256:a99cfc517144bc59b1978475ec53b46ecabec7e43635402ee5b77cc54cd1b20a
ARG USERNAME=aibox
ARG HARNESS=none
COPY install-tools.sh /tmp/install-tools.sh
RUN sh /tmp/install-tools.sh "$HARNESS" && rm /tmp/install-tools.sh \
    && useradd --create-home --uid 1000 --shell /bin/bash "$USERNAME"
ENV HOME=/home/${USERNAME}
USER ${USERNAME}
CMD ["sleep", "infinity"]

# Project-specific layers (from Dockerfile.local, migrated verbatim)
RUN echo local layer
