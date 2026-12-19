package main

import (
	"context"
	"fmt"
	"strings"
	"time"

	"github.com/projectious-work/aibox/internal/review"
	"github.com/projectious-work/aibox/internal/review/gitx"
)

func cmdDoctor(p process, args []string) int {
	pa, err := (flagSet{one: map[string]bool{"--format": true}}).parse(args)
	if err != nil {
		return p.fail(formatOfArgs(args), err)
	}
	if pa.hasDD || len(pa.pos) > 0 {
		return p.fail(pa.fmt, usageErr("doctor takes no argument"))
	}
	ctx, cancel := p.ctx()
	defer cancel()
	state, cats, err := p.doctorState(ctx)
	if err != nil {
		return p.fail(pa.fmt, err)
	}
	rep := review.BuildReport(state)
	p.emit("review.doctor", map[string]string{"categories": categoriesField(cats)})
	if pa.fmt == jsonFormat {
		p.printJSON(rep)
		return 0
	}
	fmt.Fprint(p.stdout, doctorText(rep))
	return 0
}

func categoriesField(cats []string) string {
	if len(cats) == 0 {
		return "none"
	}
	return strings.Join(cats, ",")
}

// doctorState probes the workspace: read-only and offline; it starts only the version probes, the git reads and the
// tmux read of the host list (RV-091).
func (p process) doctorState(ctx context.Context) (review.DoctorState, []string, error) {
	ctx, cancel := context_with(ctx, 4*time.Second)
	defer cancel()
	paths := p.toolPaths()
	versions := p.probeVersions(ctx, paths)
	m := p.marker()
	s := review.DoctorState{Tools: map[string]*string{}, Expected: map[string]*string{}, NativeOverrides: map[string]bool{}, SSHAliases: p.aliases()}
	for _, name := range review.ToolOrder {
		s.Tools[name] = versions[name]
	}
	exp := func(v string) *string {
		if v == "" {
			return nil
		}
		return &v
	}
	// RV-090: the expected delta is the version of the pins file the Feature installed (pins.json beside the marker); the marker
	// member deltaPinned is the fallback of an installation that carries no pins file.
	pinned := p.pinnedVersion("delta")
	if pinned == "" {
		pinned = string(m.DeltaPinned)
	}
	s.Expected["delta"], s.Expected["lazygit"], s.Expected["gh"] = exp(pinned), exp(expectedLazygit), exp(expectedGh)
	// theme
	in, known, selSHA, id, terr := p.themeState()
	if terr == nil {
		s.ThemeID, s.ThemeUnknown = id, !known
	}
	st := staleInput(selSHA, in.Delta, p.nativeExisting())
	s.RenderPresent, s.Stale = p.isStale(in, st)
	for name, path := range p.nativePaths() {
		s.NativeOverrides[name] = lexists(path)
	}
	// repository
	var repo *gitx.Repo
	if git, ok := paths["git"]; ok {
		r := gitx.Repo{Git: git, Env: gitx.Environment(p.getenv, gitx.Git, p.toolPath()), Dir: p.cwd}
		if r.IsRepo(ctx) {
			repo = &r
			s.Repo.IsRepo = true
			names, nerr := r.RemoteNames(ctx)
			if mustReport(nerr) {
				return s, nil, nerr
			}
			for _, name := range append([]string{"origin"}, names...) {
				u, uerr := r.RemoteURL(ctx, name)
				if mustReport(uerr) {
					return s, nil, uerr
				}
				if u != "" {
					s.Repo.RemoteURL = u
					break
				}
			}
		}
	}
	var cerr error
	if s.Credentials, cerr = p.credentialState(ctx, repo); cerr != nil {
		return s, nil, cerr
	}
	hosts, ok := p.githubHosts(ctx)
	s.HostsDefault = !ok
	s.GithubHosts = append([]string{"github.com"}, removeString(hosts, "github.com")...)
	applied := p.lazygitConfigApplied()
	s.LazygitConfigApplied = &applied
	s.IncludePathMismatch = p.includePathMismatch()
	_, vim := gitx.Lookup("vim", p.toolPath())
	s.VimPresent = &vim
	return s, review.BuildCredentialReport(s.Credentials).CategoryNames(), nil
}

// doctorText is RV-094: the tools, the pager, the credential categories, the statements and the fallback command.
func doctorText(r review.Report) string {
	var b strings.Builder
	b.WriteString("tools\n")
	for _, t := range r.Tools {
		v := "-"
		if t.Version != nil {
			v = *t.Version
		}
		fmt.Fprintf(&b, "  %s\t%s\t%s\n", t.Name, t.Status, v)
	}
	fmt.Fprintf(&b, "pager: %s\n", r.LocalDiff.Pager)
	fmt.Fprintf(&b, "local diff ready: %t\npr review ready: %t (optional)\n", r.LocalDiff.Ready, r.PRReview.Ready)
	themeID := "none"
	if r.Theme.ThemeID != nil {
		themeID = *r.Theme.ThemeID
	}
	fmt.Fprintf(&b, "theme: %s %s (stale: %t)\n", r.Theme.Source, themeID, r.Theme.Stale)
	fmt.Fprintf(&b, "lazygit configuration applied: %t\n", r.LazygitConfigApplied)
	b.WriteString("credentials visible (categories only; scope not verified)\n")
	if len(r.Boundary.Credentials) == 0 {
		b.WriteString("  none known (this does not mean that no write is possible)\n")
	}
	for _, c := range r.Boundary.Credentials {
		line := "  " + c.Category
		if len(c.Names) > 0 {
			line += " " + strings.Join(c.Names, ",")
		}
		if len(c.Helpers) > 0 {
			line += " " + strings.Join(c.Helpers, ",")
		}
		b.WriteString(line + "\n")
	}
	fmt.Fprintf(&b, "network write possible: %s\n", r.Boundary.NetworkWritePossible)
	b.WriteString("boundary\n")
	for _, s := range review.Statements {
		fmt.Fprintf(&b, "  [%s] %s\n", s.Kind, s.Text)
	}
	if r.Fallback.Available {
		b.WriteString("fallback: aibox-review web --pr NUMBER\n")
	} else {
		reason := "unknown"
		if r.Fallback.Reason != nil {
			reason = *r.Fallback.Reason
		}
		fmt.Fprintf(&b, "fallback: not available (%s)\n", reason)
	}
	if len(r.Findings) > 0 {
		b.WriteString("findings\n")
		for _, f := range r.Findings {
			fmt.Fprintf(&b, "  %s %s\n", f.Severity, f.Code)
		}
	}
	return b.String()
}
