package review

import "strings"

func join(list []string, sep string) string { return strings.Join(list, sep) }

func replaceOnce(s, old, new string) string { return strings.Replace(s, old, new, 1) }
