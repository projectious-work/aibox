---
title: "Standalone viewers"
description: "aibox-preview view and watch outside Yazi."
weight: 74
---

# Standalone viewers


## Full-pane view {#full-pane-view}

`aibox-preview view [MODE] FILE` shows a file in the terminal with the pager (`${PAGER:-less}`, `-R`, and mouse wheel scrolling where `less` supports it). The modes are `markdown` (also `md`, `rst`, `rich`), `json` (also `ipynb`), `code` (also `text`, `txt`), `image` (also `img`) and `auto`. Without the optional viewers (`glow`, `bat`, `chafa`) it falls back to the text of the file. Exit 3 means that a tool the chosen mode needs is missing; the message names its Feature.

## Watch preview {#watch-preview}

`aibox-preview watch FILE` (alias `pdf-watch`) re-renders a PDF, SVG or EPS file in the terminal whenever it changes: it polls the file every 250 ms, waits until it is readable and stable and draws it with `timg`. It needs `mutool` (PDF), `resvg` (SVG) or `gs` (EPS) and `timg`; `--once` renders once. A format that cannot be watched exits 2. SIGINT and SIGTERM remove the temporary files and exit 0.

## chafa and timg {#chafa-and-timg}

`chafa` is the image viewer of the `image` mode and `timg` draws the rasterized pages of `watch`. Both are optional Features (`preview/archive/chafa`, `preview/archive/timg`); without them the preview is a card.
