"""A small evaluator of the tmux format subset that the managed configuration uses (stdlib only).

Supported: `##`, `#S #I #W #P #H #T`, `#{name}`, `#{@user_option}`, `#{?cond,then,else}`, `#{=N:expr}`,
`#{==:a,b}`, `#{&&:a,b}`, `#{b:name}`, `#{d:name}`, `#{s|regex|replacement|:name}` and `#,`. This file is also copied into the fake tmux
(fakes.py), so it must stay self-contained.
"""
import re

SHORT = {"S": "session_name", "I": "window_index", "W": "window_name", "P": "pane_index", "H": "host", "T": "pane_title"}


def _split_top(s, sep=","):
    out, depth, cur, i = [], 0, "", 0
    while i < len(s):
        ch = s[i]
        if ch == "#" and i + 1 < len(s) and s[i + 1] == "{":
            depth += 1; cur += "#{"; i += 2; continue
        if ch == "#" and i + 1 < len(s) and s[i + 1] == sep and depth == 0:
            cur += "#" + sep; i += 2; continue
        if ch == "}" and depth:
            depth -= 1
        if ch == sep and depth == 0:
            out.append(cur); cur = ""; i += 1; continue
        cur += ch; i += 1
    out.append(cur)
    return out


def expand(fmt, ctx):
    out, i, n = "", 0, len(fmt)
    while i < n:
        ch = fmt[i]
        if ch != "#" or i + 1 >= n:
            out += ch; i += 1; continue
        nxt = fmt[i + 1]
        if nxt == "#":
            out += "#"; i += 2
        elif nxt == ",":
            out += ","; i += 2
        elif nxt in SHORT:
            out += str(ctx(SHORT[nxt]) or ""); i += 2
        elif nxt == "{":
            depth, j = 1, i + 2
            while j < n and depth:
                if fmt[j] == "#" and j + 1 < n and fmt[j + 1] == "{":
                    depth += 1; j += 2; continue
                if fmt[j] == "}":
                    depth -= 1
                j += 1
            out += _spec(fmt[i + 2:j - 1], ctx); i = j
        else:
            out += "#"; i += 1
    return out


def _spec(inner, ctx):
    if inner.startswith("?"):
        parts = _split_top(inner[1:])
        cond = expand(parts[0], ctx)
        truthy = cond not in ("", "0")
        pick = parts[1] if truthy else (parts[2] if len(parts) > 2 else "")
        return expand(pick, ctx)
    if inner.startswith("==:") or inner.startswith("&&:"):  # R-FAKE-OPS: comparison and conjunction of the conditional pane write (TW-133)
        a, b = (expand(x, ctx) for x in _split_top(inner[3:])[:2])
        if inner.startswith("=="):
            return "1" if a == b else "0"
        return "1" if a not in ("", "0") and b not in ("", "0") else "0"
    if inner.startswith("E:"):  # R-FAKE-E: tmux expands the value of the named variable or option as a format again
        return expand(str(ctx(inner[2:]) or ""), ctx)
    m = re.match(r"=(-?\d+):(.*)$", inner, re.S)
    if m:
        val, k = expand(m.group(2), ctx), int(m.group(1))
        return val[:k] if k >= 0 else val[k:]
    m = re.match(r"([bd]):(.*)$", inner, re.S)
    if m:
        val = expand("#{" + m.group(2) + "}", ctx)
        import os
        return os.path.basename(val.rstrip("/")) if m.group(1) == "b" else os.path.dirname(val)
    if inner.startswith("s|"):
        parts = inner.split("|", 3)
        if len(parts) == 4 and parts[3].startswith(":"):
            val = expand("#{" + parts[3][1:] + "}", ctx)
            return re.sub(parts[1], parts[2].replace("\\", "\\\\") if False else parts[2], val, count=1)
    return str(ctx(inner) or "")
