package lifecycle

import (
	"errors"
	"os/user"
	"testing"
)

func TestUserNameByID(t *testing.T) {
	found := func(id string) (*user.User, error) { return &user.User{Uid: id, Username: "u" + id}, nil }
	if got := userNameByID(501, found); got != "u501" {
		t.Error(got)
	}
	none := func(string) (*user.User, error) { return nil, errors.New("unknown") }
	if got := userNameByID(501, none); got != "" {
		t.Error(got)
	}
}
