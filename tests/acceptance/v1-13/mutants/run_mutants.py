#!/usr/bin/env python3
"""Hostile proofs of the security checks of the V1-13 suite (workspace-preview@v2).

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
MUTANTS = [
    ("S1-seccomp-filter-not-installed", [("internal/preview/seccomp_linux.go",
        "\tif _, _, e := syscall.RawSyscall(syscall.SYS_PRCTL, 22, 2, uintptr(unsafe.Pointer(&fp))); e != 0 {",
        "\tif fp.Len > 0 {\n\t\treturn nil\n\t}\n\tif _, _, e := syscall.RawSyscall(syscall.SYS_PRCTL, 22, 2, uintptr(unsafe.Pointer(&fp))); e != 0 {")],
        ["J-PV-06"], ["AF_INET", "seccomp filter"], "the socket filter of the renderer sandbox"),
    ("S2-no-new-privs-not-set", [("internal/preview/seccomp_linux.go", "SYS_PRCTL, 38, 1, 0, 0, 0, 0", "SYS_PRCTL, 38, 0, 0, 0, 0, 0")],
        ["J-PV-06"], ["no-new-privileges"], "no_new_privs of the renderer"),
    ("S3-rlimits-not-set", [("cmd/aibox-preview/main.go", "\tsetLimit(syscall.RLIMIT_AS, 2<<30)\n", ""), ("cmd/aibox-preview/main.go", "\tsetLimit(syscall.RLIMIT_NOFILE, 256)\n", "")],
        ["J-PV-06"], ["limits of sandbox.rlimits"], "the resource limits of the renderer"),
    ("S4-environment-not-scrubbed", [("internal/preview/runner.go", "\tcmd.Env = r.env(root, renderDir)\n", "\tcmd.Env = append(os.Environ(), r.env(root, renderDir)...)\n")],
        ["J-PV-06"], ["environment"], "the scrubbed environment of the renderer (proxies, tokens and AIBOX_ variables reach it)"),
    ("S5-sanitizer-off", [("internal/preview/sanitize.go", "func Sanitize(data []byte, class string) string {\n", "func Sanitize(data []byte, class string) string {\n\tif class != \"\" {\n\t\treturn string(data)\n\t}\n")],
        ["J-PV-08"], ["sanitiz", "escape", "control"], "the sanitizer of text that reaches the terminal"),
    ("S6-cache-follows-symlink", [("internal/preview/cache.go", "fi, err := os.Lstat(cur)", "fi, err := os.Stat(cur)")],
        ["J-PV-07"], ["cache_unavailable", "through the link"], "the refusal of a symbolic link as cache root"),
    ("L1-latex-shell-escape-default", [("internal/tex/config.go", "\t\t\targv = append(argv, \"-no-shell-escape\")\n", "")],
        ["J-PV-15"], ["argument vector"], "-no-shell-escape on every latexmk build"),
    ("L2-latex-forbidden-options-accepted", [("internal/tex/config.go", "\t\tif n == optNorm(f) {\n\t\t\treturn true\n\t\t}", "\t\tif n == optNorm(f) {\n\t\t\treturn false\n\t\t}")],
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


def journeys(repo: Path, bin_dir: Path, ids: list[str], evidence: Path) -> dict:
    argv = [str(SUITE / "run.sh"), "--aibox-preview", str(bin_dir / "aibox-preview"), "--aibox-tex", str(bin_dir / "aibox-tex"), "--aibox-copy", str(bin_dir / "aibox-copy"),
            "--aibox-pdf-server", str(bin_dir / "aibox-pdf-server"), "--repo", str(repo), "--evidence", str(evidence), "--jobs", "2"]
    for j in ids:
        argv += ["--journey", j]
    run(argv, timeout=1800)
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
    a = ap.parse_args()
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
        shutil.rmtree(src, ignore_errors=True)
        built.append((mid, js, words, what))
    # the control: the unmodified sources pass the journeys that the mutants are judged by
    cbin = out / "control" / "bin"
    build(repo, cbin)
    ctl = journeys(repo, cbin, need, out / "control" / "evidence")
    for j, rec in ctl.items():
        good = rec.get("outcome") == "passed"
        report.append({"mutant": "control", "journey": j, "result": "passed" if good else "FAILED", "firstFailures": [f.get("check") for f in rec.get("failures", [])[:3]]})
        ok = ok and good
    for mid, js, words, what in built:
        res = journeys(repo, out / mid / "bin", js, out / mid / "evidence")
        failed = {j: r for j, r in res.items() if r.get("outcome") != "passed"}
        texts = [f"{f.get('case', '')}: {f.get('check', '')}" for r in failed.values() for f in r.get("failures", [])]
        hit = [t for t in texts if any(w.lower() in t.lower() for w in words)]
        caught = bool(failed) and bool(hit)
        ok = ok and caught
        report.append({"mutant": mid, "removed": what, "journeys": js, "caught": caught, "failedJourneys": sorted(failed), "matchingChecks": hit[:3], "otherChecks": texts[:3] if not hit else []})
    (out / "report.json").write_text(json.dumps(report, indent=1))
    for r in report:
        if r["mutant"] == "control":
            print(f"control {r['journey']}: {r['result']}")
        else:
            print(f"{r['mutant']}: {'CAUGHT' if r['caught'] else 'SURVIVED'} by {r['failedJourneys']} {r['matchingChecks'][:1]}")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
