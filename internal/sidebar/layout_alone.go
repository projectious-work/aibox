package sidebar

// AloneInWindow tells whether the window of paneID holds no pane other than panes with the role sidebar (SB-123, tmux.lastPane):
// a dead pane counts as a pane. Where paneID is not listed it is false.
func AloneInWindow(rows []Row, paneID string) bool {
	window := ""
	for _, r := range rows {
		if r.PaneID == paneID {
			window = r.WindowID
		}
	}
	if window == "" {
		return false
	}
	for _, r := range rows {
		if r.WindowID == window && r.Role != "sidebar" {
			return false
		}
	}
	return true
}
