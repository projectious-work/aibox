package review

import (
	"regexp"
	"strings"
)

// Verdict is the class of one invocation and the reason (classification.output). The class describes the arguments only
// (boundary classification_describes_argv).
type Verdict struct {
	Class  string `json:"class"`
	Reason string `json:"reason"`
}

func verdict(class, reason string) Verdict { return Verdict{class, reason} }

func setOf(v ...string) map[string]bool {
	m := make(map[string]bool, len(v))
	for _, s := range v {
		m[s] = true
	}
	return m
}

var (
	// git.c handle_options: these options take a value, the next argument or after = (-C and -c: the next argument only)
	gitGlobalLongValue = setOf("--git-dir", "--work-tree", "--namespace", "--super-prefix", "--config-env", "--shallow-file", "--attr-source")
	gitGlobalFlags     = setOf("-v", "-h", "--version", "--help", "-p", "--paginate", "-P", "--no-pager", "--no-replace-objects", "--no-lazy-fetch",
		"--no-optional-locks", "--no-advice", "--bare", "--literal-pathspecs", "--glob-pathspecs", "--noglob-pathspecs", "--icase-pathspecs",
		"--html-path", "--man-path", "--info-path")
	gitRemoteVerbs = setOf("add", "rename", "remove", "rm", "set-head", "set-branches", "get-url", "set-url", "show", "prune", "update")
	gitLocal       = setOf("status", "diff", "log", "show", "add", "commit", "restore", "reset", "checkout", "switch", "branch", "merge", "rebase",
		"stash", "tag", "cherry-pick", "revert", "blame", "config", "rev-parse", "rev-list", "ls-files", "ls-tree", "cat-file",
		"describe", "shortlog", "grep", "mv", "rm", "clean", "apply", "am", "format-patch", "bisect", "worktree", "notes",
		"reflog", "gc", "fsck", "diff-tree", "diff-index", "for-each-ref", "merge-base", "name-rev", "range-diff", "show-ref",
		"symbolic-ref", "update-ref", "init", "remote", "submodule", "bundle", "archive", "difftool", "mergetool", "var",
		"version", "help", "credential")
	gitRead             = setOf("fetch", "pull", "clone", "ls-remote")
	ghReadVerbs         = setOf("list", "view", "status", "diff", "checks", "watch", "download", "search", "get", "ls")
	ghWriteVerbs        = setOf("create", "comment", "review", "merge", "close", "edit", "ready", "reopen", "update-branch", "lock", "unlock", "delete", "rename", "archive", "unarchive", "fork", "sync", "set", "upload", "run", "rerun", "cancel", "enable", "disable", "add", "transfer", "pin", "unpin", "develop", "revert", "clone-label", "import", "deploy")
	ghLocalGroups       = setOf("config", "completion", "alias", "version", "help")
	ghAuthLocal         = setOf("login", "logout", "refresh", "setup-git", "switch", "token")
	ghMethodFlags       = setOf("-X", "--method")
	gitPushValueLongs   = []string{"--repo", "--receive-pack", "--exec", "--push-option"}
	gitPushProgramLongs = []string{"--receive-pack", "--exec"}
	ghCoreGroups        = setOf("pr", "issue", "repo", "release", "gist", "run", "workflow", "label", "secret", "variable", "cache", "ruleset", "project",
		"codespace", "org", "ssh-key", "gpg-key", "attestation")
	ghAuthWrite = setOf("login", "refresh")

	harmlessConfig = regexp.MustCompile(`(?i)^(color\.[a-z.]+|core\.quotepath)=`)
	programOptions = []string{"--upload-pack", "--receive-pack", "--exec", "--extcmd", "--open-files-in-pager", "--exec-path"}
	// cloneProgramOptions: clone -c/--config writes configuration (a program key) into the new repository, --template copies hooks.
	cloneProgramOptions = []string{"--config", "--template"}
	// ghAPIValueShort are the short options of gh api that take a value; a bundle ends at the first of them.
	ghAPIValueShort = "XfFHqtp"
	mutationRe      = regexp.MustCompile(`\bmutation\b`)
	queryFileRe     = regexp.MustCompile(`^query=@`)
	ghAuthHelperRe  = regexp.MustCompile(`^!\s*gh\s+auth\s+git-credential`)
)

// bundle reports whether the short-option bundle a (for example -ix or -xCMD) contains letter.
func bundle(a string, letter byte) bool {
	return strings.HasPrefix(a, "-") && !strings.HasPrefix(a, "--") && strings.IndexByte(a[1:], letter) >= 0
}

// abbrev is true where the long option a (with or without =VALUE) is an exact name or an abbreviation that git's option parser
// accepts for one of longs: its name is at least `--` and one letter and a prefix of a long name. An ambiguous abbreviation is
// also true (git refuses it, and a class is never lower than the real effect, RV-040).
func abbrev(a string, longs ...string) bool {
	if !strings.HasPrefix(a, "--") || a == "--" {
		return false
	}
	name, _, _ := strings.Cut(a, "=")
	if len(name) < 3 {
		return false
	}
	for _, l := range longs {
		if strings.HasPrefix(l, name) {
			return true
		}
	}
	return false
}

func namesProgram(rest []string) bool {
	for _, a := range rest {
		if a == "--" {
			break
		}
		if abbrev(a, programOptions...) {
			return true
		}
	}
	return false
}

func anyBundle(rest []string, letter byte) bool {
	for _, a := range rest {
		if bundle(a, letter) {
			return true
		}
	}
	return false
}

func has(rest []string, v string) bool {
	for _, a := range rest {
		if a == v {
			return true
		}
	}
	return false
}

func dashed(s string) string { return strings.ReplaceAll(s, "-", "_") }

// shortLetters are the letters of a bundle of short options (-uon is "uon"), or "" where a is not a bundle.
func shortLetters(a string) string {
	if strings.HasPrefix(a, "-") && !strings.HasPrefix(a, "--") && len(a) > 1 {
		return a[1:]
	}
	return ""
}

// pushScan reads the arguments of git push or send-pack: the last dry-run flag wins, an option value is never read as a flag (the
// value of -o is the rest of its bundle or the next argument; an abbreviation of a value option skips the next argument, which
// can only make the class higher), and a program is named by any abbreviation of --receive-pack or --exec.
func pushScan(rest []string) (dry, program bool) {
	for k := 0; k < len(rest); k++ {
		a := rest[k]
		if a == "--" {
			break
		}
		if strings.HasPrefix(a, "--") {
			name, _, eq := strings.Cut(a, "=")
			if abbrev(name, gitPushProgramLongs...) {
				program = true
			}
			if abbrev(name, gitPushValueLongs...) && !eq {
				k++
			}
			if name == "--dry-run" {
				dry = true
			} else if abbrev(name, "--no-dry-run") {
				dry = false // --no-dry-run and every abbreviation of it; an abbreviation of --dry-run alone sets no dry run
			}
			continue
		}
		letters := shortLetters(a)
		for pos := 0; pos < len(letters); pos++ {
			if letters[pos] == 'o' { // -o takes the rest of the bundle, or the next argument
				if pos == len(letters)-1 {
					k++
				}
				break
			}
			if letters[pos] == 'n' {
				dry = true
			}
		}
	}
	return dry, program
}

// remoteFetchFlag: remote add -f, --fetch (or an abbreviation) before --; a bundle is read up to -t or -m, which take the rest as their value.
func remoteFetchFlag(args []string) bool {
	for _, a := range beforeDD(args) {
		if strings.HasPrefix(a, "--") {
			if abbrev(a, "--fetch") {
				return true
			}
			continue
		}
		for _, ch := range shortLetters(a) {
			if ch == 't' || ch == 'm' {
				break
			}
			if ch == 'f' {
				return true
			}
		}
	}
	return false
}

func beforeDD(args []string) []string {
	for i, a := range args {
		if a == "--" {
			return args[:i]
		}
	}
	return args
}

func classifyGit(argv []string) Verdict {
	i := 0
	var config []string
	for i < len(argv) && strings.HasPrefix(argv[i], "-") {
		a := argv[i]
		name, _, eq := strings.Cut(a, "=")
		switch {
		case a == "-c" || a == "-C":
			if a == "-c" && i+1 < len(argv) {
				config = append(config, argv[i+1])
			}
			i += 2
		case gitGlobalLongValue[name]:
			if name == "--config-env" {
				if eq {
					config = append(config, "config-env="+a)
				} else if i+1 < len(argv) {
					config = append(config, "config-env="+argv[i+1])
				} else {
					config = append(config, "config-env=")
				}
			}
			if eq {
				i++
			} else {
				i += 2
			}
		case name == "--exec-path":
			config = append(config, "exec-path")
			i++
		case gitGlobalFlags[a] || name == "--list-cmds":
			i++
		default:
			return verdict("unclassified", "unknown_global_option")
		}
	}
	for _, c := range config {
		if !harmlessConfig.MatchString(c) {
			return verdict("unclassified", "config_override")
		}
	}
	if i >= len(argv) {
		return verdict("local", "no_subcommand")
	}
	sub, rest := argv[i], argv[i+1:]
	if sub == "push" || sub == "send-pack" || sub == "http-push" {
		dry, program := pushScan(rest)
		switch {
		case program:
			return verdict("unclassified", "names_a_program")
		case sub == "push" && dry:
			return verdict("network_read", "push_dry_run")
		}
		return verdict("network_write", "git_"+dashed(sub))
	}
	if sub == "submodule" {
		var positional []string
		for _, a := range rest {
			if !strings.HasPrefix(a, "-") {
				positional = append(positional, a)
			}
		}
		if len(positional) > 0 && positional[0] == "foreach" {
			return verdict("unclassified", "runs_arbitrary_command")
		}
		if len(positional) > 0 && positional[0] == "add" {
			return verdict("network_read", "submodule_add")
		}
		if len(positional) > 0 && positional[0] == "update" {
			return verdict("network_read", "submodule_update")
		}
		return verdict("local", "submodule_local")
	}
	if sub == "rebase" && (anyBundle(rest, 'x') || namesProgram(rest)) {
		return verdict("unclassified", "runs_arbitrary_command")
	}
	if sub == "bisect" && len(rest) > 0 && rest[0] == "run" {
		return verdict("unclassified", "runs_arbitrary_command")
	}
	if (sub == "difftool" || sub == "mergetool") && (anyBundle(rest, 'x') || namesProgram(rest)) {
		return verdict("unclassified", "runs_arbitrary_command")
	}
	if sub == "grep" && (anyBundle(rest, 'O') || namesProgram(rest)) {
		return verdict("unclassified", "runs_arbitrary_command")
	}
	if gitRead[sub] && (namesProgram(rest) || anyBundle(rest, 'u')) {
		return verdict("unclassified", "names_a_program")
	}
	if sub == "clone" {
		for _, a := range rest {
			if a != "--" && (bundle(a, 'c') || abbrev(a, cloneProgramOptions...)) {
				return verdict("unclassified", "names_a_program")
			}
		}
	}
	if sub == "archive" {
		if namesProgram(rest) {
			return verdict("unclassified", "names_a_program")
		}
		for _, a := range beforeDD(rest) {
			if abbrev(a, "--remote") {
				return verdict("network_read", "archive_remote")
			}
		}
	}
	if sub == "remote" {
		j := 0
		for j < len(rest) && strings.HasPrefix(rest[j], "-") && rest[j] != "--" { // options before the verb: -v, --verbose
			letters := shortLetters(rest[j])
			if abbrev(rest[j], "--verbose") || (letters != "" && strings.Trim(letters, "v") == "") {
				j++
			} else {
				return verdict("unclassified", "unknown_remote_option")
			}
		}
		if j >= len(rest) {
			return verdict("local", "remote_config")
		}
		verb, args := rest[j], rest[j+1:]
		if !gitRemoteVerbs[verb] {
			return verdict("unclassified", "unknown_remote_verb")
		}
		switch {
		case verb == "add" && remoteFetchFlag(args):
			return verdict("network_read", "remote_add_fetch")
		case verb == "update" || (verb == "show" && !has(beforeDD(args), "-n")):
			return verdict("network_read", "remote_"+verb)
		case verb == "prune":
			return verdict("network_read", "remote_prune") // also with -n: git still contacts the remote
		case verb == "set-head":
			for _, a := range beforeDD(args) {
				if bundle(a, 'a') || abbrev(a, "--auto") {
					return verdict("network_read", "remote_set_head_auto")
				}
			}
		}
		return verdict("local", "remote_config")
	}
	if gitRead[sub] {
		return verdict("network_read", "git_"+dashed(sub))
	}
	if gitLocal[sub] {
		return verdict("local", "git_local")
	}
	return verdict("unclassified", "unknown_git_subcommand_or_alias")
}

func classifyGh(argv []string) Verdict {
	var args []string
	for _, a := range argv {
		if strings.HasPrefix(a, "--repo=") || strings.HasPrefix(a, "-R=") {
			continue
		}
		args = append(args, a)
	}
	var out []string
	skip := false
	for _, a := range args {
		if skip {
			skip = false
			continue
		}
		if a == "-R" || a == "--repo" || a == "--hostname" {
			skip = true
			continue
		}
		out = append(out, a)
	}
	args = out
	var pos []string
	for _, a := range args {
		if !strings.HasPrefix(a, "-") {
			pos = append(pos, a)
		}
	}
	if len(pos) == 0 {
		if len(args) == 0 || args[0] == "--help" || args[0] == "-h" || args[0] == "--version" {
			return verdict("local", "no_command")
		}
		return verdict("unclassified", "unknown_gh_form")
	}
	group := pos[0]
	verb := ""
	if len(pos) > 1 {
		verb = pos[1]
	}
	if ghLocalGroups[group] {
		return verdict("local", "gh_local_group")
	}
	if group == "search" || group == "status" {
		return verdict("network_read", "gh_"+group)
	}
	if group == "browse" {
		return verdict("local", "gh_browse_opens_browser")
	}
	if group == "auth" {
		switch {
		case ghAuthWrite[verb]:
			return verdict("network_write", "gh_auth_token_change")
		case ghAuthLocal[verb]:
			return verdict("local", "gh_auth_token_management")
		case verb == "status":
			return verdict("network_read", "gh_auth_status")
		}
		return verdict("unclassified", "unknown_gh_auth_verb")
	}
	if group == "api" {
		return classifyGhAPI(args)
	}
	if group == "extension" {
		if verb == "exec" {
			return verdict("unclassified", "runs_extension")
		}
		switch verb {
		case "install", "upgrade", "browse", "search":
			return verdict("network_read", "gh_extension")
		}
		return verdict("local", "gh_extension_local")
	}
	if !ghCoreGroups[group] {
		return verdict("unclassified", "unknown_gh_group_or_extension")
	}
	if group == "pr" && verb == "checkout" {
		return verdict("network_read", "gh_pr_checkout")
	}
	if ghWriteVerbs[verb] {
		return verdict("network_write", "gh_"+group+"_"+verb)
	}
	if ghReadVerbs[verb] {
		return verdict("network_read", "gh_"+group+"_"+verb)
	}
	return verdict("unclassified", "unknown_gh_verb")
}

func classifyGhAPI(args []string) Verdict {
	method, hasField, explicit, fromFile := "GET", false, false, false
	graphql := false
	for _, a := range args {
		if a == "graphql" {
			graphql = true
		}
	}
	query := ""
	field := func(val string) {
		hasField = true
		query += " " + val
		if queryFileRe.MatchString(val) {
			fromFile = true
		}
	}
	for i := 0; i < len(args); i++ {
		a := args[i]
		switch {
		case a == "--":
			i = len(args)
		case a == "--method" && i+1 < len(args):
			method, explicit = strings.ToUpper(args[i+1]), true
			i++
		case strings.HasPrefix(a, "--method="):
			method, explicit = strings.ToUpper(strings.SplitN(a, "=", 2)[1]), true
		case a == "--input" || strings.HasPrefix(a, "--input="):
			hasField, fromFile = true, true
		case (a == "--field" || a == "--raw-field") && i+1 < len(args):
			field(args[i+1])
			i++
		case strings.HasPrefix(a, "--field=") || strings.HasPrefix(a, "--raw-field="):
			field(strings.SplitN(a, "=", 2)[1])
		case strings.HasPrefix(a, "-") && !strings.HasPrefix(a, "--") && len(a) > 1:
			// a bundle of short options: -iXPOST, -if a=b, -XPOST, -fname=value; the first value-taking letter takes the rest of
			// the token, or the next argument
			for pos := 1; pos < len(a); pos++ {
				if strings.IndexByte(ghAPIValueShort, a[pos]) < 0 {
					continue
				}
				val := a[pos+1:]
				if strings.HasPrefix(val, "=") {
					val = val[1:] // -F=query=@FILE: the flag library of gh takes the text after the = as the value
				} else if val == "" && i+1 < len(args) {
					val = args[i+1]
					i++
				}
				switch a[pos] {
				case 'X':
					method, explicit = strings.ToUpper(val), true
				case 'f', 'F':
					field(val)
				}
				break
			}
		}
	}
	if graphql {
		if fromFile {
			return verdict("network_write", "gh_api_graphql_from_file")
		}
		if mutationRe.MatchString(query) {
			return verdict("network_write", "gh_api_graphql_mutation")
		}
		return verdict("network_read", "gh_api_graphql_query")
	}
	if method != "GET" && method != "HEAD" {
		return verdict("network_write", "gh_api_method_"+strings.ToLower(method))
	}
	if hasField && !explicit {
		return verdict("network_write", "gh_api_implicit_post")
	}
	return verdict("network_read", "gh_api_get")
}

// Classify is classification.rules: the class of one invocation of a tool, by its arguments (RV-040).
func Classify(tool string, argv []string) Verdict {
	switch tool {
	case "git":
		return classifyGit(argv)
	case "gh":
		return classifyGh(argv)
	case "gh-dash":
		if len(argv) > 0 && allIn(argv, "--help", "-h", "--version", "-v") {
			return verdict("local", "gh_dash_info")
		}
		return verdict("mixed", "gh_dash_can_write")
	case "lazygit":
		if len(argv) > 0 && allIn(argv, "--help", "-h", "--version", "-v", "--config", "-c", "--print-config-dir") {
			return verdict("local", "lazygit_info")
		}
		return verdict("mixed", "lazygit_can_push")
	case "delta":
		return verdict("local", "delta_pager")
	}
	return verdict("unclassified", "unknown_tool")
}

func allIn(argv []string, allowed ...string) bool {
	set := setOf(allowed...)
	for _, a := range argv {
		if !set[a] {
			return false
		}
	}
	return true
}

// MaybeWrite reports whether a report must treat the class as a possible network write (mixed and unclassified).
func MaybeWrite(class string) bool {
	return class == "network_write" || class == "mixed" || class == "unclassified"
}
