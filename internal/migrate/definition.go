package migrate

import (
	"fmt"
	"sort"
	"strings"
)

// Decisions is the operator-owned decisions file (MG-065): the home mode and the processkit reference, nothing else.
type Decisions struct {
	HomeMode          string
	ProcessKitFeature string // empty: none
}

func (d Decisions) doc() *Obj {
	var pk any
	if d.ProcessKitFeature != "" {
		pk = d.ProcessKitFeature
	}
	return O("home", O("mode", d.HomeMode), "processkitFeature", pk)
}

type defCtx struct {
	homeDir          string
	homeMounts       []homeMount
	localEnv         string
	hostnameExplicit bool
	localEnvNames    map[string]bool
}

type homeMount struct {
	entry    string
	readOnly bool
}

const keepaliveCommand = "nohup bash -c 'while true; do nslookup example.com > /dev/null 2>&1; sleep 120; done' > /dev/null 2>&1 &"

// buildDefinition converts one effective configuration (the project's, or a named environment's) to a native
// devcontainer.json (MG-042 to MG-056).
func buildDefinition(e *effective, features, ws *Obj, dec Decisions, fs *[]Finding, envName string, ctx defCtx) *Obj {
	lab := ""
	if envName != "" {
		lab = "env." + envName + "."
	}
	rootUser := e.user == "root"
	user := e.user
	if rootUser {
		user = "aibox"
	}
	name := e.name
	if secretValue(name) {
		name = "migrated-project"
	}
	dockerfile, context := "Dockerfile", "."
	if envName != "" {
		dockerfile, context = "../../Dockerfile", "../.."
	}
	d := O("name", name,
		"build", O("dockerfile", dockerfile, "context", context, "args", O("HARNESS", "none", "USERNAME", user)),
		"containerUser", user, "remoteUser", user, "workspaceFolder", "/workspace",
		"workspaceMount", "source=${localWorkspaceFolder},target=/workspace,type=bind")
	home := homePath(user)
	var mounts []any
	switch {
	case dec.HomeMode == "retain" && !rootUser:
		for _, m := range ctx.homeMounts {
			s := fmt.Sprintf("source=${localWorkspaceFolder}/%s/%s,target=%s/%s,type=bind", ctx.homeDir, m.entry, home, m.entry)
			if m.readOnly {
				s += ",readonly"
			}
			mounts = append(mounts, s)
		}
	case dec.HomeMode == "new-home" && !rootUser:
		mounts = append(mounts, fmt.Sprintf("source=aibox-home-${devcontainerId},target=%s,type=volume", home))
	}
	project := composeProject(pyStr(getOr(e.cfg, "container.name", "aibox")))
	for i, v := range e.volumes {
		if m := convertVolume(v, project, e.composeElsewhere, fs, safeName(fmt.Sprintf("%scontainer.extra_volumes[%d]", lab, i))); m != "" {
			mounts = append(mounts, m)
		}
	}
	a := e.audio
	var run []any
	if (e.hostname != "" && e.hostname != "aibox") || (e.hostname == "aibox" && ctx.hostnameExplicit) {
		run = append(run, "--hostname="+e.hostname)
	}
	if ctx.localEnv != "" {
		run = append(run, "--env-file=${localWorkspaceFolder}/"+ctx.localEnv)
	}
	cenv := map[string]any{}
	for _, k := range e.env.Keys {
		v := e.env.M[k]
		vs, isStr := v.(string)
		path := safeName(lab + "container.environment." + k)
		switch {
		case !isStr || !envNameRE.MatchString(k):
			*fs = append(*fs, newFinding("env_interpolation_manual", "not a string value or name", path, "v0:aibox.toml", ""))
		case isSecret(k, v):
			*fs = append(*fs, newFinding("secret_not_written", "environment value", path, "v0:aibox.toml", ""))
		case ctx.localEnvNames[k]:
			*fs = append(*fs, newFinding("personal_override_wins", "same variable in the private overlay", path, "v0:.aibox-local.toml", ""))
		default:
			if c, ok := convInterp(vs); !ok {
				*fs = append(*fs, newFinding("env_interpolation_manual", "interpolation form", path, "v0:aibox.toml", ""))
			} else {
				cenv[k] = c
			}
		}
	}
	var ports *Obj
	if truthy(a.M["enabled"]) {
		ps := pyStr(a.M["pulse_server"])
		for name, value := range map[string]string{"PULSE_SERVER": ps, "AUDIODRIVER": "pulseaudio"} {
			if own, set := cenv[name]; set && own != value {
				*fs = append(*fs, newFinding("conflicting_alias", "the audio settings set this variable", safeName(lab+"container.environment."+name), "v0:aibox.toml", ""))
			}
		}
		cenv["PULSE_SERVER"] = ps
		cenv["AUDIODRIVER"] = "pulseaudio"
		mounts = append(mounts, "source=${localWorkspaceFolder}/.devcontainer/audio/asound.conf,target=/etc/asound.conf,type=bind,readonly")
		if m := pulsePortRE.FindStringSubmatch(ps); m != nil {
			ports = O(ps[strings.LastIndex(ps, ":")+1:], O("onAutoForward", "ignore"))
		}
	}
	if mounts == nil {
		mounts = []any{}
	}
	d.Set("mounts", mounts)
	fe := map[string]any{}
	for _, ref := range features.Keys {
		fe[ref] = features.M[ref]
	}
	for _, u := range uxFeatures {
		opts := NewObj()
		if u == "workspace/terminal" && envName != "" {
			opts.Set("configPath", "/workspace/.devcontainer/environments/"+envName+"/devcontainer.json")
		}
		fe[registry+"/"+u+":1"] = opts
	}
	if truthy(a.M["enabled"]) {
		if truthy(a.M["install"]) {
			fe[registry+"/audio/voice:1"] = NewObj()
		}
		fe[registry+"/audio/diagnostics:1"] = NewObj()
	}
	if dec.ProcessKitFeature != "" {
		fe[dec.ProcessKitFeature] = NewObj()
	}
	d.Set("features", sortedObj(fe))
	if len(cenv) > 0 {
		d.Set("containerEnv", sortedObj(cenv))
	}
	if len(run) > 0 {
		d.Set("runArgs", run)
	}
	if pc := e.postCreate; pc != nil {
		if s, ok := pc.(string); ok && secretValue(s) {
			*fs = append(*fs, newFinding("secret_not_written", "post create command", safeName(lab+"container.lifecycle.post_create_command"), "v0:aibox.toml", ""))
		} else {
			d.Set("postCreateCommand", pc)
		}
	}
	if e.keepalive {
		d.Set("postStartCommand", O("keepalive", keepaliveCommand))
	}
	if ports != nil {
		d.Set("portsAttributes", ports)
	}
	aib := O("schemaVersion", "1")
	if ws.Len() > 0 {
		aib.Set("workspace", ws)
	}
	if len(e.harnesses) > 0 || len(e.harnessOrder) > 0 {
		launch := map[string]any{}
		for _, h := range e.harnesses {
			if h != "cursor" && h != "mistral" {
				launch[h] = O("enabled", true)
			}
		}
		for h, det := range e.harnessDetail {
			if v, ok := det.M["enabled"]; ok && v == false {
				launch[h] = O("enabled", false)
			}
		}
		var order []any
		for _, h := range e.harnesses {
			if h != "mistral" {
				order = append(order, h)
			}
		}
		if order == nil {
			order = []any{}
		}
		hs := O("order", order)
		if len(launch) > 0 {
			hs.Set("launch", sortedObj(launch))
		}
		aib.Set("harnesses", hs)
	}
	lx := NewObj()
	for _, k := range e.latex.Keys {
		switch k {
		case "cache_dir", "documents", "engine", "options":
			lx.Set(k, e.latex.M[k])
		}
	}
	if pv := objOr(e.latex.M["preview"]).M["document"]; truthy(pv) {
		lx.Set("preview", O("document", pv))
	}
	if lx.Len() > 0 {
		aib.Set("latex", lx)
	}
	if e.thresholds.Len() > 0 {
		diag := NewObj()
		for _, k := range e.thresholds.Keys {
			if e.thresholds.M[k] != nil {
				diag.Set(k, e.thresholds.M[k])
			}
		}
		aib.Set("diagnostics", diag)
	}
	d.Set("customizations", O("aibox", aib))
	for _, p := range schemaViolations(aib) {
		if len(p) > 0 && p[0] == "workspace" {
			continue // validateWorkspace reports the workspace
		}
		*fs = append(*fs, newFinding("invalid_value", "schema", safeName(lab+strings.Join(p, ".")), "v0:aibox.toml", ""))
	}
	return d
}

func sortedObj(m map[string]any) *Obj {
	keys := make([]string, 0, len(m))
	for k := range m {
		keys = append(keys, k)
	}
	sort.Strings(keys)
	o := NewObj()
	for _, k := range keys {
		o.Set(k, m[k])
	}
	return o
}
