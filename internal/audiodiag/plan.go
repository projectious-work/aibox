package audiodiag

import (
	"bytes"
	"embed"
	"encoding/json"
	"errors"
	"fmt"
	"strconv"
	"strings"
)

// plans holds a byte copy of the plan fixtures of audio-bridge@v1
// (fixtures/host-plan); TestPlansEqualSpecFixtures keeps the copy equal. The
// package adds nothing to them but the port rule (hostPlan.portRule).
//
//go:embed plans/*.json
var planFiles embed.FS

// PlanFile is the file content of a configure or undo step.
type PlanFile struct {
	Path  string   `json:"path"`
	Lines []string `json:"lines"`
}

// PlanStep is one step of a host plan. aibox never executes a step (AU-080).
type PlanStep struct {
	ID              string    `json:"id"`
	Kind            string    `json:"kind"`
	Title           string    `json:"title"`
	Argv            []string  `json:"argv"`
	File            *PlanFile `json:"file"`
	ChangesHost     bool      `json:"changesHost"`
	Scope           string    `json:"scope"`
	Undoes          *string   `json:"undoes"`
	ExecutedByAibox bool      `json:"executedByAibox"`
}

// PlanExposure states what the listener exposes (AU-082).
type PlanExposure struct {
	Listener       string   `json:"listener"`
	Authentication string   `json:"authentication"`
	ReachableBy    string   `json:"reachableBy"`
	Capabilities   []string `json:"capabilities"`
}

// Plan is the output of aibox-audio host plan (schemas/host-plan.schema.json).
type Plan struct {
	SchemaVersion   string       `json:"schemaVersion"`
	Target          string       `json:"target"`
	Server          string       `json:"server"`
	Route           string       `json:"route"`
	Port            *int         `json:"port"`
	Execution       string       `json:"execution"`
	Verified        bool         `json:"verified"`
	UnverifiedUntil *string      `json:"unverifiedUntil"`
	Exposure        PlanExposure `json:"exposure"`
	Steps           []PlanStep   `json:"steps"`
}

// ErrNoPlan reports a combination without a fixture (a usage error, exit 2).
var ErrNoPlan = errors.New("no plan exists for this combination")

// PlanRequest holds the arguments of host plan; empty fields take the defaults.
type PlanRequest struct {
	Target string
	Server string // pulseaudio (default) or pipewire
	Route  string // tcp (default) or socket
	Port   int    // 0 means not given (DefaultPort); only for the route tcp
}

// Targets are the cells with a plan (targets.cells).
var Targets = []string{"T01", "T02", "T03", "T04", "T05", "T06"}

// planName selects the fixture (hostPlan.selection).
func planName(r PlanRequest) (string, error) {
	known := false
	for _, t := range Targets {
		known = known || t == r.Target
	}
	if !known {
		return "", fmt.Errorf("unknown target %q (T01 to T06)", r.Target)
	}
	if r.Server != "pulseaudio" && r.Server != "pipewire" {
		return "", fmt.Errorf("unknown server %q (pulseaudio or pipewire)", r.Server)
	}
	if r.Route != "tcp" && r.Route != "socket" {
		return "", fmt.Errorf("unknown route %q (tcp or socket)", r.Route)
	}
	name := fmt.Sprintf("%s-%s-%s", r.Target, r.Server, r.Route)
	if _, err := planFiles.ReadFile("plans/" + name + ".json"); err != nil {
		return "", fmt.Errorf("%w: %s with %s over %s", ErrNoPlan, r.Target, r.Server, r.Route)
	}
	return name, nil
}

// BuildPlan returns the plan that matches the request with the port rule
// applied. It starts no child, writes no file and reads no host state (AU-080).
func BuildPlan(r PlanRequest) (Plan, error) {
	if r.Server == "" {
		r.Server = "pulseaudio"
	}
	if r.Route == "" {
		r.Route = "tcp"
	}
	port := r.Port
	if port == 0 {
		port = DefaultPort
	}
	if r.Port != 0 && r.Route == "socket" {
		return Plan{}, errors.New("--port applies to the route tcp only")
	}
	if port < MinPort || port > MaxPort {
		return Plan{}, fmt.Errorf("--port must be %d to %d", MinPort, MaxPort)
	}
	name, err := planName(r)
	if err != nil {
		return Plan{}, err
	}
	raw, _ := planFiles.ReadFile("plans/" + name + ".json")
	var plan Plan
	if err := json.Unmarshal(raw, &plan); err != nil {
		return Plan{}, err
	}
	if plan.Route != "tcp" || port == DefaultPort {
		return plan, nil
	}
	// hostPlan.portRule: the decimal 4714 becomes N in every field; one note
	// step tells the operator to update the project definition.
	old, now := strconv.Itoa(DefaultPort), strconv.Itoa(port)
	plan.Port = &port
	for i := range plan.Steps {
		step := &plan.Steps[i]
		step.Title = strings.ReplaceAll(step.Title, old, now)
		for j := range step.Argv {
			step.Argv[j] = strings.ReplaceAll(step.Argv[j], old, now)
		}
		if step.File != nil {
			for j := range step.File.Lines {
				step.File.Lines[j] = strings.ReplaceAll(step.File.Lines[j], old, now)
			}
		}
	}
	note := PlanStep{
		ID: "update-definition", Kind: "note", Scope: "none",
		Title: fmt.Sprintf("Set PULSE_SERVER to tcp:<host>:%d and portsAttributes.%d.onAutoForward to ignore in the project definition so that it matches this port.", port, port),
	}
	steps := make([]PlanStep, 0, len(plan.Steps)+1)
	for _, step := range plan.Steps {
		if step.Kind == "verify" {
			steps = append(steps, note)
		}
		steps = append(steps, step)
	}
	plan.Steps = steps
	return plan, nil
}

// JSON renders a plan like the fixtures: two-space indent, no HTML escaping.
func (p Plan) JSON() []byte {
	var b bytes.Buffer
	encoder := json.NewEncoder(&b)
	encoder.SetEscapeHTML(false)
	encoder.SetIndent("", "  ")
	_ = encoder.Encode(p)
	return b.Bytes()
}

// Human renders the steps for the operator. Nothing in it is executed.
func (p Plan) Human() string {
	var b strings.Builder
	fmt.Fprintf(&b, "aibox-audio host plan: %s, %s over %s", p.Target, p.Server, p.Route)
	if p.Port != nil {
		fmt.Fprintf(&b, ", port %d", *p.Port)
	}
	b.WriteString("\n")
	fmt.Fprintf(&b, "aibox never runs these steps; you do, outside aibox (execution: %s).\n", p.Execution)
	if p.Verified {
		b.WriteString("verified: yes\n")
	} else if p.UnverifiedUntil != nil {
		fmt.Fprintf(&b, "verified: no, unverified until %s\n", *p.UnverifiedUntil)
	}
	fmt.Fprintf(&b, "exposure: listener %s, %s; reachable by %s; clients can %s\n",
		p.Exposure.Listener, p.Exposure.Authentication, p.Exposure.ReachableBy, strings.Join(p.Exposure.Capabilities, " and "))
	for i, s := range p.Steps {
		scope := ""
		if s.ChangesHost {
			scope = ", changes the host (" + s.Scope + ")"
		}
		undo := ""
		if s.Undoes != nil {
			undo = ", undoes " + *s.Undoes
		}
		fmt.Fprintf(&b, "%2d. [%s] %s: %s%s%s\n", i+1, s.Kind, s.ID, s.Title, scope, undo)
		if len(s.Argv) > 0 {
			fmt.Fprintf(&b, "      run: %s\n", strings.Join(s.Argv, " "))
		}
		if s.File != nil {
			fmt.Fprintf(&b, "      file %s:\n", s.File.Path)
			for _, line := range s.File.Lines {
				fmt.Fprintf(&b, "        %s\n", line)
			}
		}
	}
	return b.String()
}
