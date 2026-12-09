// Package knowledge is the embedded guide, template and schema store of
// operator-interface@v1 and the use cases that read it. It imports no
// adapter and no MCP SDK (architecture rule A3).
package knowledge

import (
	"fmt"
	"regexp"
	"strconv"
	"strings"
)

var semverPattern = regexp.MustCompile(`^([0-9]+)\.([0-9]+)\.([0-9]+)(?:-([0-9A-Za-z.-]+))?(?:\+[0-9A-Za-z.-]+)?$`)

type semver struct {
	major, minor, patch uint64
	pre                 []string
}

func parseSemver(text string) (semver, error) {
	m := semverPattern.FindStringSubmatch(text)
	if m == nil {
		return semver{}, fmt.Errorf("%q is not a semantic version", text)
	}
	var v semver
	for i, dst := range []*uint64{&v.major, &v.minor, &v.patch} {
		n, err := strconv.ParseUint(m[i+1], 10, 64)
		if err != nil {
			return semver{}, err
		}
		*dst = n
	}
	if m[4] != "" {
		v.pre = strings.Split(m[4], ".")
	}
	return v, nil
}

func isNumeric(s string) bool {
	if s == "" {
		return false
	}
	for _, r := range s {
		if r < '0' || r > '9' {
			return false
		}
	}
	return true
}

// compare follows semantic versioning precedence (without build metadata).
func (a semver) compare(b semver) int {
	for _, pair := range [][2]uint64{{a.major, b.major}, {a.minor, b.minor}, {a.patch, b.patch}} {
		if pair[0] != pair[1] {
			if pair[0] < pair[1] {
				return -1
			}
			return 1
		}
	}
	switch {
	case len(a.pre) == 0 && len(b.pre) == 0:
		return 0
	case len(a.pre) == 0:
		return 1
	case len(b.pre) == 0:
		return -1
	}
	for i := 0; i < len(a.pre) && i < len(b.pre); i++ {
		x, y := a.pre[i], b.pre[i]
		if x == y {
			continue
		}
		xn, yn := isNumeric(x), isNumeric(y)
		switch {
		case xn && yn:
			xi, _ := strconv.ParseUint(x, 10, 64)
			yi, _ := strconv.ParseUint(y, 10, 64)
			if xi < yi {
				return -1
			}
			return 1
		case xn:
			return -1
		case yn:
			return 1
		case x < y:
			return -1
		default:
			return 1
		}
	}
	switch {
	case len(a.pre) < len(b.pre):
		return -1
	case len(a.pre) > len(b.pre):
		return 1
	}
	return 0
}

// AppliesTo reports whether version lies in a range of the form
// ">=X.Y.Z-0 <A.B.C" (store.appliesTo).
func AppliesTo(rng, version string) (bool, error) {
	parts := strings.Fields(rng)
	if len(parts) != 2 || !strings.HasPrefix(parts[0], ">=") || !strings.HasPrefix(parts[1], "<") {
		return false, fmt.Errorf("%q is not an appliesTo range", rng)
	}
	low, err := parseSemver(strings.TrimPrefix(parts[0], ">="))
	if err != nil {
		return false, err
	}
	high, err := parseSemver(strings.TrimPrefix(parts[1], "<"))
	if err != nil {
		return false, err
	}
	v, err := parseSemver(strings.TrimPrefix(version, "v"))
	if err != nil {
		return false, err
	}
	return v.compare(low) >= 0 && v.compare(high) < 0, nil
}
