"""Reference model of harness-sidebar@v2 and @v2 (roadmap V1-17), standard library only.

It computes the goldens of docs/specs/harness-sidebar/v2/fixtures and v2/fixtures from the constants of interfaces.json. A test track may
compare an implementation with the goldens without reading this file. Time is always an explicit `now` (Unix
seconds); nothing here reads a clock, a file of the host or the network.
"""
import json
import math
import re
import unicodedata
from datetime import datetime, timezone

from spec_paths import HARNESS_SIDEBAR as ROOT


def load(root=None):
    return json.loads(((root or ROOT) / "interfaces.json").read_text())


# ------------------------------------------------------------------ text helpers
def strip_controls(text, limit=160):
    """SB-052: remove Cc (C0, DEL, C1) and Cf (format, bidi) characters, then cut at `limit` characters."""
    out = "".join(c for c in str(text) if unicodedata.category(c) not in ("Cc", "Cf"))
    return out[:limit]


def cw(c):
    if unicodedata.category(c) in ("Mn", "Me", "Cf", "Cc"):
        return 0
    return 2 if unicodedata.east_asian_width(c) in ("W", "F") else 1


def width(s):
    return sum(cw(c) for c in s)


def cut(s, w):
    """Cut to w display columns; where it was cut, the last column is the ellipsis."""
    if width(s) <= w:
        return s
    out, used = "", 0
    for c in s:
        if used + cw(c) > w - 1:
            break
        out += c
        used += cw(c)
    return out + "…"


def wrap(text, w, first, cont):
    """Wrap `text` at spaces to w columns; the first line starts with `first`, the others with `cont`."""
    lines, cur = [], first
    for word in text.split(" "):
        sep = "" if cur.strip() == "" else " "
        if width(cur + sep + word) <= w:
            cur += sep + word
        else:
            if cur.strip():
                lines.append(cur)
                cur = cont
                sep = ""
            if width(cur + word) > w:
                word = cut(word, w - width(cur))
            cur += word
    lines.append(cur)
    return lines


def fmt_tokens(n):
    if n < 1000:
        return str(n)
    if n < 999950:
        t = (n * 10 + 500) // 1000
        s = f"{t // 10}.{t % 10}"
        return (s[:-2] if s.endswith(".0") else s) + "k"
    t = (n * 10 + 500000) // 1000000
    s = f"{t // 10}.{t % 10}"
    return (s[:-2] if s.endswith(".0") else s) + "M"


def fmt_age(s):
    if s < 60:
        return f"{s}s"
    if s < 3600:
        return f"{s // 60}m"
    if s < 86400:
        return f"{s // 3600}h"
    return f"{s // 86400}d"


def fmt_reset(sec):
    if sec < 60:
        return "<1m"
    if sec < 3600:
        return f"{sec // 60}m"
    if sec < 86400:
        return f"{sec // 3600}h{(sec % 3600) // 60:02d}m"
    return f"{sec // 86400}d{(sec % 86400) // 3600}h"


def pct(x):
    """Half up: the context ratio."""
    return int(math.floor(x + 0.5))


def pct_down(x):
    """Round down: an allowance never shows as fuller than the provider reports (a value of 99.5 shows 99)."""
    return int(math.floor(x))


VERIFIED_DEFAULT = "2.1"


def pin_status(pins, src, name):
    """pins[src] is a status string for every metric, or {"verifiedVersion": "x.y", "metrics": {name: status}}."""
    p = pins.get(src)
    if isinstance(p, str):
        return p
    return ((p or {}).get("metrics") or {}).get(name, "unverified")


def pin_version(pins, src):
    p = pins.get(src)
    return VERIFIED_DEFAULT if isinstance(p, str) else (p or {}).get("verifiedVersion")


def parse_ts(s):
    return int(datetime.strptime(s, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc).timestamp())


def iso(ts):
    return datetime.fromtimestamp(ts, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


# ------------------------------------------------------------------ state (SB-020 to SB-029)
def derive_state(I, row, now):
    """row: role, harness, attention{state,updated}, command, dead. Returns None where the pane is not listed."""
    S = I["state"]
    role, harness = row.get("role", ""), row.get("harness", "")
    if role == "sidebar" or not (role == "harness" or harness):
        return None
    att, upd = row.get("attentionState", ""), row.get("updated", "")
    base = {"state": "unknown", "reason": "no_signal", "observedAt": None, "ageSeconds": None, "stale": False}
    ts = None
    if re.fullmatch(r"[0-9]{1,12}", str(upd)):
        ts = int(upd)
    if row.get("dead") in (1, "1", True):
        return {**base, "state": "stopped", "reason": "pane_dead"}
    if row.get("command") in S["shellCommands"] and att not in ("working", "question") and not (ts is not None and 0 <= now - ts < S["stoppedGraceSeconds"]):
        # SB-023: a shell in the foreground is the exit of the harness only where it did not record work or a question
        return {**base, "state": "stopped", "reason": "exited_with_error" if att == "error" else "process_exited"}
    if att == "":
        return base
    if att not in S["fromAttention"]:
        return {**base, "reason": "signal_invalid"}
    if str(upd) != "" and ts is None:
        return {**base, "reason": "signal_invalid"}
    state = S["fromAttention"][att]
    if ts is None:
        return {**base, "state": state, "reason": "no_time" if state != "unknown" else "signalled_unknown"}
    if ts > now + I["freshness"]["skewSeconds"]:
        return {**base, "reason": "clock_skew"}
    age = max(0, now - ts)
    stale = state == "working" and age > I["freshness"]["workingStaleSeconds"]
    reason = "stale_working" if stale else ("signalled_unknown" if state == "unknown" else "signalled")
    return {"state": state, "reason": reason, "observedAt": iso(ts), "ageSeconds": age, "stale": stale}


# ------------------------------------------------------------------ metrics (SB-030 to SB-039)
def _num(v, lo, hi):
    return isinstance(v, (int, float)) and not isinstance(v, bool) and lo <= v <= hi


def _int(v):
    """SB-041: a JSON integer without sign, fraction or exponent, at most 12 digits."""
    if not isinstance(v, int) or isinstance(v, bool):
        return False
    t = getattr(v, "text", None)
    if t is not None:
        return re.fullmatch(r"0|[1-9][0-9]{0,11}", t) is not None
    return 0 <= v < 10**12


class JInt(int):
    """An integer that keeps the text it was written with."""


def _mk_int(t):
    o = JInt(t)
    o.text = t
    return o


def _no_dup(pairs):
    d = {}
    for k, v in pairs:
        if k in d:
            raise ValueError("duplicate member name")
        d[k] = v
    return d


def _depth(v, n=1):
    if n > 64:
        return False
    if isinstance(v, dict):
        return all(_depth(x, n + 1) for x in v.values())
    if isinstance(v, list):
        return all(_depth(x, n + 1) for x in v)
    return True


def parse_payload(raw, limit=1048576):
    """SB-041 grammar: at most `limit` bytes, depth 64, no duplicate member name, no NaN or Infinity. Returns (doc, reason)."""
    if len(raw.encode("utf-8", "replace")) > limit:
        return None, "too_large"
    def bad(_c):
        raise ValueError("constant")
    try:
        doc = json.loads(raw, object_pairs_hook=_no_dup, parse_int=_mk_int, parse_constant=bad)
    except (ValueError, RecursionError):
        return None, "invalid_json"
    if not _depth(doc):
        return None, "invalid_json"
    return doc, None


VERSION_RE = r"[0-9]+\.[0-9]+\.[0-9]+"


def provider_version(doc):
    v = _ptr(doc, "/version")
    return v if isinstance(v, str) and len(v.encode()) <= 32 and re.fullmatch(VERSION_RE, v) else None


def evaluate_metric(I, name, harness, record, pins, now, pane=None):
    """Returns the metric object of schemas/sidebar-snapshot.schema.json."""
    M = I["metrics"][name]
    src = I["harnesses"][harness]["metricsSource"]
    row = I["sources"].get(src) if src else None
    un = lambda reason: {"status": "unavailable", "reason": reason, "source": src, "observedAt": None, "ageSeconds": None, "stale": False}
    if row is None or name not in row["provides"]:
        return {**un("no_source"), "source": None}
    if pin_status(pins, src, name) != "verified":
        return un("source_not_qualified")
    if record is None:
        return un("not_configured")
    ok = (isinstance(record, dict) and record.get("schemaVersion") == "aibox.sidebar-metrics/v1" and record.get("source") == src
          and record.get("harness") == harness and record.get("scope") == M["scope"] and isinstance(record.get("metrics"), dict)
          and "providerVersion" in record
          and re.fullmatch(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z", str(record.get("observedAt", ""))))
    if ok and M["scope"] == "session":
        ok = pane is not None and record.get("paneId") == pane["paneId"] and record.get("tmuxServerPid") == pane["serverPid"]
        if not ok:
            return un("not_configured")
    if not ok:
        return un("invalid_record")
    pv = record.get("providerVersion")
    if not (isinstance(pv, str) and re.fullmatch(VERSION_RE, pv) and ".".join(pv.split(".")[:2]) == pin_version(pins, src)):
        return un("version_not_qualified")
    obs = parse_ts(record["observedAt"])
    if obs > now + I["freshness"]["skewSeconds"]:
        return un("clock_skew")
    age = max(0, now - obs)
    if age > I["freshness"]["metricExpireSeconds"]:
        return un("expired")
    v = record["metrics"].get(name)
    if v is None:
        return un("not_provided")
    value = None
    if name == "context":
        if not (isinstance(v, dict) and _int(v.get("usedTokens")) and _int(v.get("windowTokens")) and v["windowTokens"] > 0):
            return un("invalid_record")
        value = {"usedTokens": v["usedTokens"], "windowTokens": v["windowTokens"], "usedPercent": min(100, pct(100 * v["usedTokens"] / v["windowTokens"]))}
    else:
        if not (isinstance(v, dict) and _num(v.get("usedPercent"), 0, 100)
                and re.fullmatch(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z", str(v.get("resetsAt", "")))):
            return un("invalid_record")
        rs = parse_ts(v["resetsAt"])
        if rs <= now:
            return un("window_reset")
        value = {"usedPercent": min(100, pct_down(v["usedPercent"])), "resetsAt": v["resetsAt"], "resetsInSeconds": rs - now}
    return {"status": "available", "value": value, "source": src, "observedAt": record["observedAt"], "ageSeconds": age,
            "stale": age > I["freshness"]["metricStaleSeconds"], "reason": None}


# ------------------------------------------------------------------ ingest (SB-040 to SB-049)
def _ptr(doc, path):
    cur = doc
    for p in path.strip("/").split("/"):
        if not isinstance(cur, dict) or p not in cur:
            return None
        cur = cur[p]
    return cur


def ingest(I, source, payload, env, now, existing=None, text=None):
    """env: paneId, tmuxServerPid (parsed from TMUX_PANE and TMUX). existing: {"session": record, "account": record} of the
    files already on disk. text, where given, is the raw document and is parsed by the SB-041 grammar.
    Returns {"records": [...], "outcome", "reason"}."""
    row = I["sources"][source]
    skew = I["freshness"]["skewSeconds"]
    if text is not None:
        payload, why = parse_payload(text, row["grammar"]["maxBytes"])
        if why:
            return {"outcome": "refused", "reason": why, "records": []}
    if not isinstance(payload, dict):
        return {"outcome": "refused", "reason": "invalid_json", "records": []}
    mets = {"session": {}, "account": {}}
    for name, spec in row["fields"].items():
        scope = I["metrics"][name]["scope"]
        v = None
        if spec["op"] == "sum_and_copy":
            parts = [_ptr(payload, p) for p in spec["sum"]]
            win = _ptr(payload, spec["copy"])
            if all(_int(x) for x in parts) and _int(win) and sum(parts) > 0 and win >= 1:
                v = {spec["members"][0]: int(sum(parts)), spec["members"][1]: int(win)}
        elif spec["op"] == "percent_reset":
            pc, rs = _ptr(payload, spec["percent"]), _ptr(payload, spec["reset"])
            if _num(pc, 0, 100) and _int(rs) and now < rs <= now + spec["window"] + skew:
                v = {"usedPercent": pc, "resetsAt": iso(int(rs))}
        if v is not None:
            mets[scope][name] = v
    pv = provider_version(payload)
    recs = []
    for scope, m in mets.items():
        if not m:
            continue
        rec = {"schemaVersion": "aibox.sidebar-metrics/v1", "source": source, "harness": row["harness"], "scope": scope,
               "observedAt": iso(now), "providerVersion": pv, "metrics": m}
        if scope == "session":
            if not env.get("paneId") or env.get("tmuxServerPid") is None:
                continue
            rec["paneId"], rec["tmuxServerPid"] = env["paneId"], env["tmuxServerPid"]
        old = (existing or {}).get(scope)
        if old and _ahead(old, now, skew):
            old = None  # SB-045 (v2): a record dated beyond the tolerance is ignored as if it did not exist
        if old and old.get("metrics") == m and old.get("providerVersion") == pv and old.get("paneId") == rec.get("paneId"):
            rec["observedAt"] = old["observedAt"]  # SB-033: observedAt is the last change, never the last receipt
        recs.append(rec)
    if not recs:
        return {"outcome": "nothing", "reason": "no_mapped_field", "records": []}
    return {"outcome": "written", "reason": None, "records": recs}


def _ahead(record, now, skew):
    ts = parse_ts(record.get("observedAt", "")) if re.fullmatch(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z", str(record.get("observedAt", ""))) else None
    return ts is not None and ts > now + skew


def merge_account(existing, new, now=None, skew=5):
    """SB-045: a record of an older observation never replaces a newer one; with `now` (version 2) an existing record dated
    more than `skew` seconds after the time of receipt is ignored, so that a clock that was once ahead blocks nothing."""
    if existing and now is not None and _ahead(existing, now, skew):
        return new
    if existing and existing.get("observedAt", "") > new["observedAt"]:
        return existing
    return new


def resolve_dirs(env):
    """SB-124: the state directory of ${XDG_STATE_HOME:-$HOME/.local/state} (XDG: an empty or relative XDG_STATE_HOME is
    ignored). Returns {"state": path} or {"refused": "invalid_input"}; nothing is ever relative to the current directory."""
    xdg = env.get("XDG_STATE_HOME") or ""
    if xdg.startswith("/"):
        return {"state": xdg}
    home = env.get("HOME") or ""
    if home.startswith("/"):
        return {"state": home.rstrip("/") + "/.local/state" if home != "/" else "/.local/state"}
    return {"refused": "invalid_input"}


def sidebar_alone(rows, pane_id):
    """SB-123: True where the window of `pane_id` holds no pane other than panes with the role sidebar (a dead pane counts)."""
    me = next(r for r in rows if r["paneId"] == pane_id)
    return all(r["role"] == "sidebar" for r in rows if r["windowId"] == me["windowId"])


def tmux_arg(value):
    """tmux.argumentRule: a value that ends in `;` is written with that last character as `\\;`."""
    return value[:-1] + "\\;" if value.endswith(";") else value


# ------------------------------------------------------------------ settings and layout (SB-060 to SB-069)
def resolve_settings(I, definition):
    D = I["settings"]["defaults"]
    sb = (((definition or {}).get("customizations") or {}).get("aibox") or {}).get("workspace", {}).get("sidebar")
    out = dict(D)
    out["widthClamped"] = False
    if sb is None:
        return {"ok": True, "settings": out, "error": None}
    if not isinstance(sb, dict) or set(sb) - set(D):
        return {"ok": False, "settings": None, "error": "definition_invalid"}
    for k, v in sb.items():
        if k == "width":
            if not isinstance(v, int) or isinstance(v, bool) or v < I["layout"]["minWidth"]:
                return {"ok": False, "settings": None, "error": "definition_invalid"}
        elif not isinstance(v, bool):
            return {"ok": False, "settings": None, "error": "definition_invalid"}
        out[k] = v
    L = I["layout"]
    if out["width"] > L["maxWidth"]:
        out["width"], out["widthClamped"] = L["maxWidth"], True
    return {"ok": True, "settings": out, "error": None}


def resolve_layout(I, desired, configured, win_w, win_h):
    L = I["layout"]
    if win_w < L["refuseBelowColumns"]:
        return {"state": "refused", "width": 0, "reason": "terminal_too_narrow"}
    if win_h < L["refuseBelowRows"]:
        return {"state": "refused", "width": 0, "reason": "terminal_too_small"}
    if desired == "collapsed":
        return {"state": "collapsed", "width": L["collapsedWidth"], "reason": None}
    if win_w < L["expandAtColumns"]:
        return {"state": "collapsed", "width": L["collapsedWidth"], "reason": "auto_collapsed"}
    w = max(L["minWidth"], min(max(L["minWidth"], min(configured, L["maxWidth"])), win_w * L["maxFractionPercent"] // 100))
    return {"state": "expanded", "width": w, "reason": None}


# ------------------------------------------------------------------ snapshot (SB-070 to SB-079)
def build_snapshot(I, case):
    now, pins, settings = case["now"], case["pins"], case.get("settings") or I["settings"]["defaults"]
    rows, recs = case["panes"], case.get("records", {})
    harnesses, counts, hidden, omitted = [], {}, 0, 0
    for r in rows:
        st = derive_state(I, r, now)
        if st is None or r["harness"] not in I["harnesses"] or I["harnesses"][r["harness"]]["kind"] != "container":
            continue
        if st["state"] == "unknown" and not settings["showUnknown"]:
            hidden += 1
            continue
        if len(harnesses) >= I["cadence"]["perCollection"]["rows"]:
            omitted += 1
            continue
        h = r["harness"]
        counts[h] = counts.get(h, 0) + 1
        label = h if counts[h] == 1 else f"{h} {counts[h]}"
        pane = {"paneId": r["paneId"], "serverPid": r["serverPid"]}
        sess = recs.get("session/" + r["paneId"])
        m = {n: evaluate_metric(I, n, h, sess, pins, now, pane) for n in ("context", "usage")}
        harnesses.append({"paneId": r["paneId"], "harness": h, "label": label, "integration": I["harnesses"][h]["integration"],
                          **st, "agent": strip_controls(r.get("agent", "")), "message": strip_controls(r.get("message", ""), I["state"]["messageMax"]),
                          "metrics": m})
    accounts, seen = [], []
    for h in harnesses:
        if h["harness"] in seen:
            continue
        seen.append(h["harness"])
        rec = recs.get("account/" + h["harness"])
        accounts.append({"harness": h["harness"], **{n: evaluate_metric(I, n, h["harness"], rec, pins, now) for n in ("fiveHour", "weekly")}})
    cage = case.get("collectionAgeSeconds", 0)
    return {"schemaVersion": "aibox.sidebar-snapshot/v1", "generatedAt": iso(now),
            "collection": {"ok": case.get("collectionOk", True), "ageSeconds": cage, "stale": cage > I["freshness"]["collectionStaleSeconds"]},
            "harnesses": harnesses, "accounts": accounts, "hiddenUnknown": hidden, "omittedRows": omitted}


def redraw(I, snap, now):
    """SB-068: the last snapshot drawn again at `now` after a failed collection. Every age grows by the time since the snapshot,
    the stale flags and expiries follow the same thresholds, and a reset time that has passed ends the allowance."""
    F = I["freshness"]
    delta = max(0, now - parse_ts(snap["generatedAt"]))
    out = json.loads(json.dumps(snap))
    out["generatedAt"] = iso(now)
    c = out["collection"]
    c["ageSeconds"] += delta
    c["stale"] = c["ageSeconds"] > F["collectionStaleSeconds"]
    def metric(m):
        if m["status"] != "available":
            return m
        age = m["ageSeconds"] + delta
        if age > F["metricExpireSeconds"]:
            return {"status": "unavailable", "reason": "expired", "source": m["source"], "observedAt": None, "ageSeconds": None, "stale": False}
        m = {**m, "ageSeconds": age, "stale": age > F["metricStaleSeconds"]}
        if "resetsInSeconds" in m["value"]:
            left = m["value"]["resetsInSeconds"] - delta
            if left <= 0:
                return {"status": "unavailable", "reason": "window_reset", "source": m["source"], "observedAt": None, "ageSeconds": None, "stale": False}
            m["value"] = {**m["value"], "resetsInSeconds": left}
        return m
    for h in out["harnesses"]:
        if h["ageSeconds"] is not None:
            h["ageSeconds"] += delta
            h["stale"] = h["state"] == "working" and h["ageSeconds"] > F["workingStaleSeconds"]
            if h["stale"]:
                h["reason"] = "stale_working"
        h["metrics"] = {k: metric(v) for k, v in h["metrics"].items()}
    for a in out["accounts"]:
        for k in ("fiveHour", "weekly"):
            a[k] = metric(a[k])
    return out


# ------------------------------------------------------------------ render (SB-080 to SB-089)
SGR = {"working": "36", "waiting_for_user": "33", "done": "32", "error": "31", "idle": "", "stopped": "2", "unknown": "2"}


def _paint(text, code, color):
    return f"\x1b[{code}m{text}\x1b[0m" if color and code else text


def _metric_text(I, name, m):
    lab = I["metrics"][name]["label"]
    if m["status"] == "unavailable":
        return f"{lab} unavailable ({m['reason']})"
    v = m["value"]
    if name == "context":
        t = f"{fmt_tokens(v['usedTokens'])}/{fmt_tokens(v['windowTokens'])} {v['usedPercent']}%"
    else:
        t = f"{v['usedPercent']}% resets in {fmt_reset(v['resetsInSeconds'])}"
    return f"{lab} {t}" + (f" stale {fmt_age(m['ageSeconds'])}" if m["stale"] else "")


def _metric_lines(I, names, ms, w):
    """Two unavailable metrics with one reason share one line (SB-084)."""
    a, b = ms[names[0]], ms[names[1]]
    if a["status"] == b["status"] == "unavailable" and a["reason"] == b["reason"]:
        la, lb = I["metrics"][names[0]]["label"], I["metrics"][names[1]]["label"]
        return wrap(f"{la}, {lb} unavailable ({a['reason']})", w, "  ", "    ")
    out = []
    for n in names:
        out += wrap(_metric_text(I, n, ms[n]), w, "  ", "    ")
    return out


def _fit(header, body, h, starts, selected):
    """The header never scrolls (SB-084). Where the body does not fit, it shows h-2 lines from the offset that keeps the
    selected row visible, and the last line counts the lines not shown."""
    if len(body) + 1 <= h:
        return [header] + body
    avail = max(0, h - 2)
    off = starts[selected] if starts and starts[selected] >= avail else 0
    hidden = len(body) - avail
    return [header] + body[off: off + avail] + ([("…", hidden)] if h >= 2 else [])


def render(I, snap, w, h, color=False, selected=0):
    """Returns the list of lines (SB-080 to SB-089); `plain` text where color is false."""
    S = I["state"]["states"]
    hs = snap["harnesses"]
    coll = snap["collection"]
    if w < I["layout"]["collapsedWidth"]:
        # SB-084 (version 2): below the strip every line is cut to the width and no colour is written, the header stays first
        return [cut(l, w) for l in render(I, snap, I["layout"]["collapsedWidth"] + 16, h, False, selected)]
    if w == I["layout"]["collapsedWidth"]:
        head = _paint("HS!" if coll["stale"] else "HS", "1", color)
        rows = []
        for x in hs:
            t = S[x["state"]]["glyph"] + I["harnesses"][x["harness"]]["abbr"] + ("!" if x["stale"] else "")
            rows.append(_paint(t, SGR[x["state"]], color))
        if not hs:
            rows = ["--"]
        if h <= 1:
            return [head][:h]
        if len(rows) > h - 1:
            keep = max(0, h - 2)
            rows = rows[:keep] + [cut(f"+{len(rows) - keep}", w)]
        return [head] + rows
    body, starts = [], []
    head = "Harnesses" + (f" stale {fmt_age(coll['ageSeconds'])}" if coll["stale"] else "")
    head = _paint(cut(head, w), "1", color)
    if not hs:
        body += wrap("no harness panes", w, "", "")
    for i, x in enumerate(hs):
        starts.append(len(body))
        sel = ">" if i == selected else " "
        st = S[x["state"]]
        l1 = cut(f"{sel}{st['glyph']} {x['label']} {st['label']}", w)
        body.append(_paint(l1, "2" if x["stale"] else SGR[x["state"]], color))
        if x["stale"]:
            age = f"no signal {fmt_age(x['ageSeconds'])}"
        else:
            age = f"{fmt_age(x['ageSeconds'])} ago" if x["ageSeconds"] is not None else I["state"]["reasonText"][x["reason"]]
        l2 = age + (f", {x['agent']}" if x["agent"] else "")
        body += wrap(l2, w, "  ", "    ")
        if x["state"] == "waiting_for_user" and x["message"]:
            body += wrap('"' + x["message"] + '"', w, "  ", "    ")
        body += _metric_lines(I, ("context", "usage"), x["metrics"], w)
    if snap["hiddenUnknown"]:
        body += wrap(f"+{snap['hiddenUnknown']} unknown hidden", w, "", "")
    if snap["omittedRows"]:
        body += wrap(f"+{snap['omittedRows']} panes not listed", w, "", "")
    if snap["accounts"]:
        body.append("")
        body.append(_paint(cut("Accounts (all panes)", w), "1", color))
        for a in snap["accounts"]:
            body.append(cut(a["harness"], w))
            body += _metric_lines(I, ("fiveHour", "weekly"), a, w)
    out = _fit(head, body, h, starts, selected if hs else 0)
    return [cut(f"… +{l[1]} more", w) if isinstance(l, tuple) else l for l in out]


# ------------------------------------------------------------------ keys (SB-054)
def used_keys(tw_root):
    used = set()
    for f in ("default", "theme"):
        for b in json.loads((tw_root / f"fixtures/keymap/{f}.json").read_text()):
            used.add((b["table"], b["key"]))
    for p in json.loads((tw_root / "fixtures/keymap/plugin-owned.json").read_text())["plugins"]:
        for t, k in p["bindings"] + p.get("collides", []):
            used.add((t, k))
    for line in json.loads((tw_root / "fixtures/render/tmux-default-bindings.json").read_text())["lines"]:
        f = line.split()
        if not f or f[0] != "bind-key":
            continue
        table, i = "prefix", 1
        while i < len(f) and f[i].startswith("-"):
            if f[i] == "-T" and i + 1 < len(f):
                table, i = f[i + 1], i + 1
            elif f[i] == "-n":
                table = "root"
            i += 1
        if i < len(f):
            used.add((table, f[i]))
    used.add(("prefix", "L"))  # the layout chooser key of TW-073 (default)
    return used


# ------------------------------------------------------------------ listing (SB-020)
def parse_listing(I, text):
    """Parse the output of tmux list-panes -s -F (tmux.listPanes.format). Lines with another field count are dropped."""
    names = I["tmux"]["listPanes"]["fields"]
    rows, dropped = [], 0
    for line in text.split("\n"):
        if line == "":
            continue
        f = line.split("\t")
        if len(f) != len(names) or not re.fullmatch(r"%[0-9]+", f[0]):
            dropped += 1
            continue
        r = dict(zip(names, f))
        for k in ("windowWidth", "windowHeight", "serverPid"):
            r[k] = int(r[k]) if re.fullmatch(r"[0-9]{1,9}", r[k]) else 0
        r["dead"] = 1 if r["dead"] == "1" else 0
        rows.append(r)
    return {"rows": rows, "dropped": dropped}
