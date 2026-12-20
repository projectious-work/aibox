#!/usr/bin/env python3
"""Hostile proofs of the security checks of the V1-13 suite (workspace-preview@v3).

A security check proves nothing until it is seen to fail against a product that lacks the protection. This script builds the unmodified
sources (the control: every selected journey must pass) and then, per mutant, a copy of the sources with ONE protection removed on purpose,
runs the journeys that guard it and requires that they FAIL, with a failed check whose text contains the expected words.

    run_mutants.py --repo DIR --out DIR [--mutant ID ...] [--jobs 3] [--list]

Run in the gate image (Go and the tools of the journeys). Exit 0: the control passed and every mutant was caught; 1: a mutant survived or
the control failed; 2: usage or infrastructure error. The mutations are text replacements that must match exactly once, so a refactoring of
the product that moves a protection makes the replacement fail loudly instead of the mutant silently passing as unmodified.
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
SUITE = HERE.parent

# id, [(file, old, new)], journeys, [words of the expected failed check (any one)], what is removed
G = "internal/preview/gitsafe.go"
MUTANTS = [
    ("S1-seccomp-filter-not-installed", [("internal/preview/seccomp_linux.go",
        "\tif _, _, e := syscall.RawSyscall(syscall.SYS_PRCTL, 22, 2, uintptr(unsafe.Pointer(&fp))); e != 0 {",
        "\tif fp.Len > 0 {\n\t\treturn nil\n\t}\n\tif _, _, e := syscall.RawSyscall(syscall.SYS_PRCTL, 22, 2, uintptr(unsafe.Pointer(&fp))); e != 0 {")],
        ["J-PV-06"], ["AF_INET", "seccomp filter"], "the socket filter of the renderer sandbox"),
    ("S2-no-new-privs-not-set", [("internal/preview/seccomp_linux.go", "SYS_PRCTL, 38, 1, 0, 0, 0, 0", "SYS_PRCTL, 38, 0, 0, 0, 0, 0")],
        ["J-PV-06"], ["no-new-privileges"], "no_new_privs of the renderer"),
    ("S3-rlimits-not-set", [("cmd/aibox-preview/main.go", "func setLimit(res int, v uint64) error {\n\treturn syscall.Setrlimit(res, &syscall.Rlimit{Cur: v, Max: v})", "func setLimit(res int, v uint64) error {\n\treturn nil")],
        ["J-PV-06"], ["limits of sandbox.rlimits"], "the resource limits of the renderer"),
    ("S4-environment-not-scrubbed", [("internal/preview/runner.go", "\tcmd.Env = r.env(root, renderDir)\n", "\tcmd.Env = append(os.Environ(), r.env(root, renderDir)...)\n")],
        ["J-PV-06"], ["environment"], "the scrubbed environment of the renderer (proxies, tokens and AIBOX_ variables reach it)"),
    ("S5-sanitizer-off", [("internal/preview/sanitize.go", "func Sanitize(data []byte, class string) string {\n", "func Sanitize(data []byte, class string) string {\n\tif class != \"\" {\n\t\treturn string(data)\n\t}\n")],
        ["J-PV-08"], ["sanitiz", "escape", "control"], "the sanitizer of text that reaches the terminal"),
    ("S6-cache-follows-symlink", [("internal/preview/cache.go", "fi, err := os.Lstat(cur)", "fi, err := os.Stat(cur)")],
        ["J-PV-07"], ["cache_unavailable", "through the link"], "the refusal of a symbolic link as cache root"),
    ("L1-latex-shell-escape-default", [("internal/tex/config.go", "\t\t\targv = append(argv, \"-no-shell-escape\")\n", "")],
        ["J-PV-15"], ["argument vector"], "-no-shell-escape on every latexmk build"),
    ("L2-latex-forbidden-options-accepted", [("internal/tex/config.go", "func (v Validation) optAllowed(engine, o string) bool {\n", "func (v Validation) optAllowed(engine, o string) bool {\n\tif true {\n\t\treturn true\n\t}\n")],
        ["J-PV-14"], ["rule identifiers"], "the refusal of forbidden TeX options (-outdir, -output-directory, -jobname, -shell-escape bypasses ...)"),
    ("L3-latex-clean-follows-symlink", [("internal/tex/fsutil.go", "\t\tif fi.Mode()&os.ModeSymlink != 0 {\n\t\t\treturn \"\", ErrOutsideCache\n\t\t}", "\t\tif fi.Mode()&os.ModeSymlink != 0 && false {\n\t\t\treturn \"\", ErrOutsideCache\n\t\t}")],
        ["J-PV-17"], ["through the link", "clean_outside_cache"], "the refusal to delete through a symbolic link"),
    ("L4-latex-environment-not-scrubbed", [("internal/tex/run.go", "if k == \"PATH\" || k == \"HOME\"", "if true || k == \"PATH\" || k == \"HOME\"")],
        ["J-PV-15"], ["environment is exactly"], "the scrubbed environment of the TeX engine"),
    ("L5-latex-path-with-dotdot", [("internal/tex/config.go", "\t\tif x == \"..\" {\n\t\t\treturn nil\n\t\t}\n", "")],
        ["J-PV-14"], ["rule identifiers"], "the refusal of .. in a configured path"),
    ("V1-server-host-check-off", [("internal/pdfserver/decide.go", "\tif !ok {\n\t\treturn c.fail(403, \"host_not_allowed\", \"\")\n\t}\n\tfor _, h := range req.Headers {", "\tif false && !ok {\n\t\treturn c.fail(403, \"host_not_allowed\", \"\")\n\t}\n\tfor _, h := range req.Headers {")],
        ["J-PV-18"], ["equals the golden", "status", "host_not_allowed"], "the Host check (DNS rebinding)"),
    ("V2-server-cross-site-check-off", [("internal/pdfserver/decide.go", "if v != \"same-origin\" && v != \"none\" {", "if false && v != \"none\" {")],
        ["J-PV-18"], ["equals the golden", "status", "cross_site"], "the Sec-Fetch-Site check (cross-site requests)"),
    ("V3-server-manifest-escape", [("internal/pdfserver/server.go", "\t\t\tpdf = \"\"\n", "\t\t\t_ = pdf\n"),
                                   ("internal/pdfserver/server.go", "if err != nil || !strings.HasPrefix(p, s.Root+string(filepath.Separator)) {\n\t\treturn \"\", nil", "if err != nil {\n\t\treturn \"\", nil")],
        ["J-PV-19"], ["not_built", "never opened", "outside the root"], "the confinement of manifest paths to the root"),
    ("V4-server-any-method", [("internal/pdfserver/decide.go", "allowedMethod = allowedMethod || m == req.Method", "allowedMethod = allowedMethod || m == req.Method || true")],
        ["J-PV-18"], ["equals the golden", "status", "405"], "the GET/HEAD-only method rule"),
    ("V5-server-header-budget-off", [("internal/pdfserver/server.go", "budget := s.Cfg.Limits.MaxHeaderBytes", "budget := 1 << 30")],
        ["J-PV-18"], ["header", "limit", "431", "400"], "the header size limit"),
    ("V6-server-writes-a-file", [("internal/pdfserver/server.go", "func (s *Server) Serve(l net.Listener) error {\n\ts.loadManifest()\n", "func (s *Server) Serve(l net.Listener) error {\n\ts.loadManifest()\n\t_ = os.WriteFile(filepath.Join(s.Root, \"preview\", \".pid\"), []byte(\"1\"), 0o644)\n")],
        ["J-PV-18", "J-PV-19"], ["no file", "creates", "writing", "unchanged"], "the read-only behaviour of the server"),
    # ---- verification round 1 (reviews/v113-verify-r1.md): every blocking and major finding, and the nine mutants that survived the first suite
    ("R-B1-git-config-not-checked", [("internal/preview/gitsafe.go", "func (g *GitSafety) allowed(k CfgKey) bool {\n", "func (g *GitSafety) allowed(k CfgKey) bool {\n\tif k.Section != \"\" {\n\t\treturn true\n\t}\n")],
        ["J-PV-08", "J-PV-09"], ["runs no program", "refuses with exit 5"], "B1: the refusal of a repository whose configuration names a program"),
    ("R-B2-tmux-format-unescaped", [("internal/preview/viewers.go", "func escapeTmuxFormat(s string) string {\n", "func escapeTmuxFormat(s string) string {\n\tif true {\n\t\treturn s\n\t}\n")],
        ["J-PV-10"], ["runs no command named by the directory", "opens in the directory"], "B2: `#` -> `##` in the popup directory of edit"),
    ("R-B3-pipes-held-by-descendant", [("internal/procctl/procctl.go", "\tcmd.WaitDelay = lim.Pipes\n", "\tcmd.WaitDelay = 0\n")],
        ["J-PV-06", "J-PV-15"], ["ends within 5 s", "time limit holds", "limit (10 s)"], "B3: the bound on how long a descendant may hold the output pipes"),
    ("R-B3-descendants-survive", [("internal/procctl/procctl.go", "\to.Leftover = KillDescendants(os.Getpid(), time.Second)\n", "\t_ = os.Getpid()\n")],
        ["J-PV-06", "J-PV-15"], ["does not survive", "are gone", "die with"], "B3: the kill of descendants that left the process group"),
    ("R-M4-no-parent-death-signal", [("internal/procctl/procctl_linux.go", "func setPdeathsig(a *syscall.SysProcAttr) { a.Pdeathsig = syscall.SIGKILL }", "func setPdeathsig(a *syscall.SysProcAttr) {}")],
        ["J-PV-06"], ["SIGKILL of the render"], "M4: the parent-death signal of every child"),
    ("R-M4-tex-ignores-sighup", [("cmd/aibox-tex/main.go", "syscall.SIGINT, syscall.SIGTERM, syscall.SIGHUP)", "syscall.SIGINT, syscall.SIGTERM)")],
        ["J-PV-15"], ["SIGHUP ends the build", "engine started (SIGHUP)", "SIGHUP"], "M4: the handling of SIGHUP by aibox-tex"),
    ("R-M1-ensuredir-race", [("internal/tex/fsutil.go", "if !errors.Is(err, os.ErrExist) { // another process may have made it between the Lstat and the Mkdir (M1)", "if true { // another process may have made it between the Lstat and the Mkdir (M1)")],
        ["J-PV-15"], ["both watches stay running"], "M1: EnsureDir accepts a directory that another process made"),
    ("R-M2-no-document-lock", [("internal/tex/fsutil.go", "if err := syscall.Flock(int(f.Fd()), syscall.LOCK_EX|syscall.LOCK_NB); err == nil {", "if true {")],
        ["J-PV-15"], ["two builds", "both builds end"], "M2: the lock per document"),
    ("R-M3-shared-render-directory", [("internal/preview/runner.go", "func NewRenderID() string {", "func NewRenderID() string {\n\tif true {\n\t\treturn \"00000000000000000000000000000000\"\n\t}")],
        ["J-PV-05"], ["eight renders", "eight different directories"], "M3: a directory of its own for every render"),
    ("R-M5-fifo-stage-pdf", [("internal/tex/fsutil.go", "os.O_RDONLY|syscall.O_NOFOLLOW|syscall.O_NONBLOCK, 0)\n\tif err != nil {\n\t\treturn nil, nil, err\n\t}\n\tfi, err := f.Stat()\n\tif err != nil || !fi.Mode().IsRegular() {", "os.O_RDONLY, 0)\n\tif err != nil {\n\t\treturn nil, nil, err\n\t}\n\tfi, err := f.Stat()\n\tif err != nil {")],
        ["J-PV-15"], ["FIFO", "does not block", "build fails at once"], "M5: regular files only, without blocking and without following links"),
    ("R-M6-exclusive-temporary-names", [("internal/tex/fsutil.go", "os.O_WRONLY|os.O_CREATE|os.O_EXCL|syscall.O_NOFOLLOW, mode)", "os.O_WRONLY|os.O_CREATE|os.O_TRUNC, mode)"),
                                        ("internal/tex/fsutil.go", "tmp = filepath.Join(filepath.Dir(path), \".\"+filepath.Base(path)+\".\"+hex.EncodeToString(b[:])+\".tmp\")", "tmp = filepath.Join(filepath.Dir(path), \".\"+filepath.Base(path)+\".tmp\"+hex.EncodeToString(b[:0]))")],
        ["J-PV-15"], ["no file outside the project"], "M6: exclusive random temporary files (no write through a planted link)"),
    ("R-M7-env-overrides-project", [("internal/tex/project.go", "if explicit == \"\" && aiboxWorkspace != \"\"", "if aiboxWorkspace != \"\"")],
        ["J-PV-15"], ["--project names is cleaned"], "M7: an explicit --project wins over AIBOX_WORKSPACE"),
    ("R-M8-compose-without-services", [("internal/tex/commands.go", "if err != nil || services == nil {", "if err != nil {")],
        ["J-PV-15"], ["does not panic", "claims no safe exposure"], "M8: check on a Compose file without services"),
    ("R-M9-option-allowlist", [("internal/tex/config.go", "func (v Validation) optAllowed(engine, o string) bool {\n", "func (v Validation) optAllowed(engine, o string) bool {\n\tif true {\n\t\treturn true\n\t}\n")],
        ["J-PV-14"], ["rule identifiers"], "M9: the allowlist of latexmk and tectonic options"),
    ("R-M10-pixel-overflow", [("internal/preview/runner.go", "if px, ok := imagePixels(hd, cls.Extension); !ok || px > uint64(r.C.Limits.MaxPixels) {", "if px, ok := imagePixels(hd, cls.Extension); !ok && false || px > uint64(r.C.Limits.MaxPixels) {")],
        ["J-PV-05"], ["pixel_limit"], "M10: an unknown pixel size is over the bound"),
    ("R-M11-path-not-sanitized", [("internal/preview/viewers.go", "\tt := Sanitize([]byte(p), \"data\")\n", "\tt := p\n")],
        ["J-PV-15", "J-PV-05"], ["control byte", "operating-system command", "Compose file that a file system controls"], "M11: the sanitizer of a path that a file system controls"),
    ("R-M11-server-log-raw", [("internal/pdfserver/server.go", "func logText(s string, max int) string {\n", "func logText(s string, max int) string {\n\tif true {\n\t\treturn s\n\t}\n")],
        ["J-PV-18"], ["no control byte"], "M11: the control-byte filter of the server log"),
    ("R-M12-manifest-follows-link", [("internal/pdfserver/server.go", "syscall.Openat(dfd, \"documents.json\", syscall.O_RDONLY|syscall.O_NOFOLLOW|syscall.O_NONBLOCK|syscall.O_CLOEXEC, 0)", "syscall.Openat(dfd, \"documents.json\", syscall.O_RDONLY|syscall.O_CLOEXEC, 0)")],
        ["J-PV-18"], ["symbolic link is not used", "FIFO"], "M12: the manifest is a regular file that is no link and is opened without blocking"),
    ("R-m5-host-suffix", [("internal/pdfserver/decide.go", "func hostPart(hv string) string {\n", "func hostPart(hv string) string {\n\tif i := strings.Index(hv, \"]\"); i >= 0 {\n\t\treturn hv[:i+1]\n\t}\n\tif i := strings.Index(hv, \":\"); i >= 0 {\n\t\treturn hv[:i]\n\t}\n\treturn hv\n}\n\nfunc hostPartOld(hv string) string {\n")],
        ["J-PV-18"], ["Host:"], "m5: the exact form of the Host value"),
    ("R-m3-deleted-include-ignored", [("internal/tex/commands.go", "\t\t\tif _, ok := now[f]; !ok {\n\t\t\t\tchanged = time.Now()\n\t\t\t}", "\t\t\tif _, ok := now[f]; !ok && false {\n\t\t\t\tchanged = time.Now()\n\t\t\t}")],
        ["J-PV-15"], ["third build"], "m3: a file deleted during a build is a change"),
    ("R-m8-limit-errors-ignored", [("cmd/aibox-preview/main.go", "if err := setLimit(l.res, l.v); err != nil {", "if err := setLimit(l.res, l.v); err != nil && false {")],
        ["J-PV-05"], ["resource limit that cannot be set", "ends with 125"], "m8: a limit that cannot be set is an error"),
    ("R-A1-no-os-thread-lock", [("cmd/aibox-preview/main.go", "\truntime.LockOSThread()\n\tcpu, filter, probe := 10, true, false", "\t_ = runtime.GOOS\n\tcpu, filter, probe := 10, true, false")],
        ["J-PV-06"], ["LockOSThread"], "A1: the OS thread of sandbox-exec stays the same from filter to exec"),
    ("R-A2-pdf-published-in-place", [("internal/tex/run.go", "if WriteAtomic(r.abs(p.PublishedPDF), data, 0o644) == nil {", "if os.WriteFile(r.abs(p.PublishedPDF), data, 0o644) == nil {")],
        ["J-PV-15"], ["replaced by rename"], "A2: atomic publication of the PDF"),
    ("R-A3-no-pdf-magic-check", [("internal/tex/run.go", "err == nil && isPDF(data) {", "err == nil {")],
        ["J-PV-15"], ["last good PDF stays", "does not report success"], "A3: the %PDF- check before publication"),
    ("R-A10-no-kill-at-output-cap", [("internal/preview/runner.go", "\t\tif w.kill != nil {\n\t\t\tw.kill()\n\t\t}\n", "")],
        ["J-PV-05"], ["never stops writing", "ends within 6 s"], "A10: the kill of a renderer that reaches the output cap"),
    ("R-A14-texmf-var-mode", [("internal/tex/run.go", "{cache + \"/texmf-var\", 0o700}", "{cache + \"/texmf-var\", 0o755}")],
        ["J-PV-15"], ["mode 0700"], "A14: mode 0700 of texmf-var"),
    ("R-A16-view-text-head-raw", [("internal/preview/viewers.go", "\t\t\ttext = Sanitize(b, \"data\")\n", "\t\t\ttext = string(b)\n")],
        ["J-PV-05"], ["view (text head)"], "A16: the sanitizer of the text head in view"),
    ("R-A16-view-card-raw", [("internal/preview/viewers.go", "text = Sanitize([]byte(fmt.Sprintf(\"%s\\n%d bytes\\n\", filepath.Base(abs), fi.Size())), \"data\")", "text = fmt.Sprintf(\"%s\\n%d bytes\\n\", filepath.Base(abs), fi.Size())")],
        ["J-PV-05"], ["view (card of an image)"], "A16: the sanitizer of the card in view"),
    ("R-A16-view-renderer-raw", [("internal/preview/viewers.go", "text, done = Sanitize(out, \"sgr\"), true", "text, done = string(out), true")],
        ["J-PV-05"], ["view (renderer output)"], "A16: the sanitizer of the renderer output in view"),
    ("R-A18-state-written-in-place", [("internal/tex/run.go", "_ = WriteAtomic(r.abs(p.State), append(sb, '\\n'), 0o600)", "_ = os.WriteFile(r.abs(p.State), append(sb, '\\n'), 0o600)"),
                                       ("internal/tex/run.go", "return WriteAtomic(r.abs(*r.V.CacheDir+\"/preview/documents.json\"), append(b, '\\n'), 0o644)", "return os.WriteFile(r.abs(*r.V.CacheDir+\"/preview/documents.json\"), append(b, '\\n'), 0o644)")],
        ["J-PV-15"], ["replaced by rename"], "A18: atomic write of the state file and the manifest"),
    ("R-A19-edit-without-real-path", [("internal/preview/viewers.go", "real, err := filepath.EvalSymlinks(args[0])\n\tif err != nil {", "real, err := args[0], error(nil)\n\tif err != nil {")],
        ["J-PV-10"], ["real directory and the real path"], "A19: the real path in edit"),
    # round 2 (reviews/v113-verify-r2.md): the seven mutants that survived, and the protections of the new findings
    ("R2-X2-git-caller-env", [(G, "cmd.Env = gitEnv(r.Getenv, d, r.pathList())", "cmd.Env = append(os.Environ(), gitEnv(r.Getenv, d, r.pathList())...)")],
        ["J-PV-08"], ["named by the environment"], "git without the caller's environment (GIT_CONFIG_COUNT would win over -c)"),
    ("R2-X3-git-no-timeout", [(G, "procctl.Limit{Timeout: gitTimeout, KillAfter", "procctl.Limit{KillAfter")],
        ["J-PV-08"], ["5 s limit", "git process is gone"], "the 5 second limit of the git child"),
    ("R2-X4-git-output-raw", [(G, "_, _ = io.WriteString(stdout, Sanitize(cw.buf.Bytes(), class))", "_ = class\n\t_, _ = stdout.Write(cw.buf.Bytes())")],
        ["J-PV-08"], ["escape, bell", "only SGR"], "the sanitizer of the output of git"),
    ("R2-X5-watch-ignores-signal-in-render", [("internal/preview/viewers.go", "\tr.Ctx = ctx\n", "\tr.Ctx = nil\n")],
        ["J-PV-06"], ["watch ends", "renderer is stopped", "m4"], "the signal context of a render inside watch"),
    ("R2-X8-pdf-size-unbounded", [("internal/tex/run.go", "ReadRegular(r.abs(p.StagePDF), maxPDFBytes)", "ReadRegular(r.abs(p.StagePDF), 1<<40)")],
        ["J-PV-15"], ["not published", "bound is 512"], "the size bound of the stage PDF"),
    ("R2-X11-pixel-head-4096", [("internal/preview/imagesize.go", "const PixelHeadBytes = 262144", "const PixelHeadBytes = 4096")],
        ["J-PV-05"], ["EXIF", "APP1"], "the 256 KiB head that the pixel size is read from"),
    ("R2-X14-render-ignores-sighup", [("cmd/aibox-preview/main.go", "signal.Notify(ch, syscall.SIGTERM, syscall.SIGHUP, syscall.SIGINT)", "signal.Notify(ch, syscall.SIGTERM, syscall.SIGINT)")],
        ["J-PV-06"], ["SIGHUP"], "SIGHUP handling of render"),
    ("R2-F13-preview-directory-link-followed", [("internal/pdfserver/server.go", "syscall.O_RDONLY|syscall.O_DIRECTORY|syscall.O_NOFOLLOW|syscall.O_CLOEXEC, 0)", "syscall.O_RDONLY|syscall.O_DIRECTORY|syscall.O_CLOEXEC, 0)")],
        ["J-PV-18"], ["linked preview directory"], "the refusal of a symbolic link at <root>/preview"),
    ("R2-F9-tmux-style-doubled", [("internal/preview/viewers.go", "\t\tif j < len(s) && s[j] == '[' {", "\t\tif false && j < len(s) && s[j] == '[' {")],
        ["J-PV-10"], ["opens in the directory"], "the style exception of the tmux escape"),
    ("R2-F10-watch-directory-not-recreated", [("internal/preview/viewers.go", "\t\t_ = os.MkdirAll(dir, 0o700) // another render may have pruned", "\t\t// another render may have pruned")],
        ["J-PV-06"], ["rendered again"], "the new directory of a watch before each render"),
    ("R2-F3-view-no-signal-handling", [("cmd/aibox-preview/main.go", "\t\tstop, sig := watchSignals(r)\n\t\tdefer stop()\n\t\terr = r.View(", "\t\tvar sig = func() int { return 0 }\n\t\terr = r.View(")],
        ["J-PV-06"], ["view"], "the signal handling of view (temporary directory, renderer, pager)"),
]


def run(cmd, **kw):
    return subprocess.run(cmd, capture_output=True, text=True, **kw)


def build(src: Path, out: Path) -> None:
    out.mkdir(parents=True, exist_ok=True)
    env = {**os.environ, "CGO_ENABLED": "0"}
    for name in ("aibox-preview", "aibox-tex", "aibox-copy", "aibox-pdf-server"):
        p = run(["go", "build", "-trimpath", "-tags", "pvtest", "-o", str(out / name), f"./cmd/{name}"], cwd=src, env=env)
        if p.returncode != 0:
            raise SystemExit(f"build of {name} failed:\n{p.stderr[-1500:]}")
    os.chmod(out, 0o755)


def journeys(repo: Path, bin_dir: Path, ids: list[str], evidence: Path, src: Path | None = None) -> dict:
    argv = [str(SUITE / "run.sh"), "--aibox-preview", str(bin_dir / "aibox-preview"), "--aibox-tex", str(bin_dir / "aibox-tex"), "--aibox-copy", str(bin_dir / "aibox-copy"),
            "--aibox-pdf-server", str(bin_dir / "aibox-pdf-server"), "--repo", str(repo), "--evidence", str(evidence), "--jobs", "2"]
    for j in ids:
        argv += ["--journey", j]
    # the release builds of pv13/hardening.py are made from the sources that the mutant (or the control) was built from
    env = {**os.environ, "PV_V113_RELEASE_SRC": str(src or repo)}
    run(argv, timeout=1800, env=env)
    out = {}
    for j in ids:
        f = evidence / "journeys" / f"{j}.json"
        out[j] = json.loads(f.read_text()) if f.exists() else {"outcome": "failed", "failures": [{"check": "no record"}]}
    return out


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo", required=True)
    ap.add_argument("--out", required=False)
    ap.add_argument("--mutant", action="append", default=[])
    ap.add_argument("--list", action="store_true")
    ap.add_argument("--build-only", action="store_true", help="build every mutant and stop (finds a mutation that does not compile)")
    ap.add_argument("--check-edits", action="store_true", help="only check that every replacement matches exactly once in --repo")
    a = ap.parse_args()
    if a.check_edits:
        bad = 0
        for mid, edits, *_ in MUTANTS:
            for rel, old, new in edits:
                n = (Path(a.repo) / rel).read_text().count(old)
                if n != 1:
                    print(f"{mid}: {n} matches in {rel}")
                    bad += 1
        print("edits ok" if not bad else f"{bad} edit(s) do not match once")
        return 1 if bad else 0
    if a.list:
        for m in MUTANTS:
            print(m[0], m[2], "-", m[4])
        return 0
    if not a.out:
        ap.error("--out is required")
    repo, out = Path(a.repo).resolve(), Path(a.out).resolve()
    shutil.rmtree(out, ignore_errors=True)
    out.mkdir(parents=True)
    os.chmod(out, 0o755)
    chosen = [m for m in MUTANTS if not a.mutant or m[0] in a.mutant]
    need = sorted({j for m in chosen for j in m[2]})
    report, ok = [], True
    # every mutant is built first, so that a mutation that does not compile is found before the slow journeys run
    built = []
    for mid, edits, js, words, what in chosen:
        src = out / mid / "src"
        for d in ("cmd", "internal"):
            shutil.copytree(repo / d, src / d, ignore=shutil.ignore_patterns("*_test.go"))
        for f in ("go.mod", "go.sum"):
            shutil.copy2(repo / f, src / f)
        for rel, old, new in edits:
            p = src / rel
            text = p.read_text()
            if text.count(old) != 1:
                print(f"{mid}: the text to replace occurs {text.count(old)} times in {rel}", file=sys.stderr)
                return 2
            p.write_text(text.replace(old, new))
        build(src, out / mid / "bin")
        built.append((mid, js, words, what))
    if a.build_only:
        print(f"{len(built)} mutant(s) build")
        return 0
    # the control: the unmodified sources pass the journeys that the mutants are judged by
    cbin = out / "control" / "bin"
    build(repo, cbin)
    ctl = journeys(repo, cbin, need, out / "control" / "evidence")
    for j, rec in ctl.items():
        good = rec.get("outcome") == "passed"
        report.append({"mutant": "control", "journey": j, "result": "passed" if good else "FAILED", "firstFailures": [f.get("check") for f in rec.get("failures", [])[:3]]})
        ok = ok and good
    for mid, js, words, what in built:
        res = journeys(repo, out / mid / "bin", js, out / mid / "evidence", out / mid / "src")
        failed = {j: r for j, r in res.items() if r.get("outcome") != "passed"}
        texts = [f"{f.get('case', '')}: {f.get('check', '')}" for r in failed.values() for f in r.get("failures", [])]
        hit = [t for t in texts if any(w.lower() in t.lower() for w in words)]
        caught = bool(failed) and bool(hit)
        ok = ok and caught
        report.append({"mutant": mid, "removed": what, "journeys": js, "caught": caught, "failedJourneys": sorted(failed), "matchingChecks": hit[:3], "otherChecks": texts[:3] if not hit else []})
        shutil.rmtree(out / mid / "src", ignore_errors=True)
    (out / "report.json").write_text(json.dumps(report, indent=1))
    for r in report:
        if r["mutant"] == "control":
            print(f"control {r['journey']}: {r['result']}")
        else:
            print(f"{r['mutant']}: {'CAUGHT' if r['caught'] else 'SURVIVED'} by {r['failedJourneys']} {r['matchingChecks'][:1]}")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
