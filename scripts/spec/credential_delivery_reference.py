"""Reference classifier for credential-transfer@v2 and @v3 (non-normative).

It implements the rules of docs/specs/credential-transfer/v2/interfaces.json
`inspection.credentialDelivery` so that the golden fixtures are derived, not
hand-written. The Go implementation of V1-07 is checked against the same
fixtures. The rules, not this file, are the contract. It reproduces every golden of
credential-transfer@v1 unchanged, and never raises on a wrong-typed input.

`classify(doc, v3=True)` applies the changes of credential-transfer@v3 (its CHANGES.md).
The default stays version 2, which the present product implements.
"""
import json
import re

NAME_RE = re.compile(r"(?i)(token|secret|passw|passphrase|(^|_)pass|credential|creds?|api_?key|private_?key|auth|(^|_)pat($|_)|session|cookie|bearer|signature|(^|_)key($|_)|_key$)")
SHAPES = [re.compile(p) for p in [r"gh[pousr]_[A-Za-z0-9]{36,}", r"github_pat_[A-Za-z0-9_]{22,}", r"sk-[A-Za-z0-9_-]{20,}", r"AKIA[0-9A-Z]{16}", r"-----BEGIN [A-Z ]*PRIVATE KEY-----", r"(?i)bearer [A-Za-z0-9._~+/-]{16,}=*"]]
URLCRED = re.compile(r"://[^/\s:@]+:[^/\s@]+@")
TOKENLIKE = re.compile(r"^[A-Za-z0-9_-]{24,}$")
SEGMENT_RE = re.compile(r"(?i)^(.*(secret|token|passw|passphrase|pass|credential|creds?|api_?key|private_?key|auth).*|\.ssh|\.gnupg|\.aws|\.config|\.kube|\.docker|\.azure|\.gcloud|\.netrc|\.git-credentials|\.npmrc|\.pypirc|\.password-store|id_.*|\.env.*|.*\.pem|.*\.key)$")
SOCK_RE = re.compile(r"(?i)^(docker|podman|containerd|buildkitd)(\.proxy)?\.sock(\.raw)?$")
BROAD = {"/", "~", "${localEnv:HOME}", "${env:HOME}", "${localEnv:USERPROFILE}", "${env:USERPROFILE}", "/etc", "/var", "/var/run", "/run", "/root", "/home", "/Users", "/proc", "/sys", "/dev"}
BROAD_RE = re.compile(r"^/(home|Users)/[^/]+$")
DOTDIRS = {".ssh", ".gnupg", ".aws", ".config", ".kube", ".docker", ".azure", ".gcloud", ".netrc", ".git-credentials", ".npmrc", ".pypirc", ".password-store"}
VAR = re.compile(r"\$\{(localEnv|env):")
FIELD = {"src": "source", "dst": "target", "destination": "target", "ro": "readonly"}
MOUNT_KEYS = {"type", "source", "src", "target", "destination", "dst", "readonly", "ro", "volume-opt", "volume-driver", "bind-propagation", "consistency", "volume-nocopy", "volume-subpath"}
RUNARG_ENV = {"--env", "-e", "--env-file"}
RUNARG_VOL = {"--volume", "-v", "--mount"}
RUNARG_PRIV = {"--cap-add", "--security-opt", "--device"}
CLUSTER_BOOL = set("ditPq")  # v3: a cluster of these letters only keeps its class
RUNARG_NS = {"--network", "--net", "--pid", "--ipc", "--userns", "--uts"}
RUNARG_IGN_VAL = {"--name", "--hostname", "-h", "--label", "-l", "--memory", "-m", "--cpus", "--shm-size", "--ulimit", "--restart", "--platform", "--pull", "--add-host", "--dns", "-p", "--publish", "--user", "-u", "--workdir", "-w"}
RUNARG_IGN_BOOL = {"--init", "--rm", "-i", "-t", "-it", "--read-only"}
SHORT = {"e", "v", "m", "h", "l", "p", "u", "w"}


def strip_jsonc(text):
    out, i, n, in_str = [], 0, len(text), False
    while i < n:
        c = text[i]
        if in_str:
            out.append(c)
            if c == "\\":
                out.append(text[i + 1]); i += 1
            elif c == '"':
                in_str = False
        elif c == '"':
            in_str = True; out.append(c)
        elif text.startswith("//", i):
            while i < n and text[i] != "\n":
                i += 1
            continue
        elif text.startswith("/*", i):
            i = text.index("*/", i) + 2
            continue
        else:
            out.append(c)
        i += 1
    return re.sub(r",(\s*[}\]])", r"\1", "".join(out))


def esc(key):
    return key.replace("~", "~0").replace("/", "~1")


def redact(text):
    for s in SHAPES:
        text = s.sub("[redacted]", text)
    return text


def clip(text, limit):
    return text if len(text) <= limit else text[: limit - 3] + "..."


def entry(kind, cls, form, target, access, pointer):
    return {"kind": kind, "class": cls, "sourceForm": form, "target": clip(redact(target), 512), "access": access, "input": clip(redact(pointer), 256)}


def path_form(src):
    if VAR.search(src):
        return "variable_reference"
    if src.startswith("${localWorkspaceFolder}"):
        return "workspace_relative"
    if src.startswith("/"):
        return "absolute_path"
    if src.startswith("~"):
        return "home_relative"
    return "relative_path"


def value_sensitive(name, value):
    return bool(VAR.search(value) or any(s.search(value) for s in SHAPES) or URLCRED.search(value) or NAME_RE.search(name) or TOKENLIKE.match(value))


def mask(s):
    return re.sub(r"\$\{[^}]*\}", lambda m: "\0" * len(m.group(0)), s)


def parse_mount(text):
    """Return (type, source, target, readonly, extras) or None."""
    if not isinstance(text, str) or any("," in sp.group(0) for sp in re.finditer(r"\$\{[^}]*\}", text)):
        return None  # a ${...} span with a comma could hide mount keys from the CLI, which leaves it unchanged
    kv, ro, masked, seen = {}, False, mask(text), set()
    pos = 0
    parts = []
    for piece in masked.split(","):
        parts.append(text[pos:pos + len(piece)]); pos += len(piece) + 1
    for part in parts:
        if part in ("readonly", "ro"):
            if "readonly" in seen:
                return None
            seen.add("readonly"); ro = True; continue
        if "=" not in part:
            return None
        k, v = part.split("=", 1)
        if k not in MOUNT_KEYS:
            return None
        if FIELD.get(k, k) not in ("source", "target") and "${" in v:
            return None  # a substituted variable (for example ${containerWorkspaceFolder}) could add keys
        field = FIELD.get(k, k)
        if field in seen and k != "volume-opt":
            return None  # repeated key or two aliases of one field: Docker takes the last
        seen.add(field)
        if field == "readonly":
            ro = v in ("true", "1"); continue
        kv.setdefault(k, v)
    t = kv.get("type")
    if t not in ("bind", "volume"):
        return None
    if "${" in kv.get("target", kv.get("destination", kv.get("dst", ""))):
        return None  # an opaque span in the target could hide mount keys
    return t, kv.get("source", kv.get("src", "")), kv.get("target", kv.get("destination", kv.get("dst", ""))), ro, ("volume-opt" in kv or "volume-driver" in kv)


def parse_v(text):
    masked = mask(text)
    idx = [i for i, c in enumerate(masked) if c == ":"]
    if not idx:
        if "${" in text:
            return None  # the whole value is the destination, and a ${ target is rule 1
        return "volume", "", text, False, False
    src = text[: idx[0]]
    rest = text[idx[0] + 1:]
    m2 = masked[idx[0] + 1:]
    j = m2.find(":")
    dst, opts = (rest, "") if j < 0 else (rest[:j], rest[j + 1:])
    if "${" in dst:
        return None
    t = "bind" if re.match(r"^(/|\.|~|\$\{)", src) else "volume"
    return t, src, dst, "ro" in opts.split(","), False


def mount_entry(parsed, pointer, kind_override=None):
    if parsed is None:
        return entry("unrecognized", "sensitive", "none", "mounts" if not pointer.startswith("/runArgs") else "runArgs", "not_applicable", pointer)
    t, src, dst, ro, disguised = parsed
    access = "read_only" if ro else "read_write"
    if t == "volume":
        if "${" in src.replace("${devcontainerId}", ""):
            return entry("unrecognized", "sensitive", "none", "mounts" if not pointer.startswith("/runArgs") else "runArgs", "not_applicable", pointer)
        form = "volume_name" if src else "none"
        cls = "sensitive" if disguised else "ordinary"
        return entry(kind_override or "named_volume_mount", cls, form, dst, access, pointer)
    base = lambda s: s.rstrip("/").split("/")[-1]
    form = path_form(src)
    if SOCK_RE.match(base(src)) or SOCK_RE.match(base(dst)):
        return entry(kind_override or "runtime_socket_mount", "sensitive", form, dst, access, pointer)
    if src in ("${localEnv:SSH_AUTH_SOCK}", "${env:SSH_AUTH_SOCK}"):
        return entry(kind_override or "agent_socket_mount", "sensitive", form, dst, access, pointer)
    s = src.rstrip("/") or "/"
    segs = s.split("/")
    if s in BROAD or BROAD_RE.match(s) or (len(segs) > 1 and segs[-1] in DOTDIRS and s != segs[-1]):
        return entry(kind_override or "broad_bind_mount", "sensitive", form, dst, access, pointer)
    if s == "${localWorkspaceFolder}" or s.startswith("${localWorkspaceFolder}/"):
        rest = s[len("${localWorkspaceFolder}"):].split("/")[1:]
        tsegs = [x for x in dst.split("/") if x]
        ok = ("${" not in "".join(rest) and all(seg not in ("", ".", "..") and not SEGMENT_RE.match(seg) for seg in rest)
              and not dst.startswith("/run/secrets") and not any(SEGMENT_RE.match(x) for x in tsegs))
        return entry(kind_override or "bind_mount", "ordinary" if ok else "sensitive", form, dst, access, pointer)
    return entry(kind_override or "bind_mount", "sensitive", form, dst, access, pointer)


def tokenize(args, valued):
    """Yield (index, flag, value, inline_present, value_missing) per flag."""
    i = 0
    while i < len(args):
        a = args[i]
        if not isinstance(a, str):
            yield i, None, None; i += 1; continue
        flag, val = a, None
        if a.startswith("--") and "=" in a:
            flag, val = a.split("=", 1)
        elif re.match(r"^-[a-zA-Z]", a) and len(a) > 2 and a[1] in SHORT and a not in RUNARG_IGN_BOOL:
            flag, val = a[:2], a[2:]
        if flag.startswith("-") and val is None and flag in valued:
            if i + 1 < len(args):
                val = args[i + 1]; yield i, flag, val; i += 2; continue
            yield i, flag, None; i += 1; continue
        yield i, flag if flag.startswith("-") else None, val if flag.startswith("-") else a
        i += 1


def network_long_form_is_host(value):
    if any(c in value for c in ('"', "\r", "\n")) or "${" in value:
        return True
    fields = [field.partition("=") for field in value.split(",")]
    if any(not separator for _, separator, _ in fields):
        return True
    names = [v.strip().lower() for k, _, v in fields if k.strip().lower() == "name"]
    return len(names) != 1 or not names[0] or names[0] == "host" or names[0].startswith("container:")


def build_options_entries(items, pointer, v3):
    valued = {"--secret", "--ssh", "--build-arg"} | ({"--progress"} if v3 else set())
    out = []
    for i, flag, v in tokenize(items, valued):
        pi = f"{pointer}/{i}"
        element = items[i]
        consumed = flag in valued and element == flag and i + 1 < len(items)
        value = v if isinstance(v, str) else None
        if flag in ("--secret", "--ssh"):
            form = "none"
            typed_env = False
            for part in (value or "").split(","):
                k, _, v2 = part.partition("=")
                if v3 and flag == "--secret":
                    k = k.lower()  # buildx lower-cases the keys of --secret
                if k in ("src", "source"):
                    form = path_form(v2)
                elif k == "env":
                    form = "variable_reference"
                elif v3 and flag == "--secret" and k == "type":
                    typed_env = v2 == "env"
            if typed_env:
                form = "variable_reference"
            out.append(entry("build_secret", "sensitive", form, flag, "not_applicable", pi))
        elif flag == "--build-arg":
            if value is not None:
                name = value.split("=", 1)[0]
                if "=" not in value or value_sensitive(name, value.split("=", 1)[1]):
                    out.append(entry("build_arg", "sensitive", "literal" if "=" in value and not VAR.search(value) else "variable_reference", name, "not_applicable", pi))
        elif v3 and flag not in ("--progress", "--pull", "--no-cache"):
            if flag is None:
                target = "build.options"
            else:
                target = flag if element.startswith("--") else element[:2]
            out.append(entry("privileged", "sensitive", "none", target, "not_applicable", pi))
        if v3 and consumed and not isinstance(items[i + 1], str):
            out.append(entry("privileged", "sensitive", "none", "build.options", "not_applicable", f"{pointer}/{i + 1}"))
    return out


def cache_from_entries(value, pointer):
    if isinstance(value, str):
        items = [(pointer, value)]
    elif isinstance(value, list):
        items = [(f"{pointer}/{i}", v) for i, v in enumerate(value)]
    else:
        return []
    return [entry("privileged", "sensitive", "none", "cacheFrom", "not_applicable", p) for p, v in items
            if not (isinstance(v, str) and "=" not in v and "," not in v and not v.startswith("-"))]


def classify(doc, v3=False):
    out = []
    if not isinstance(doc, dict):
        return [], False
    valued = RUNARG_ENV | RUNARG_VOL | RUNARG_PRIV | RUNARG_NS | RUNARG_IGN_VAL
    for key, val in doc.items():
        p = "/" + esc(key)
        if key == "mounts" and isinstance(val, list):
            for i, m in enumerate(val):
                pm = f"{p}/{i}"
                if isinstance(m, str):
                    out.append(mount_entry(parse_mount(m), pm))
                elif isinstance(m, dict) and set(m) <= {"type", "source", "target", "readOnly", "readonly"} and all(isinstance(m[k], str) for k in ("type", "source", "target") if k in m) and not ("readOnly" in m and "readonly" in m) and not any(isinstance(x, str) and "," in x for x in m.values()) and not any(isinstance(x, str) and "${" in x for k, x in m.items() if k not in ("source", "target")) and "${" not in str(m.get("target", "")):
                    t = m.get("type"); ro = m.get("readOnly", m.get("readonly", False)) is True
                    out.append(mount_entry((t, m.get("source", ""), m.get("target", ""), ro, False) if t in ("bind", "volume") else None, pm))
                else:
                    out.append(mount_entry(None, pm))
        elif key == "workspaceMount" and val is not None:
            if isinstance(val, str):
                out.append(mount_entry(parse_mount(val), p, "workspace_mount"))
            else:
                out.append(entry("unrecognized", "sensitive", "none", "workspaceMount", "not_applicable", p))
        elif key in ("containerEnv", "remoteEnv") and isinstance(val, dict):
            kind = "container_env" if key == "containerEnv" else "remote_env"
            for k, v in val.items():
                pk = f"{p}/{esc(k)}"
                if not isinstance(v, str):
                    out.append(entry("unrecognized", "sensitive", "none", k, "not_applicable", pk)); continue
                form = "variable_reference" if VAR.search(v) else "literal"
                out.append(entry(kind, "sensitive" if value_sensitive(k, v) else "ordinary", form, k, "not_applicable", pk))
        elif key == "privileged" and val is not False and val is not None:
            if val is True:
                out.append(entry("privileged", "sensitive", "none", "privileged", "not_applicable", p))
            else:
                out.append(entry("unrecognized", "sensitive", "none", "privileged", "not_applicable", p))
        elif key in ("capAdd", "securityOpt") and isinstance(val, list):
            for i, _ in enumerate(val):
                out.append(entry("privileged", "sensitive", "none", key, "not_applicable", f"{p}/{i}"))
        elif key == "initializeCommand" and val not in (None, "", [], {}):
            out.append(entry("host_hook", "sensitive", "none", "initializeCommand", "not_applicable", p))
        elif key == "dockerComposeFile":
            out.append(entry("not_inspected", "sensitive", "none", "dockerComposeFile", "not_applicable", p))
        elif key == "features" and isinstance(val, dict):
            for fk, fv in val.items():
                pf = f"{p}/{esc(fk)}"
                out.append(entry("not_inspected", "sensitive", "none", fk, "not_applicable", pf))
                if isinstance(fv, dict):
                    for ok, ov in fv.items():
                        if isinstance(ov, str) and value_sensitive(ok, ov):
                            out.append(entry("feature_option", "sensitive", "variable_reference" if VAR.search(ov) else "literal", ok, "not_applicable", f"{pf}/{esc(ok)}"))
        elif key == "runArgs" and isinstance(val, list):
            for i, flag, v in tokenize(val, valued | ({"--volumes-from", "--device-cgroup-rule"} if v3 else set())):
                pi = f"{p}/{i}"
                e = val[i]
                if v3 and isinstance(e, str) and (e.startswith(("${", "-${")) or (e.startswith("--") and "${" in e.split("=", 1)[0])):
                    out.append(entry("privileged", "sensitive", "none", "runArgs", "not_applicable", pi)); continue
                if v3 and isinstance(e, str) and len(e) > 2 and e[0] == "-" and e[1] != "-" and e[1] not in SHORT and e[1] not in "ac" and e not in RUNARG_IGN_BOOL and not set(e[1:].split("=", 1)[0]) <= CLUSTER_BOOL:
                    out.append(entry("privileged", "sensitive", "none", "runArgs", "not_applicable", pi)); continue
                if v3 and flag == "--use-api-socket":
                    out.append(entry("privileged", "sensitive", "none", flag, "not_applicable", pi)); continue
                if v3 and flag == "--volumes-from":
                    out.append(entry("privileged", "sensitive", "none", flag, "not_applicable", pi)); continue
                if flag is None or (flag in valued and not isinstance(v, str)):
                    out.append(entry("unrecognized", "sensitive", "none", "runArgs", "not_applicable", pi)); continue
                if flag in RUNARG_ENV:
                    form = path_form(v) if flag == "--env-file" else ("literal" if "=" in v else "variable_reference")
                    out.append(entry("run_args_env", "sensitive", form, flag, "not_applicable", pi))
                elif flag in RUNARG_VOL:
                    out.append(mount_entry(parse_mount(v) if flag == "--mount" else parse_v(v), pi))
                elif flag == "--privileged" or flag in RUNARG_PRIV or (v3 and flag == "--device-cgroup-rule"):
                    out.append(entry("privileged", "sensitive", "none", flag, "not_applicable", pi))
                elif flag in RUNARG_NS:
                    if v3 and flag in ("--network", "--net") and "=" in v:
                        host = network_long_form_is_host(v)
                    else:
                        host = v == "host" or (v3 and (v.startswith("container:") or "${" in v))
                    if host:
                        out.append(entry("host_namespace", "sensitive", "none", flag, "not_applicable", pi))
                elif v3 and flag == "--restart":
                    if v != "no":
                        out.append(entry("unrecognized", "sensitive", "none", flag, "not_applicable", pi))
                elif flag in ("--label", "-l"):
                    if v is not None and "=" in v and value_sensitive(*v.split("=", 1)):
                        out.append(entry("unrecognized", "sensitive", "none", "runArgs", "not_applicable", pi))
                elif flag in RUNARG_IGN_VAL or flag in RUNARG_IGN_BOOL:
                    pass
                else:
                    out.append(entry("unrecognized", "sensitive", "none", "runArgs", "not_applicable", pi))
        elif key == "build" and isinstance(val, dict):
            for bk, bv in val.items():
                pb = f"{p}/{esc(bk)}"
                if bk == "args" and isinstance(bv, dict):
                    for k, v in bv.items():
                        if isinstance(v, str) and value_sensitive(k, v):
                            out.append(entry("build_arg", "sensitive", "variable_reference" if VAR.search(v) else "literal", k, "not_applicable", f"{pb}/{esc(k)}"))
                elif bk == "options" and isinstance(bv, list):
                    out.extend(build_options_entries(bv, pb, v3))
                elif bk == "cacheFrom" and v3:
                    out.extend(cache_from_entries(bv, pb))
    return out[:256], len(out) > 256


def load(path):
    with open(path) as f:
        return json.loads(strip_jsonc(f.read()))
