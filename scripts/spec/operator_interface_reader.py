"""Reference reader of the aibox log source and the entry processing order of operator-interface@v1 (readLogs)."""
# reference reader of the aibox log source (readLogs.sources.aibox); used by the fixture generator and by the validator
import json, re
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
def read_window(files_newest_first_text, current, tail, since, validator=None):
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
        t = process_line(ln)
        out.append({'text': t, 'timestamp': o['timestamp'], 'event': o['event'], 'line': ln})
    return {'entries': out, 'truncated': truncated, 'skipped': skipped}

def process_line(raw):
    t = redact(raw); t = controls(t); t = redact(t); t = t[:4096]; return redact(t)
