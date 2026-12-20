package preview

import (
	"bytes"
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"fmt"
	"sort"
	"strconv"
	"strings"
	"unicode/utf8"
)

// Finding is one entry of the finding list of a result (PV-036).
type Finding struct {
	ID      string  `json:"id"`
	Tool    string  `json:"tool,omitempty"`
	Feature *string `json:"feature,omitempty"`
}

// Classification is the outcome of Classify.
type Classification struct {
	Format    string   `json:"format"`
	Extension string   `json:"extension"`
	Findings  []string `json:"findings"`
}

// SplitExt returns the compound or last extension of a name, lower case (PV-031).
func SplitExt(name string) string {
	base := name
	if i := strings.LastIndexByte(base, '/'); i >= 0 {
		base = base[i+1:]
	}
	base = strings.ToLower(base)
	for _, c := range []string{"tar.gz", "tar.bz2", "tar.xz"} {
		if strings.HasSuffix(base, "."+c) && len(base) > len(c)+1 {
			return c
		}
	}
	if !strings.Contains(strings.TrimLeft(base, "."), ".") {
		return ""
	}
	return base[strings.LastIndexByte(base, '.')+1:]
}

func hexes(v any) [][]byte {
	var out [][]byte
	switch t := v.(type) {
	case string:
		b, _ := hex.DecodeString(t)
		out = append(out, b)
	case []any:
		for _, x := range t {
			b, _ := hex.DecodeString(x.(string))
			out = append(out, b)
		}
	}
	return out
}

func (m Magic) ok(head []byte) bool {
	ok := false
	for _, b := range hexes(m.Hex) {
		if m.Window > 0 {
			w := head
			if len(w) > m.Window {
				w = w[:m.Window]
			}
			ok = ok || bytes.Contains(w, b)
		} else {
			ok = ok || (m.Offset+len(b) <= len(head) && bytes.Equal(head[m.Offset:m.Offset+len(b)], b))
		}
	}
	if ok && m.Also != nil {
		b, _ := hex.DecodeString(m.Also.Hex)
		ok = m.Also.Offset+len(b) <= len(head) && bytes.Equal(head[m.Also.Offset:m.Also.Offset+len(b)], b)
	}
	return ok
}

func contains(list []string, s string) bool {
	for _, x := range list {
		if x == s {
			return true
		}
	}
	return false
}

// Classify classifies a path by kind ("file", "directory", other), name and the first bytes (PV-031).
func (c *Contract) Classify(name string, head []byte, kind string) Classification {
	if kind == "directory" {
		return Classification{"directory", "", []string{}}
	}
	if kind != "file" {
		return Classification{"binary", "", []string{"not_regular_file"}}
	}
	ext := SplitExt(name)
	for i := range c.Formats {
		f := &c.Formats[i]
		if !contains(f.Extensions, ext) {
			continue
		}
		var entries []Magic
		for _, m := range f.Magic {
			if contains(m.Ext, ext) {
				entries = append(entries, m)
			}
		}
		if len(entries) > 0 {
			match := false
			for _, m := range entries {
				match = match || m.ok(head)
			}
			if !match {
				return Classification{"binary", ext, []string{"magic_mismatch"}}
			}
		}
		return Classification{f.ID, ext, []string{}}
	}
	if contains(c.Classification.UnsupportedExtensions, ext) {
		return Classification{"binary", ext, []string{"unsupported_format"}}
	}
	probe := head
	if len(probe) > c.Classification.TextProbeBytes {
		probe = probe[:c.Classification.TextProbeBytes]
	}
	for _, s := range c.Classification.UnsupportedSignatures {
		b, _ := hex.DecodeString(s.Hex)
		if bytes.HasPrefix(probe, b) {
			return Classification{"binary", ext, []string{"unsupported_format"}}
		}
	}
	isText := utf8.Valid(probe) && !bytes.Contains(probe, []byte{0})
	if !isText && len(head) > len(probe) && !bytes.Contains(probe, []byte{0}) && len(probe) >= 3 && utf8.Valid(probe[:len(probe)-3]) {
		isText = true // a cut inside a multi-byte character at the probe boundary
	}
	f := "binary"
	if isText {
		f = "text"
	}
	return Classification{f, ext, []string{}}
}

// asciiJSON is the canonical JSON of the cache key: sorted keys, no spaces, non-ASCII as \uXXXX (as Python's json.dumps).
func asciiJSON(v any) string {
	var b bytes.Buffer
	enc := json.NewEncoder(&b)
	enc.SetEscapeHTML(false)
	_ = enc.Encode(v)
	s := strings.TrimRight(b.String(), "\n")
	var out strings.Builder
	for _, r := range s {
		switch {
		case r < 0x80:
			out.WriteRune(r)
		case r < 0x10000:
			fmt.Fprintf(&out, "\\u%04x", r)
		default:
			r -= 0x10000
			fmt.Fprintf(&out, "\\u%04x\\u%04x", 0xd800+(r>>10), 0xdc00+(r&0x3ff))
		}
	}
	return out.String()
}

// CacheKey is the key formula of sandbox.cache.keyFormula (PV-056).
func CacheKey(path string, size, mtimeNs int64, format, mode string, page, cols, rows int) string {
	doc := map[string]any{"path": path, "size": size, "mtimeNs": mtimeNs, "format": format, "mode": mode, "page": page,
		"cols": cols, "rows": rows, "matrix": "1"}
	sum := sha256.Sum256([]byte(asciiJSON(doc)))
	return hex.EncodeToString(sum[:])[:32]
}

// FillContext holds the values of the placeholders of an argument vector.
type FillContext struct {
	Path       string
	Cols, Rows int
	Page       int
	Key        string
	RenderID   string // <renderId>: 32 random hex characters per render (sandbox.renderId)
	CacheRoot  string
	SQL        string
}

// Fill substitutes the placeholders of an argument vector in a single pass (a file name that contains a
// placeholder is never substituted again).
func (x FillContext) Fill(argv []string) []string {
	r := strings.NewReplacer("{file}", x.Path, "{cols}", strconv.Itoa(x.Cols), "{rows}", strconv.Itoa(x.Rows),
		"{lines}", strconv.Itoa(x.Rows), "{pxWidth}", strconv.Itoa(x.Cols*4), "{pxHeight}", strconv.Itoa(x.Rows*4),
		"{page}", strconv.Itoa(x.Page), "{out}", x.CacheRoot+"/tmp/"+x.RenderID+"/out.png", "{outBase}", x.CacheRoot+"/tmp/"+x.RenderID+"/out",
		"{emptyDir}", x.CacheRoot+"/tmp/"+x.RenderID+"/empty", "{sql}", x.SQL)
	out := make([]string, len(argv))
	for i, a := range argv {
		out[i] = r.Replace(a)
	}
	return out
}

func (cs Case) pixelsOver(max int) bool {
	if len(cs.Pixels) == 0 {
		return false
	}
	if string(cs.Pixels) == "null" {
		return true
	}
	var n float64
	if json.Unmarshal(cs.Pixels, &n) != nil {
		return true
	}
	return n > float64(max)
}

// Case is an input of PlanRender.
type Case struct {
	Path      string            `json:"path"`
	Kind      string            `json:"kind"`
	HeadHex   string            `json:"headHex"`
	Size      *int64            `json:"size"`
	MtimeNs   int64             `json:"mtimeNs"`
	Installed []string          `json:"installed"`
	Outcomes  map[string]string `json:"outcomes"`
	Width     int               `json:"width"`
	Height    int               `json:"height"`
	Page      int               `json:"page"`
	Mode      string            `json:"mode"`
	// Pixels is absent for 0, a number, or null for an unknown size (limits.unknownPixels).
	Pixels json.RawMessage `json:"pixels"`
}

// Output describes the kind of output of a result.
type Output struct {
	Kind      string `json:"kind"`
	MediaType string `json:"mediaType"`
	Path      string `json:"path,omitempty"`
	Bytes     *int64 `json:"bytes,omitempty"`
	Text      string `json:"text,omitempty"`
}

// Timing is the optional timing member of a result.
type Timing struct {
	ElapsedMs int64 `json:"elapsedMs"`
}

// Result is the render result of schemas/preview-result.schema.json.
type Result struct {
	SchemaVersion string    `json:"schemaVersion"`
	Path          string    `json:"path"`
	Format        string    `json:"format"`
	Status        string    `json:"status"`
	Previewer     string    `json:"previewer"`
	Tool          *string   `json:"tool"`
	FallbackLevel int       `json:"fallbackLevel"`
	Output        Output    `json:"output"`
	Argv          any       `json:"argv"`
	Findings      []Finding `json:"findings"`
	Timing        *Timing   `json:"timing,omitempty"`
}

// Outcome of a step as known to a planner: "ok", "fail", "timeout", "truncated".
// Planner decides what a step does; Runner reports outcomes. PlanRender is the pure model used by the goldens.
func (c *Contract) PlanRender(cs Case) Result {
	kind := cs.Kind
	if kind == "" {
		kind = "file"
	}
	head, _ := hex.DecodeString(cs.HeadHex)
	size := int64(len(head))
	if cs.Size != nil {
		size = *cs.Size
	}
	installed := map[string]bool{}
	for _, t := range cs.Installed {
		installed[t] = true
	}
	cols, rows, page, mode := cs.Width, cs.Height, cs.Page, cs.Mode
	if cols == 0 {
		cols = 80
	}
	if rows == 0 {
		rows = 24
	}
	if page == 0 {
		page = 1
	}
	if mode == "" {
		mode = "auto"
	}
	cls := c.Classify(cs.Path, head, kind)
	fs := map[[2]string]Finding{}
	add := func(id, tool string) {
		f := Finding{ID: id, Tool: tool}
		if tool != "" && id == "tool_missing" {
			f.Feature = c.ToolFeatures[tool]
			fs[[2]string{id, tool}] = f
			return
		}
		fs[[2]string{id, tool}] = f
	}
	res := Result{SchemaVersion: "aibox.preview-result/v1", Path: cs.Path, Format: cls.Format}
	if kind != "file" && kind != "directory" {
		res.Status, res.Previewer, res.FallbackLevel = "refused", "aibox-preview", 0
		res.Output = Output{Kind: "card", MediaType: "text/plain"}
		res.Findings = []Finding{{ID: "not_regular_file"}}
		return res
	}
	for _, f := range cls.Findings {
		add(f, "")
	}
	fmtRow := c.FormatByID(cls.Format)
	key := CacheKey(cs.Path, size, cs.MtimeNs, fmtRow.ID, mode, page, cols, rows)
	ctx := FillContext{Path: cs.Path, Cols: cols, Rows: rows, Page: page, Key: key, RenderID: "<renderId>", CacheRoot: "/cache/preview", SQL: c.SQLiteSchemaQuery}
	var chain []Step
	for _, s := range fmtRow.Chain {
		if len(s.Modes) > 0 && !contains(s.Modes, mode) {
			continue
		}
		chain = append(chain, s)
	}
	tooLarge := fmtRow.Bounds.MaxInputBytes > 0 && size > fmtRow.Bounds.MaxInputBytes
	if tooLarge {
		add("input_too_large", "")
	}
	status, level := "", 0
	var tool *string
	var argv any
	var out Output
	for i, st := range chain {
		b := st.Builtin
		if tooLarge && b != "text-head" && b != "card" {
			continue
		}
		if tooLarge && b == "text-head" && !fmtRow.TextLike {
			continue
		}
		switch b {
		case "yazi-dir":
			status, out = "rendered", Output{Kind: "text", MediaType: "text/plain"}
		case "image-native":
			if mode == "text" {
				continue
			}
			if cs.pixelsOver(c.Limits.MaxPixels) {
				add("pixel_limit", "")
				continue
			}
			status, out = "rendered", Output{Kind: "image", MediaType: "image/*"}
		case "text-head":
			status, out = "fallback", Output{Kind: "text", MediaType: "text/plain"}
		case "card":
			status, out = "card", Output{Kind: "card", MediaType: "text/plain"}
		default:
			var missing []string
			for _, t := range append([]string{st.Tool}, pipeTool(st)...) {
				if !installed[t] {
					missing = append(missing, t)
				}
			}
			if len(missing) > 0 {
				for _, t := range missing {
					add("tool_missing", t)
				}
				continue
			}
			oc := cs.Outcomes[st.Tool]
			if oc == "" {
				oc = "ok"
			}
			if oc == "timeout" {
				add("timeout", st.Tool)
				continue
			}
			if oc == "fail" {
				add("tool_failed", st.Tool)
				continue
			}
			if oc == "truncated" {
				add("output_truncated", "")
			}
			t := st.Tool
			tool = &t
			a := ctx.Fill(st.Argv)
			if st.Pipe != nil {
				argv = [][]string{a, ctx.Fill(st.Pipe.Argv)}
			} else {
				argv = a
			}
			status = "rendered"
			if st.Output == "png-file" {
				out = Output{Kind: "image", MediaType: "image/png"}
			} else {
				out = Output{Kind: "text", MediaType: "text/plain"}
			}
		}
		level = i
		break
	}
	if status != "card" {
		if level == 0 {
			status = "rendered"
		} else {
			status = "fallback"
		}
	}
	res.Status, res.Previewer, res.Tool, res.FallbackLevel, res.Output, res.Argv = status, fmtRow.Previewer, tool, level, out, argv
	res.Findings = SortFindings(fs)
	return res
}

func pipeTool(s Step) []string {
	if s.Pipe != nil {
		return []string{s.Pipe.Tool}
	}
	return nil
}

// SortFindings returns the distinct findings ordered by (id, tool).
func SortFindings(fs map[[2]string]Finding) []Finding {
	keys := make([][2]string, 0, len(fs))
	for k := range fs {
		keys = append(keys, k)
	}
	sort.Slice(keys, func(i, j int) bool {
		if keys[i][0] != keys[j][0] {
			return keys[i][0] < keys[j][0]
		}
		return keys[i][1] < keys[j][1]
	})
	out := make([]Finding, 0, len(keys))
	for _, k := range keys {
		out = append(out, fs[k])
	}
	return out
}
