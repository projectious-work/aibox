package review

import (
	"bytes"
	"sort"
	"strconv"
	"strings"
)

// FileChange is one file of a diff summary (schemas/diff-summary.schema.json).
type FileChange struct {
	Path        string  `json:"path"`
	OldPath     *string `json:"oldPath"`
	Status      string  `json:"status"`
	ModeChanged bool    `json:"modeChanged"`
	Binary      bool    `json:"binary"`
	Additions   int     `json:"additions"`
	Deletions   int     `json:"deletions"`
}

// Totals are the totals of a diff summary.
type Totals struct {
	Files     int `json:"files"`
	Additions int `json:"additions"`
	Deletions int `json:"deletions"`
	Binary    int `json:"binary"`
}

// Selector is the selector of a diff (tasks.selectors).
type Selector struct {
	Kind string `json:"kind"`
	A    string `json:"a,omitempty"`
	B    string `json:"b,omitempty"`
}

// DiffSummary is the result of `aibox-review diff --format json` without the selector and pager members.
type DiffSummary struct {
	Files  []FileChange `json:"files"`
	Totals Totals       `json:"totals"`
}

func rawPaths(p []byte) string { return EscapePath(p) }

// ParseDiff builds the summary from `git diff --raw -z` and `git diff --numstat -z` (RV-017, RV-016): an unmerged path is
// listed once, with status U and no counts; a path that is not valid UTF-8 is escaped as \xNN by bytes.
func ParseDiff(raw, numstat []byte) DiffSummary {
	rawToks := bytes.Split(raw, []byte{0})
	numToks := bytes.Split(numstat, []byte{0})
	var files []FileChange
	// the first path of a rename or copy is the old one
	for i := 0; i < len(rawToks) && len(rawToks[i]) > 0; {
		meta := string(rawToks[i])
		fields := strings.Fields(strings.TrimLeft(meta, ":"))
		if len(fields) < 5 || i+1 >= len(rawToks) {
			break
		}
		status := fields[4][:1]
		var old *string
		var path string
		if status == "R" || status == "C" {
			if i+2 >= len(rawToks) {
				break
			}
			o := rawPaths(rawToks[i+1])
			old, path = &o, rawPaths(rawToks[i+2])
			i += 3
		} else {
			path = rawPaths(rawToks[i+1])
			i += 2
		}
		files = append(files, FileChange{Path: path, OldPath: old, Status: status, ModeChanged: fields[0] != fields[1] && status == "M"})
	}
	type counts struct{ a, d string }
	stats := map[string]counts{}
	for j := 0; j < len(numToks) && len(numToks[j]) > 0; {
		parts := bytes.SplitN(numToks[j], []byte{'\t'}, 3)
		if len(parts) < 3 {
			break
		}
		if len(parts[2]) == 0 {
			if j+2 >= len(numToks) {
				break
			}
			stats[rawPaths(numToks[j+2])] = counts{string(parts[0]), string(parts[1])}
			j += 3
		} else {
			stats[rawPaths(parts[2])] = counts{string(parts[0]), string(parts[1])}
			j++
		}
	}
	seen := map[string]bool{}
	uniq := make([]FileChange, 0, len(files))
	for _, f := range files {
		if seen[f.Path] {
			continue
		}
		seen[f.Path] = true
		uniq = append(uniq, f)
	}
	sum := DiffSummary{Files: uniq}
	for i := range sum.Files {
		f := &sum.Files[i]
		c, ok := stats[f.Path]
		if !ok {
			c = counts{"0", "0"}
		}
		if f.Status == "U" {
			c = counts{"0", "0"}
		}
		f.Binary = c.a == "-"
		if c.a != "-" {
			f.Additions, _ = strconv.Atoi(c.a)
		}
		if c.d != "-" {
			f.Deletions, _ = strconv.Atoi(c.d)
		}
		sum.Totals.Additions += f.Additions
		sum.Totals.Deletions += f.Deletions
		if f.Binary {
			sum.Totals.Binary++
		}
	}
	sum.Totals.Files = len(sum.Files)
	if sum.Files == nil {
		sum.Files = []FileChange{}
	}
	return sum
}

// Conflict is one unmerged path of the repository state.
type Conflict struct {
	Path string `json:"path"`
	Code string `json:"code"`
}

// RepoStatus is the result of `aibox-review status --format json` (schemas/repo-status.schema.json).
type RepoStatus struct {
	SchemaVersion string     `json:"schemaVersion"`
	InProgress    string     `json:"inProgress"`
	Conflicts     []Conflict `json:"conflicts"`
	Staged        int        `json:"staged"`
	Unstaged      int        `json:"unstaged"`
	Untracked     int        `json:"untracked"`
}

var unmerged = setOf("DD", "AU", "UD", "UA", "DU", "AA", "UU")

// OperationMarkers are the marker files of the git directory, in the order that RV-016 states.
var OperationMarkers = [][2]string{{"rebase", "rebase-merge"}, {"rebase", "rebase-apply"}, {"merge", "MERGE_HEAD"}, {"cherry-pick", "CHERRY_PICK_HEAD"},
	{"revert", "REVERT_HEAD"}, {"bisect", "BISECT_LOG"}}

// ParseStatus reads `git status --porcelain=v1 -z --untracked-files=all --no-renames`; state is the operation in progress.
func ParseStatus(porcelain []byte, state string) RepoStatus {
	st := RepoStatus{SchemaVersion: "aibox.review-repo-status/v1", InProgress: state, Conflicts: []Conflict{}}
	for _, e := range bytes.Split(porcelain, []byte{0}) {
		if len(e) < 4 {
			continue
		}
		xy, path := string(e[:2]), rawPaths(e[3:])
		switch {
		case unmerged[xy]:
			st.Conflicts = append(st.Conflicts, Conflict{Path: path, Code: xy})
		case xy == "??":
			st.Untracked++
		default:
			if xy[0] != ' ' {
				st.Staged++
			}
			if xy[1] != ' ' {
				st.Unstaged++
			}
		}
	}
	sort.SliceStable(st.Conflicts, func(i, j int) bool { return st.Conflicts[i].Path < st.Conflicts[j].Path })
	return st
}

// RefProblem is tasks.refValidation: the empty string where the ref may be passed to git rev-parse.
func RefProblem(ref string) string {
	if ref == "" {
		return "the ref is empty"
	}
	if strings.HasPrefix(ref, "-") {
		return "a ref must not begin with -"
	}
	for _, r := range ref {
		if r < 0x20 || r == 0x7f || r == ' ' || strings.ContainsRune("~^:?*[\\", r) {
			return "a ref must not contain a control character, a space or one of ~^:?*[\\"
		}
	}
	if strings.Contains(ref, "..") {
		return "a ref must not contain .."
	}
	return ""
}

// TextSummary is the text form of a summary (RV-021): one line per file, then the totals.
func (s DiffSummary) TextSummary() string {
	var b strings.Builder
	for _, f := range s.Files {
		line := f.Status + "\t" + f.Path
		if f.OldPath != nil {
			line = f.Status + "\t" + *f.OldPath + " -> " + f.Path
		}
		switch {
		case f.Binary:
			line += "\tbinary"
		case f.Status != "U":
			line += "\t+" + strconv.Itoa(f.Additions) + " -" + strconv.Itoa(f.Deletions)
		}
		b.WriteString(StripControl(line) + "\n")
	}
	b.WriteString(strconv.Itoa(s.Totals.Files) + " files, +" + strconv.Itoa(s.Totals.Additions) + " -" + strconv.Itoa(s.Totals.Deletions) + ", " + strconv.Itoa(s.Totals.Binary) + " binary\n")
	return b.String()
}
