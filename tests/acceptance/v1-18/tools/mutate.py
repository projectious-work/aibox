#!/usr/bin/env python3
"""Mutation proof of the security boundary (V1-18 task 4). Scratch copy only: ev/v118/scratch (a clone), never the worktree."""
import json, os, subprocess, sys, time, shutil, pathlib
E = pathlib.Path('/home/aibox/worktrees/ev/v118'); S = E/'scratch'
JOURNEYS = ['02','03','04','05','06','07','08','09','10','11','12','13','14','15','16']
M = []
def m(id, group, file, old, new, count=1): M.append(dict(id=id, group=group, file=file, old=old, new=new, count=count))

# environment allowlist
m('E1-ssh-command-passed','env-allowlist','internal/review/gitx/gitx.go','var firstGroup = []string{"HOME",','var firstGroup = []string{"GIT_SSH_COMMAND", "HOME",')
m('E2-whole-environment','env-allowlist','internal/review/gitx/gitx.go','	env = append(env, "GIT_TERMINAL_PROMPT=0", "GIT_OPTIONAL_LOCKS=0")','	env = append(env, "GIT_TERMINAL_PROMPT=0", "GIT_OPTIONAL_LOCKS=0")\n	env = append(env, os.Environ()...)')
m('E3-less-var-to-pager','env-allowlist','internal/review/gitx/gitx.go','	case Pager:\n','	case Pager:\n		if v := getenv("LESS"); v != "" {\n			env = append(env, "LESS="+v)\n		}\n')
m('E4-token-to-plain-git','env-allowlist','internal/review/gitx/gitx.go','	switch kind {\n	case Fetch:','	if kind == Git {\n		for _, k := range fetchGroup {\n			if v := getenv(k); v != "" {\n				env = append(env, k+"="+v)\n			}\n		}\n	}\n	switch kind {\n	case Fetch:')
m('E5-prompt-allowed','env-allowlist','internal/review/gitx/gitx.go','"GIT_TERMINAL_PROMPT=0", "GIT_OPTIONAL_LOCKS=0")','"GIT_OPTIONAL_LOCKS=0")')
m('E6-fetch-loses-proxy','env-allowlist','internal/review/gitx/gitx.go','"HTTP_PROXY", "HTTPS_PROXY", "NO_PROXY", "http_proxy", "https_proxy", "no_proxy", "SSL_CERT_FILE", "SSL_CERT_DIR", "GIT_SSL_CAINFO"}','"SSL_CERT_FILE", "SSL_CERT_DIR", "GIT_SSL_CAINFO"}')
# repository configuration denylist, one group each
m('D1-core-keys','denylist','internal/review/denylist.go','setOf("core.sshcommand", "core.gitproxy", "core.askpass", "core.alternaterefscommand", "protocol.allow")','setOf("protocol.allow")')
m('D2-credential-helper','denylist','internal/review/denylist.go','		return value != ""\n','		return false\n')
m('D3-remote-uploadpack-vcs','denylist','internal/review/denylist.go','(last == "uploadpack" || last == "vcs")','(last == "none-never")')
m('D4-protocol-allow','denylist','internal/review/denylist.go','setOf("core.sshcommand", "core.gitproxy", "core.askpass", "core.alternaterefscommand", "protocol.allow")','setOf("core.sshcommand", "core.gitproxy", "core.askpass", "core.alternaterefscommand")')
m('D4b-protocol-name-allow','denylist','internal/review/denylist.go','	if parts[0] == "protocol" && last == "allow" {\n		return true\n	}','	if parts[0] == "protocol" && last == "allow" && len(parts) == 2 {\n		return true\n	}')
m('D4c-protocol-allow-both-forms','denylist','internal/review/denylist.go','','',1)
M[-1]['pairs']=[('setOf("core.sshcommand", "core.gitproxy", "core.askpass", "core.alternaterefscommand", "protocol.allow")','setOf("core.sshcommand", "core.gitproxy", "core.askpass", "core.alternaterefscommand")'),('if parts[0] == "protocol" && last == "allow" {','if parts[0] == "protocol" && last == "allow" && false {')]
m('D4d-plain-protocol-allow','denylist','internal/review/denylist.go','','',1)
M[-1]['pairs']=[('setOf("core.sshcommand", "core.gitproxy", "core.askpass", "core.alternaterefscommand", "protocol.allow")','setOf("core.sshcommand", "core.gitproxy", "core.askpass", "core.alternaterefscommand")'),('if parts[0] == "protocol" && last == "allow" {','if parts[0] == "protocol" && last == "allow" && len(parts) == 3 {')]
m('D5b-includes-switched-off','denylist','internal/review/gitx/repo.go','"--show-scope", "--includes", "-z"','"--show-scope", "--no-includes", "-z"')
m('D6-worktree-scope-ignored','denylist','internal/review/denylist.go','if e.Scope != "local" && e.Scope != "worktree" {','if e.Scope != "local" {')
m('D7-denylist-checked-after-fetch','denylist','cmd/aibox-review/pr.go','','',0)  # filled in below if the pattern exists
# token redaction
m('R1-redaction-off','redaction','internal/review/errors.go','	text = userinfoRe.ReplaceAllString(text, "${1}<redacted>@")\n','	text = userinfoRe.ReplaceAllString(text, "${1}@")\n	return text\n')
m('R1b-userinfo-not-redacted','redaction','internal/review/errors.go','func RedactURLs(text string) string {\n','func RedactURLs(text string) string {\n	if text != "" {\n		return text\n	}\n')
m('R2-query-not-redacted','redaction','internal/review/errors.go','	return queryRe.ReplaceAllString(text, "${1}?<redacted>")','	return text')
m('R3-error-message-raw','redaction','internal/review/errors.go','	message = StripControl(RedactURLs(message))','	message = StripControl(message)')
# write classification
m('C1-git-push-local','write-classification','internal/review/classify.go','		return verdict("network_write", "git_push")','		return verdict("local", "git_push")')
m('C2-gh-write-verbs-local','write-classification','internal/review/classify.go','ghWriteVerbs[verb] {\n		return verdict("network_write"','ghWriteVerbs[verb] && false {\n		return verdict("network_write"')
m('C3-gh-merge-comment-unlisted','write-classification','internal/review/classify.go','"review", "merge", "close"','"review", "close"')
m('C4-unknown-tool-local','write-classification','internal/review/classify.go','	return verdict("unclassified", "unknown_tool")','	return verdict("local", "unknown_tool")')
m('C5-dash-info-only','write-classification','internal/review/classify.go','		return verdict("mixed", "gh_dash_can_write")','		return verdict("local", "gh_dash_can_write")')
# typed acknowledgement
m('A1-anything-is-yes','acknowledgement','cmd/aibox-review/dash.go','	if line == "yes\\n" || line == "yes\\r\\n" {','	if line != "" {')
m('A2-y-is-yes','acknowledgement','cmd/aibox-review/dash.go','	if line == "yes\\n" || line == "yes\\r\\n" {','	if line == "yes\\n" || line == "yes\\r\\n" || line == "y\\n" {')
m('A3-prompt-skipped','acknowledgement','cmd/aibox-review/dash.go','	answer, reason := p.askAcknowledgement(review.DashPromptText(cats, host))','	answer, reason := "yes", ""')
m('A4-no-terminal-check','acknowledgement','cmd/aibox-review/dash.go','	if !p.isTTY(0) || !p.isTTY(2) {\n		return "", "no_tty"\n	}\n	tty, err := p.openTTY()','	var tty io.ReadWriteCloser\n	var err error\n	tty = struct{ io.Reader; io.Writer; io.Closer }{p.stdin, p.stderr, io.NopCloser(nil)}\n	_ = err')
m('A5-release-has-seam','acknowledgement','cmd/aibox-review/seams_release.go','func (seams) answerFile() string           { return "" }','func (seams) answerFile() string           { return os.Getenv("AIBOX_TEST_RV_ANSWER_FILE") }')
m('A6b-release-seam-behaviour-only','acknowledgement','cmd/aibox-review/seams_release.go','',  '',1)
M[-1]['pairs']=[('func (seams) answerFile() string           { return "" }','func (seams) answerFile() string           { return os.Getenv("AIBOX_TEST_RV_" + "ANSWER_FILE") }'),('func openAnswer(string) (io.Reader, error) { return nil, nil }','func openAnswer(p string) (io.Reader, error) { return os.Open(p) }')]
m('A7-eof-is-yes','acknowledgement','cmd/aibox-review/dash.go','	if line == "" && !complete {\n		return "", "eof"\n	}','	if line == "" && !complete {\n		return "yes", ""\n	}')
m('A8-acknowledgement-after-launch-dry','acknowledgement','cmd/aibox-review/dash.go','	if reason != "" {\n		return p.dashRefusal(reason','	if reason != "" && reason != "answer_not_yes" {\n		return p.dashRefusal(reason')
# no network
m('N1-diff-fetches','no-network','cmd/aibox-review/diff.go','	summary, err := r.Summary(ctx, sel, paths)','	_, _ = gitx.Run(ctx, gitx.Command{Path: r.Git, Args: append(append([]string{}, gitx.ArgvPrefix...), "fetch", "origin"), Env: r.Env, Dir: r.Dir, Limit: 1 << 20})\n	summary, err := r.Summary(ctx, sel, paths)')
m('N2-web-dials-proxy','no-network','cmd/aibox-review/web.go','	out, _ := review.WebURL(*rem, kind, a, b)','	if px := p.getenv("http_proxy"); px != "" {\n		if c, derr := net.DialTimeout("tcp", strings.TrimPrefix(px, "http://"), time.Second); derr == nil {\n			c.Close()\n		}\n	}\n	out, _ := review.WebURL(*rem, kind, a, b)', 1)
m('N3-status-fetches','no-network','internal/review/gitx/repo.go','	res, err := r.run(ctx, nil, 64<<20, "status", "--porcelain=v1"','	_, _ = r.run(ctx, nil, 1<<20, "ls-remote", "origin")\n	res, err := r.run(ctx, nil, 64<<20, "status", "--porcelain=v1"')
m('N4-diff-starts-gh','no-network','cmd/aibox-review/diff.go','	summary, err := r.Summary(ctx, sel, paths)','	if gh, ok := gitx.Lookup("gh", p.toolPath()); ok {\n		_, _ = gitx.Run(ctx, gitx.Command{Path: gh, Args: []string{"auth", "status"}, Env: r.Env, Dir: r.Dir, Limit: 1 << 10})\n	}\n	summary, err := r.Summary(ctx, sel, paths)')

def run(cmd, timeout):
    t = time.time()
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
        return r.returncode, r.stdout + r.stderr, time.time() - t, False
    except subprocess.TimeoutExpired as e:
        subprocess.run(['pkill', '-f', 'aibox-v118'], capture_output=True)
        return None, '', time.time() - t, True

def failing(evid):
    out = []
    for j in sorted((evid/'journeys').glob('J-RV-*.json')):
        d = json.load(open(j))
        for f in d.get('failures', []):
            out.append((d['journey'], f['case'], f['check']))
    return out

def fix_imports(path, text):
    # mutants that need an import
    if path.endswith('web.go') and '"net"' not in text:
        text = text.replace('import (\n', 'import (\n\t"net"\n', 1)
    if path.endswith('seams_release.go') and '"os"' not in text:
        text = text.replace('import "io"', 'import (\n\t"io"\n\t"os"\n)', 1)
    return text

def main():
    only = sys.argv[1:]
    log = []
    base = None
    for mu in [None] + [x for x in M if x['count']]:
        if mu and only and mu['id'] not in only: continue
        ident = 'baseline' if mu is None else mu['id']
        path = S/mu['file'] if mu else None
        orig = None
        if mu:
            orig = path.read_text()
            pairs = mu.get('pairs') or [(mu['old'], mu['new'])]
            new = orig
            for o_, n_ in pairs:
                assert o_ in new, f"pattern of {ident} not found in {mu['file']}"
                new = new.replace(o_, n_, 1)
            path.write_text(fix_imports(mu['file'], new))
        ev = E/'mut'/ident; shutil.rmtree(ev, ignore_errors=True); ev.mkdir(parents=True)
        js = [a for j in JOURNEYS for a in ('--journey', 'J-RV-'+j)]
        cmd = [str(E/'gorun118.sh'), str(S), 'bash', '-c',
               f"CGO_ENABLED=0 go build -trimpath -tags rvtest -o {ev}/rv ./cmd/aibox-review && CGO_ENABLED=0 go build -trimpath -o {ev}/rel ./cmd/aibox-review && "
               f"timeout 800 tests/acceptance/v1-18/run.sh --aibox-review {ev}/rv --aibox-review-release {ev}/rel --repo $PWD --evidence {ev}/out --jobs 4 --journey-timeout 300 " + ' '.join(js)]
        env = dict(os.environ, ACCEPTANCE_FROZEN_BASE='6ee29690')
        os.environ['ACCEPTANCE_FROZEN_BASE'] = '6ee29690'
        code, out, dur, to = run(cmd, 1000)
        if mu: path.write_text(orig)
        built = (ev/'rv').exists() and (ev/'rel').exists()
        fl = failing(ev/'out') if (ev/'out'/'journeys').exists() else []
        timed = to or code == 124 or 'timed out' in out
        entry = dict(id=ident, group=mu['group'] if mu else '-', exit=code, built=built, seconds=round(dur), timedOut=timed, failedChecks=len(fl),
                     journeys=sorted({f[0] for f in fl}), first=[f"{a} / {b} / {c}"[:200] for a, b, c in fl[:3]])
        if mu is None: base = set(fl); entry['caught'] = None
        else:
            new = [f for f in fl if f not in (base or set())]
            entry['newFailures'] = len(new); entry['caught'] = bool(built and not timed and code == 1 and new)
            entry['first'] = [f"{a} / {b} / {c}"[:200] for a, b, c in new[:3]]
        log.append(entry); print(json.dumps(entry), flush=True)
        with open(E/'mutants.jsonl', 'a') as fh: fh.write(json.dumps(entry) + '\n')
main()
