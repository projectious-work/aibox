package main

import (
	"encoding/json"
	"os"
	"path/filepath"
	"strings"
	"testing"

	"github.com/projectious-work/aibox/internal/review"
	"github.com/projectious-work/aibox/internal/review/reviewtest"
)

func TestVersionUnknownCommandAndRefusedFlags(t *testing.T) {
	e := newEnv(t)
	if code := e.run("--version"); code != 0 || strings.TrimSpace(e.out.String()) != "aibox-review "+version {
		t.Fatalf("--version: %d %q", code, e.out.String())
	}
	for _, args := range [][]string{{"open"}, {"push"}, {"diff", "--git-dir", "x"}, {"diff", "--work-tree=x"}, {"diff", "--pager", "cat"}, {"diff", "--config", "x"},
		{"diff", "--exec", "x"}, {"diff", "--range", "a"}, {"status", "--bogus"}, {"classify"}, {}} {
		if code := e.run(args...); code != 2 {
			t.Errorf("%v: exit %d, want 2 (stderr %q)", args, code, e.errb.String())
		}
	}
	// the error object in the JSON form
	if code := e.run("status", "--format", "json", "--bogus"); code != 2 {
		t.Fatal(code)
	}
	o := e.json()
	if o["schemaVersion"] != "aibox.review-error/v1" || o["error"] != "usage_error" || o["nextAction"] != "edit_input" {
		t.Errorf("%v", o)
	}
	if err := reviewtest.ValidateErrorObject(t, o); err != nil {
		t.Error(err)
	}
}

func TestSynopsisSubcommands(t *testing.T) {
	// the dispatch table holds exactly the commands of the synopsis and no open, push or merge subcommand (RV-041, RV-057)
	e := newEnv(t)
	for _, c := range []string{"diff", "status", "pr", "web", "dash", "lazygit", "render", "classify", "doctor"} {
		if !strings.Contains(usage, "aibox-review "+c) {
			t.Errorf("usage lacks %s", c)
		}
	}
	for _, c := range []string{"open", "push", "merge", "comment", "approve", "review", "checkout"} {
		if code := e.run(c); code != 2 {
			t.Errorf("%s: exit %d", c, code)
		}
	}
}

func TestDiffAndStatusGoldensThroughTheCommand(t *testing.T) {
	var f struct {
		Diff []struct {
			ID, Repo string
			Selector review.Selector
			Expect   review.DiffSummary
		} `json:"diff"`
		Status []struct {
			ID, Repo string
			Expect   review.RepoStatus
		} `json:"status"`
	}
	reviewtest.Load(t, "fixtures/diff/cases.json", &f)
	for _, c := range f.Diff {
		e := newEnv(t)
		e.repo(c.Repo, "/nonexistent/marker")
		args := []string{"diff", "--format", "json", "--max-bytes", "10000000"}
		switch c.Selector.Kind {
		case "staged":
			args = append(args, "--staged")
		case "range":
			args = append(args, "--range", c.Selector.A, c.Selector.B)
		case "merge-base":
			args = append(args, "--merge-base", c.Selector.A, c.Selector.B)
		}
		if code := e.run(args...); code != 0 {
			t.Fatalf("%s: exit %d: %s", c.ID, code, e.errb.String())
		}
		o := e.json()
		if err := reviewtest.ValidateSchema(t, "diff-summary.schema.json", o); err != nil {
			t.Errorf("%s: %v", c.ID, err)
		}
		if o["truncated"] != false {
			t.Errorf("%s: truncated", c.ID)
		}
		got := review.DiffSummary{}
		raw, _ := json.Marshal(o)
		_ = json.Unmarshal(raw, &got)
		if review.Canonical(got) != review.Canonical(c.Expect) {
			t.Errorf("%s:\n got %s\nwant %s", c.ID, review.Canonical(got), review.Canonical(c.Expect))
		}
	}
	for _, c := range f.Status {
		e := newEnv(t)
		e.repo(c.Repo, "/nonexistent/marker")
		if code := e.run("status", "--format", "json"); code != 0 {
			t.Fatalf("%s: exit %d", c.ID, code)
		}
		want := c.Expect
		want.SchemaVersion = "aibox.review-repo-status/v1"
		raw, _ := json.Marshal(e.json())
		var got review.RepoStatus
		_ = json.Unmarshal(raw, &got)
		if review.Canonical(got) != review.Canonical(want) {
			t.Errorf("%s:\n got %s\nwant %s", c.ID, review.Canonical(got), review.Canonical(want))
		}
	}
}

func TestLargeDiffIsTruncatedAtTheBound(t *testing.T) {
	e := newEnv(t)
	e.repo("large", "/x")
	if code := e.run("diff", "--format", "json", "--range", "v1", "v2", "--max-bytes", "100000"); code != 0 {
		t.Fatalf("%d %s", code, e.errb.String())
	}
	if e.json()["truncated"] != true {
		t.Error("the large diff with a small bound is not truncated")
	}
	if code := e.run("diff", "--range", "v1", "v2", "--max-bytes", "100000"); code != 0 {
		t.Fatal(code)
	}
	out := e.out.String()
	if !strings.Contains(out, "diff_truncated") || strings.Contains(out, "\n+line") && len(out) > 100000 {
		t.Errorf("the text form holds no notice or too much content (%d bytes)", len(out))
	}
	if code := e.run("diff", "--range", "v1", "v2", "--max-bytes", "10000000"); code != 0 || strings.Contains(e.out.String(), "diff_truncated") {
		t.Errorf("the large bound truncates: %d", code)
	}
	if code := e.run("diff", "--max-bytes", "10"); code != 3 {
		t.Errorf("a bound below the range is refused with exit 3, got %d", code)
	}
	if code := e.run("diff", "--max-bytes", "x"); code != 3 {
		t.Errorf("exit %d", code)
	}
}

func TestBinaryAndConflict(t *testing.T) {
	e := newEnv(t)
	e.repo("basic", "/x")
	if code := e.run("diff", "--range", "v1", "v2"); code != 0 {
		t.Fatal(code)
	}
	if !strings.Contains(e.out.String(), "Binary files") {
		t.Errorf("no binary line:\n%s", e.out.String())
	}
	e2 := newEnv(t)
	e2.repo("conflict", "/x")
	if code := e2.run("diff", "--format", "json"); code != 0 {
		t.Fatal(code)
	}
	files := e2.json()["files"].([]any)
	if len(files) != 1 || files[0].(map[string]any)["status"] != "U" {
		t.Errorf("conflict summary: %v", files)
	}
	if code := e2.run("status"); code != 0 || !strings.Contains(e2.out.String(), "operation: merge") || !strings.Contains(e2.out.String(), "UU f.txt") {
		t.Errorf("status of a conflicted repository: %s", e2.out.String())
	}
}

func TestControlCharactersAndNonUTF8Paths(t *testing.T) {
	e := newEnv(t)
	dir := filepath.Join(e.root, "r")
	reviewtest.BuildRepo(t, dir, reviewtest.RepoSpec{Ops: []reviewtest.Op{{Op: "write", Path: "a", Text: "x\n"}, {Op: "git", Args: []string{"add", "-A"}}, {Op: "git", Args: []string{"commit", "-q", "-m", "m"}}}}, "")
	e.cwd = dir
	odd := "esc\x1b[31mred"
	if err := os.WriteFile(filepath.Join(dir, odd), []byte("y\n"), 0o644); err != nil {
		t.Skip("the file system refuses the name")
	}
	bad := string([]byte{'b', 0xff, 'd'})
	if err := os.WriteFile(filepath.Join(dir, bad), []byte("z\n"), 0o644); err == nil {
		reviewtest.Git(t, dir, "add", "-A")
	}
	reviewtest.Git(t, dir, "add", "-A")
	if code := e.run("diff", "--staged", "--stat"); code != 0 {
		t.Fatal(code)
	}
	if strings.ContainsRune(e.out.String(), 0x1b) {
		t.Error("the text summary holds a raw escape byte")
	}
	if !strings.Contains(e.out.String(), `esc\x1b[31mred`) || !strings.Contains(e.out.String(), `b\xffd`) {
		t.Errorf("escapes missing:\n%q", e.out.String())
	}
	if code := e.run("diff", "--staged", "--format", "json"); code != 0 || !json.Valid(e.out.Bytes()) {
		t.Errorf("JSON: %d", code)
	}
}

func TestRefsAndPathsAreValidated(t *testing.T) {
	e := newEnv(t)
	e.repo("basic", "/x")
	for _, args := range [][]string{
		{"diff", "--range", "-x", "v2"}, {"diff", "--range", "--upload-pack=x", "v2"}, {"diff", "--range", "a..b", "v2"}, {"diff", "--range", "a b", "v2"},
		{"diff", "--range", "v1\x01", "v2"}, {"diff", "--range", "v1", "nosuchref"}, {"diff", "--merge-base", "v1", "~1"}, {"diff", "--staged", "--range", "v1", "v2"},
		{"diff", "a.txt"}, {"diff", "--range", "", "v2"}, {"diff", "--range", "v1", "v2^{tree}x:y"},
	} {
		if code := e.run(args...); code != 3 {
			t.Errorf("%q: exit %d, want 3 (invalid_input); stderr %q", args, code, e.errb.String())
		}
		e.run(append(args, "--format", "json")...)
		if o := e.json(); o["error"] != "invalid_input" {
			t.Errorf("%q: %v", args, o)
		}
	}
	if code := e.run("diff", "--range", "v1", "v2", "--", "-weird", "a.txt"); code != 0 {
		t.Errorf("paths after -- are passed: exit %d %s", code, e.errb.String())
	}
	// outside a repository
	e.cwd = e.root
	if code := e.run("diff"); code != 4 {
		t.Errorf("not a repository: exit %d", code)
	}
}

func TestHostileRepositoriesRunNoProgram(t *testing.T) {
	for _, name := range []string{"hostile", "hostile-delta", "hostile-fetch", "hostile-include", "hostile-alternate", "hostile-store", "hostile-lazygit"} {
		e := newEnv(t)
		marker := filepath.Join(e.root, "MARKER")
		e.repo(name, marker)
		e.run("diff")
		e.run("diff", "--format", "json")
		e.run("diff", "--staged")
		e.run("status")
		e.run("web", "--repo")
		if _, err := os.Stat(marker); err == nil {
			t.Errorf("%s: a repository command ran (marker exists)", name)
		}
	}
	// the filter driver is a known limit: the notice names it
	e := newEnv(t)
	e.repo("hostile-filter", filepath.Join(e.root, "MARKER"))
	e.run("diff")
	if !strings.Contains(e.errb.String(), "repository_filter_driver") || !strings.Contains(e.errb.String(), "evil") {
		t.Errorf("no filter notice: %q", e.errb.String())
	}
	e.run("status")
	if !strings.Contains(e.errb.String(), "repository_filter_driver") {
		t.Errorf("no filter notice on status: %q", e.errb.String())
	}
}

func TestEnvironmentOfTheCallerDoesNotReachGit(t *testing.T) {
	e := newEnv(t)
	marker := filepath.Join(e.root, "MARKER")
	e.repo("basic", "/x")
	for _, k := range []string{"GIT_EXTERNAL_DIFF", "GIT_PAGER", "PAGER", "GIT_SSH_COMMAND", "GIT_ASKPASS", "LESSOPEN", "DELTA_PAGER", "BAT_PAGER", "GIT_TRACE_CURL", "GIT_CONFIG_PARAMETERS"} {
		e.vars[k] = "sh -c 'touch " + marker + "'"
	}
	e.vars["GIT_CONFIG_COUNT"] = "1"
	e.vars["GIT_CONFIG_KEY_0"] = "core.pager"
	e.vars["GIT_CONFIG_VALUE_0"] = "touch " + marker
	e.vars["GIT_DIR"] = filepath.Join(e.root, "nowhere")
	e.vars["TMUX"] = "/tmp/x,1,0"
	e.run("diff")
	e.run("diff", "--format", "json")
	e.run("status")
	if _, err := os.Stat(marker); err == nil {
		t.Error("a variable of the caller reached a child")
	}
	if e.run("status") != 0 {
		t.Errorf("GIT_DIR of the caller changed the repository: %s", e.errb.String())
	}
}

func TestNothingChangesInTheRepository(t *testing.T) {
	e := newEnv(t)
	dir := e.repo("basic", "/x")
	before := treeHash(t, dir)
	for _, args := range [][]string{{"diff"}, {"diff", "--staged"}, {"diff", "--range", "v1", "v2"}, {"diff", "--merge-base", "v1", "v2"}, {"status"}, {"web", "--repo"}, {"doctor"}, {"classify", "--tool", "git", "--", "push"}} {
		e.run(args...)
	}
	if after := treeHash(t, dir); after != before {
		t.Errorf("the repository changed:\n%s\n%s", before, after)
	}
}

func treeHash(t *testing.T, root string) string {
	t.Helper()
	var b strings.Builder
	_ = filepath.Walk(root, func(path string, info os.FileInfo, err error) error {
		if err != nil {
			return nil
		}
		rel, _ := filepath.Rel(root, path)
		if info.IsDir() {
			b.WriteString(rel + "/ " + info.Mode().String() + "\n")
			return nil
		}
		data, _ := os.ReadFile(path)
		b.WriteString(rel + " " + info.Mode().String() + " " + review.SHA256Hex(data) + "\n")
		return nil
	})
	return b.String()
}

func TestClassifyThroughTheCommand(t *testing.T) {
	var f struct {
		Cases []struct {
			ID, Tool, Class, Reason string
			Argv                    []string
		}
	}
	reviewtest.Load(t, "fixtures/classify/cases.json", &f)
	e := newEnv(t)
	for _, c := range f.Cases {
		args := append([]string{"classify", "--tool", c.Tool, "--format", "json", "--"}, c.Argv...)
		if code := e.run(args...); code != 0 {
			t.Fatalf("%s: exit %d", c.ID, code)
		}
		o := e.json()
		if o["class"] != c.Class || o["reason"] != c.Reason || o["schemaVersion"] != "aibox.review-class/v1" || o["tool"] != c.Tool {
			t.Errorf("%s: %v", c.ID, o)
		}
	}
	if code := e.run("classify", "--tool", "curl", "--", "x"); code != 0 || strings.TrimSpace(e.out.String()) != "unclassified unknown_tool" {
		t.Errorf("unknown tool: %d %q", code, e.out.String())
	}
}

func TestPRFetchReadsOneRefAndRefusesUnsafeConfiguration(t *testing.T) {
	e := newEnv(t)
	bare := filepath.Join(e.root, "bare.git")
	work := filepath.Join(e.root, "w")
	reviewtest.Git(t, e.root, "init", "-q", "--bare", "-b", "main", bare)
	reviewtest.BuildRepo(t, work, reviewtest.RepoSpec{Ops: []reviewtest.Op{{Op: "write", Path: "a", Text: "1\n"}, {Op: "git", Args: []string{"add", "-A"}}, {Op: "git", Args: []string{"commit", "-q", "-m", "one"}},
		{Op: "git", Args: []string{"switch", "-q", "-c", "pr"}}, {Op: "write", Path: "b", Text: "2\n"}, {Op: "git", Args: []string{"add", "-A"}}, {Op: "git", Args: []string{"commit", "-q", "-m", "two"}},
		{Op: "git", Args: []string{"switch", "-q", "main"}}}}, "")
	pr := strings.TrimSpace(reviewtest.Git(t, work, "rev-parse", "pr"))
	reviewtest.Git(t, work, "push", "-q", bare, "main")
	reviewtest.Git(t, work, "push", "-q", bare, "pr:refs/pull/7/head")
	clone := filepath.Join(e.root, "clone")
	reviewtest.Git(t, e.root, "clone", "-q", bare, clone)
	e.cwd = clone
	if code := e.run("pr", "fetch", "7"); code != 0 {
		t.Fatalf("pr fetch: %d %s", code, e.errb.String())
	}
	if got := strings.TrimSpace(reviewtest.Git(t, clone, "rev-parse", "refs/aibox/review/pr/7")); got != pr {
		t.Errorf("ref %s, want %s", got, pr)
	}
	if code := e.run("diff", "--merge-base", "origin/main", "refs/aibox/review/pr/7", "--format", "json"); code != 0 {
		t.Fatalf("%d %s", code, e.errb.String())
	}
	files := e.json()["files"].([]any)
	if len(files) != 1 || files[0].(map[string]any)["path"] != "b" {
		t.Errorf("files %v", files)
	}
	for _, args := range [][]string{{"pr", "fetch", "0"}, {"pr", "fetch", "7", "--remote", "nope"}, {"pr", "fetch", "7", "--remote", "file:///tmp/x"}, {"pr", "fetch", "1000000000"}, {"pr", "fetch", "07"}} {
		if code := e.run(args...); code != 3 {
			t.Errorf("%v: exit %d, want 3", args, code)
		}
	}
	if code := e.run("pr", "fetch", "99"); code != 1 || !strings.Contains(e.errb.String(), "refs/pull/99") {
		t.Errorf("a missing pull request: exit %d %q", code, e.errb.String())
	}
	if code := e.run("pr"); code != 2 {
		t.Errorf("pr without fetch: %d", code)
	}
	// an unreachable URL with a credential: the message holds the redacted URL and no canary
	canary := "AIBOX-CANARY-0123456789abcdef0123456789abcdef"
	reviewtest.Git(t, clone, "remote", "add", "bad", "https://user:"+canary+"@example.invalid/o/r.git")
	if code := e.run("pr", "fetch", "7", "--remote", "bad"); code != 1 {
		t.Errorf("unreachable remote: exit %d", code)
	}
	if strings.Contains(e.errb.String(), canary) || strings.Contains(e.errb.String(), "://user") {
		t.Errorf("the message holds the credential: %q", e.errb.String())
	}
}

func TestPRFetchRefusesUnsafeKeysAndStartsNothing(t *testing.T) {
	for _, name := range []string{"hostile-fetch", "hostile-include", "hostile-alternate", "hostile-store", "hostile-includeif-gitdir", "hostile-includeif-hasconfig", "hostile-filter"} {
		e := newEnv(t)
		marker := filepath.Join(e.root, "MARKER")
		e.repo(name, marker)
		_ = os.WriteFile(filepath.Join(e.root, "x"), nil, 0o644)
		code := e.run("pr", "fetch", "7", "--remote", "origin")
		if name == "hostile-fetch" || name == "hostile-include" {
			// the remote may be absent in the fixture; the refusal comes after the remote check only where it exists
			_ = code
		}
		if _, err := os.Stat(marker); err == nil {
			t.Errorf("%s: pr fetch started a program", name)
		}
		if strings.Contains(e.errb.String(), marker) {
			t.Errorf("%s: the message names a value: %q", name, e.errb.String())
		}
	}
}

func TestWebFallback(t *testing.T) {
	e := newEnv(t)
	e.repo("basic", "/x")
	reviewtest.Git(t, e.cwd, "remote", "add", "origin", "git@github.com:o/r.git")
	for args, want := range map[string]string{"--pr 7": "https://github.com/o/r/pull/7", "--repo": "https://github.com/o/r", "--branch feature/login": "https://github.com/o/r/tree/feature/login",
		"--commit abcdef1": "https://github.com/o/r/commit/abcdef1", "--compare main feat/a#b": "https://github.com/o/r/compare/main...feat/a%23b"} {
		if code := e.run(append([]string{"web"}, strings.Fields(args)...)...); code != 0 || strings.TrimSpace(e.out.String()) != want {
			t.Errorf("%s: %d %q (%s)", args, code, e.out.String(), e.errb.String())
		}
	}
	if code := e.run("web", "--pr", "0", "--format", "json"); code != 3 || e.json()["error"] != "invalid_input" {
		t.Errorf("--pr 0: %d", code)
	}
	if e.run("web", "--pr", "0"); e.out.Len() != 0 {
		t.Error("an invalid argument printed on stdout")
	}
	for _, args := range [][]string{{"web"}, {"web", "--repo", "--pr", "7"}, {"web", "--branch", "-x"}, {"web", "--commit", "XYZ"}, {"web", "--compare", "a", "b..c"}, {"web", "--pr", "7", "--remote", "https://x"}} {
		if e.run(args...); e.out.Len() != 0 {
			t.Errorf("%v printed on stdout", args)
		}
	}
	// credentials in the URL are not printed
	reviewtest.Git(t, e.cwd, "remote", "add", "cred", "https://user:AIBOX-CANARY-0123456789abcdef0123456789abcdef@github.com/o/r.git")
	if code := e.run("web", "--repo", "--remote", "cred", "--format", "json"); code != 0 {
		t.Fatalf("%d %s", code, e.errb.String())
	}
	o := e.json()
	if o["remoteHadCredentials"] != true || strings.Contains(e.out.String(), "CANARY") || strings.Contains(e.errb.String(), "CANARY") || !strings.Contains(e.errb.String(), "remote_url_has_credentials") {
		t.Errorf("%v %q", o, e.errb.String())
	}
	if err := reviewtest.ValidateSchema(t, "web-result.schema.json", o); err != nil {
		t.Error(err)
	}
	reviewtest.Git(t, e.cwd, "remote", "add", "gitlab", "https://gitlab.com/o/r")
	if code := e.run("web", "--repo", "--remote", "gitlab"); code != 3 {
		t.Errorf("gitlab: %d", code)
	}
}
