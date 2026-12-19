package tex

import (
	"math"
	"path"
	"sort"
	"strings"
)

func tick(t, poll int) int { return int(math.Ceil(float64(t)/float64(poll))) * poll }

// WatchEvent is one input event of a watch case.
type WatchEvent struct {
	T    int    `json:"t"`
	Kind string `json:"kind"`
}

// Build is one scheduled build of the watch model.
type Build struct {
	Start          int    `json:"start"`
	End            int    `json:"end"`
	Reason         string `json:"reason"`
	Status         string `json:"status"`
	PublishedBuild *int   `json:"publishedBuild"`
}

// Schedule computes the builds of a watch session (PV-128, latex.watch.loop): one build at a time, a debounce of
// debounceMilliseconds after the last observed change, changes during a build cause exactly one further build.
func (c *Contract) Schedule(events []WatchEvent, durations []int, results []string) []Build {
	poll, deb := c.Watch.Loop.PollMilliseconds, c.Watch.Loop.DebounceMilliseconds
	if results == nil {
		results = make([]string, len(durations))
		for i := range results {
			results[i] = "ok"
		}
	}
	var obs []int
	for _, e := range events {
		if e.Kind == "change" {
			obs = append(obs, tick(e.T, poll))
		}
	}
	sort.Ints(obs)
	builds := []Build{{Start: 0, End: durations[0], Reason: "initial", Status: results[0]}}
	maxInt := func(a, b int) int {
		if a > b {
			return a
		}
		return b
	}
	for k := 1; k < len(durations); k++ {
		last := builds[len(builds)-1]
		var pending []int
		for _, o := range obs {
			if o > last.Start {
				pending = append(pending, o)
			}
		}
		if len(pending) == 0 {
			break
		}
		cand := tick(maxInt(last.End, pending[0]+deb), poll)
		for {
			lastObs, found := 0, false
			for _, o := range pending {
				if o <= cand && (!found || o > lastObs) {
					lastObs, found = o, true
				}
			}
			if !found {
				lastObs = pending[0]
			}
			nxt := tick(maxInt(last.End, lastObs+deb), poll)
			if nxt == cand {
				break
			}
			cand = nxt
		}
		builds = append(builds, Build{Start: cand, End: cand + durations[k], Reason: "change", Status: results[k]})
	}
	var published *int
	for i := range builds {
		if builds[i].Status == "ok" {
			n := i
			published = &n
		}
		builds[i].PublishedBuild = published
	}
	return builds
}

// WatchSet computes the files a watcher observes from the INPUT lines of a recorder file (PV-128).
func WatchSet(workspace, cacheDir, source, fls string) []string {
	set := map[string]bool{source: true}
	for _, line := range strings.Split(fls, "\n") {
		if !strings.HasPrefix(line, "INPUT ") {
			continue
		}
		p := strings.TrimSpace(line[6:])
		if strings.HasPrefix(p, "/") {
			if !strings.HasPrefix(p, workspace+"/") {
				continue
			}
			p = p[len(workspace)+1:]
		}
		p = path.Clean(p)
		if p == cacheDir || strings.HasPrefix(p, cacheDir+"/") {
			continue
		}
		set[p] = true
	}
	out := make([]string, 0, len(set))
	for p := range set {
		out = append(out, p)
	}
	sort.Strings(out)
	return out
}
