---
title: "LaTeX browser preview"
description: "Serve built PDFs read-only in a browser, on loopback only."
weight: 76
---

# LaTeX browser preview


The browser preview is a small server, `aibox-pdf-server`, that serves the PDFs listed in `<cache_dir>/preview/documents.json` (written by `aibox-tex`). It serves nothing else, accepts only `GET` and `HEAD`, writes nothing and makes no outbound connection.

## Enable the preview {#enable-the-preview}

The default is a Compose service `latex-preview` next to the workspace: a `FROM scratch` image with the server, read-only, user 65532, no capabilities, the cache directory mounted read-only and the port published on `127.0.0.1` only.

```yaml
services:
  latex-preview:
    image: "ghcr.io/projectious-work/aibox-preview@sha256:0000000000000000000000000000000000000000000000000000000000000000"
    command:
      - "serve"
      - "--root"
      - "/preview"
      - "--bind"
      - "0.0.0.0"
      - "--port"
      - "8765"
    read_only: true
    user: "65532:65532"
    cap_drop:
      - "ALL"
    mem_limit: "128m"
    pids_limit: 64
    restart: "no"
    volumes:
      - type: "bind"
        source: "../.latex-cache"
        target: "/preview"
        read_only: true
    ports:
      - mode: "host"
        host_ip: "127.0.0.1"
        target: 8765
        published: "8765"
        protocol: "tcp"
    healthcheck:
      test:
        - "CMD"
        - "/usr/local/bin/aibox-pdf-server"
        - "healthcheck"
        - "--port"
        - "8765"
      interval: "30s"
      timeout: "3s"
      retries: 3
```

The members of the Dev Container definition:

```json
{
  "dockerComposeFile": "[\"docker-compose.yml\"]",
  "service": "workspace",
  "runServices": [
    "workspace",
    "latex-preview"
  ],
  "portsAttributes": {
    "8765": {
      "label": "LaTeX preview",
      "onAutoForward": "ignore"
    }
  }
}
```

## Choose the port {#choose-the-port}

To choose another port, change the published port and the `--port` of the service command together (for example `18765`); the health check takes the same port. A service that publishes any other port is reported by `aibox-tex check`.

## Exposure and access {#exposure-and-access}

There is no authentication. The default is loopback only: the PDFs are reachable from the browser of the engine host and by every local user of that host, from no other machine. A public bind (`host_ip` that is not a loopback address) is an operator decision that the lifecycle does not review: aibox documents it, never generates it and `aibox-tex check` reports it as `preview_public_bind` (error). The server refuses a `Host` header that is not `localhost`, `127.0.0.1` or `[::1]` (or a value of `--allowed-host`), either alone or followed by `:` and a port of up to five digits and nothing else, and every request that a browser marks as cross-site or same-site. The log of the server never holds a control character of a request.

## Approvals {#approvals}

The cache bind mount `../.latex-cache` is a relative bind mount: building, starting or rebuilding the project through aibox needs the host approval of the operator for every build, up and rebuild, and `aibox-tex check` reports `preview_lifecycle_approval` as a notice. The example sets no lifecycle command.

## Remote hosts {#remote-hosts}

On a remote engine host forward the loopback port (an SSH tunnel). With a client that implements `forwardPorts` use the variant `forward-port`; Codespaces needs `--allowed-host`.

```yaml
services:
  latex-preview:
    image: "ghcr.io/projectious-work/aibox-preview@sha256:0000000000000000000000000000000000000000000000000000000000000000"
    command:
      - "serve"
      - "--root"
      - "/preview"
      - "--bind"
      - "0.0.0.0"
      - "--port"
      - "8765"
    read_only: true
    user: "65532:65532"
    cap_drop:
      - "ALL"
    mem_limit: "128m"
    pids_limit: 64
    restart: "no"
    volumes:
      - type: "bind"
        source: "../.latex-cache"
        target: "/preview"
        read_only: true
    healthcheck:
      test:
        - "CMD"
        - "/usr/local/bin/aibox-pdf-server"
        - "healthcheck"
        - "--port"
        - "8765"
      interval: "30s"
      timeout: "3s"
      retries: 3
    expose:
      - "8765"
```

```json
{
  "dockerComposeFile": "[\"docker-compose.yml\"]",
  "service": "workspace",
  "runServices": [
    "workspace",
    "latex-preview"
  ],
  "forwardPorts": [
    "latex-preview:8765"
  ],
  "portsAttributes": {
    "latex-preview:8765": {
      "label": "LaTeX preview",
      "onAutoForward": "notify"
    }
  }
}
```

Where the definition has no Compose file the variant `in-container` runs the server in the workspace container with `aibox-tex preview`:

```json
{
  "forwardPorts": [
    8765
  ],
  "portsAttributes": {
    "8765": {
      "label": "LaTeX preview",
      "onAutoForward": "notify"
    }
  }
}
```

## What the preview serves {#what-the-preview-serves}

`/` is the viewer of the only document or an index; `/documents/NAME/` the viewer, `/documents/NAME/document.pdf` the PDF (single `bytes=a-b` ranges are honoured), `/documents/NAME/events` a server-sent-event stream that announces a new revision after the file has been stable for two polls of 250 ms, and `/health`. A file that does not start with `%PDF-` is not served. At most 32 event streams, 128 connections and 256 MiB per PDF.

## Stopping {#stopping}

The server stops on SIGTERM or SIGINT: it stops accepting, ends its event streams and exits 0 within 5 seconds. `docker compose stop` and `down` and the Dev Container shutdown stop it with the rest of the project; no host process is started. `aibox-tex preview` runs in the foreground and ends with Ctrl-C.

## Check {#check}

`aibox-tex check` reads the Compose files that `dockerComposeFile` names and prints `preview exposure: loopback, read-only` or `preview exposure: not read-only loopback`. The Dev Container CLI forwards no port: from the command line use `docker exec` with `aibox-tex preview` and your own port forward.
