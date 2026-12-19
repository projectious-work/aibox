package sidebar

// Collector makes one collection: one tmux call, at most RecordReadLimit record reads, no other process (SB-067).
type Collector struct {
	Tmux     *Tmux
	Records  string // the records directory
	Pins     Pins
	Settings Settings
	// Window is the target of list-panes -s; "" for the session of the current pane or client.
	Window string
}

// Collection is the result of one collection.
type CollectionResult struct {
	Rows     []Row
	Dropped  int
	Snapshot Snapshot
}

// Collect lists the panes of the session and builds the snapshot at now. On a tmux failure it returns the error and
// nothing else (the caller draws the last snapshot again, SB-068).
func (c *Collector) Collect(now int64) (CollectionResult, error) {
	args := []string{"list-panes", "-s", "-F", ListFormat}
	if c.Window != "" {
		args = append(args, "-t", c.Window)
	}
	out, err := c.Tmux.Run(args...)
	if err != nil {
		return CollectionResult{}, err
	}
	l := ParseListing(out)
	in := SnapshotInput{Now: now, Pins: c.Pins, Settings: c.Settings, Panes: l.Rows, CollectionOK: true, Records: map[string]Record{}}
	reads := 0
	read := func(key, name string) {
		if reads >= RecordReadLimit {
			return
		}
		reads++
		if r := ReadRecord(c.Records, name); r != nil {
			in.Records[key] = r
		}
	}
	// Only the rows that will be listed, and only for a harness that has a source, need a record.
	listed, accounts := 0, map[string]bool{}
	for _, r := range l.Rows {
		st := DeriveState(r, now)
		h, known := Harnesses[r.Harness]
		if st == nil || !known || h.Kind != "container" || (st.State == "unknown" && !c.Settings.ShowUnknown) || listed >= MaxRows {
			continue
		}
		listed++
		if h.MetricsSrc == "" {
			continue
		}
		read("session/"+r.PaneID, SessionFile(r.PaneID))
		if !accounts[r.Harness] {
			accounts[r.Harness] = true
			read("account/"+r.Harness, AccountFile(r.Harness))
		}
	}
	return CollectionResult{Rows: l.Rows, Dropped: l.Dropped, Snapshot: BuildSnapshot(in)}, nil
}
