"""Reference model of harness-sidebar@v1 (roadmap V1-17), standard library only.

It computes the goldens of spec/harness-sidebar/v1/fixtures from the constants of interfaces.json. A test track may
compare an implementation with the goldens without reading this file. Time is always an explicit `now` (Unix
seconds); nothing here reads a clock, a file of the host or the network.
"""
import json
import math
import re
import unicodedata
from datetime import datetime, timezone

from spec_paths import HARNESS_SIDEBAR as ROOT


def load():
    return json.loads((ROOT / "interfaces.json").read_text())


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
    return int(math.floor(x + 0.5))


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
    if row.get("command") in S["shellCommands"] and not (ts is not None and 0 <= now - ts < S["stoppedGraceSeconds"]):
        return {**base, "state": "stopped", "reason": "process_exited"}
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
    return isinstance(v, int) and not isinstance(v, bool) and 0 <= v <= 10**12


def evaluate_metric(I, name, harness, record, pins, now, pane=None):
    """Returns the metric object of schemas/sidebar-snapshot.schema.json."""
    M = I["metrics"][name]
    src = I["harnesses"][harness]["metricsSource"]
    row = I["sources"].get(src) if src else None
    un = lambda reason: {"status": "unavailable", "reason": reason, "source": src, "observedAt": None, "ageSeconds": None, "stale": False}
    if row is None or name not in row["provides"]:
        return {**un("no_source"), "source": None}
    if pins.get(src) != "verified":
        return un("source_not_qualified")
    if record is None:
        return un("not_configured")
    ok = (isinstance(record, dict) and record.get("schemaVersion") == "aibox.sidebar-metrics/v1" and record.get("source") == src
          and record.get("harness") == harness and record.get("scope") == M["scope"] and isinstance(record.get("metrics"), dict)
          and re.fullmatch(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z", str(record.get("observedAt", ""))))
    if ok and M["scope"] == "session":
        ok = pane is not None and record.get("paneId") == pane["paneId"] and record.get("tmuxServerPid") == pane["serverPid"]
        if not ok:
            return un("not_configured")
    if not ok:
        return un("invalid_record")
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
    elif name == "usage":
        if not (isinstance(v, dict) and _int(v.get("totalTokens"))):
            return un("invalid_record")
        value = {"totalTokens": v["totalTokens"]}
    else:
        if not (isinstance(v, dict) and _num(v.get("usedPercent"), 0, 100)
                and re.fullmatch(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z", str(v.get("resetsAt", "")))):
            return un("invalid_record")
        rs = parse_ts(v["resetsAt"])
        if rs <= now:
            return un("window_reset")
        value = {"usedPercent": min(100, pct(v["usedPercent"])), "resetsAt": v["resetsAt"], "resetsInSeconds": rs - now}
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


def ingest(I, source, payload, env, now):
    """env: paneId, tmuxServerPid (parsed from TMUX_PANE and TMUX). Returns {"records": [...], "outcome", "reason"}."""
    row = I["sources"][source]
    if not isinstance(payload, dict):
        return {"outcome": "refused", "reason": "invalid_json", "records": []}
    mets = {"session": {}, "account": {}}
    for name, spec in row["fields"].items():
        scope = I["metrics"][name]["scope"]
        v = None
        if spec["op"] == "sum_and_copy":
            parts = [_ptr(payload, p) for p in spec["sum"]]
            win = _ptr(payload, spec["copy"])
            if all(_int(x) for x in parts) and _int(win):
                v = {spec["members"][0]: sum(parts), spec["members"][1]: win}
        elif spec["op"] == "sum":
            parts = [_ptr(payload, p) for p in spec["paths"]]
            if all(_int(x) for x in parts):
                v = {spec["member"]: sum(parts)}
        elif spec["op"] == "percent_reset":
            pc, rs = _ptr(payload, spec["percent"]), _ptr(payload, spec["reset"])
            if _num(pc, 0, 100) and _int(rs):
                v = {"usedPercent": pc, "resetsAt": iso(rs)}
        if v is not None:
            mets[scope][name] = v
    recs = []
    for scope, m in mets.items():
        if not m:
            continue
        rec = {"schemaVersion": "aibox.sidebar-metrics/v1", "source": source, "harness": row["harness"], "scope": scope,
               "observedAt": iso(now), "metrics": m}
        if scope == "session":
            if not env.get("paneId") or env.get("tmuxServerPid") is None:
                continue
            rec["paneId"], rec["tmuxServerPid"] = env["paneId"], env["tmuxServerPid"]
        recs.append(rec)
    if not recs:
        return {"outcome": "nothing", "reason": "no_mapped_field", "records": []}
    return {"outcome": "written", "reason": None, "records": recs}


def merge_account(existing, new):
    """SB-045: a record of an older observation never replaces a newer one."""
    if existing and existing.get("observedAt", "") > new["observedAt"]:
        return existing
    return new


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
            "collection": {"ok": True, "ageSeconds": cage, "stale": cage > I["freshness"]["collectionStaleSeconds"]},
            "harnesses": harnesses, "accounts": accounts, "hiddenUnknown": hidden, "omittedRows": omitted}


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
    elif name == "usage":
        t = f"{fmt_tokens(v['totalTokens'])} tok"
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


def render(I, snap, w, h, color=False, selected=0):
    """Returns the list of lines (SB-080 to SB-089); `plain` text where color is false."""
    S = I["state"]["states"]
    hs = snap["harnesses"]
    if w == I["layout"]["collapsedWidth"]:
        lines = [f"{S[x['state']]['glyph']} {I['harnesses'][x['harness']]['abbr']}" for x in hs]
        lines = [_paint(l, SGR[x["state"]], color) for l, x in zip(lines, hs)]
        if len(lines) > h:
            lines = lines[: h - 1] + [cut(f"+{len(lines) - (h - 1)}", w)]
        return lines
    out, starts = [], []
    head = "Harnesses" + (" stale" if snap["collection"]["stale"] else "")
    out.append(_paint(cut(head, w), "1", color))
    if not hs:
        out += wrap("no harness panes", w, "", "")
    for i, x in enumerate(hs):
        starts.append(len(out))
        sel = ">" if i == selected else " "
        st = S[x["state"]]
        l1 = f"{sel}{st['glyph']} {x['label']} {st['label']}"
        l1 = cut(l1, w)
        out.append(_paint(l1, "2" if x["stale"] else SGR[x["state"]], color))
        age = f"{fmt_age(x['ageSeconds'])} ago" if x["ageSeconds"] is not None else I["state"]["reasonText"][x["reason"]]
        l2 = ("stale " if x["stale"] else "") + age + (f", {x['agent']}" if x["agent"] else "")
        out += wrap(l2, w, "  ", "    ")
        if x["state"] == "waiting_for_user" and x["message"]:
            out += wrap('"' + x["message"] + '"', w, "  ", "    ")
        out += _metric_lines(I, ("context", "usage"), x["metrics"], w)
    if snap["hiddenUnknown"]:
        out += wrap(f"+{snap['hiddenUnknown']} unknown hidden", w, "", "")
    if snap["omittedRows"]:
        out += wrap(f"+{snap['omittedRows']} panes not listed", w, "", "")
    if snap["accounts"]:
        out.append("")
        out.append(_paint(cut("Accounts (all panes)", w), "1", color))
        for a in snap["accounts"]:
            out.append(cut(a["harness"], w))
            out += _metric_lines(I, ("fiveHour", "weekly"), a, w)
    if len(out) > h:
        off = starts[selected] if hs and starts and starts[selected] >= h - 1 else 0
        rest = len(out) - off - (h - 1)
        out = out[off: off + h - 1] + ([cut(f"… +{rest} more", w)] if rest > 0 else [])
    return out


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
        if len(f) > 3:
            used.add((f[2], f[3]))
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
