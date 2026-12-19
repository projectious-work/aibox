package review

import "testing"

// Round 2 (workspace-review@v2): credential-weakening settings are refused in the repository scopes, a value rule keeps benign ones.
func TestDeniedKeyCredentialSettings(t *testing.T) {
	denied := []ConfigEntry{
		{Key: "http.sslverify", Value: "false"}, {Key: "http.sslverify", Value: "off"}, {Key: "http.sslverify", Value: "0"}, {Key: "http.sslverify", Value: ""},
		{Key: "http.sslverify", NoValue: false, Value: "no"}, {Key: "http.curloptresolve", Value: "a:443:127.0.0.1"}, {Key: "http.proxy", Value: "http://x"},
		{Key: "http.sslcainfo", Value: "/x"}, {Key: "remote.origin.proxy", Value: "http://x"}, {Key: "credential.username", Value: "u"},
		{Key: "http.https://e.invalid/.sslverify", Value: "false"}, {Key: "http.https://e.invalid/.curloptresolve", Value: "a:1:127.0.0.1"},
	}
	for _, e := range denied {
		e.Scope = "local"
		if !DeniedKey(e) {
			t.Errorf("%s=%q is not denied", e.Key, e.Value)
		}
	}
	stands := []ConfigEntry{
		{Key: "http.sslverify", Value: "true"}, {Key: "http.sslverify", NoValue: true}, {Key: "http.sslverify", Value: "1"},
		{Key: "http.extraheader", Value: "X: 1"}, {Key: "url.https://m.invalid/.insteadof", Value: "https://e.invalid/"}, {Key: "http.useragent", Value: "x"},
	}
	for _, e := range stands {
		e.Scope = "local"
		if DeniedKey(e) {
			t.Errorf("%s=%q is denied", e.Key, e.Value)
		}
	}
}

func TestFalseLike(t *testing.T) {
	for v, want := range map[string]bool{"false": true, "FALSE": true, "no": true, "off": true, "": true, "0": true, "00": true, "true": false, "1": false, "yes": false, "on": false} {
		if got := FalseLike(v); got != want {
			t.Errorf("FalseLike(%q) = %v, want %v", v, got, want)
		}
	}
}
