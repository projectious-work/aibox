package lifecycle

import (
	"path/filepath"
	"sort"
	"strings"

	"github.com/projectious-work/aibox/internal/contract"
	"github.com/projectious-work/aibox/internal/operation"
	"github.com/projectious-work/aibox/internal/project"
	"github.com/projectious-work/aibox/internal/redact"
)

// inputFiles is record.newMembers.inputFiles of the current computation: null
// for a file that can hold a secret.
func (f *flow) inputFiles() []operation.InputFile {
	secret := map[string]bool{}
	mark := func(abs string) {
		if rel, ok := insideRoot(project.ComparablePath(f.root), resolvedPath(abs)); ok {
			secret[filepath.ToSlash(rel)] = true
		}
	}
	for _, source := range f.def.found.list {
		if source.build {
			if abs, ok := source.lexical(f.def.sub.env["HOME"]); ok {
				mark(abs)
			}
		}
	}
	if f.def.Compose != nil {
		for _, rel := range f.def.Compose.EnvFiles {
			secret[rel] = true
		}
	}
	var out []operation.InputFile
	for _, rel := range f.def.InputFiles {
		file := operation.InputFile{Path: rel}
		base := filepath.Base(rel)
		if !secret[rel] && base != ".env" && !strings.HasPrefix(base, ".env.") && !strings.HasSuffix(base, ".env") && !secretFileName.MatchString(base) {
			if sum, err := f.def.in.sum(rel); err == nil {
				digest := sum.Digest
				file.SHA256 = &digest
			}
		}
		out = append(out, file)
	}
	return out
}

var secretFileName = redact.SecretName()

// delegates reports whether the operation would run a delegated build or up.
func (f *flow) delegates() bool {
	switch f.op {
	case contract.BuildEnvironment, contract.RebuildEnvironment:
		return true
	case contract.StartEnvironment:
		primary := f.disc.Primary()
		return primary == nil || !primary.Running
	}
	return false
}

// newestDelegated is the newest record of one of the operations in any
// terminal state with delegatedCall true. A record that is not terminal is
// reconciled into one before the effects, and counts as well.
func newestDelegated(records []operation.OperationRecord, operations ...contract.Operation) (operation.OperationRecord, bool) {
	for i := len(records) - 1; i >= 0; i-- {
		rec := records[i]
		if !rec.DelegatedCall {
			continue
		}
		for _, op := range operations {
			if rec.Operation == op {
				return rec, true
			}
		}
	}
	return operation.OperationRecord{}, false
}

// inputChange is LC-368: whether this CLI request needs a confirmation for a
// changed input, and the changedFiles lines of its summary.
func (f *flow) inputChange() (bool, []string) {
	// a request that discovery already refuses asks for no confirmation
	if f.req.Initiator != InitiatorCLI || f.disc == nil || f.deferred != nil || !f.delegates() {
		return false, nil
	}
	record, found := newestDelegated(f.records, contract.BuildEnvironment, contract.StartEnvironment, contract.RebuildEnvironment)
	if !found {
		if len(f.disc.Candidates) == 0 && len(f.disc.Members) == 0 && len(f.loose) == 0 {
			return false, nil
		}
		return true, []string{"no earlier run is recorded"}
	}
	if record.InputDigest == f.digest {
		return false, nil
	}
	return true, changedFiles(record.InputFiles, f.inputFiles())
}

// changedFiles lists the paths whose digest differs, the added and removed
// paths, and every file recorded without a digest as not compared.
func changedFiles(before, now []operation.InputFile) []string {
	old := map[string]*string{}
	for _, file := range before {
		old[file.Path] = file.SHA256
	}
	var out []string
	seen := map[string]bool{}
	for _, file := range now {
		seen[file.Path] = true
		previous, known := old[file.Path]
		switch {
		case !known:
			out = append(out, "added: "+escaped(file.Path))
		case previous == nil || file.SHA256 == nil:
			out = append(out, "not compared: "+escaped(file.Path))
		case *previous != *file.SHA256:
			out = append(out, "changed: "+escaped(file.Path))
		}
	}
	for path := range old {
		if !seen[path] {
			out = append(out, "removed: "+escaped(path))
		}
	}
	sort.Strings(out)
	if len(out) == 0 {
		out = []string{"no file changed; the policy or the Dev Container CLI did"}
	}
	return out
}

// hookApprovalRequired is hostHook.required for the CLI.
func (f *flow) hookApprovalRequired() bool {
	if len(f.def.HostHooks) == 0 || f.disc == nil || f.op == contract.BuildEnvironment || !f.delegates() {
		return false
	}
	record, found := newestDelegated(f.records, contract.StartEnvironment, contract.RebuildEnvironment)
	return !found || record.InputDigest != f.digest
}
