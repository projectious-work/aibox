package lifecycle

import (
	"testing"
	"time"

	"github.com/projectious-work/aibox/internal/contract"
)

// MG-081, MG-112, LC-084: a digest grant matches only its requester, root, operation and digest, has no resource and is
// not expired.
func TestADigestGrantMatchesOnlyItsRequest(t *testing.T) {
	now := time.Date(2026, 12, 20, 12, 0, 0, 0, time.UTC)
	grant := Grant{ID: "g1", Requester: "me", ProjectRoot: "/p", Operation: string(contract.MigrateApply), InputDigest: "sha256:aa",
		ExpiresAt: now.Add(time.Hour).Format(time.RFC3339)}
	query := GrantQuery{Requester: "me", ProjectRoot: "/p", Operation: contract.MigrateApply, InputDigest: "sha256:aa", Now: now}
	match := func(g Grant) bool { return (&Policy{Grants: []Grant{g}}).MatchDigestGrant(query) != nil }
	if !match(grant) {
		t.Fatal("the grant of the request does not match")
	}
	for name, change := range map[string]func(*Grant){
		"other requester": func(g *Grant) { g.Requester = "other" },
		"other root":      func(g *Grant) { g.ProjectRoot = "/q" },
		"other operation": func(g *Grant) { g.Operation = string(contract.MigrateRollback) },
		"other digest":    func(g *Grant) { g.InputDigest = "sha256:bb" },
		"a resource":      func(g *Grant) { g.ResourceID = "c1" },
		"expired":         func(g *Grant) { g.ExpiresAt = now.Add(-time.Second).Format(time.RFC3339) },
		"expires now":     func(g *Grant) { g.ExpiresAt = now.Format(time.RFC3339) },
		"no expiry":       func(g *Grant) { g.ExpiresAt = "" },
	} {
		g := grant
		change(&g)
		if match(g) {
			t.Errorf("%s matches", name)
		}
	}
}
