package sidebar

// Layout is the effective sidebar state and width (SB-056).
type Layout struct {
	State  string  `json:"state"`
	Width  int     `json:"width"`
	Reason *string `json:"reason"`
}

// ResolveLayout resolves the effective state and width from the desired state, the configured width and the window size.
func ResolveLayout(desired string, configured, winW, winH int) Layout {
	r := func(s string) *string { return &s }
	switch {
	case winW < RefuseBelowCols:
		return Layout{State: "refused", Reason: r("terminal_too_narrow")}
	case winH < RefuseBelowRows:
		return Layout{State: "refused", Reason: r("terminal_too_small")}
	case desired == "collapsed":
		return Layout{State: "collapsed", Width: CollapsedWidth}
	case winW < ExpandAtColumns:
		return Layout{State: "collapsed", Width: CollapsedWidth, Reason: r("auto_collapsed")}
	}
	w := configured
	if w > MaxWidth {
		w = MaxWidth
	}
	if w < MinWidth {
		w = MinWidth
	}
	if f := winW * MaxFractionPct / 100; w > f {
		w = f
	}
	if w < MinWidth {
		w = MinWidth
	}
	return Layout{State: "expanded", Width: w}
}
