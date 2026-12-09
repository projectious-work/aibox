package harnessmerge

import "sort"

// mergePerFile applies the marker rules to the one-document-per-server target
// (Continue, M12). existing maps the file stem to the file text of every
// regular .json file of the directory. It returns the new text of each file to
// write and the stems to delete.
func mergePerFile(existing map[string]string, owner string, wanted map[string]wantedEntry) (writes map[string]string, deletes []string, results []EntryResult, err error) {
	writes = map[string]string{}
	names := make([]string, 0, len(wanted))
	for name := range wanted {
		names = append(names, name)
	}
	sort.Strings(names)
	for _, name := range names {
		want := wanted[name]
		if want.entry == nil {
			results = append(results, EntryResult{name, ActionSkipped, want.reason})
			continue
		}
		fresh := withMarker(owner, name, want.entry)
		text, present := existing[name]
		if !present {
			writes[name] = Marshal(fresh)
			results = append(results, EntryResult{name, ActionAdded, ""})
			continue
		}
		value, parseErr := ParseStrict([]byte(text))
		if parseErr != nil {
			return nil, nil, nil, refusal(ReasonUnparseable)
		}
		document, ok := value.(*Object)
		if !ok {
			return nil, nil, nil, refusal(ReasonShape)
		}
		marker := markerOf(document)
		switch {
		case marker == nil || markerText(marker, "name") != name:
			results = append(results, EntryResult{name, ActionSkipped, SkipCollision})
		case markerText(marker, "owner") != owner:
			results = append(results, EntryResult{name, ActionSkipped, SkipForeign})
		case Digest(stripMarker(document)) != markerText(marker, "sha256"):
			results = append(results, EntryResult{name, ActionSkipped, SkipUserEdited})
		case Equal(document, fresh):
			results = append(results, EntryResult{name, ActionUnchanged, ""})
		default:
			writes[name] = Marshal(fresh)
			results = append(results, EntryResult{name, ActionUpdated, ""})
		}
	}
	stems := make([]string, 0, len(existing))
	for stem := range existing {
		stems = append(stems, stem)
	}
	sort.Strings(stems)
	for _, stem := range stems {
		if _, isWanted := wanted[stem]; isWanted || !namePattern.MatchString(stem) {
			continue
		}
		value, parseErr := ParseStrict([]byte(existing[stem]))
		if parseErr != nil {
			continue
		}
		marker := markerOf(value)
		if marker == nil || markerText(marker, "name") != stem || markerText(marker, "owner") != owner {
			continue
		}
		if Digest(stripMarker(value)) != markerText(marker, "sha256") {
			results = append(results, EntryResult{stem, ActionSkipped, SkipUserEdited})
		} else {
			deletes = append(deletes, stem)
			results = append(results, EntryResult{stem, ActionRemoved, ""})
		}
	}
	sort.SliceStable(results, func(a, b int) bool { return results[a].Name < results[b].Name })
	return writes, deletes, results, nil
}
