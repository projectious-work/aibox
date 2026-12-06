package lifecycle

import (
	"strconv"

	"github.com/projectious-work/aibox/internal/contract"
	"github.com/projectious-work/aibox/internal/logging"
)

// event emits one log event of logging.events with the members of the request.
func (f *flow) event(name string, severity logging.Severity, component string, fields map[string]string) {
	if f.s.cfg.Events == nil {
		return
	}
	clean := map[string]string{}
	for k, v := range fields {
		if v != "" {
			clean[k] = v
		}
	}
	if len(clean) == 0 {
		clean = nil
	}
	f.s.cfg.Events.Emit(logging.Event{
		Severity: severity, Name: name, Component: component, Operation: string(f.op), RequestID: f.req.RequestID,
		Initiator: f.req.Initiator, Executor: Executor, Fields: clean,
	})
}

// emitEnd emits the closing events of the request: operation.refused,
// operation.cancelled or operation.timed_out where they apply, then
// operation.finished.
func (f *flow) emitEnd(res *contract.Result) {
	if f.s.cfg.Events == nil || f.reported {
		return
	}
	f.reported = true
	category := ""
	code := ""
	if res.Error != nil {
		category, code = res.Error.Category, res.Error.Code
	}
	emit := func(name string, severity logging.Severity, fields map[string]string) {
		f.s.cfg.Events.Emit(logging.Event{
			Severity: severity, Name: name, Component: "usecase", Operation: string(f.op), RequestID: f.req.RequestID,
			Initiator: f.req.Initiator, Executor: Executor, Outcome: string(res.Outcome), ErrorCategory: category, Fields: fields,
		})
	}
	// operation.cancelled and operation.timed_out follow the error category
	// (LC-202), so a partial result of an interruption reports them too.
	switch {
	case res.Outcome == contract.Refused:
		emit("operation.refused", logging.Warn, map[string]string{"code": code})
	case res.Outcome == contract.Cancelled || category == "interrupted":
		emit("operation.cancelled", logging.Warn, nil)
	case res.Outcome == contract.TimedOut || category == "timeout":
		emit("operation.timed_out", logging.Warn, nil)
	}
	emit("operation.finished", logging.Info, nil)
}

// onChild turns a ChildEvent into child.started and child.finished (LC-203).
func (f *flow) onChild(c ChildEvent) {
	if f.s.cfg.Events == nil {
		return
	}
	event := logging.Event{
		Component: "runtime", Operation: string(f.op), RequestID: f.req.RequestID,
		Initiator: f.req.Initiator, Executor: Executor, ChildTool: c.Tool,
		Fields: map[string]string{"subcommand": c.Subcommand},
	}
	if !c.Finished {
		event.Name, event.Severity = "child.started", logging.Info
	} else {
		event.Name, event.Severity = "child.finished", logging.Info
		if c.ExitCode != 0 {
			event.Severity = logging.Warn
		}
		event.Fields["exitCode"] = strconv.Itoa(c.ExitCode)
		event.Fields["stdoutBytes"] = strconv.FormatUint(c.StdoutSize, 10)
		event.Fields["stderrBytes"] = strconv.FormatUint(c.StderrSize, 10)
		event.Fields["outputDropped"] = "false"
		if c.StderrTail != "" {
			event.Fields["stderrTail"] = c.StderrTail
		}
	}
	f.s.cfg.Events.Emit(event)
}

// observer is the MutationObserver that turns lock and record steps into events.
func (f *flow) observer() *MutationObserver {
	return &MutationObserver{
		Lock: func(name string) {
			if name == "lock.waiting" {
				f.event(name, logging.Info, "lifecycle", map[string]string{"waitLimitSeconds": strconv.Itoa(int(f.s.cfg.LockWait.Seconds()))})
				return
			}
			f.event(name, logging.Debug, "lifecycle", nil)
		},
		Saved: func(state, step string) {
			f.event("record.saved", logging.Debug, "lifecycle", map[string]string{"state": state, "step": step})
			// progress.mapping: the saves of validated, authorized and inspected
			if state == step && (step == StepValidated || step == StepAuthorized || step == StepInspected) {
				f.progress(step)
			}
		},
		Effect: func(resource, action, status string) {
			f.event("effect.recorded", logging.Info, "lifecycle", map[string]string{"resource": resource, "action": action, "status": status})
			if status == "unknown" { // the write-ahead save of one native effect or child
				f.progress("executing")
			}
		},
	}
}

// progress tells the adapter of a record step that progress.mapping names.
func (f *flow) progress(message string) {
	if f.s.cfg.Progress != nil {
		f.s.cfg.Progress(message)
	}
}
