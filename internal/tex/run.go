package tex

import (
	"context"
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"errors"
	"fmt"
	"os"
	"os/exec"
	"path/filepath"
	"strings"
	"time"

	"github.com/projectious-work/aibox/internal/preview"
	"github.com/projectious-work/aibox/internal/procctl"
)

// Runner executes builds for one project.
type Runner struct {
	C        *Contract
	P        *Project
	V        Validated
	Timeout  time.Duration
	Kind     string // build or watch
	Now      func() time.Time
	pathList func() string
	// Notice receives the one-line notes for standard error (a lock wait over two seconds); nil: standard error.
	Notice func(string)
	// CleanLockWait is how long clean waits for the lock of one document (latex.clean.lock).
	CleanLockWait time.Duration
}

func (r *Runner) note(s string) {
	if r.Notice != nil {
		r.Notice(s)
		return
	}
	fmt.Fprintln(os.Stderr, s)
}

func (r *Runner) lockNotice(name string) func() {
	return func() {
		r.note("waiting for the lock of " + preview.Sanitize([]byte(name), "data") + " (held by another build or clean)")
	}
}

// NewRunner validates the project's configuration; the caller checks V.OK.
func NewRunner(p *Project) *Runner {
	c := Load()
	r := &Runner{C: c, P: p, V: c.Validate(p.LatexConfig()), Timeout: time.Duration(c.BuildCfg.TimeoutSeconds.Default) * time.Second, Kind: "build", Now: time.Now, CleanLockWait: 30 * time.Second}
	return r
}

// Have reports whether a command is on PATH (PV_TEST_PATH in test builds).
func (r *Runner) Have(tool string) bool { _, ok := r.look(tool); return ok }

func (r *Runner) look(tool string) (string, bool) {
	if root := preview.Seam("PATH"); root != "" {
		p := filepath.Join(root, tool)
		fi, err := os.Stat(p)
		return p, err == nil && fi.Mode()&0o111 != 0
	}
	p, err := exec.LookPath(tool)
	return p, err == nil
}

func (r *Runner) abs(rel string) string { return filepath.Join(r.P.Workspace, rel) }

// SourceHere reports whether a source file exists as a regular file.
func (r *Runner) SourceHere(rel string) bool {
	fi, err := os.Stat(r.abs(rel))
	return err == nil && fi.Mode().IsRegular()
}

// LastGood reports whether a published PDF exists.
func (r *Runner) LastGood(name string) bool {
	for _, d := range r.V.Documents {
		if d.Name == name {
			fi, err := os.Lstat(r.abs(*d.OutputDir + "/" + name + ".pdf"))
			return err == nil && fi.Mode().IsRegular()
		}
	}
	return false
}

func (r *Runner) env(p Plan) []string {
	keep := []string{}
	for _, kv := range os.Environ() {
		k := kv[:strings.IndexByte(kv+"=", '=')]
		if k == "PATH" || k == "HOME" || k == "SOURCE_DATE_EPOCH" || strings.HasPrefix(k, "TEX") || strings.HasPrefix(k, "BIB") || strings.HasPrefix(k, "BST") {
			keep = append(keep, kv)
		}
	}
	if root := preview.Seam("PATH"); root != "" {
		keep = append(keep, "PATH="+root)
	}
	out := keep[:0:0]
	for _, kv := range keep {
		k := kv[:strings.IndexByte(kv, '=')]
		if k == "TEXMFVAR" || k == "TEXMFCONFIG" {
			continue
		}
		out = append(out, kv)
	}
	return append(out, "LANG="+p.Env["LANG"], "TERM=dumb", "TEXMFVAR="+p.Env["TEXMFVAR"], "TEXMFCONFIG="+p.Env["TEXMFCONFIG"], "openout_any=p")
}

type state struct {
	SchemaVersion string  `json:"schemaVersion"`
	Name          string  `json:"name"`
	Status        string  `json:"status"`
	LastGood      *good   `json:"lastGood"`
	LastAttempt   *attemp `json:"lastAttempt"`
}
type good struct {
	PDF     string `json:"pdf"`
	SHA256  string `json:"sha256"`
	Bytes   int    `json:"bytes"`
	BuiltAt string `json:"builtAt"`
}
type attemp struct {
	Kind       string `json:"kind"`
	StartedAt  string `json:"startedAt"`
	FinishedAt string `json:"finishedAt"`
	ExitCode   *int   `json:"exitCode"`
	DurationMs int64  `json:"durationMs"`
	Engine     string `json:"engine"`
}

func (r *Runner) readState(name string) *state {
	b, err := ReadRegular(r.abs(*r.V.CacheDir+"/state/"+name+".json"), 1<<20)
	if err != nil {
		return nil
	}
	var s state
	if json.Unmarshal(b, &s) != nil {
		return nil
	}
	return &s
}

// Prepare creates the cache layout with the modes of latex.files.mode.
func (r *Runner) Prepare() error {
	cache := *r.V.CacheDir
	for _, d := range []struct {
		rel  string
		mode os.FileMode
	}{{cache, 0o755}, {cache + "/preview", 0o755}, {cache + "/logs", 0o700}, {cache + "/state", 0o700}, {cache + "/texmf-var", 0o700}, {cache + "/texmf-config", 0o700}} {
		if _, err := EnsureDir(r.P.Workspace, d.rel, d.mode); err != nil {
			return err
		}
	}
	return nil
}

// WriteManifest writes the preview manifest atomically (PV-180).
func (r *Runner) WriteManifest() error {
	if _, err := EnsureDir(r.P.Workspace, *r.V.CacheDir+"/preview", 0o755); err != nil {
		return err
	}
	b, _ := json.MarshalIndent(MakeManifest(r.V), "", "  ")
	return WriteAtomic(r.abs(*r.V.CacheDir+"/preview/documents.json"), append(b, '\n'), 0o644)
}

// BuildOne runs one document: staging, engine, publish and state (PV-123 to PV-127). ctx cancels the build.
func (r *Runner) BuildOne(ctx context.Context, name string) Outcome {
	var doc Document
	for _, d := range r.V.Documents {
		if d.Name == name {
			doc = d
		}
	}
	p := r.C.MakePlan(r.V, name, r.P.Workspace)
	fail := Outcome{Status: "failed"}
	if ctx.Err() != nil {
		return fail
	}
	out := *doc.OutputDir
	if _, err := EnsureDir(r.P.Workspace, out, 0o755); err != nil {
		return fail
	}
	stageRel := p.Stage
	stage := r.abs(stageRel)
	// one build of a document at a time (PV-236)
	// the wait counts against the timeout of the document: the engine gets the rest of the budget
	began := r.Now()
	release, lerr := LockDocument(ctx, r.abs(*r.V.CacheDir+"/state/"+name+".lock"), r.Timeout, r.lockNotice(name))
	if lerr != nil {
		if errors.Is(lerr, ErrLockWait) {
			return Outcome{Status: "timeout", LockTimeout: true}
		}
		return fail
	}
	defer release()
	engineBudget := r.Timeout - r.Now().Sub(began)
	if engineBudget < time.Second {
		engineBudget = time.Second
	}
	// the stage belongs to the lock holder: clear and make it only now
	_ = os.RemoveAll(stage)
	if err := os.Mkdir(stage, 0o700); err != nil {
		return fail
	}
	started := r.Now()
	var lb logBuffer
	bin, found := r.look(p.Argv[0])
	if !found {
		bin = p.Argv[0]
	}
	cmd := exec.Command(bin, p.Argv[1:]...)
	cmd.Dir, cmd.Env = r.P.Workspace, r.env(p)
	cmd.Stdout, cmd.Stderr = &lb, &lb
	status, code := "failed", -1
	o := procctl.RunLimited(cmd, procctl.Limit{Timeout: engineBudget, KillAfter: 5 * time.Second, Ctx: ctx, Session: false, Pipes: time.Second})
	switch {
	case o.StartErr != nil:
	case o.TimedOut:
		status = "timeout"
	case o.Interrupted:
		status = "interrupted"
	case o.Err == nil:
		code = 0
	default:
		if ee, ok := o.Err.(*exec.ExitError); ok {
			code = ee.ExitCode()
		}
	}
	dur := r.Now().Sub(started).Milliseconds()
	if status == "interrupted" {
		_ = os.RemoveAll(stage)
		return Outcome{Status: "failed"}
	}
	_ = WriteAtomic(r.abs(p.BuildLog), lb.Bytes(), 0o600)
	stem := strings.TrimSuffix(filepath.Base(p.StagePDF), ".pdf")
	if b, err := capFile(filepath.Join(stage, stem+".log")); err == nil {
		_ = WriteAtomic(r.abs(p.TexLog), b, 0o600)
	}
	ended := r.Now()
	st := r.readState(name)
	if st == nil {
		st = &state{SchemaVersion: "aibox.tex-state/v1", Name: name}
	}
	published := false
	if status == "failed" && code == 0 {
		// a regular file, opened without following a link or blocking, of bounded size (PV-236)
		if data, err := ReadRegular(r.abs(p.StagePDF), maxPDFBytes); err == nil && isPDF(data) {
			if WriteAtomic(r.abs(p.PublishedPDF), data, 0o644) == nil {
				published = true
				sum := sha256.Sum256(data)
				st.LastGood = &good{PDF: p.PublishedPDF[len(*r.V.CacheDir)+1:], SHA256: hex.EncodeToString(sum[:]), Bytes: len(data), BuiltAt: ended.UTC().Format(time.RFC3339)}
			}
		}
	}
	res := "failed"
	switch {
	case published:
		res = "built"
	case status == "timeout":
		res = "timeout"
	}
	st.Status = res
	c := code
	var cp *int
	if code >= 0 {
		cp = &c
	}
	st.LastAttempt = &attemp{Kind: r.Kind, StartedAt: started.UTC().Format(time.RFC3339), FinishedAt: ended.UTC().Format(time.RFC3339), ExitCode: cp, DurationMs: dur, Engine: r.V.Engine}
	sb, _ := json.MarshalIndent(st, "", "  ")
	_ = WriteAtomic(r.abs(p.State), append(sb, '\n'), 0o600)
	if published {
		_ = r.WriteManifest()
	}
	if r.Kind != "watch" {
		_ = os.RemoveAll(stage)
	}
	return Outcome{Status: res, ExitCode: cp, DurationMs: &dur, Log: p.BuildLog}
}

// Build is the build command (PV-122): it checks the toolchain once, then builds sequentially.
func (r *Runner) Build(ctx context.Context, names []string) Result {
	prepared := false
	cacheBad := false
	lockTimedOut := map[string]bool{}
	res := r.C.Build(r.P.LatexConfig(), names, r.P.Workspace, Deps{
		Have: r.Have, LastGood: r.LastGood, SourceHere: r.SourceHere,
		Run: func(p Plan, d Document) Outcome {
			if !prepared {
				if err := r.Prepare(); err != nil {
					cacheBad = true
					return Outcome{Status: "failed"}
				}
				prepared = true
			}
			o := r.BuildOne(ctx, d.Name)
			if o.LockTimeout {
				lockTimedOut[d.Name] = true
			}
			return o
		},
	})
	for _, d := range res.Documents {
		if d.Status == "timeout" && lockTimedOut[d.Name] {
			res.Findings = sortFindings(append(res.Findings, Finding{"timeout"}))
			break
		}
	}
	if cacheBad {
		res.Findings = sortFindings(append(res.Findings, Finding{"cache_unavailable"}))
	}
	return res
}
