"""Reference model of workspace-review@v1 and @v2 (V1-18); `render(inp, version)` is the only version-dependent function.

Pure functions that compute every golden of docs/specs/workspace-review/v1/fixtures:
the classification of tool invocations (RV-040), the parsing of remote URLs and
the web fallback URLs (RV-060 to RV-065), the credential categories (RV-045),
the rendering of the three generated configuration files from a theme input
(RV-070 to RV-078), the generation identifier (RV-080) and the summary of a
local diff (RV-017).  It uses no network and no third-party module.  An
implementation is compared with the goldens, not with this file; this file only
proves that the goldens are computable from the text of the specification.
"""
import hashlib
import json
import re
import subprocess
from urllib.parse import quote

# --------------------------------------------------------------------------
# Classification (RV-040)
# --------------------------------------------------------------------------

# git.c handle_options: these options take a value, the next argument or after `=` (`-C` and `-c` the next argument only)
GIT_GLOBAL_LONG_WITH_VALUE = {"--git-dir", "--work-tree", "--namespace", "--super-prefix", "--config-env", "--shallow-file", "--attr-source"}
GIT_GLOBAL_FLAGS = {"-v", "-h", "--version", "--help", "-p", "--paginate", "-P", "--no-pager", "--no-replace-objects", "--no-lazy-fetch", "--no-optional-locks",
                    "--no-advice", "--bare", "--literal-pathspecs", "--glob-pathspecs", "--noglob-pathspecs", "--icase-pathspecs", "--html-path", "--man-path", "--info-path"}
GIT_LOCAL = {"status", "diff", "log", "show", "add", "commit", "restore", "reset", "checkout", "switch", "branch", "merge", "rebase",
             "stash", "tag", "cherry-pick", "revert", "blame", "config", "rev-parse", "rev-list", "ls-files", "ls-tree", "cat-file",
             "describe", "shortlog", "grep", "mv", "rm", "clean", "apply", "am", "format-patch", "bisect", "worktree", "notes",
             "reflog", "gc", "fsck", "diff-tree", "diff-index", "for-each-ref", "merge-base", "name-rev", "range-diff", "show-ref",
             "symbolic-ref", "update-ref", "init", "remote", "submodule", "bundle", "archive", "difftool", "mergetool", "var",
             "version", "help", "credential"}
GIT_READ = {"fetch", "pull", "clone", "ls-remote"}
GIT_WRITE = {"push", "send-pack", "http-push"}
GH_READ_VERBS = {"list", "view", "status", "diff", "checks", "watch", "download", "search", "get", "ls"}
GH_WRITE_VERBS = {"create", "comment", "review", "merge", "close", "edit", "ready", "reopen", "update-branch", "lock", "unlock",
                  "delete", "rename", "archive", "unarchive", "fork", "sync", "set", "upload", "run", "rerun", "cancel", "enable",
                  "disable", "add", "transfer", "pin", "unpin", "develop", "revert", "clone-label", "import", "deploy"}
GH_LOCAL_GROUPS = {"config", "completion", "alias", "version", "help"}
GH_AUTH_LOCAL = {"login", "logout", "refresh", "setup-git", "switch", "token"}
GH_METHOD_FLAGS = {"-X", "--method"}
GH_FIELD_FLAGS = {"-f", "-F", "--field", "--raw-field", "--input"}


def _verdict(cls, reason):
    return {"class": cls, "reason": reason}


GIT_PUSH_VALUE_LONGS = ("--repo", "--receive-pack", "--exec", "--push-option")  # a value follows, in the next argument unless after `=`
GIT_PUSH_PROGRAM_LONGS = ("--receive-pack", "--exec")
GIT_REMOTE_VERBS = {"add", "rename", "remove", "rm", "set-head", "set-branches", "get-url", "set-url", "show", "prune", "update"}
GH_CORE_GROUPS = {"pr", "issue", "repo", "release", "gist", "run", "workflow", "label", "secret", "variable", "cache", "ruleset", "project",
                  "codespace", "org", "ssh-key", "gpg-key", "attestation"}
GH_AUTH_WRITE = {"login", "refresh"}


HARMLESS_CONFIG = re.compile(r"^(color\.[a-z.]+|core\.quotepath)=", re.I)
PROGRAM_OPTIONS = ("--upload-pack", "--receive-pack", "--exec", "--extcmd", "--open-files-in-pager", "--exec-path")
CLONE_PROGRAM_OPTIONS = ("--config", "--template")
GH_API_VALUE_SHORT = "XfFHqtp"  # the short options of gh api that take a value; a bundle ends at the first of them


def _bundle(a, letter):
    """True where the short-option bundle `a` (for example -ix or -xCMD) contains `letter`."""
    return a.startswith("-") and not a.startswith("--") and letter in a[1:]


def _abbrev(a, longs):
    """True where the long option `a` (with or without =VALUE) is an exact name or a unique-prefix abbreviation that git's option parser accepts
    for one of `longs`.  An ambiguous abbreviation is also true: git refuses it, and a class is never lower than the real effect (RV-040)."""
    if not a.startswith("--") or a == "--":
        return False
    name = a.split("=", 1)[0]
    return len(name) >= 3 and any(l.startswith(name) for l in longs)


def _names_program(rest):
    for a in rest:
        if a == "--":
            break
        if _abbrev(a, PROGRAM_OPTIONS):
            return True
    return False


def _short_letters(a):
    """The letters of a bundle of short options, `-uon` -> 'uon', or '' where `a` is not a bundle."""
    return a[1:] if a.startswith("-") and not a.startswith("--") and len(a) > 1 else ""


def _push_scan(rest):
    """(dry, program) of the arguments of git push or send-pack: the last dry-run flag wins, an option value is never read as a flag
    (the value of -o is the rest of its bundle or the next argument; an abbreviation of a value option skips the next argument, which
    can only make the class higher), and a program is named by any abbreviation of --receive-pack or --exec."""
    dry, program, k = False, False, 0
    while k < len(rest):
        a = rest[k]
        if a == "--":
            break
        if a.startswith("--"):
            name, eq, _ = a.partition("=")
            if _abbrev(name, GIT_PUSH_PROGRAM_LONGS):
                program = True
            if _abbrev(name, GIT_PUSH_VALUE_LONGS) and not eq:
                k += 1
            if name == "--dry-run":
                dry = True
            elif _abbrev(name, ("--no-dry-run",)):
                dry = False  # --no-dry-run and every abbreviation of it; an abbreviation of --dry-run alone sets no dry run
        else:
            letters = _short_letters(a)
            for pos, ch in enumerate(letters):
                if ch == "o":  # -o takes the rest of the bundle, or the next argument
                    if pos == len(letters) - 1:
                        k += 1
                    break
                if ch == "n":
                    dry = True
        k += 1
    return dry, program


def _remote_fetch_flag(args):
    """remote add: -f, --fetch (or an abbreviation) before `--`; a bundle is read up to -t or -m, which take the rest as their value."""
    for a in args:
        if a == "--":
            break
        if a.startswith("--"):
            if _abbrev(a, ("--fetch",)):
                return True
            continue
        for ch in _short_letters(a):
            if ch in "tm":
                break
            if ch == "f":
                return True
    return False


def _before_dd(args):
    return args[: args.index("--")] if "--" in args else args


def classify_git(argv):
    i, config = 0, []
    while i < len(argv) and argv[i].startswith("-"):
        a = argv[i]
        name, eq, _ = a.partition("=")
        if a in ("-c", "-C"):
            if a == "-c" and i + 1 < len(argv):
                config.append(argv[i + 1])
            i += 2
        elif name in GIT_GLOBAL_LONG_WITH_VALUE:
            if name == "--config-env":
                config.append("config-env=" + (a if eq else (argv[i + 1] if i + 1 < len(argv) else "")))
            i += 1 if eq else 2
        elif name == "--exec-path":
            config.append("exec-path")
            i += 1
        elif a in GIT_GLOBAL_FLAGS or name == "--list-cmds":
            i += 1
        else:
            return _verdict("unclassified", "unknown_global_option")
    if any(not HARMLESS_CONFIG.match(c) for c in config):
        return _verdict("unclassified", "config_override")
    if i >= len(argv):
        return _verdict("local", "no_subcommand")
    sub, rest = argv[i], argv[i + 1:]
    if sub in ("push", "send-pack", "http-push"):
        dry, program = _push_scan(rest)
        if program:
            return _verdict("unclassified", "names_a_program")
        if sub == "push" and dry:
            return _verdict("network_read", "push_dry_run")
        return _verdict("network_write", "git_" + sub.replace("-", "_"))
    if sub == "submodule":
        positional = [a for a in rest if not a.startswith("-")]
        if positional[:1] == ["foreach"]:
            return _verdict("unclassified", "runs_arbitrary_command")
        if positional[:1] == ["add"]:
            return _verdict("network_read", "submodule_add")
        return _verdict("network_read", "submodule_update") if positional[:1] == ["update"] else _verdict("local", "submodule_local")
    if sub == "rebase" and (any(_bundle(a, "x") for a in rest) or _names_program(rest)):
        return _verdict("unclassified", "runs_arbitrary_command")
    if sub == "bisect" and rest[:1] == ["run"]:
        return _verdict("unclassified", "runs_arbitrary_command")
    if sub in ("difftool", "mergetool") and (any(_bundle(a, "x") for a in rest) or _names_program(rest)):
        return _verdict("unclassified", "runs_arbitrary_command")
    if sub == "grep" and (any(_bundle(a, "O") for a in rest) or _names_program(rest)):
        return _verdict("unclassified", "runs_arbitrary_command")
    if sub in ("fetch", "pull", "clone", "ls-remote") and (_names_program(rest) or any(_bundle(a, "u") for a in rest)):
        return _verdict("unclassified", "names_a_program")
    if sub == "clone" and any(_bundle(a, "c") or _abbrev(a, CLONE_PROGRAM_OPTIONS) for a in rest if a != "--"):
        return _verdict("unclassified", "names_a_program")  # -c/--config writes configuration (a program key) into the new repository; --template copies hooks
    if sub == "archive":
        if _names_program(rest):
            return _verdict("unclassified", "names_a_program")
        if any(_abbrev(a, ("--remote",)) for a in _before_dd(rest)):
            return _verdict("network_read", "archive_remote")
    if sub == "remote":
        j = 0
        while j < len(rest) and rest[j].startswith("-") and rest[j] != "--":  # options before the verb: -v, --verbose
            letters = _short_letters(rest[j])
            if _abbrev(rest[j], ("--verbose",)) or (letters and set(letters) == {"v"}):
                j += 1
            else:
                return _verdict("unclassified", "unknown_remote_option")
        verb, args = (rest[j] if j < len(rest) else None), rest[j + 1:]
        if verb is None:
            return _verdict("local", "remote_config")
        if verb not in GIT_REMOTE_VERBS:
            return _verdict("unclassified", "unknown_remote_verb")
        if verb == "add" and _remote_fetch_flag(args):
            return _verdict("network_read", "remote_add_fetch")
        if verb == "update" or (verb == "show" and "-n" not in _before_dd(args)):
            return _verdict("network_read", "remote_" + verb)
        if verb == "prune":
            return _verdict("network_read", "remote_prune")  # also with -n/--dry-run: git still contacts the remote
        if verb == "set-head" and any(_bundle(a, "a") or _abbrev(a, ("--auto",)) for a in _before_dd(args)):
            return _verdict("network_read", "remote_set_head_auto")
        return _verdict("local", "remote_config")
    if sub in GIT_READ:
        return _verdict("network_read", "git_" + sub.replace("-", "_"))
    if sub in GIT_LOCAL:
        return _verdict("local", "git_local")
    return _verdict("unclassified", "unknown_git_subcommand_or_alias")


def classify_gh(argv):
    args = [a for a in argv if not (a.startswith("--repo=") or a.startswith("-R="))]
    out, skip = [], False
    for a in args:
        if skip:
            skip = False
            continue
        if a in ("-R", "--repo", "--hostname"):
            skip = True
            continue
        out.append(a)
    args = out
    pos = [a for a in args if not a.startswith("-")]
    if not pos:
        return _verdict("local", "no_command") if not args or args[0] in ("--help", "-h", "--version") else _verdict("unclassified", "unknown_gh_form")
    group = pos[0]
    verb = pos[1] if len(pos) > 1 else ""
    if group in GH_LOCAL_GROUPS:
        return _verdict("local", "gh_local_group")
    if group in ("search", "status"):
        return _verdict("network_read", "gh_" + group)
    if group == "browse":
        return _verdict("local", "gh_browse_opens_browser")
    if group == "auth":
        if verb in GH_AUTH_WRITE:
            return _verdict("network_write", "gh_auth_token_change")
        if verb in GH_AUTH_LOCAL:
            return _verdict("local", "gh_auth_token_management")
        if verb == "status":
            return _verdict("network_read", "gh_auth_status")
        return _verdict("unclassified", "unknown_gh_auth_verb")
    if group == "api":
        return classify_gh_api(args)
    if group == "extension":
        if verb == "exec":
            return _verdict("unclassified", "runs_extension")
        return _verdict("network_read", "gh_extension") if verb in ("install", "upgrade", "browse", "search") else _verdict("local", "gh_extension_local")
    if group not in GH_CORE_GROUPS:
        return _verdict("unclassified", "unknown_gh_group_or_extension")
    if group == "pr" and verb == "checkout":
        return _verdict("network_read", "gh_pr_checkout")
    if verb in GH_WRITE_VERBS:
        return _verdict("network_write", f"gh_{group}_{verb}")
    if verb in GH_READ_VERBS:
        return _verdict("network_read", f"gh_{group}_{verb}")
    return _verdict("unclassified", "unknown_gh_verb")


def classify_gh_api(args):
    method, has_field, explicit_method = "GET", False, False
    graphql = any(a == "graphql" for a in args)
    query, from_file, i = "", False, 0

    def field(val):
        nonlocal has_field, query, from_file
        has_field = True
        query += " " + val
        if re.match(r"^query=@", val):
            from_file = True

    while i < len(args):
        a = args[i]
        if a == "--":
            break
        if a == "--method" and i + 1 < len(args):
            method, explicit_method, i = args[i + 1].upper(), True, i + 1
        elif a.startswith("--method="):
            method, explicit_method = a.split("=", 1)[1].upper(), True
        elif a == "--input" or a.startswith("--input="):
            has_field, from_file = True, True
        elif a in ("--field", "--raw-field") and i + 1 < len(args):
            field(args[i + 1])
            i += 1
        elif a.startswith(("--field=", "--raw-field=")):
            field(a.split("=", 1)[1])
        elif a.startswith("-") and not a.startswith("--") and len(a) > 1:
            # a bundle of short options: -iXPOST, -if a=b, -XPOST, -fname=value; the first value-taking letter takes the rest of the token, or the next argument
            for pos, ch in enumerate(a[1:], 1):
                if ch in GH_API_VALUE_SHORT:
                    val = a[pos + 1:]
                    if val.startswith("="):
                        val = val[1:]  # -F=query=@FILE: pflag takes the text after the = as the value
                    elif val == "" and i + 1 < len(args):
                        val, i = args[i + 1], i + 1
                    if ch == "X":
                        method, explicit_method = val.upper(), True
                    elif ch in "fF":
                        field(val)
                    break
        i += 1
    if graphql:
        if from_file:
            return _verdict("network_write", "gh_api_graphql_from_file")
        if re.search(r"\bmutation\b", query):
            return _verdict("network_write", "gh_api_graphql_mutation")
        return _verdict("network_read", "gh_api_graphql_query")
    if method not in ("GET", "HEAD"):
        return _verdict("network_write", "gh_api_method_" + method.lower())
    if has_field and not explicit_method:
        return _verdict("network_write", "gh_api_implicit_post")
    return _verdict("network_read", "gh_api_get")


def classify(tool, argv):
    if tool == "git":
        return classify_git(argv)
    if tool == "gh":
        return classify_gh(argv)
    if tool == "gh-dash":
        if argv and all(a in ("--help", "-h", "--version", "-v") for a in argv):
            return _verdict("local", "gh_dash_info")
        return _verdict("mixed", "gh_dash_can_write")
    if tool == "lazygit":
        if argv and all(a in ("--help", "-h", "--version", "-v", "--config", "-c", "--print-config-dir") for a in argv):
            return _verdict("local", "lazygit_info")
        return _verdict("mixed", "lazygit_can_push")
    if tool == "delta":
        return _verdict("local", "delta_pager")
    return _verdict("unclassified", "unknown_tool")


# --------------------------------------------------------------------------
# Remote URLs and the web fallback (RV-060 to RV-065)
# --------------------------------------------------------------------------

SEG = re.compile(r"^[A-Za-z0-9_.-]{1,100}$")
HOST = re.compile(r"^[a-z0-9]([a-z0-9.-]{0,251}[a-z0-9])?$")
TOKEN_PREFIX = re.compile(r"^(ghp_|gho_|ghs_|ghu_|ghr_|github_pat_)")


def userinfo_is_credential(userinfo, scheme="https"):
    """RV-065: any userinfo of an http or https URL is a credential (a token, a canary or a password can take any form); in an ssh or git URL
    only a password (a colon) or a token prefix is, so that the user name `git@` is not."""
    if scheme.lower() in ("http", "https"):
        return userinfo != ""
    return ":" in userinfo or bool(TOKEN_PREFIX.match(userinfo))


def parse_remote(url, hosts, aliases):
    """Return ({host, owner, repo, userinfoCredential}, None) or (None, error)."""
    ui = False
    m = re.match(r"^(https?|ssh|git)://(?:([^/@]*)@)?([^/:@]+)(?::\d+)?/(.+)$", url, re.I)
    if m:
        scheme, userinfo, host, path = m.groups()
        if userinfo is not None:
            ui = userinfo_is_credential(userinfo, scheme)
    else:
        m = re.match(r"^(?:([A-Za-z0-9._-]+)@)?([A-Za-z0-9.-]+):(?!//)(.+)$", url)
        if not m or url.startswith("/") or url.startswith("."):
            return None, "unsupported_remote"
        _, host, path = m.groups()
    host = host.lower()
    host = aliases.get(host, host)
    if host not in hosts:
        return None, "unsupported_host"
    path = path.rstrip("/")
    if path.endswith(".git"):
        path = path[:-4]
    parts = path.split("/")
    if len(parts) != 2 or not all(SEG.match(p) and p not in (".", "..") for p in parts):
        return None, "unsupported_remote"
    return {"host": host, "owner": parts[0], "repo": parts[1], "userinfoCredential": ui}, None


def valid_ref(ref):
    """RV-062: the subset of git check-ref-format that a URL segment may carry."""
    if not ref or ref.startswith("-") or ref.startswith("/") or ref.endswith("/") or ref.endswith(".") or ref.endswith(".lock"):
        return False
    if ".." in ref or "@{" in ref or "//" in ref or ref == "@":
        return False
    return not re.search(r"[\x00-\x20\x7f~^:?*\[\\]", ref)


def _ref(ref):
    if not valid_ref(ref):
        raise ValueError("invalid_input")
    return "/".join(quote(p, safe="") for p in ref.split("/"))


def web_url(remote, kind, **kw):
    base = f"https://{remote['host']}/{remote['owner']}/{remote['repo']}"
    if kind == "repo":
        return base
    if kind == "branch":
        return f"{base}/tree/{_ref(kw['branch'])}"
    if kind == "pr":
        n = kw["number"]
        if not (isinstance(n, int) and not isinstance(n, bool) and 1 <= n <= 999999999):
            raise ValueError("invalid_input")
        return f"{base}/pull/{n}"
    if kind == "compare":
        return f"{base}/compare/{_ref(kw['base'])}...{_ref(kw['head'])}"
    if kind == "commit":
        if not re.match(r"^[0-9a-f]{7,40}$", kw["sha"]):
            raise ValueError("invalid_input")
        return f"{base}/commit/{kw['sha']}"
    raise ValueError(kind)


def redact_urls(text):
    """RV-053: userinfo, query and fragment of every URL in a message are replaced."""
    text = re.sub(r"(://)[^/@\s]+@", r"\1<redacted>@", text)
    return re.sub(r"(://[^\s?#]+)[?#]\S*", r"\1?<redacted>", text)


# --------------------------------------------------------------------------
# Credential categories (RV-045)
# --------------------------------------------------------------------------

TOKEN_VARIABLES = ["GH_TOKEN", "GITHUB_TOKEN", "GH_ENTERPRISE_TOKEN", "GITHUB_ENTERPRISE_TOKEN"]
ASKPASS_NAMES = ["GIT_ASKPASS", "SSH_ASKPASS", "core.askPass"]
CATEGORY_ORDER = ["env_token_variable", "gh_hosts_file", "ssh_agent_socket", "ssh_key_file", "git_credential_helper", "askpass", "netrc_file",
                  "git_credentials_file", "remote_url_userinfo"]


def helper_name(value):
    first = re.split(r"\s+", value.strip(), maxsplit=1)[0] if value.strip() else ""
    if first.startswith("!"):
        return "gh" if re.match(r"^!\s*gh\s+auth\s+git-credential", value.strip()) else "other"
    return first if first in ("store", "cache", "osxkeychain", "manager", "libsecret") else "other"


def credential_report(state):
    """state: env (names set), files (set of fixed names that exist), socket (bool), helpers (list of config values), askpassConfig (bool),
    remotes (list of URLs).  A report without a category means that no known category was found; it never means that no write is possible (RV-045)."""
    cats = []
    names = [n for n in TOKEN_VARIABLES if n in state.get("env", [])]
    if names:
        cats.append({"category": "env_token_variable", "names": names})
    if "gh_hosts_file" in state.get("files", []):
        cats.append({"category": "gh_hosts_file"})
    if state.get("socket"):
        cats.append({"category": "ssh_agent_socket"})
    if "ssh_key_file" in state.get("files", []):
        cats.append({"category": "ssh_key_file"})
    hs = sorted({helper_name(h) for h in state.get("helpers", [])})
    if hs:
        cats.append({"category": "git_credential_helper", "helpers": hs})
    ap = [n for n in ASKPASS_NAMES if n in state.get("env", []) or (n == "core.askPass" and state.get("askpassConfig"))]
    if ap:
        cats.append({"category": "askpass", "names": ap})
    if "netrc_file" in state.get("files", []):
        cats.append({"category": "netrc_file"})
    if "git_credentials_file" in state.get("files", []):
        cats.append({"category": "git_credentials_file"})
    for r in state.get("remotes", []):
        m = re.match(r"^(https?|ssh|git)://([^/@]*)@", r, re.I)
        if m and userinfo_is_credential(m.group(2), m.group(1)):
            cats.append({"category": "remote_url_userinfo"})
            break
    cats.sort(key=lambda c: CATEGORY_ORDER.index(c["category"]))
    return {"networkWritePossible": "yes" if cats else "unknown", "scopeVerified": False, "credentials": cats}


# --------------------------------------------------------------------------
# Rendering (RV-070 to RV-078)
# --------------------------------------------------------------------------

COLOR = re.compile(r"^#[0-9A-F]{6}$")
SYNTAX_FAMILY = {  # RV-076: built-in syntax themes of delta, by family and effective mode
    ("gruvbox", "dark"): "gruvbox-dark", ("gruvbox", "light"): "gruvbox-light",
    ("dracula", "dark"): "Dracula", ("nord", "dark"): "Nord",
    ("solarized", "dark"): "Solarized (dark)", ("solarized", "light"): "Solarized (light)",
    ("github", "light"): "GitHub",
}
SYNTAX_MODE = {"dark": "base16", "light": "base16"}
ALLOWED_KEYS = {
    "gitconfig": {"core.pager", "core.whitespace", "interactive.diffFilter", "diff.algorithm", "diff.colorMoved", "diff.tool", "merge.tool",
                  "merge.conflictstyle", "alias.st", "alias.br", "alias.lg", "alias.lp", "alias.d", "alias.ds", "alias.last", "alias.aliases",
                  "delta.navigate", "delta.line-numbers", "delta.side-by-side", "delta.dark", "delta.light", "delta.syntax-theme",
                  "delta.hunk-header-decoration-style", "delta.file-decoration-style", "delta.minus-style", "delta.minus-emph-style",
                  "delta.plus-style", "delta.plus-emph-style", "delta.zero-style", "delta.hunk-header-style", "delta.file-style",
                  "delta.sbs.side-by-side", "delta.keep-plus-minus-markers"},
}


def _check_closed(inp):
    t = inp.get("theme")
    if t is None:
        return
    for slot in ("accent_text", "muted", "selection_bg", "cyan", "red", "green", "yellow", "fg", "diff_add_bg", "diff_del_bg", "diff_change_bg", "border_active", "border_inactive"):
        v = t["colors"][slot]
        if not COLOR.match(v):
            raise ValueError("invalid_input:" + slot)
    if t["effectiveMode"] not in ("dark", "light"):
        raise ValueError("invalid_input:effectiveMode")
    for a in t["bold"].values():
        if not isinstance(a, bool):
            raise ValueError("invalid_input:bold")
    if not re.match(r"^[a-z0-9-]{1,40}$", t["id"]) or not re.match(r"^[a-z0-9-]{1,40}$", t["family"]):
        raise ValueError("invalid_input:id")


def render(inp, version=2):
    """inp: {delta: bool, theme: null | {...}, noColor: bool, nativeGhDash: bool}. Returns {name: text}."""
    _check_closed(inp)
    t = inp.get("theme")
    no_color = bool(inp.get("noColor"))
    colored = t is not None and not no_color
    delta = inp["delta"]
    g = []
    g.append("[core]")
    g.append("\tpager = delta" if delta else "\tpager = less -FRX")
    g.append("\twhitespace = fix,-indent-with-non-tab,trailing-space,cr-at-eol")
    if delta:
        g += ["[interactive]", "\tdiffFilter = delta --color-only"]
    g += ["[diff]", "\talgorithm = histogram", "\tcolorMoved = default", "\ttool = vimdiff",
          "[merge]", "\ttool = vimdiff", "\tconflictstyle = zdiff3",
          "[alias]", "\tst = status -sb", "\tbr = branch -vv", "\tlg = log --oneline --graph --decorate --all",
          "\tlp = log --pretty=format:'%C(yellow)%h%Creset %ad | %s%d [%an]' --date=short",
          "\td = diff", "\tds = diff --staged", "\tlast = log -1 HEAD --stat", "\taliases = config --get-regexp alias"]
    if delta:
        g += ["[delta]", "\tnavigate = true", "\tline-numbers = true", "\tside-by-side = false"]
        if t is not None:
            c = t["colors"]
            hb = " bold" if t["bold"]["diff_header"] else ""
            eb = " bold" if t["bold"]["diff_emphasis"] else ""
            g.append("\t" + ("dark = true" if t["effectiveMode"] == "dark" else "light = true"))
            syn = SYNTAX_FAMILY.get((t["family"], t["effectiveMode"]), SYNTAX_MODE[t["effectiveMode"]])
            g.append(f"\tsyntax-theme = {syn if colored else 'none'}")
            if colored:
                g += [f'\thunk-header-decoration-style = "{c["muted"]}" box{hb}',
                      f'\tfile-decoration-style = "{c["accent_text"]}" ul{hb}',
                      f'\tminus-style = syntax "{c["diff_del_bg"]}"',
                      f'\tminus-emph-style = syntax "{c["diff_del_bg"]}"{eb}',
                      f'\tplus-style = syntax "{c["diff_add_bg"]}"',
                      f'\tplus-emph-style = syntax "{c["diff_add_bg"]}"{eb}',
                      f'\tzero-style = syntax "{c["diff_change_bg"]}"']
            else:
                g += [f"\thunk-header-decoration-style = box{hb}", f"\tfile-decoration-style = ul{hb}",
                      "\tkeep-plus-minus-markers = true", f"\tminus-emph-style =" + (eb or " normal"), f"\tplus-emph-style =" + (eb or " normal")]
        g += ['[delta "sbs"]', "\tside-by-side = true"]
    gitconfig = "\n".join(g) + "\n"

    pager = "delta --paging=never" if delta else ""
    l = ["# Generated by aibox (workspace-review). Do not edit; put changes in ~/.config/lazygit/config.yml.", "git:", "  autoFetch: false"]
    if delta:
        if version == 1:  # lazygit before 0.66: renamed by lazygit 0.66.2, which rewrites such a file at start (SD-12)
            l += ["  pagers:", f"    - pager: {pager}", "      colorArg: always"]
        else:
            l += ["  diffRenderers:", f"    - command: {pager}", "      colorArg: always"]
    l += ["update:", "  method: never"]
    if colored:
        c = t["colors"]
        ab = "\n      - bold" if t["bold"]["active_foreground"] else ""
        wb = "\n      - bold" if t["bold"]["status_warning"] else ""
        l += ["gui:", "  theme:",
              "    activeBorderColor:", f"      - '{c['accent_text']}'" + ab,
              "    inactiveBorderColor:", f"      - '{c['muted']}'",
              "    optionsTextColor:", f"      - '{c['cyan']}'",
              "    selectedLineBgColor:", f"      - '{c['selection_bg']}'",
              "    cherryPickedCommitBgColor:", f"      - '{c['muted']}'",
              "    cherryPickedCommitFgColor:", f"      - '{c['accent_text']}'",
              "    unstagedChangesColor:", f"      - '{c['red']}'",
              "    defaultFgColor:", f"      - '{c['fg']}'",
              "    searchingActiveBorderColor:", f"      - '{c['yellow']}'" + wb]
    lazygit = "\n".join(l) + "\n"

    d = ["# Generated by aibox (workspace-review). Do not edit; put changes in ~/.config/gh-dash/config.yml.",
         "smartFilteringAtLaunch: true", "prSections:",
         "  - title: Review requested", "    filters: is:open review-requested:@me",
         "  - title: Mine", "    filters: is:open author:@me",
         "issuesSections: []"]
    if delta:
        d += ["pager:", "  diff: delta"]
    if colored:
        c = t["colors"]
        d += ["theme:", "  ui:", "    table:", "      showSeparator: true",
              "  colors:", "    text:", f'      primary: "{c["fg"]}"', f'      secondary: "{c["accent_text"]}"', f'      inverted: "{c["selection_bg"]}"', f'      faint: "{c["muted"]}"', f'      warning: "{c["yellow"]}"', f'      success: "{c["green"]}"', f'      error: "{c["red"]}"',
              "    background:", f'      selected: "{c["selection_bg"]}"',
              "    border:", f'      primary: "{c["border_active"]}"', f'      secondary: "{c["border_inactive"]}"', f'      faint: "{c["border_inactive"]}"']
    ghdash = "\n".join(d) + "\n"
    return {"gitconfig": gitconfig, "lazygit.yml": lazygit, "gh-dash.yml": ghdash}


def canonical(v):
    return json.dumps(v, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def sha(b):
    return hashlib.sha256(b if isinstance(b, bytes) else b.encode()).hexdigest()


def manifest(inp, files):
    entries = [{"path": n, "owner": "aibox", "mode": "0644", "sha256": sha(t)} for n, t in sorted(files.items())]
    digest = sha(canonical(inp))
    gid = sha(canonical({"input": digest, "files": [[e["path"], e["sha256"]] for e in entries]}))[:12]
    return {"schemaVersion": "aibox.review-manifest/v1", "generationId": gid, "inputDigest": digest, "files": entries}


# --------------------------------------------------------------------------
# Repository configuration that starts a program (RV-023)
# --------------------------------------------------------------------------

DENY_EXACT = {"core.sshcommand", "core.gitproxy", "core.askpass", "core.alternaterefscommand", "protocol.allow"}
# http.<var> and http.<url>.<var>: the variables by which a repository can start a program (cookie files), receive the credential of the user
# (a proxy, a client certificate, a resolver entry, a delegation, proactive or empty authentication), or weaken its protection (no verification,
# another CA, an older protocol version, a weaker cipher list); http.sslverify counts only where the value is false (RV-023, M5)
DENY_HTTP = {"cookiefile", "savecookies", "sslcainfo", "sslcapath", "sslcert", "sslkey", "sslbackend", "sslcertpasswordprotected", "sslversion",
             "sslcipherlist", "curloptresolve", "proxy", "proxyauthmethod", "delegation", "proactiveauth", "emptyauth"}


def false_like(value):
    """A value that git reads as false (git_parse_maybe_bool): false, no, off, an empty value or a number that is zero; None is a key without a value (true)."""
    if value is None:
        return False
    v = value.strip().lower()
    if v in ("false", "no", "off", ""):
        return True
    try:
        return int(v, 0) == 0
    except ValueError:
        return False


def denied_key(key, value):
    """The closed list of tasks.repositoryDenylist: True where a local or worktree value of `key` can start a program, or hand a credential to
    something the repository chose, during a fetch.  filter.*, diff.*.command and core.fsmonitor never run during a fetch and are not listed.
    `value` is None for a key written without a value."""
    k = key.lower()
    parts = k.split(".")
    if k in DENY_EXACT:
        return True
    if parts[0] == "credential" and len(parts) >= 2:
        return True  # every credential.* key and credential.<url>.*: helper, username, useHttpPath, interactive, sanitizePrompt
    if parts[0] == "remote" and len(parts) >= 3 and parts[-1] in ("uploadpack", "vcs", "proxy", "proxyauthmethod"):
        return True
    if parts[0] == "protocol" and parts[-1] == "allow":
        return True
    if parts[0] == "http" and len(parts) >= 2:
        var = parts[-1]
        if var in DENY_HTTP or var.startswith("proxyssl"):
            return True
        if var == "sslverify":
            return false_like(value)
    return False


def display_key(key):
    """Section and variable in lower case, the subsection in its own case, userinfo and query of a URL subsection redacted (RV-053)."""
    parts = key.split(".")
    if len(parts) >= 3:
        return parts[0].lower() + "." + redact_urls(".".join(parts[1:-1])) + "." + parts[-1].lower()
    return key.lower()


def repo_config_entries(repo):
    """(scope, key, value) of every value that git reports for the repository after includes, read without running any program."""
    env = {"PATH": "/usr/bin:/bin:/usr/local/bin", "HOME": str(repo), "GIT_CONFIG_NOSYSTEM": "1", "GIT_CONFIG_GLOBAL": "/dev/null", "LC_ALL": "C", "GIT_OPTIONAL_LOCKS": "0"}
    out = subprocess.run(["git", "-C", str(repo), "config", "--list", "--show-scope", "--includes", "-z"], capture_output=True, env=env, check=False).stdout
    toks = out.split(b"\0")  # scope NUL key LF value NUL, repeated
    entries = []
    for scope, kv in zip(toks[0::2], toks[1::2]):
        key, sep, value = kv.decode().partition("\n")
        entries.append((scope.decode(), key, value if sep else None))  # None: a key written without a value
    return entries


def repository_config_report(entries):
    """RV-023: the denied keys (names only, never values) of local and worktree scope, and the filter drivers that local scope defines (RV-024)."""
    unsafe = sorted({display_key(k) for s, k, v in entries if s in ("local", "worktree") and denied_key(k, v)})
    drivers = sorted({k.split(".")[1] for s, k, v in entries if s in ("local", "worktree") and k.lower().startswith("filter.") and k.lower().split(".")[-1] in ("clean", "smudge", "process")})
    return {"unsafeKeys": unsafe, "filterDrivers": drivers}


# --------------------------------------------------------------------------
# Local diff summary (RV-017): computed with git plumbing in a built repository
# --------------------------------------------------------------------------

def _git(repo, *args):
    env = {"PATH": "/usr/bin:/bin:/usr/local/bin", "HOME": str(repo), "GIT_CONFIG_NOSYSTEM": "1", "GIT_CONFIG_GLOBAL": "/dev/null",
           "LC_ALL": "C", "GIT_OPTIONAL_LOCKS": "0"}
    return subprocess.run(["git", "-c", "core.quotepath=off", "-c", "diff.external=", "-C", str(repo), *args], capture_output=True, env=env, check=False)


def diff_summary(repo, selector):
    """selector: {"kind": "working"|"staged"|"range"|"merge-base", "a": ref, "b": ref}"""
    k = selector["kind"]
    base = {"working": [], "staged": ["--cached"], "range": [selector.get("a", ""), selector.get("b", "")],
            "merge-base": [f"{selector.get('a', '')}...{selector.get('b', '')}"]}[k]
    opts = ["diff", "--no-ext-diff", "--no-textconv", "-M", "--no-color"]
    raw = _git(repo, *opts, "--raw", "-z", *base).stdout.split(b"\0")
    num = _git(repo, *opts, "--numstat", "-z", *base).stdout.split(b"\0")
    files, i = [], 0
    while i < len(raw) and raw[i]:
        meta = raw[i].decode()
        parts = meta.lstrip(":").split()
        status = parts[4][0]
        if status in "RC":
            old, new = raw[i + 1].decode(), raw[i + 2].decode()
            i += 3
        else:
            old, new = None, raw[i + 1].decode()
            i += 2
        files.append({"path": new, "oldPath": old, "status": status, "modeChanged": parts[0] != parts[1] and status == "M"})
    stats, j = {}, 0
    while j < len(num) and num[j]:
        a, d, rest = num[j].decode().split("\t", 2)
        if rest == "":
            j += 3
            path = num[j - 1].decode()
        else:
            path = rest
            j += 1
        stats[path] = (a, d)
    seen, uniq = set(), []
    for f in files:  # RV-016: an unmerged path is listed once, with status U and no counts
        if f["path"] in seen:
            continue
        seen.add(f["path"])
        uniq.append(f)
    files = uniq
    for f in files:
        a, d = stats.get(f["path"], ("0", "0"))
        if f["status"] == "U":
            a = d = "0"
        f["binary"] = a == "-"
        f["additions"] = 0 if a == "-" else int(a)
        f["deletions"] = 0 if d == "-" else int(d)
    return {"files": files, "totals": {"files": len(files), "additions": sum(f["additions"] for f in files), "deletions": sum(f["deletions"] for f in files),
                                        "binary": sum(1 for f in files if f["binary"])}}


UNMERGED = {"DD", "AU", "UD", "UA", "DU", "AA", "UU"}


def repo_status(repo):
    """Summary of the local state (RV-016): conflicts, staged, unstaged, untracked, operation in progress. Reads nothing from a remote."""
    out = _git(repo, "status", "--porcelain=v1", "-z", "--untracked-files=all", "--no-renames").stdout.split(b"\0")
    conflicts, staged, unstaged, untracked = [], 0, 0, 0
    for e in out:
        if len(e) < 4:
            continue
        xy, path = e[:2].decode(), e[3:].decode()
        if xy in UNMERGED:
            conflicts.append({"path": path, "code": xy})
        elif xy == "??":
            untracked += 1
        else:
            staged += xy[0] != " "
            unstaged += xy[1] != " "
    gd = _git(repo, "rev-parse", "--absolute-git-dir").stdout.decode().strip()
    from pathlib import Path
    g = Path(gd)
    state = "none"
    for name, marker in (("rebase", "rebase-merge"), ("rebase", "rebase-apply"), ("merge", "MERGE_HEAD"), ("cherry-pick", "CHERRY_PICK_HEAD"),
                         ("revert", "REVERT_HEAD"), ("bisect", "BISECT_LOG")):
        if (g / marker).exists():
            state = name
            break
    conflicts.sort(key=lambda c: c["path"])
    return {"inProgress": state, "conflicts": conflicts, "staged": staged, "unstaged": unstaged, "untracked": untracked}


def build_repo(root, spec):
    """Build a deterministic repository from fixtures/diff/repos.json ops."""
    import base64
    from pathlib import Path
    root = Path(root)
    root.mkdir(parents=True, exist_ok=True)
    env = {"PATH": "/usr/bin:/bin:/usr/local/bin", "HOME": str(root), "GIT_CONFIG_NOSYSTEM": "1", "GIT_CONFIG_GLOBAL": "/dev/null", "LC_ALL": "C",
           "GIT_AUTHOR_NAME": "Fixture", "GIT_AUTHOR_EMAIL": "fixture@example.invalid", "GIT_COMMITTER_NAME": "Fixture",
           "GIT_COMMITTER_EMAIL": "fixture@example.invalid", "GIT_AUTHOR_DATE": "2026-01-01T00:00:00Z", "GIT_COMMITTER_DATE": "2026-01-01T00:00:00Z"}
    run = lambda *a, check=True: subprocess.run(["git", "-C", str(root), *a], env=env, capture_output=True, check=check)
    run("init", "-q", "-b", "main")
    for op in spec["ops"]:
        k = op["op"]
        if k == "write":
            p = root / op["path"]
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(op["text"])
        elif k == "write_lines":
            p = root / op["path"]
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text("".join(f"{op['prefix']}{n}\n" for n in range(op["count"])))
        elif k == "write_b64":
            p = root / op["path"]
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_bytes(base64.b64decode(op["b64"]))
        elif k == "chmod":
            (root / op["path"]).chmod(int(op["mode"], 8))
        elif k == "git":
            run(*op["args"], check=op.get("check", True))
        elif k == "config":
            run("config", op["key"], op["value"])
        elif k == "config_add":
            run("config", "--add", op["key"], op["value"])
        else:
            raise ValueError(k)
    return root


# --------------------------------------------------------------------------
# Report of `aibox-review doctor` (RV-090 to RV-092)
# --------------------------------------------------------------------------

TOOL_ORDER = ["git", "delta", "lazygit", "gh", "gh-dash"]
TOOL_SOURCE = {"git": "base", "delta": "workspace/review", "lazygit": "git-ui/lazygit", "gh": "git-ui/gh", "gh-dash": "workspace/review"}
BOUNDARY = {
    "enforced": ["aibox_adds_no_write_operation", "no_token_in_aibox_files", "dash_launch_requires_acknowledgement", "no_aibox_push_policy"],
    "reported": ["credential_visibility", "client_forwarding", "scope_unknown", "remote_url_credentials", "dash_acknowledgement_log", "lazygit_background_fetch_off"],
    "notEnforced": ["native_tools_write_directly", "dash_acts_after_acknowledgement", "terminal_confirmation_not_identity", "same_user_bypass", "agent_in_container",
                    "classification_describes_argv", "forge_side_scope_only"],
}


def doctor(state):
    tools, findings = [], {}
    add = lambda code, sev: findings.setdefault(code, sev)
    for name in TOOL_ORDER:
        ver, exp = state["tools"].get(name), state["expected"].get(name)
        if ver is None:
            status = "absent"
            add(name.replace("-", "_") + "_absent", "error" if name == "git" else "info")
        elif exp is not None and ver != exp:
            status = "version_mismatch"
            add("tool_version_mismatch", "warn")
        else:
            status = "present"
        tools.append({"name": name, "status": status, "version": ver, "expected": exp, "source": TOOL_SOURCE[name]})
    st = {t["name"]: t["status"] for t in tools}
    cred = credential_report(state["credentials"])
    if cred["networkWritePossible"] == "yes":
        add("credential_visible", "info")
    if any(c["category"] == "remote_url_userinfo" for c in cred["credentials"]):
        add("remote_url_has_credentials", "warn")
    over = state["nativeOverrides"]
    overrides = [{"consumer": "gitconfig", "state": "layered" if over.get("gitconfig") else "none"},
                 {"consumer": "lazygit", "state": "layered" if over.get("lazygit") else "none"},
                 {"consumer": "gh-dash", "state": "replaces" if over.get("gh-dash") else "none"}]
    if any(o["state"] != "none" for o in overrides):
        add("native_override_present", "info")
    if st["lazygit"] != "absent" and not state.get("lazygitConfigApplied", True):
        add("lazygit_config_not_applied", "warn")
    if state.get("includePathMismatch"):
        add("include_path_mismatch", "warn")
    if state.get("themeUnknown"):
        add("theme_unknown", "warn")
    if state.get("hostsDefault"):
        add("github_hosts_default", "info")
    if not state.get("vimPresent", True):
        add("vim_absent", "info")
    if not state["renderPresent"]:
        add("render_missing", "warn")
    elif state["stale"]:
        add("render_stale", "warn")
    repo = state["repo"]
    reason = None
    if not repo["isRepo"]:
        reason = "not_a_repository"
        add("not_a_repository", "info")
    elif not repo["remoteUrl"]:
        reason = "no_remote"
    else:
        res, err = parse_remote(repo["remoteUrl"], state["githubHosts"], state["sshAliases"])
        if err:
            reason = "remote_unsupported"
            add("remote_unsupported", "info")
    return {
        "schemaVersion": "aibox.review-status/v1",
        "tools": tools,
        "localDiff": {"ready": st["git"] != "absent", "pager": "delta" if st["delta"] != "absent" else "less"},
        "prReview": {"optional": True, "ghDash": st["gh-dash"], "ready": st["gh-dash"] != "absent" and st["gh"] != "absent" and cred["networkWritePossible"] == "yes"},
        "theme": {"source": "selection" if state["themeId"] and not state.get("themeUnknown") else "neutral",
                  "themeId": None if state.get("themeUnknown") else state["themeId"], "stale": bool(state["stale"]) and bool(state["renderPresent"])},
        "lazygitConfigApplied": bool(state.get("lazygitConfigApplied", True)),
        "nativeOverrides": overrides,
        "boundary": {**BOUNDARY, **cred},
        "fallback": {"method": "print_url", "available": reason is None, "reason": reason},
        "findings": [{"code": c, "severity": s} for c, s in sorted(findings.items())],
    }
