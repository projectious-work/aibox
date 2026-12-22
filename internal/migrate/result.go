package migrate

import (
	"fmt"
	"path/filepath"
	"strings"
	"time"

	"github.com/projectious-work/aibox/internal/contract"
)

// Data is the closed `data` of the three operations (MG-110).
type Data struct {
	PlanID    string     `json:"planId"`
	Manifest  string     `json:"manifest"`
	Conflicts []Conflict `json:"conflicts"`
	Activated bool       `json:"activated"`
}

// Conflict is a finding as the envelope reports it, with the time of the observation.
type Conflict struct {
	Code        string `json:"code"`
	Severity    string `json:"severity"`
	Status      string `json:"status"`
	Message     string `json:"message"`
	Source      string `json:"source"`
	Path        string `json:"path,omitempty"`
	ObservedAt  string `json:"observedAt"`
	Remediation string `json:"remediation"`
}

// Meta identifies one request.
type Meta struct {
	RequestID string
	Initiator string
}

func (m Meta) withDefaults() Meta {
	if m.RequestID == "" {
		m.RequestID = "req-1"
	}
	if m.Initiator == "" {
		m.Initiator = "cli"
	}
	return m
}

func conflictsOf(fs []Finding, at string) []Conflict {
	out := make([]Conflict, 0, len(fs))
	for _, f := range fs {
		out = append(out, Conflict{f.Code, f.Severity, f.Status, f.Message, f.Source, f.Path, at, f.Remediation})
	}
	return out
}

// errorOf builds a structured error.
func errorOf(code, category, message, next string, retryable bool) *contract.Error {
	return &contract.Error{Code: code, Category: category, Message: message, Retryable: retryable, NextAction: next}
}

// envelopeOpts are the variable parts of a result.
type envelopeOpts struct {
	err         *contract.Error
	conflicts   []Finding
	setConflict bool
	activated   bool
	evidence    []string
	changed     []string
	completed   []contract.Effect
	unknown     []contract.Effect
	partial     bool
}

// manifestPath is the absolute path that apply writes and preview only names (MG-110).
func manifestPath(stateRoot, planID string) string {
	return filepath.Join(stateRoot, "aibox", "migrations", planID, "manifest.json")
}

func (s *Service) envelope(meta Meta, op contract.Operation, outcome contract.Outcome, doc *Obj, o envelopeOpts) contract.Result {
	meta = meta.withDefaults()
	r := contract.NewResult(op, meta.RequestID, meta.Initiator)
	r.Outcome = outcome
	if o.changed != nil {
		r.ChangedResources = o.changed
	}
	if o.evidence != nil {
		r.Evidence = o.evidence
	}
	if doc != nil {
		r.Target = &contract.Target{Scope: "operator", WorkspaceRoot: docString(doc, "source.root")}
		r.InputDigest = docString(doc, "confirmation.digest")
		var fs []Finding
		if o.setConflict {
			fs = o.conflicts
		} else {
			fs = findingsOfDoc(doc)
		}
		r.Data = Data{PlanID: docString(doc, "planId"), Manifest: manifestPath(s.StateRoot, docString(doc, "planId")), Conflicts: conflictsOf(fs, s.now()), Activated: o.activated}
	}
	r.Error = o.err
	if o.partial {
		c, u := o.completed, o.unknown
		if c == nil {
			c = []contract.Effect{}
		}
		if u == nil {
			u = []contract.Effect{}
		}
		r.CompletedEffects, r.UnknownEffects = &c, &u
	}
	return r
}

func findingsOfDoc(doc *Obj) []Finding {
	var out []Finding
	for _, x := range asList(doc.M["findings"]) {
		o := asObj(x)
		out = append(out, Finding{Code: strOr(o.M["code"], ""), Severity: strOr(o.M["severity"], ""), Status: strOr(o.M["status"], ""), Message: strOr(o.M["message"], ""),
			Source: strOr(o.M["source"], ""), Path: strOr(o.M["path"], ""), Remediation: strOr(o.M["remediation"], "")})
	}
	return out
}

func (s *Service) now() string {
	if s.Clock != nil {
		return s.Clock().UTC().Format("2006-01-02T15:04:05Z")
	}
	return time.Now().UTC().Format("2006-01-02T15:04:05Z")
}

// planBlockers counts the findings of class blocker.
func planBlockers(doc *Obj) int {
	n, _ := getOr(doc, "counts.blockers", 0).(int)
	return n
}

func hasCode(fs []Finding, code string) bool {
	for _, f := range fs {
		if f.Code == code {
			return true
		}
	}
	return false
}

// evidenceLines are the reviewable lines of the plan for MCP callers (MG-015).
func evidenceLines(doc *Obj, journal string) []string {
	var out []string
	for _, o := range Outputs(doc) {
		out = append(out, fmt.Sprintf("output %s %s %s", o.Action, o.Path, o.SHA256))
	}
	for _, p := range PrivateOutputs(doc) {
		out = append(out, fmt.Sprintf("private %s %s", p.Path, p.SHA256))
	}
	for _, x := range asList(doc.M["environments"]) {
		e := asObj(x)
		out = append(out, fmt.Sprintf("environment %s -> %s", strOf(e, "name"), strOf(e, "definition")))
	}
	out = append(out, fmt.Sprintf("home %s %s -> %s", docString(doc, "home.mode"), docString(doc, "home.directory"), docString(doc, "home.target")))
	out = append(out, "coverage "+Canon(getOr(doc, "coverage.byDisposition", NewObj())))
	var acks []string
	for _, a := range asList(getOr(doc, "confirmation.acknowledges", nil)) {
		acks = append(acks, a.(string))
	}
	out = append(out, "acknowledges "+strings.Join(acks, ","))
	out = append(out, "digest "+docString(doc, "confirmation.digest"))
	out = append(out, "planId "+docString(doc, "planId"))
	out = append(out, "journal "+journal)
	if len(out) > 1000 {
		out = out[:1000]
	}
	return out
}

// previewResult is the result of migrate_preview (MG-013): succeeded without a blocker, refused with `migration_conflict`
// (or `recovery_required` while another plan is open) with one, failed without data where there is no plan.
func (s *Service) previewResult(meta Meta, pl *Plan, perr *PlanError, journal string) contract.Result {
	if perr != nil {
		return s.envelope(meta, contract.MigratePreview, contract.Failed, nil, envelopeOpts{err: errorOf(perr.Code, perr.Category, perr.Message, perr.NextAction, false)})
	}
	ev := evidenceLines(pl.Doc, journal)
	n := planBlockers(pl.Doc)
	if n > 0 {
		code, cat, next := "migration_conflict", "incompatible", "edit_configuration"
		if hasCode(pl.Findings, "migration_in_progress") {
			code, cat, next = "recovery_required", "partial_failure", "inspect_operation"
		}
		return s.envelope(meta, contract.MigratePreview, contract.Refused, pl.Doc, envelopeOpts{err: errorOf(code, cat, fmt.Sprintf("The plan has %d blocking finding(s).", n), next, false), evidence: ev})
	}
	return s.envelope(meta, contract.MigratePreview, contract.Succeeded, pl.Doc, envelopeOpts{evidence: ev})
}
