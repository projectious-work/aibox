#!/usr/bin/env python3
"""Write the six documentation pages of workspace-preview@v3 (interfaces.json docs.pages).

The tables and snippets come from the embedded contract (internal/preview/data/contract.json) and the fixtures of the
specification; the prose is in this file. Usage: gen-preview-docs.py [write|check]
"""
import json
import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
SPEC = ROOT / "docs/specs/workspace-preview/v3"
OUT = ROOT / "docs-site/content/docs/workspace"
C = json.loads((ROOT / "internal/preview/data/contract.json").read_text())
I = json.loads((SPEC / "interfaces.json").read_text())


def human(n):
    for unit, size in (("GiB", 1 << 30), ("MiB", 1 << 20), ("KiB", 1 << 10)):
        if n >= size and n % size == 0:
            return f"{n // size} {unit}"
    return f"{n} B"


def format_rows():
    rows = ["| Format | Extensions | Previewer | Tools (Feature) | Fallback |", "|---|---|---|---|---|"]
    for f in C["formats"]:
        tools = ", ".join(f"`{s['tool']}` (`{s['feature']}`)" for s in f["chain"] if s.get("tool") and s.get("feature")) or "none"
        builtin = [s["builtin"] for s in f["chain"] if "builtin" in s]
        fallback = " then ".join(builtin) if builtin else "none"
        ext = ", ".join(f"`{e}`" for e in f["extensions"]) or "any other file"
        rows.append(f"| {f['label']} (`{f['id']}`) | {ext} | `{f['previewer']}` | {tools} | {fallback} |")
    return "\n".join(rows)


def direct_rows():
    cmd = {"chafa": "`chafa FILE`", "timg": "`timg FILE`", "glow": "`glow FILE.md`", "bat": "`bat FILE`", "mutool": "`mutool draw` or `mutool show`",
           "pdftoppm": "`pdftoppm -png FILE.pdf OUT`", "resvg": "`resvg FILE.svg OUT.png`", "gs": "`gs -sDEVICE=png16m -o OUT.png FILE.eps`"}
    rows = ["| Tool | Feature | Direct use |", "|---|---|---|"]
    for tool in I["viewers"]["direct"]:
        rows.append(f"| `{tool}` | `{C['toolFeatures'][tool]}` | {cmd[tool]} |")
    return "\n".join(rows)


def other_tool_rows():
    used = {s["tool"] for f in C["formats"] for s in f["chain"] if s.get("tool")}
    rows = ["| Tool | Feature | Used by |", "|---|---|---|"]
    use = {"timg": "`aibox-preview watch`", "entr": "file watching of the standalone viewers", "latexmk": "`aibox-tex build` and `watch`", "pdflatex": "`aibox-tex` with the engine pdflatex",
           "lualatex": "`aibox-tex` with the engine lualatex", "xelatex": "`aibox-tex` with the engine xelatex", "biber": "`aibox-tex` (optional, reported by `check`)", "tectonic": "`aibox-tex` with the engine tectonic"}
    for tool, feat in C["toolFeatures"].items():
        if tool not in used:
            rows.append(f"| `{tool}` | {('`' + feat + '`') if feat else 'supplied by the user (no Feature)'} | {use.get(tool, 'a viewer or `aibox-tex`')} |")
    return "\n".join(rows)


def limit_rows():
    rows = ["| Format | Maximum input | Timeout | Maximum output | Maximum lines |", "|---|---|---|---|---|"]
    for f in C["formats"]:
        b = f["bounds"]
        rows.append(f"| `{f['id']}` | {human(b['maxInputBytes']) if b['maxInputBytes'] else 'not read'} | {str(b['timeoutSeconds']) + ' s' if b['timeoutSeconds'] else 'no process'} | {human(b['maxOutputBytes'])} | {b['maxLines']} |")
    return "\n".join(rows)


def key_rows():
    rows = ["| Keys | Action | Command |", "|---|---|---|"]
    for k in C["yazi"]["keymap"]:
        run = k["run"].replace("|", "\\|")
        rows.append(f"| `{' '.join(k['on'])}` | {k['desc']} | `{run}` |")
    return "\n".join(rows)


def fm(title, desc, weight):
    return f'---\ntitle: "{title}"\ndescription: "{desc}"\nweight: {weight}\n---\n\n# {title}\n\n'


compose = (SPEC / "fixtures/recipes/rendered/compose-loopback.yml").read_text()
forward = (SPEC / "fixtures/recipes/rendered/compose-forward-port.yml").read_text()
two_docs = (SPEC / "fixtures/latex/valid/two-documents.json").read_text().strip()
variants = I["previewSite"]["variants"]
members = lambda name: json.dumps(variants[name]["devcontainer"], indent=2)

PREVIEW = fm("File previews", "The formats that aibox-preview and Yazi preview, their bounds, fallbacks and cache.", 71) + f"""
The opt-in Feature `workspace/preview` gives the terminal workspace file previews. It installs the helpers `aibox-preview`, `aibox-tex`, `aibox-copy` and `aibox-pdf-server`, the Yazi assets that `aibox refresh` copies into the workspace, a Vim defaults file and Vim itself. Nothing is installed by the Feature for the optional tools below: each has its own Feature, and a missing tool is never an error.

## Formats and previewers {{#formats-and-previewers}}

`aibox-preview render FILE` classifies a file by its first bytes and its extension and walks the chain of the format: the first available tool wins, then the built-in text preview, then a card (name, size, type). The same chain serves Yazi (through the plugin `aibox-preview.yazi`) and the full-pane viewers. `aibox-preview formats` prints this table.

{format_rows()}

Office documents and `rar` archives are not formats of their own: they are shown as a card. Image files that no terminal graphics tool can show are cards too.

## Format limits {{#format-limits}}

{limit_rows()}

A file above its maximum input is not read: the preview is a card that says so. Output beyond the maximum is cut at a line boundary and marked as truncated. Every limit is a bound, not a promise to preview that much.

## Fallbacks and missing tools {{#fallbacks-and-missing-tools}}

`aibox-preview check` reports `full`, `degraded` or `text-only`. A missing optional tool is named with its Feature id (for example `preview/archive/resvg`); the preview then uses the next step of the chain. Every fallback exits 0. `aibox-preview render` exits 4 only for a path that does not exist or is not a regular file, and 2 for a usage error.

Tools that no preview chain uses but that other commands need, with their Features:

{other_tool_rows()}

## Safety of untrusted files {{#safety-of-untrusted-files}}

Previews parse untrusted files, so aibox treats every previewer as hostile:

- **Bounds.** The input, output, line and pixel limits above and a per-format timeout apply; a process that exceeds its timeout gets SIGTERM and, after one second, SIGKILL of its process group. An image whose pixel size cannot be read from its first 256 KiB (a TIFF, a header that is cut, a size that does not fit in 64 bits) counts as over the limit and gets the card with the finding `pixel_limit`.
- **Descendants.** `aibox-preview` waits at most one second for a renderer's output after the renderer has ended, and then kills every process that is still a descendant of it, also one that started a new session. Every renderer is also started with a parent-death signal: if `aibox-preview` is killed with SIGKILL the renderer it started is killed, but a program that the renderer started in a new session of its own may stay, because Linux has no signal for that case and nothing can run after SIGKILL. SIGTERM, SIGHUP and SIGINT of `aibox-preview` stop the whole tree of the current renderer and remove its directory.
- **No network.** Every renderer runs through `aibox-preview sandbox-exec`, which sets resource limits, `no_new_privs` and a seccomp filter that refuses every socket that is not `AF_UNIX`, after the proxy variables are removed from its environment. Where the filter cannot be installed (an old kernel, a container that forbids it) the renderer still runs, **without** the filter, and the render carries the finding `sandbox_network_filter_unavailable`; `aibox-preview check` reports it once. The other limits (resource limits, a scrubbed environment, confined writes) stay in force. Read that finding as "this preview has no network filter", not as a safe fallback.
- **No shell, no file content in messages.** Commands are argument vectors; a file name starting with `-` is never taken for an option; the text that reaches a terminal is sanitized (control sequences are removed except colours).
- **Confined writes.** A renderer writes only below the cache directory.

## Cache {{#cache}}

Rendered images and text are cached in `${{XDG_CACHE_HOME:-$HOME/.cache}}/aibox/preview` (mode 0700, files 0600), keyed by a digest of the file, the options and the previewer. The cache is pruned to 256 MiB and 2000 entries. `aibox-preview cache status|prune|clear` manages it. A cache that is not owned by the user or that is reached through a symbolic link is refused, and the preview continues without a cache (`cache_unavailable`).
"""

YAZI = fm("Yazi preview controls", "The Yazi keys, preview controls and how the Yazi files reach the workspace.", 72) + f"""
Yazi is the file manager of the terminal workspace. Its preview of every format of the [file previews](preview.md) page goes through `aibox-preview`.

The terminal workspace decides whether the Yazi on the machine is the pinned one by the first `x.y.z` that `yazi --version` prints (the rule of the terminal workspace, TW-290), for the preview Feature too. A build with another name or a suffix that prints the pinned number therefore counts as the pinned Yazi; the check is a guard against a stale install, not a proof of origin.

## Keys {{#keys}}

{key_rows()}

## Preview controls {{#preview-controls}}

The plugin `preview-options` toggles line numbers and wrapping of the code preview; the keys are in the table above. The `aibox-preview` plugin asks for the page of a PDF (the preview scroll keys `J` and `K`) and shows images with Yazi's own image protocol where the terminal supports one. Previews of text use the terminal palette (`bat --theme=ansi`), so the colours follow the theme of the workspace.

## Opening files {{#opening-files}}

`Enter` opens a file in place; `e` opens it in a Vim popup of the tmux session (`open-in-editor`, the same as `aibox-preview edit`); `O` asks which opener to use; `p` shows the file in a full pane (`aibox-preview view`). There is no persistent editor pane.

## Git signs and `g s`, `g c` {{#git-signs}}

Yazi shows git signs in the file list and in the directory preview, and the keys `g s` and `g c` print a status. All of them read the repository only through `aibox-preview git-status`, never with `git` itself. The reason is that a repository that came from somewhere else can name a program in its own configuration (`core.fsmonitor`, a `filter` driver, an `include` of another file), and `git status` would run it when the cursor moves onto the directory.

`git-status` finds the repository from the directory upward without starting `git`, and reads the configuration as text first. It shows an ordinary repository: a clone (also a shallow or partial one), a linked worktree, a submodule directory, a sparse checkout, and a configuration with the keys that tools write (`pull.rebase`, `remote.<name>.*`, `branch.<name>.*`, `lfs.*`, signing keys, `core.hooksPath` and `core.fsmonitor`, which the helper overrides for its own run). It refuses the repository, with one line on standard error and exit 5, when the configuration (`config`, and `config.worktree` where there is one) holds a key that names a program or a place to read from (`filter.*`, `include.*`, `diff.<driver>.*`, `credential.*`, `core.sshCommand` and the like), when the repository or any file that is read is owned by someone else, when `.git` or one of the paths that its `gitdir:` link names passes a symbolic link, or when the repository is bare. Nothing is printed on standard output then, the signs of that directory are left out and the one line is shown in the status bar. Outside a repository the exit status is 1 and nothing is printed.

When it does read a repository it starts `git` with `--git-dir` and `--work-tree` set to what it checked, a fixed environment that drops every `GIT_*` variable of the caller, no hooks, no fsmonitor, no optional locks and no object fetching, and a time limit of five seconds. It does **not** switch off the system or global Git configuration: your own `~/.gitconfig` is read as usual. A filter driver, textconv or hook that you defined there and that a repository's `.gitattributes` selects therefore runs as you configured it; that program is yours, not the repository's. `workspace-review` rules its own repositories differently (it runs a repository's filter drivers and prints a notice); `git-status` instead shows no status for a repository whose own configuration defines `filter.*`, because a preview runs unattended.

Two limits of this rule: a filter driver that you configured yourself in your own repository is also refused (a repository that you trust has to be read with `git` in a terminal), and a submodule is never looked into (`--ignore-submodules=all`), so its sign shows no change.

## Configuration part and upgrades {{#configuration-part-and-upgrades}}

The Yazi files reach the workspace only through `aibox refresh` of terminal-workspace@v2 (the preview part): the Feature installs them under `/usr/local/share/aibox/<version>/preview/yazi` and `refresh` copies them byte for byte into the generation directory. A user's own `~/.config/yazi` wins over them, and the Feature never writes a file under a home directory. The Yazi version the assets were written for is `yaziPin` in the marker `/usr/local/share/aibox/preview/feature.json`.
"""

VIM = fm("Vim and the clipboard", "Vim defaults and copying to the host clipboard with OSC 52.", 73) + """
## Vim defaults {#vim-defaults}

The Feature installs Vim from the Debian package at the pinned version and one managed block in `/etc/vim/vimrc.local` that sources `aibox.vim` (the rest of the file is never touched). The defaults are the ones of aibox v0: line numbers, a sensible indent, a persistent undo directory and a few file-type settings. Vim's background follows the theme selection (`selection.json`, `effectiveMode`) and is dark where the file is absent; no colour scheme is applied, and bat previews use the terminal palette (`--theme=ansi`). Your own `~/.vimrc` is read after the defaults and wins.

## Copying to the host clipboard {#copying-to-the-host-clipboard}

`aibox-copy` reads standard input (at most 75000 bytes, `--max-bytes N` for less) and copies it to the clipboard of the machine that shows the terminal: inside tmux it loads the tmux buffer (`tmux load-buffer -w -`), otherwise it writes one OSC 52 sequence to the controlling terminal, never to standard output. In Vim the yank commands `y`, `yy`, `Y` and `<leader>y` call it after yanking. Clipboard writes use OSC 52 and need terminal support; nothing reads the clipboard, ever, and no desktop clipboard program is started. Exit 0 means the payload was sent, not that the clipboard changed; an empty payload sends nothing; exit 2 is a usage error, 3 a payload above the limit (nothing is sent) and 4 no destination or a failed one.

## Terminal requirements {#terminal-requirements}

The terminal must accept OSC 52 writes (Ghostty, kitty, WezTerm and iTerm2 do when the option is on) and, inside tmux, `set-clipboard on` or `allow-passthrough on`. A terminal that ignores OSC 52 shows nothing and `aibox-copy` still exits 0: it cannot know.

## Headless targets {#headless-targets}

On targets without a terminal that shows the container (CI, a remote shell without a terminal emulator) and on headless targets there is no desktop clipboard: `aibox-copy` exits 4 (`no_destination`) unless tmux holds the text, and no X or Wayland tool is installed. A headless target is not an error of the workspace.
"""

VIEWERS = fm("Standalone viewers", "aibox-preview view and watch outside Yazi.", 74) + f"""
## Full-pane view {{#full-pane-view}}

`aibox-preview view [MODE] FILE` shows a file in the terminal with the pager (`${{PAGER:-less}}`, `-R`, and mouse wheel scrolling where `less` supports it). The modes are `markdown` (also `md`, `rst`, `rich`), `json` (also `ipynb`), `code` (also `text`, `txt`), `image` (also `img`) and `auto`. Without the optional viewers (`glow`, `bat`, `chafa`) it falls back to the text of the file. Exit 3 means that a tool the chosen mode needs is missing; the message names its Feature.

## Watch preview {{#watch-preview}}

`aibox-preview watch FILE` (alias `pdf-watch`) re-renders a PDF, SVG or EPS file in the terminal whenever it changes: it polls the file every 250 ms, waits until it is readable and stable and draws it with `timg`. It needs `mutool` (PDF), `resvg` (SVG) or `gs` (EPS) and `timg`; `--once` renders once. A format that cannot be watched exits 2. SIGINT, SIGTERM and SIGHUP stop a running renderer, remove the temporary directory and exit 0. `aibox-preview view` ends the same way with 128 plus the signal (130, 143, 129) and also stops its pager.

## chafa and timg {{#chafa-and-timg}}

`chafa` is the image viewer of the `image` mode and `timg` draws the rasterized pages of `watch`. Both are optional Features (`preview/archive/chafa`, `preview/archive/timg`); without them the preview is a card.

The tools of the previews are also direct standalone viewers; each one is a catalog Feature, and every command of v0 that still applies keeps working in the container once the Feature is selected:

{direct_rows()}
"""

LATEX = fm("LaTeX build and watch", "Configure documents, build, watch, clean and read the logs with aibox-tex.", 75) + f"""
`aibox-tex` builds the LaTeX documents of the project inside the container. It needs the Feature `workspace/preview` and a TeX toolchain: the Feature `latex/recommended` (with `latex/core` and `latex/fonts` for other engines).

## Configure documents {{#configure-documents}}

In the Dev Container definition, below `customizations.aibox.latex`:

```json
{two_docs}
```

`engine` is `lualatex` (the default), `pdflatex`, `xelatex` or `tectonic`; `cache_dir` defaults to `.latex-cache`; a document has a `name`, a `source` and, optionally, an `output_dir` below the cache directory. Paths are relative to the workspace and never leave it; `options` are extra engine options (options that change the output location or the build tool, such as `-outdir`, `-pdf`, `-jobname` or `-pvc`, are refused; `-shell-escape` is allowed and reported as `shell_escape_enabled`). `aibox-tex check` reports every problem of the configuration with its id.

## Build {{#build}}

`aibox-tex build [NAME...]` builds the named documents, or all of them, one after the other; a failure does not stop the others. Each document is built in a staging directory (`<output_dir>/.stage`); only a complete PDF replaces the published one, so the last good PDF always stays. `--timeout SECONDS` (10 to 3600, default 600) bounds each build: the process group gets SIGTERM and, after 5 seconds, SIGKILL. `--format json` prints one result object.

The exit codes are 0 for success, 1 where at least one document failed, timed out or has no source, 2 for a usage error, 3 where the toolchain is missing and nothing was attempted and 4 for an invalid configuration, no documents, an unknown document or no project. tectonic needs a warm cache: it runs with `--only-cached` and never downloads at build time.

## Watch {{#watch}}

`aibox-tex watch [NAME]` (alias `aibox-latex-watch`) builds once and then rebuilds when the source or one of the input files that the previous run recorded changes, 750 ms after the last change, one build at a time. Without a name it needs exactly one document. tectonic has no watch (exit 2). SIGINT, SIGTERM and SIGHUP stop the running build and exit 0.

## Clean {{#clean}}

`aibox-tex clean NAME...|--all` removes the staging directories; `--deep` also removes the published PDF, the logs, the state and the TeX caches and rewrites the preview manifest. Nothing outside the cache directory is ever removed, and a path that crosses a symbolic link is refused with exit 4.

## Logs and state {{#logs-and-state}}

`aibox-tex logs NAME [--tail N]` prints the last lines (default 200) of the build log, sanitized. The state of every document (`never_built`, `built`, `failed`, `timeout`, `toolchain_missing`) is in `<cache_dir>/state/<name>.json`; `aibox-tex list` prints it. Logs are capped at 4 MiB.

## When TeX is missing {{#when-tex-is-missing}}

Without the toolchain `aibox-tex build` exits 3, names the missing commands with the Feature that provides them, attempts nothing and leaves the workspace running. `aibox-tex check` shows the same without building.

## Security of builds {{#security-of-builds}}

A build runs project code inside the container: LaTeX is a programming language and a `latexmkrc` in the project can change anything. aibox adds `-no-shell-escape` unless the project enables shell escape in `options` (then `check` reports `shell_escape_enabled`), sets `openout_any=p`, runs the engine in its own process group with a timeout and a scrubbed environment and never starts a build by itself.

`options` is an allowlist, not a list of forbidden words: an option is accepted only when its name is on the list of `aibox-tex` for the engine (for `latexmk` the switches such as `-silent`, `-g`, `-f-`, `-time` and `-bibtex-cond`; for `tectonic` `--untrusted` and the two-part `-Z` forms `shell-escape` and `shell-escape-cwd`). Every other option, including every spelling of an option that names a program (`-pdflualatex=CMD`, `-pdfxelatex=CMD`, `-bibtex=CMD`, `-deps-out=FILE`, `-outdir`), is refused with the finding `option_forbidden` and nothing is started. After the engine has ended, `aibox-tex` waits at most one second for its output and kills any process that the engine left behind, also one that started a new session; SIGTERM, SIGHUP and SIGINT of `aibox-tex build` stop the engine at once. A SIGKILL of `aibox-tex` kills the engine it started, but not a program that the engine started in a session of its own. The processes that existed below `aibox-tex` or `aibox-preview` before its first child started (a shell that `exec`ed the command may have left some) are never signalled, and where `/proc` is not the PID namespace of the process the scan for leftovers is not made at all; a program that such an older process starts later cannot be told from the engine's own descendants and is not stopped either.

One build of a document at a time: `build`, `watch` and `clean` take the lock `<cache_dir>/state/<name>.lock`. A build that waits for it counts the wait against its `--timeout`; it prints `waiting for the lock of <name> (held by another build or clean)` once after two seconds, and when the budget is spent it ends with the status `timeout` and the finding `timeout` (exit 1) without starting the engine. `clean` waits at most 30 seconds for the lock of each document, does not clean one it did not get, names it on standard error and exits 1 after the others were cleaned.

Two builds of one document never run at the same time: the second waits for the first. The cache is written only through exclusive temporary files and renames, a link inside the cache is never followed, and a PDF that is not a regular file of at most 512 MiB beginning with `%PDF-` is not published.
"""

PREVIEW_SITE = fm("LaTeX browser preview", "Serve built PDFs read-only in a browser, on loopback only.", 76) + f"""
The browser preview is a small server, `aibox-pdf-server`, that serves the PDFs listed in `<cache_dir>/preview/documents.json` (written by `aibox-tex`). It serves nothing else, accepts only `GET` and `HEAD`, writes nothing and makes no outbound connection.

## Enable the preview {{#enable-the-preview}}

The default is a Compose service `latex-preview` next to the workspace: a `FROM scratch` image with the server, read-only, user 65532, no capabilities, the cache directory mounted read-only and the port published on `127.0.0.1` only.

```yaml
{compose.rstrip()}
```

The members of the Dev Container definition:

```json
{members("compose-loopback")}
```

## Choose the port {{#choose-the-port}}

To choose another port, change the published port and the `--port` of the service command together (for example `18765`); the health check takes the same port. A service that publishes any other port is reported by `aibox-tex check`.

## Exposure and access {{#exposure-and-access}}

There is no authentication. The default is loopback only: the PDFs are reachable from the browser of the engine host and by every local user of that host, from no other machine. A public bind (`host_ip` that is not a loopback address) is an operator decision that the lifecycle does not review: aibox documents it, never generates it and `aibox-tex check` reports it as `preview_public_bind` (error). The server refuses a `Host` header that is not `localhost`, `127.0.0.1` or `[::1]` (or a value of `--allowed-host`), either alone or followed by `:` and a port of up to five digits and nothing else, and every request that a browser marks as cross-site or same-site. The log of the server never holds a control character of a request.

## Approvals {{#approvals}}

The cache bind mount `../.latex-cache` is a relative bind mount: building, starting or rebuilding the project through aibox needs the host approval of the operator for every build, up and rebuild, and `aibox-tex check` reports `preview_lifecycle_approval` as a notice. The example sets no lifecycle command.

## Remote hosts {{#remote-hosts}}

On a remote engine host forward the loopback port (an SSH tunnel). With a client that implements `forwardPorts` use the variant `forward-port`; Codespaces needs `--allowed-host`.

```yaml
{forward.rstrip()}
```

```json
{members("forward-port")}
```

Where the definition has no Compose file the variant `in-container` runs the server in the workspace container with `aibox-tex preview`:

```json
{members("in-container")}
```

## What the preview serves {{#what-the-preview-serves}}

`/` is the viewer of the only document or an index; `/documents/NAME/` the viewer, `/documents/NAME/document.pdf` the PDF (single `bytes=a-b` ranges are honoured), `/documents/NAME/events` a server-sent-event stream that announces a new revision after the file has been stable for two polls of 250 ms, and `/health`. A file that does not start with `%PDF-` is not served. At most 32 event streams, 128 connections and 256 MiB per PDF.

## Stopping {{#stopping}}

The server stops on SIGTERM or SIGINT: it stops accepting, ends its event streams and exits 0 within 5 seconds. `docker compose stop` and `down` and the Dev Container shutdown stop it with the rest of the project; no host process is started. `aibox-tex preview` runs in the foreground and ends with Ctrl-C.

## Check {{#check}}

`aibox-tex check` reads the Compose files that `dockerComposeFile` names and prints `preview exposure: loopback, read-only` or `preview exposure: not read-only loopback`. The Dev Container CLI forwards no port: from the command line use `docker exec` with `aibox-tex preview` and your own port forward.
"""

PAGES = {
    "preview.md": PREVIEW,
    "yazi.md": YAZI,
    "vim-clipboard.md": VIM,
    "viewers.md": VIEWERS,
    "latex.md": LATEX,
    "latex-preview.md": PREVIEW_SITE,
}

if __name__ == "__main__":
    mode = sys.argv[1] if len(sys.argv) > 1 else "write"
    bad = []
    for name, text in PAGES.items():
        path = OUT / name
        if mode == "check":
            if not path.exists() or path.read_text() != text:
                bad.append(name)
        else:
            path.write_text(text)
    if bad:
        sys.exit("stale: " + ", ".join(bad) + " (run scripts/gen-preview-docs.py)")
