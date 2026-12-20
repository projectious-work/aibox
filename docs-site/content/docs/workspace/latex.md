---
title: "LaTeX build and watch"
description: "Configure documents, build, watch, clean and read the logs with aibox-tex."
weight: 75
---

# LaTeX build and watch


`aibox-tex` builds the LaTeX documents of the project inside the container. It needs the Feature `workspace/preview` and a TeX toolchain: the Feature `latex/recommended` (with `latex/core` and `latex/fonts` for other engines).

## Configure documents {#configure-documents}

In the Dev Container definition, below `customizations.aibox.latex`:

```json
{
  "engine": "pdflatex",
  "cache_dir": ".latex-cache",
  "documents": [
    {
      "name": "overview",
      "source": "docs/overview.tex"
    },
    {
      "name": "appendix",
      "source": "docs/appendix.tex"
    }
  ]
}
```

`engine` is `lualatex` (the default), `pdflatex`, `xelatex` or `tectonic`; `cache_dir` defaults to `.latex-cache`; a document has a `name`, a `source` and, optionally, an `output_dir` below the cache directory. Paths are relative to the workspace and never leave it; `options` are extra engine options (options that change the output location or the build tool, such as `-outdir`, `-pdf`, `-jobname` or `-pvc`, are refused; `-shell-escape` is allowed and reported as `shell_escape_enabled`). `aibox-tex check` reports every problem of the configuration with its id.

## Build {#build}

`aibox-tex build [NAME...]` builds the named documents, or all of them, one after the other; a failure does not stop the others. Each document is built in a staging directory (`<output_dir>/.stage`); only a complete PDF replaces the published one, so the last good PDF always stays. `--timeout SECONDS` (10 to 3600, default 600) bounds each build: the process group gets SIGTERM and, after 5 seconds, SIGKILL. `--format json` prints one result object.

The exit codes are 0 for success, 1 where at least one document failed, timed out or has no source, 2 for a usage error, 3 where the toolchain is missing and nothing was attempted and 4 for an invalid configuration, no documents, an unknown document or no project. tectonic needs a warm cache: it runs with `--only-cached` and never downloads at build time.

## Watch {#watch}

`aibox-tex watch [NAME]` (alias `aibox-latex-watch`) builds once and then rebuilds when the source or one of the input files that the previous run recorded changes, 750 ms after the last change, one build at a time. Without a name it needs exactly one document. tectonic has no watch (exit 2). SIGINT, SIGTERM and SIGHUP stop the running build and exit 0.

## Clean {#clean}

`aibox-tex clean NAME...|--all` removes the staging directories; `--deep` also removes the published PDF, the logs, the state and the TeX caches and rewrites the preview manifest. Nothing outside the cache directory is ever removed, and a path that crosses a symbolic link is refused with exit 4.

## Logs and state {#logs-and-state}

`aibox-tex logs NAME [--tail N]` prints the last lines (default 200) of the build log, sanitized. The state of every document (`never_built`, `built`, `failed`, `timeout`, `toolchain_missing`) is in `<cache_dir>/state/<name>.json`; `aibox-tex list` prints it. Logs are capped at 4 MiB.

## When TeX is missing {#when-tex-is-missing}

Without the toolchain `aibox-tex build` exits 3, names the missing commands with the Feature that provides them, attempts nothing and leaves the workspace running. `aibox-tex check` shows the same without building.

## Security of builds {#security-of-builds}

A build runs project code inside the container: LaTeX is a programming language and a `latexmkrc` in the project can change anything. aibox adds `-no-shell-escape` unless the project enables shell escape in `options` (then `check` reports `shell_escape_enabled`), sets `openout_any=p`, runs the engine in its own process group with a timeout and a scrubbed environment and never starts a build by itself.

`options` is an allowlist, not a list of forbidden words: an option is accepted only when its name is on the list of `aibox-tex` for the engine (for `latexmk` the switches such as `-silent`, `-g`, `-f-`, `-time` and `-bibtex-cond`; for `tectonic` `--untrusted` and the two-part `-Z` forms `shell-escape` and `shell-escape-cwd`). Every other option, including every spelling of an option that names a program (`-pdflualatex=CMD`, `-pdfxelatex=CMD`, `-bibtex=CMD`, `-deps-out=FILE`, `-outdir`), is refused with the finding `option_forbidden` and nothing is started. After the engine has ended, `aibox-tex` waits at most one second for its output and kills any process that the engine left behind, also one that started a new session; SIGTERM, SIGHUP and SIGINT of `aibox-tex build` stop the engine at once. A SIGKILL of `aibox-tex` kills the engine it started, but not a program that the engine started in a session of its own. The processes that existed below `aibox-tex` or `aibox-preview` before its first child started (a shell that `exec`ed the command may have left some) are never signalled, and where `/proc` is not the PID namespace of the process the scan for leftovers is not made at all; a program that such an older process starts later cannot be told from the engine's own descendants and is not stopped either.

One build of a document at a time: `build`, `watch` and `clean` take the lock `<cache_dir>/state/<name>.lock`. A build that waits for it counts the wait against its `--timeout`; it prints `waiting for the lock of <name> (held by another build or clean)` once after two seconds, and when the budget is spent it ends with the status `timeout` and the finding `timeout` (exit 1) without starting the engine. `clean` waits at most 30 seconds for the lock of each document, does not clean one it did not get, names it on standard error and exits 1 after the others were cleaned.

Two builds of one document never run at the same time: the second waits for the first. The cache is written only through exclusive temporary files and renames, a link inside the cache is never followed, and a PDF that is not a regular file of at most 512 MiB beginning with `%PDF-` is not published.
