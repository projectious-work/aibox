package theme

import (
	"math"
	"math/big"
	"strconv"
)

func rgb(h string) [3]int {
	var out [3]int
	for i := 0; i < 3; i++ {
		n, _ := strconv.ParseInt(h[1+2*i:3+2*i], 16, 32)
		out[i] = int(n)
	}
	return out
}

func lin(c int) float64 {
	f := float64(c) / 255
	if f <= 0.03928 {
		return f / 12.92
	}
	return math.Pow((f+0.055)/1.055, 2.4)
}

func lum(h string) float64 {
	c := rgb(h)
	return 0.2126*lin(c[0]) + 0.7152*lin(c[1]) + 0.0722*lin(c[2])
}

// Ratio is the WCAG 2.1 contrast ratio of two #RRGGBB colours (exact, unrounded).
func Ratio(a, b string) float64 {
	la, lb := lum(a), lum(b)
	if la < lb {
		la, lb = lb, la
	}
	return (la + 0.05) / (lb + 0.05)
}

// Mix is the integer mix of the derived slots: per channel (a*p + b*(100-p)) / 100.
func Mix(p, s string, pc int) string {
	a, b := rgb(p), rgb(s)
	out := "#"
	for i := 0; i < 3; i++ {
		out += hex2((a[i]*pc + b[i]*(100-pc)) / 100)
	}
	return out
}

func hex2(n int) string {
	const digits = "0123456789ABCDEF"
	return string([]byte{digits[n>>4], digits[n&15]})
}

// SGR is the 24-bit foreground code of a colour.
func SGR(h string) string {
	c := rgb(h)
	return "38;2;" + strconv.Itoa(c[0]) + ";" + strconv.Itoa(c[1]) + ";" + strconv.Itoa(c[2])
}

// Round2 is the display rounding: half away from zero to two decimals of the shortest decimal form of x.
func Round2(x float64) float64 {
	r, _ := new(big.Rat).SetString(strconv.FormatFloat(x, 'f', -1, 64))
	r.Mul(r, big.NewRat(100, 1))
	// half up for positive values
	num, den := r.Num(), r.Denom()
	q, rem := new(big.Int).QuoRem(num, den, new(big.Int))
	if new(big.Int).Mul(rem, big.NewInt(2)).Cmp(den) >= 0 {
		q.Add(q, big.NewInt(1))
	}
	f, _ := new(big.Rat).SetFrac(q, big.NewInt(100)).Float64()
	return f
}

// Effective is the flat colour table of a variant: palette plus the chrome slots, accent being the text accent.
func Effective(v Variant) map[string]string {
	e := map[string]string{}
	for k, x := range v.Palette {
		e[k] = x
	}
	e["accent"] = v.Chrome["accent_text"]
	for _, k := range []string{"accent_fill", "surface", "selection_bg", "selection_fg", "border_active", "border_inactive",
		"pane_inactive_bg", "pane_inactive_fg", "status_active_ink", "cursor", "cursor_text"} {
		e[k] = v.Chrome[k]
	}
	return e
}

// Check is one named contrast check of a variant.
type Check struct {
	Name  string
	Ratio float64
	Floor float64
}

// Checks are the named checks of accessibility.checks for a variant (TH-045).
func Checks(v Variant) []Check {
	c := catalog()
	e := Effective(v)
	bg := e["bg"]
	floor := func(slot string) float64 {
		if f, ok := v.ContrastFloors[slot]; ok {
			return f
		}
		if v.ContrastFloor != nil {
			return *v.ContrastFloor
		}
		return c.floors[slot]
	}
	var out []Check
	for _, slot := range []string{"fg", "muted", "accent", "green", "red", "yellow", "orange", "cyan", "magenta"} {
		out = append(out, Check{"text." + slot, Ratio(e[slot], bg), floor(slot)})
	}
	out = append(out,
		Check{"surface.step", Ratio(e["surface"], bg), c.floors["surface"]},
		Check{"border.active", Ratio(e["border_active"], bg), c.floors["border"]},
		Check{"border.inactive", Ratio(e["border_inactive"], bg), c.floors["border"]},
		Check{"pane_inactive.text", Ratio(e["pane_inactive_fg"], e["pane_inactive_bg"]), c.floors["pane_inactive_fg"]},
		Check{"selection.step", Ratio(e["selection_bg"], bg), c.selFloor[v.Mode]},
		Check{"status.text", Ratio(e["fg"], e["surface"]), 4.5},
		Check{"selection.text", Ratio(e["selection_fg"], e["selection_bg"]), 4.5},
		Check{"accent.ink", Ratio(e["status_active_ink"], e["accent_fill"]), 4.5},
		Check{"cursor.text", Ratio(e["cursor_text"], e["cursor"]), 3})
	return out
}
