package jsonc

import (
	"errors"
	"testing"
)

// TR-010: what the parser of the pinned Dev Container CLI (jsonc-parser) reads
// differently from this one is refused.
func TestTextThatTheCLIReadsDifferentlyIsRefused(t *testing.T) {
	for name, text := range map[string]string{
		"carriage return ends a comment": "{\"a\":1 // x\r, \"b\":2\n}",
		"carriage return at the end":     "{} // x\r",
		"duplicate key":                  `{"a":1,"a":2}`,
		"duplicate key by escape":        `{"a":1,"\u0061":2}`,
		"duplicate key below":            `{"x":[{"a":1,"a":2}]}`,
		"__proto__":                      `{"__proto__":{"privileged":true}}`,
		"__proto__ by escape":            `{"x":{"\u005f_proto__":1}}`,
		"invalid UTF-8":                  "{\"a\":\"\xff\"}",
		"invalid UTF-8 in a comment":     "{} // \xc3\n",
		"byte order mark":                "\ufeff{}",
		"lone high surrogate":            `{"a":"\ud800"}`,
		"lone low surrogate":             `{"\udc00":1}`,
		"two high surrogates":            `{"a":"\ud800\ud800"}`,
	} {
		var v any
		if err := Unmarshal([]byte(text), &v); err == nil {
			t.Errorf("%s: accepted as %v", name, v)
		}
	}
}

func TestWhatBothReadAlikeIsAccepted(t *testing.T) {
	for name, text := range map[string]string{
		"windows line ends":               "{ // x\r\n\"a\":1 }\r\n",
		"carriage return outside comment": "{\r\"a\":1}",
		"carriage return in a block":      "{/* x\r y */\"a\":1}",
		"slashes in a string":             "{\"a\":\"//\\r\"}",
		"surrogate pair":                  `{"a":"\ud83d\ude00"}`,
		"escaped backslash before u":      `{"a":"\\ud800"}`,
		"names that differ in case":       `{"http_proxy":"","HTTP_PROXY":""}`,
	} {
		var v any
		if err := Unmarshal([]byte(text), &v); err != nil {
			t.Errorf("%s: %v", name, err)
		}
	}
	if errors.Is(ErrTooDeep, ErrAmbiguous) {
		t.Fatal("the errors are one")
	}
}

// Keys that a JavaScript object reads as more than a member.
func TestKeysOfTheObjectPrototypeAreRefused(t *testing.T) {
	for _, text := range []string{`{"constructor":1}`, `{"a":[{"prototype":{}}]}`, `{"a":{"\u0063onstructor":1}}`} {
		var v any
		if err := Unmarshal([]byte(text), &v); !errors.Is(err, ErrAmbiguous) {
			t.Error(text, err)
		}
	}
	var v any
	if err := Unmarshal([]byte(`{"a":"constructor","b":["prototype","__proto__"]}`), &v); err != nil {
		t.Error(err)
	}
}
