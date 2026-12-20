package main

import (
	"os"
	"path/filepath"
	"regexp"
	"strconv"
	"strings"
	"testing"
)

var (
	exampleRun  = regexp.MustCompile(`^\s*-\s+command:\s*(.+?)\s*$`)
	exampleExit = regexp.MustCompile(`^\s+exit:\s*(\d+)\s*$`)
)

// guideExamples reads the front-matter `examples` entries of a guide: `- command: <line>` optionally followed by `exit: <n>`.
func guideExamples(text string) map[string]int {
	out := map[string]int{}
	if !strings.HasPrefix(text, "---\n") {
		return out
	}
	front, _, _ := strings.Cut(text[4:], "\n---")
	inList, last := false, ""
	for _, line := range strings.Split(front, "\n") {
		switch {
		case strings.HasPrefix(line, "examples:"):
			inList = true
		case inList && exampleRun.MatchString(line):
			last = exampleRun.FindStringSubmatch(line)[1]
			out[last] = 0
		case inList && last != "" && exampleExit.MatchString(line):
			out[last], _ = strconv.Atoi(exampleExit.FindStringSubmatch(line)[1])
		case inList && line != "" && !strings.HasPrefix(line, " "):
			inList = false
		}
	}
	return out
}

// fencedAibox lists the lines that start with `aibox` in the fenced blocks of a guide body.
func fencedAibox(text string) []string {
	var lines []string
	fenced := false
	for _, line := range strings.Split(text, "\n") {
		trimmed := strings.TrimSpace(line)
		if strings.HasPrefix(trimmed, "```") {
			fenced = !fenced
			continue
		}
		if fenced && strings.HasPrefix(trimmed, "aibox ") {
			lines = append(lines, trimmed)
		}
	}
	return lines
}

// TestGuideExamplesRunOffline (guidance@v2 GD-024, J-GD-07): every fenced `aibox` line of a guide that names a project
// below examples/ runs offline against a copy of that project and ends with the exit code of its front-matter entry
// (default 0).
func TestGuideExamplesRunOffline(t *testing.T) {
	guides, err := filepath.Glob("../../docs-site/content/docs/guides/*.md")
	if err != nil || len(guides) == 0 {
		t.Fatalf("no guides: %v", err)
	}
	ran := 0
	for _, guide := range guides {
		raw, err := os.ReadFile(guide)
		if err != nil {
			t.Fatal(err)
		}
		text := string(raw)
		expected := guideExamples(text)
		for _, line := range fencedAibox(text) {
			if !strings.Contains(line, "examples/") {
				continue
			}
			t.Run(filepath.Base(guide)+"/"+line, func(t *testing.T) {
				h := newHarness(t)
				args := strings.Fields(line)[1:]
				for i, a := range args {
					if project, ok := strings.CutPrefix(a, "examples/"); ok && i > 0 && args[i-1] == "--project" {
						root := filepath.Join(t.TempDir(), project)
						copyTree(t, filepath.Join("../../examples", project), root)
						args[i] = root
					}
				}
				want := expected[line]
				if code := h.run(args...); code != want {
					t.Fatalf("exit %d, want %d; stdout %.400s stderr %.400s", code, want, h.stdout.String(), h.stderr.String())
				}
			})
			ran++
		}
	}
	if ran < 3 {
		t.Fatalf("only %d example lines ran", ran)
	}
}
