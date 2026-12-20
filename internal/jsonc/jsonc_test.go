package jsonc

import (
	"errors"
	"strings"
	"testing"
)

func TestDeepDocumentIsRejectedNotACrash(t *testing.T) {
	for _, n := range []int{MaxDepth + 1, 1 << 20} {
		doc := []byte(strings.Repeat("[", n))
		if _, err := Standardize(doc); !errors.Is(err, ErrTooDeep) {
			t.Fatalf("%d levels: %v", n, err)
		}
		var v any
		if err := Unmarshal(doc, &v); !errors.Is(err, ErrTooDeep) {
			t.Fatalf("%d levels: %v", n, err)
		}
	}
}

func TestTheLimitItselfIsParsed(t *testing.T) {
	doc := strings.Repeat("[", MaxDepth) + strings.Repeat("]", MaxDepth)
	var v any
	if err := Unmarshal([]byte(doc), &v); err != nil {
		t.Fatal(err)
	}
}

func TestBracketsInStringsAndCommentsDoNotCount(t *testing.T) {
	doc := `{"a": "` + strings.Repeat("[", MaxDepth*2) + `", // ` + strings.Repeat("{", MaxDepth*2) + "\n" +
		`/* ` + strings.Repeat("[", MaxDepth*2) + ` */ "b": "\"" , "c": [1,],}`
	var v any
	if err := Unmarshal([]byte(doc), &v); err != nil {
		t.Fatal(err)
	}
}

func TestInputIsNotChanged(t *testing.T) {
	in := []byte("{/*x*/\"a\":1,}")
	want := string(in)
	if _, err := Standardize(in); err != nil || string(in) != want {
		t.Fatalf("%v %q", err, in)
	}
}
