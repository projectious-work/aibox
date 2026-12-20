---
title: "File previews"
description: "The formats that aibox-preview and Yazi preview, their bounds, fallbacks and cache."
weight: 71
---

# File previews


The opt-in Feature `workspace/preview` gives the terminal workspace file previews. It installs the helpers `aibox-preview`, `aibox-tex`, `aibox-copy` and `aibox-pdf-server`, the Yazi assets that `aibox refresh` copies into the workspace, a Vim defaults file and Vim itself. Nothing is installed by the Feature for the optional tools below: each has its own Feature, and a missing tool is never an error.

## Formats and previewers {#formats-and-previewers}

`aibox-preview render FILE` classifies a file by its first bytes and its extension and walks the chain of the format: the first available tool wins, then the built-in text preview, then a card (name, size, type). The same chain serves Yazi (through the plugin `aibox-preview.yazi`) and the full-pane viewers. `aibox-preview formats` prints this table.

| Format | Extensions | Previewer | Tools (Feature) | Fallback |
|---|---|---|---|---|
| Text and code (`text`) | any other file | `yazi-code` | `bat` (`preview/enhanced/bat`) | text-head then card |
| Excalidraw (`excalidraw`) | `excalidraw` | `yazi-code` | `bat` (`preview/enhanced/bat`) | text-head then card |
| Directory (`directory`) | any other file | `yazi-dir` | none | yazi-dir |
| Markdown (`markdown`) | `md`, `markdown`, `mdown`, `mkd` | `aibox-preview` | `glow` (`preview/enhanced/glow`), `bat` (`preview/enhanced/bat`) | text-head then card |
| reStructuredText (`rst`) | `rst` | `aibox-preview` | `bat` (`preview/enhanced/bat`) | text-head then card |
| JSON (`json`) | `json` | `aibox-preview` | `bat` (`preview/enhanced/bat`) | text-head then card |
| Jupyter notebook (`ipynb`) | `ipynb` | `aibox-preview` | `bat` (`preview/enhanced/bat`) | text-head then card |
| Raster image (`image`) | `jpg`, `jpeg`, `png`, `gif`, `webp`, `bmp`, `tiff`, `tif` | `aibox-preview` | `chafa` (`preview/archive/chafa`) | image-native then card |
| SVG (`svg`) | `svg` | `aibox-preview` | `resvg` (`preview/archive/resvg`), `rsvg-convert` (`preview/archive/librsvg`) | text-head then card |
| EPS (`eps`) | `eps` | `aibox-preview` | `gs` (`preview/enhanced/ghostscript`) | text-head then card |
| PDF (`pdf`) | `pdf` | `aibox-preview` | `pdftoppm` (`preview/archive/poppler`), `mutool` (`preview/archive/mupdf`), `pdftotext` (`preview/archive/poppler`) | card |
| Video (`video`) | `mp4`, `mkv`, `webm`, `avi` | `aibox-preview` | `ffmpeg` (`preview/enhanced/ffmpeg`), `ffprobe` (`preview/enhanced/ffmpeg`) | card |
| Audio (`audio`) | `mp3`, `flac`, `ogg`, `opus`, `wav`, `m4a` | `aibox-preview` | `ffprobe` (`preview/enhanced/ffmpeg`) | card |
| Archive (`archive`) | `zip`, `tar`, `tgz`, `tar.gz`, `tar.bz2`, `tar.xz`, `gz`, `bz2`, `xz`, `7z` | `aibox-preview` | `7z` (`preview/archive/p7zip`) | card |
| CSV (`csv`) | `csv` | `aibox-preview` | `csvlook` (`data/preview/csvkit`) | text-head then card |
| TSV (`tsv`) | `tsv` | `aibox-preview` | `csvlook` (`data/preview/csvkit`) | text-head then card |
| Excel (`spreadsheet`) | `xls`, `xlsx` | `aibox-preview` | `in2csv` (`data/preview/csvkit`) | card |
| SQLite database (`sqlite`) | `sqlite`, `sqlite3`, `db` | `aibox-preview` | `sqlite3` (`data/preview/sqlite3`) | card |
| Other or unsupported (`binary`) | any other file | `aibox-preview` | none | card |

Office documents and `rar` archives are not formats of their own: they are shown as a card. Image files that no terminal graphics tool can show are cards too.

## Format limits {#format-limits}

| Format | Maximum input | Timeout | Maximum output | Maximum lines |
|---|---|---|---|---|
| `text` | 4 MiB | 10 s | 256 KiB | 2000 |
| `excalidraw` | 4 MiB | 10 s | 256 KiB | 2000 |
| `directory` | not read | no process | 256 KiB | 2000 |
| `markdown` | 2 MiB | 10 s | 256 KiB | 2000 |
| `rst` | 4 MiB | 10 s | 256 KiB | 2000 |
| `json` | 4 MiB | 10 s | 256 KiB | 2000 |
| `ipynb` | 8 MiB | 10 s | 256 KiB | 2000 |
| `image` | 64 MiB | 10 s | 256 KiB | 2000 |
| `svg` | 16 MiB | 10 s | 256 KiB | 2000 |
| `eps` | 32 MiB | 15 s | 256 KiB | 2000 |
| `pdf` | 256 MiB | 10 s | 256 KiB | 2000 |
| `video` | 4 GiB | 20 s | 256 KiB | 2000 |
| `audio` | 1 GiB | 10 s | 256 KiB | 2000 |
| `archive` | 2 GiB | 10 s | 256 KiB | 500 |
| `csv` | 16 MiB | 10 s | 256 KiB | 250 |
| `tsv` | 16 MiB | 10 s | 256 KiB | 250 |
| `spreadsheet` | 16 MiB | 20 s | 256 KiB | 250 |
| `sqlite` | 8 GiB | 10 s | 256 KiB | 400 |
| `binary` | not read | no process | 256 KiB | 2000 |

A file above its maximum input is not read: the preview is a card that says so. Output beyond the maximum is cut at a line boundary and marked as truncated. Every limit is a bound, not a promise to preview that much.

## Fallbacks and missing tools {#fallbacks-and-missing-tools}

`aibox-preview check` reports `full`, `degraded` or `text-only`. A missing optional tool is named with its Feature id (for example `preview/archive/resvg`); the preview then uses the next step of the chain. Every fallback exits 0. `aibox-preview render` exits 4 only for a path that does not exist or is not a regular file, and 2 for a usage error.

Tools that no preview chain uses but that other commands need, with their Features:

| Tool | Feature | Used by |
|---|---|---|
| `biber` | `latex/biber` | `aibox-tex` (optional, reported by `check`) |
| `entr` | `preview/archive/entr` | file watching of the standalone viewers |
| `latexmk` | `latex/recommended` | `aibox-tex build` and `watch` |
| `lualatex` | `latex/fonts` | `aibox-tex` with the engine lualatex |
| `pdflatex` | `latex/core` | `aibox-tex` with the engine pdflatex |
| `tectonic` | supplied by the user (no Feature) | `aibox-tex` with the engine tectonic |
| `timg` | `preview/archive/timg` | `aibox-preview watch` |
| `xelatex` | `latex/recommended` | `aibox-tex` with the engine xelatex |

## Safety of untrusted files {#safety-of-untrusted-files}

Previews parse untrusted files, so aibox treats every previewer as hostile:

- **Bounds.** The input, output, line and pixel limits above and a per-format timeout apply; a process that exceeds its timeout gets SIGTERM and, after one second, SIGKILL of its process group. An image whose pixel size cannot be read from its first 256 KiB (a TIFF, a header that is cut, a size that does not fit in 64 bits) counts as over the limit and gets the card with the finding `pixel_limit`.
- **Descendants.** `aibox-preview` waits at most one second for a renderer's output after the renderer has ended, and then kills every process that is still a descendant of it, also one that started a new session. Every renderer is also started with a parent-death signal: if `aibox-preview` is killed with SIGKILL the renderer it started is killed, but a program that the renderer started in a new session of its own may stay, because Linux has no signal for that case and nothing can run after SIGKILL. SIGTERM, SIGHUP and SIGINT of `aibox-preview` stop the whole tree of the current renderer and remove its directory.
- **No network.** Every renderer runs through `aibox-preview sandbox-exec`, which sets resource limits, `no_new_privs` and a seccomp filter that refuses every socket that is not `AF_UNIX`, after the proxy variables are removed from its environment. Where the filter cannot be installed (an old kernel, a container that forbids it) the renderer still runs, **without** the filter, and the render carries the finding `sandbox_network_filter_unavailable`; `aibox-preview check` reports it once. The other limits (resource limits, a scrubbed environment, confined writes) stay in force. Read that finding as "this preview has no network filter", not as a safe fallback.
- **No shell, no file content in messages.** Commands are argument vectors; a file name starting with `-` is never taken for an option; the text that reaches a terminal is sanitized (control sequences are removed except colours).
- **Confined writes.** A renderer writes only below the cache directory.

## Cache {#cache}

Rendered images and text are cached in `${XDG_CACHE_HOME:-$HOME/.cache}/aibox/preview` (mode 0700, files 0600), keyed by a digest of the file, the options and the previewer. The cache is pruned to 256 MiB and 2000 entries. `aibox-preview cache status|prune|clear` manages it. A cache that is not owned by the user or that is reached through a symbolic link is refused, and the preview continues without a cache (`cache_unavailable`).
