package doctorfacts

import "testing"

// DR-S2 (doctor@v3 credentialSources): the path of an `unknown` source is the mount source as written,
// a variable reference not expanded.
func TestUnknownCredentialSourceCarriesTheSourceAsWritten(t *testing.T) {
	definition := []byte(`{"mounts": ["source=${localEnv:AIBOX_DR_UNSET}/.config/example/c,target=/home/dev/.config/example/c,type=bind"]}`)
	got := Credentials(definition, t.TempDir())
	if len(got) != 1 {
		t.Fatalf("got %+v, want one source", got)
	}
	if got[0].State != "unknown" || got[0].Path != "${localEnv:AIBOX_DR_UNSET}/.config/example/c" {
		t.Fatalf("got %+v", got[0])
	}
}
