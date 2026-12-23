package process

import (
	"encoding/json"
	"io/fs"
	"os"
	"strconv"
	"strings"
	"testing"
)

func readFixture(t *testing.T, into any) {
	t.Helper()
	raw, err := os.ReadFile("../../docs/specs/operation-core/v2/fixtures/executable-ancestors.json")
	if err != nil {
		t.Fatal(err)
	}
	if err := json.Unmarshal(raw, into); err != nil {
		t.Fatal(err)
	}
}

// OPC-097 and OPC-099, every case of the fixture.
func TestInterpreterFixture(t *testing.T) {
	var fixture struct {
		Interpreters []struct {
			ID, Role, Expect, ConfiguredPath string
			Line                             *string
			SearchPath                       []string
			Programs                         map[string]struct {
				Resolved           string
				Script, MayExecute bool
			}
		}
	}
	readFixture(t, &fixture)
	if len(fixture.Interpreters) == 0 {
		t.Fatal("the fixture holds no case")
	}
	for _, c := range fixture.Interpreters {
		t.Run(c.ID, func(t *testing.T) {
			resolved := map[string]string{}
			runnable, script := map[string]bool{}, map[string]bool{}
			for path, p := range c.Programs {
				resolved[path] = p.Resolved
				runnable[p.Resolved], script[p.Resolved] = p.MayExecute, p.Script
			}
			fsys := programFiles{
				resolve: func(path string) (string, error) {
					if found, ok := resolved[path]; ok {
						return found, nil
					}
					return "", fs.ErrNotExist
				},
				runnable: func(path string) bool { return runnable[path] },
				script:   func(path string) (bool, error) { return script[path], nil },
			}
			executable := c.ConfiguredPath
			if found, ok := resolved[executable]; ok {
				executable = found
			}
			var found interpretation
			var err error
			if refused := shim(c.ConfiguredPath, executable); refused != nil {
				err = refused
			} else if c.Line != nil {
				found, err = fsys.interpret(c.ConfiguredPath, *c.Line, Search{Launcher: c.Role == "launcher", PATH: c.SearchPath})
			}
			got := found.Path
			if err != nil {
				got = "refused"
			}
			if got != c.Expect {
				t.Fatalf("%q (%v), want %q", got, err, c.Expect)
			}
		})
	}
}

// OPC-089 on Linux, every answer of the fixture.
func TestAccountAnswersFixture(t *testing.T) {
	var fixture struct {
		AccountAnswers []struct {
			ID                   string
			InPasswd, OverflowId bool
			InSubordinateRange   any
			Getent               any
			Nsswitch             string
			AccountExists        bool
		}
	}
	readFixture(t, &fixture)
	if len(fixture.AccountAnswers) == 0 {
		t.Fatal("the fixture holds no case")
	}
	const uid = 4711
	line := "n:x:" + strconv.Itoa(uid) + ":1::/:/bin/sh\n"
	for _, c := range fixture.AccountAnswers {
		sources := accountSources{
			read: func(path string) ([]byte, error) {
				switch path {
				case "/etc/passwd":
					if c.InPasswd {
						return []byte(line), nil
					}
					return []byte("root:x:0:0::/:/bin/sh\n"), nil
				case "/etc/subuid", "/etc/subgid":
					if c.InSubordinateRange == "unreadable" {
						return nil, fs.ErrPermission
					}
					if c.InSubordinateRange == true && strings.Contains(c.ID, "group") == (path == "/etc/subgid") {
						return []byte("n:" + strconv.Itoa(uid-10) + ":11\n"), nil
					}
					return []byte("n:100000:65536\n"), nil
				case "/proc/sys/kernel/overflowuid":
					if c.OverflowId {
						return []byte(strconv.Itoa(uid) + "\n"), nil
					}
					return []byte("65534\n"), nil
				}
				text, ok := map[string]string{"files": "passwd:  files\n", "other": "passwd: files sss\n", "no-passwd-line": "group: files\n"}[c.Nsswitch]
				switch {
				case ok:
					return []byte(text), nil
				case c.Nsswitch == "absent":
					return nil, fs.ErrNotExist
				}
				return nil, fs.ErrPermission
			},
			getent: func(uint32) (int, error) {
				switch status := c.Getent.(type) {
				case float64:
					return int(status), nil
				case string:
					if status == "missing" {
						return 0, fs.ErrNotExist
					}
				}
				return 0, os.ErrDeadlineExceeded
			},
		}
		if got := sources.hasAccount(uid); got != c.AccountExists {
			t.Error(c.ID, got)
		}
	}
}
