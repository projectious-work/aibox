package lifecycle

import (
	"encoding/json"
	"slices"
	"strconv"
	"strings"

	"github.com/projectious-work/aibox/internal/redact"
)

// violationDetail is the sentence that follows the refusal of a member by
// memberViolation: the value that the engine reports and what aibox expects,
// so that one run shows why an engine differs. It adds to what LC-364 and
// LC-365 require the message to name. Options of a volume are never shown,
// as they may hold a password.
func violationDetail(r *redact.Redactor, c *Container, want expected, property, target string) string {
	show := func(value string) string {
		value = escaped(r.All(value))
		if len(value) > 200 {
			value = strings.ToValidUTF8(value[:200], "") + "..."
		}
		return "`" + value + "`"
	}
	list := func(values []string) string {
		if len(values) == 0 {
			return "none"
		}
		shown := []string{}
		for _, value := range values[:min(len(values), 6)] {
			shown = append(shown, show(value))
		}
		if len(values) > len(shown) {
			shown = append(shown, strconv.Itoa(len(values)-len(shown))+" more")
		}
		return strings.Join(shown, ", ")
	}
	if property != "" {
		h := c.Host
		values := map[string][]string{
			"CapAdd": h.CapAdd, "SecurityOpt": h.SecurityOpt, "DeviceCgroupRules": h.DeviceCgroupRules,
			"VolumesFrom": h.VolumesFrom, "Devices": rawTexts(h.Devices), "DeviceRequests": rawTexts(h.DeviceRequests),
			"PidMode": {h.PidMode}, "IpcMode": {h.IpcMode}, "UTSMode": {h.UTSMode},
			"UsernsMode": {h.UsernsMode}, "NetworkMode": {h.NetworkMode},
		}
		expect := "nothing"
		switch {
		case property == "Privileged":
			return "The engine reports HostConfig.Privileged `true`; aibox expects `false`."
		case strings.HasSuffix(property, "Mode"):
			expect = "neither `host` nor the namespace of a container outside this environment"
		}
		return "The engine reports HostConfig." + property + " " + list(values[property]) + "; aibox expects " + expect + "."
	}
	for _, m := range c.Mounts {
		name := visible(m.Destination)
		if name == "" {
			name = "an unnamed target"
		}
		if name != target {
			continue
		}
		switch m.Type {
		case "bind":
			sources := sortedKeys(want.sources)
			if slices.Contains(sources, resolvedPath(m.Source)) {
				return "The engine reports the bind source " + show(m.Source) +
					", which the definition names, but which is a protected path, a credential or a source with a link."
			}
			return "The engine reports the bind source " + show(m.Source) + "; aibox expects a source of the definition: " + list(sources) + "."
		case "volume":
			return "The engine reports the volume " + show(m.Name) + "; aibox expects a volume of the definition (" +
				list(sortedKeys(want.volumes)) + ") or one of the driver `local` without options."
		}
		return "The engine reports a mount of type " + show(m.Type) + "; aibox expects `bind`, `volume` or `tmpfs`."
	}
	return ""
}

func rawTexts(values []json.RawMessage) []string {
	out := make([]string, len(values))
	for i, value := range values {
		out[i] = string(value)
	}
	return out
}
