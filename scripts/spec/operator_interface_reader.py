"""Reference reader of the aibox log source and the entry processing order of operator-interface@v1 (readLogs)."""
# reference reader of the aibox log source (readLogs.sources.aibox); used by the fixture generator and by the validator
import json, re, unicodedata
SHAPES = [r'gh[pousr]_[A-Za-z0-9]{36,}', r'github_pat_[A-Za-z0-9_]{22,}', r'sk-[A-Za-z0-9_-]{20,}', r'AKIA[0-9A-Z]{16}', r'-----BEGIN [A-Z ]*PRIVATE KEY-----', r'(?i)bearer [A-Za-z0-9._~+/-]{16,}=*']
def redact(s):
    for p in SHAPES: s = re.sub(p, '[redacted]', s)
    return s
def controls(s):
    s = re.sub(r'\x1b\[[0-9;?]*[ -/]*[@-~]', '', s); s = re.sub(r'\x1b\][^\x07\x1b]*(\x07|\x1b\\)', '', s)
    return re.sub(r'[\x00-\x1f\x7f]', ' ', s)
REQ = ['schemaVersion', 'timestamp', 'severity', 'event', 'component', 'requestId', 'sequence']
def whole(line, validator=None):
    try: o = json.loads(line)
    except Exception: return None
    if not isinstance(o, dict): return None
    if validator is not None:
        if list(validator.iter_errors(o)): return None
    elif not all(k in o for k in REQ): return None
    return o
def read_window(files_newest_first_text, current, tail, since, validator=None, format_step=False):
    # files given newest first (aibox.log, aibox.log.1, ...)
    evs = []; skipped = 0
    for txt in reversed(files_newest_first_text):          # oldest file first
        parts = txt.split('\n')
        last = parts.pop()                                   # text after the final LF
        lines = parts + ([last] if last != '' else [])
        for i, ln in enumerate(lines):
            terminated = not (i == len(lines) - 1 and last != '')
            o = whole(ln, validator) if terminated else None
            if o is None: skipped += 1; continue
            if o['requestId'] == current: continue
            if since and o['timestamp'] < since: continue
            evs.append((ln, o))
    truncated = len(evs) > tail
    sel = evs[-tail:]
    out = []
    for ln, o in sel:
        t = process_line(ln, format_step)
        out.append({'text': t, 'timestamp': o['timestamp'], 'event': o['event'], 'line': ln})
    return {'entries': out, 'truncated': truncated, 'skipped': skipped}

def redact_split(s):
    """operator-interface@v6, first step: redact a secret that escape sequences, Cc or Cf characters split."""
    esc = re.compile(r'\x1b\[[0-9;?]*[ -/]*[@-~]|\x1b\][^\x07\x1b]*(\x07|\x1b\\)')
    hidden = {i for m in esc.finditer(s) for i in range(*m.span())}
    keep = [i for i, c in enumerate(s) if i not in hidden and unicodedata.category(c) not in ('Cc', 'Cf')]
    copy = ''.join(s[i] for i in keep)
    spans = sorted((keep[m.start()], keep[m.end() - 1] + 1) for p in SHAPES for m in re.finditer(p, copy))
    out, last = [], 0
    for a, b in spans:
        if a >= last: out += [s[last:a], '[redacted]']
        last = max(last, b)
    return ''.join(out) + s[last:]

def process_line(raw, format_step=False):
    if format_step: raw = redact_split(raw)
    t = redact(raw); t = controls(t); t = redact(t); t = t[:4096]; return redact(t)
