# Overview


# Addons

aibox uses the Debian runtime image family (`base-debian-v0.26.x` for legacy releases, `base-debian-runtime-v0.27.0+` after the image-tag cutover) with **36 composable addons** that install language runtimes, tool bundles, documentation frameworks, and AI coding agents into your container.

## Managing Addons

### Via CLI

```bash
# See all available addons
aibox get addon

# Add an addon (updates aibox.toml and runs apply)
aibox set addon python

# Remove an addon
aibox delete addon python

# View addon details (tools, versions)
aibox describe addon rust

# Emit the machine-readable addon catalog index
aibox describe addon-catalog -o json
```

### Via aibox.toml

```toml
[addons.python.tools]
python = { version = "3.14" }
uv = { version = "0.14.0" }

[addons.rust.tools]
rustc = { version = "1.100.1" }
clippy = {}
rustfmt = {}

[addons.node.tools]
node = { version = "26" }
pnpm = { version = "12.30.1" }
```

Each addon has **default-enabled tools** that are included automatically, and **optional tools** you can enable explicitly. Tools with version selection let you pick from curated, tested versions.

Language addons also expose composable nested groups. For example,
`[addons.go.quality]`, `[addons.go.supply-chain]`, and
`[addons.go.release]` select the canonical `go-quality`, `supply-chain`, and
`go-release` recipes and expand their dependencies automatically. Nested
`[addons.<language>.<group>.tools]` entries use the same `version` and
`enabled` overrides as flat addons.

`aibox describe addon-catalog -o json` emits the stable `aibox.addon-catalog.v0`
index used by downstream automation. It includes each addon's profile intent,
automation usage class, supported aibox profiles, exported surfaces,
dependencies, and tool metadata. Canonical processkit `Artifact{kind=addon-spec}`
emission remains gated on the upstream processkit schema release.

After editing `aibox.toml`, run `aibox apply` to regenerate the Dockerfile and rebuild.

## Available Addons

### Language Runtimes

| Addon | Default Tools | Optional Tools |
|-------|--------------|----------------|
| `python` | python (3.12/3.13/3.14/3.15), uv (0.7/0.11.10/0.11.11/0.11.15/0.11.19/0.11.26/0.12.0/0.12.5/0.12.20/0.13.5/0.14.0) | poetry (1.8/2.0/2.4.1/2.5.1/2.5.3), pdm (2.22/2.26.9/2.27.0/2.28.0/2.28.1/2.28.2/2.29.2/2.29.3/2.29.8) |
| `rust` | rustc (1.90/1.91/1.92/1.93/1.94/1.94.1/1.96.0/1.96.1/1.97.1/1.98.0/1.98.1/1.99.1/1.100.1), clippy, rustfmt | — |
| `node` | node (20/22/24/26), pnpm (9/10/11.1.3/11.5.2/11.10.0/11.18.0/11.20.0/11.21.0/11.22.0/12.6.0/12.8.1/12.15.0/12.30.1) | yarn (4/4.16.0/4.17.0/4.18.1/4.19.0), bun (1.2/1.3.14/1.4.0/1.4.2/1.4.4/1.5.0) |
| `go` | go (1.25.12/1.26.3/1.26.4/1.26.5/1.26.6/1.27.0/1.27.1/1.27.3/1.27.5) | — |
| `go-quality` | goimports, staticcheck, golangci-lint, govulncheck, gosec | — |
| `typst` | typst (0.13.1/0.14.2/0.15.0/0.15.1) | — |
| `latex` | texlive-core, texlive-recommended, texlive-fonts, biber, texlive-code, texlive-diagrams, texlive-math | texlive-music, texlive-chemistry |

### Tool Bundles

| Addon | Default Tools | Optional Tools |
|-------|--------------|----------------|
| `infrastructure` | opentofu, ansible, packer | podman (rootless engine and Compose) |
| `supply-chain` | gitleaks, osv-scanner, syft, grype, cosign | — |
| `release` | shellcheck, hadolint | — |
| `go-release` | goreleaser (requires `go` and `release`) | — |
| `git-ui` | gh, lazygit | — |
| `preview-archive` | chafa, librsvg, poppler, timg, mupdf, entr, p7zip, resvg | — |
| `preview-enhanced` | rich, ffmpeg, ghostscript | — |
| `data-preview` | sqlite3, csvkit | — |
| `audio-voice` | sox, pulseaudio-utils, ALSA PulseAudio plugins | — |
| `kubernetes` | kubectl, helm, kustomize | k9s |
| `cloud-aws` | aws-cli | — |
| `cloud-gcp` | gcloud-cli | — |
| `cloud-azure` | azure-cli | — |
| `browser-testing` | @playwright/test, @axe-core/playwright, Chromium | Firefox, WebKit |
| `diagramming` | D2, Graphviz | Either renderer can be disabled independently |
| `data-visualization` | Vega CLI, Vega-Lite CLI | Either CLI can be disabled independently |
| `mermaid` | Mermaid CLI, Puppeteer Chrome headless shell | Puppeteer can be disabled when an external browser is configured |

### Documentation Frameworks

| Addon | Tools |
|-------|-------|
| `docs-mkdocs` | mkdocs + mkdocs-material |
| `docs-zensical` | zensical |
| `docs-docusaurus` | docusaurus |
| `docs-starlight` | starlight |
| `docs-mdbook` | mdbook |
| `docs-hugo` | hugo |

### AI Harnesses

AI harnesses are selected under `[ai]`, not as public addon blocks. aibox still
uses internal install recipes for container CLIs when `install = true`.

```toml
[ai]
harnesses = [
  { harness = "claude", enable = true, install = true },
  { harness = "codex", enable = true, install = true, version = "latest" },
]
```

Legacy `[addons.ai-*.tools]` entries are accepted for compatibility, but fresh
scaffolding keeps AI configuration in the `[ai]` section.

## Addons and Skills

As of v0.16.0, all skills live in [processkit](https://github.com/projectious-work/processkit).
Projects using `context.mode = "processkit"` install processkit skills under
`context/skills/` independently from addons. Projects using
`context.mode = "harness-only"` do not install processkit skills at all. There
is no longer an addon-driven "auto-deploy a skill" mechanism.

The relevant skills for each addon's tooling are still in the catalogue —
agents pick them up via skill descriptions, not via addon membership:

| Addon | Naturally relevant skills |
|-------|---------------------------|
| `python` | `python-best-practices`, `fastapi-patterns`, `pandas-polars` |
| `rust` | `rust-conventions`, `concurrency-patterns` |
| `go` | concurrency-patterns and the Go-flavoured patterns shipped upstream |
| `node` | `typescript-patterns`, `tailwind` |
| `latex` / `typst` | `documentation` |
| `git-ui` | `git-workflow` |
| `kubernetes` | `container-orchestration` |
| `cloudflare` | Cloudflare Tunnel workflows |
| `infrastructure` | terraform-flavoured patterns shipped upstream |

See [Skills (via processkit)](../skills/index.md) for the full split.

## How Addons Work

When you run `aibox apply`, the CLI:

1. Reads `[addons]` from `aibox.toml`
2. Looks up each addon definition from YAML files in `~/.config/aibox/addons/`
3. Merges your tool selections with addon defaults
4. Generates Dockerfile builder stages (for heavy builds like Rust, LaTeX)
5. Generates runtime `RUN`/`COPY` commands
6. Builds the container image

Addons that need compilation (Rust, LaTeX, infrastructure, Kubernetes) use **multi-stage Docker builds** -- heavy compilation happens in isolated builder stages, and only the final binaries are copied into the runtime image.

### Addon Definition Format

Addon definitions are YAML files stored in `~/.config/aibox/addons/` with category subdirectories (`languages/`, `tools/`, `docs/`, `ai/`). They are installed automatically by the install script and updated when you upgrade aibox.

## Extra Packages

For one-off apt packages not covered by addons, add a `RUN` line to
`.devcontainer/Dockerfile.local`. aibox appends the file to the generated
Dockerfile, after the addons, and never overwrites it. The build runs as `root`
at that point:

```dockerfile
RUN apt-get update && apt-get install -y --no-install-recommends \
    universal-ctags graphviz postgresql-client \
    && rm -rf /var/lib/apt/lists/*
```

Then run `aibox apply` to rebuild the image. See
[configuration](../container/configuration.md) for this and other
customizations.

## Version Selection

Each tool in an addon has a curated list of supported versions. Use `aibox describe addon <name>` to see available versions:

```bash
$ aibox describe addon python
Add-on: python
Recipe version: 1.0.0

  TOOL      DEFAULT    VERSION  SUPPORTED
  python        yes       3.14  3.12, 3.13, 3.14, 3.15
  uv            yes   0.14.0  0.7, 0.11.10, 0.11.11, 0.11.15, 0.11.19, 0.11.26, 0.12.0, 0.12.5, 0.12.20, 0.13.5, 0.14.0
  poetry         no      2.5.3  1.8, 2.0, 2.4.1, 2.5.1, 2.5.3
  pdm            no     2.29.8  2.22, 2.26.9, 2.27.0, 2.28.0, 2.28.1, 2.28.2, 2.29.2, 2.29.3, 2.29.8
```

Tools marked "DEFAULT: yes" are included automatically when you set the addon. Tools marked "no" must be explicitly listed in your `aibox.toml` to be installed.


---
Source: https://projectious-work.github.io/aibox/v0.x/v0.35.10/docs/addons/overview/index.md
