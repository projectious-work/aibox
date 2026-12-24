package lifecycle

import (
	"errors"
	"testing"
)

func TestUserNameByID(t *testing.T) {
	found := func(id string) (string, error) { return "u" + id, nil }
	if got := userNameByID(501, found); got != "u501" {
		t.Error(got)
	}
	none := func(string) (string, error) { return "", errors.New("unknown") }
	if got := userNameByID(501, none); got != "" {
		t.Error(got)
	}
}
