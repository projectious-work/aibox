"""The fake third-party tools of the offline journeys (journeys.md, offline kind): ONE Python program, installed under the name of
every tool. Each call is logged as one JSON line (argument vector, complete environment, working directory, standard input target,
session and process group, resource limits, the attempted socket calls) and answered from `<dir>/.behavior.json`:

    {"<tool>": {"expect": [[argv...], ...] | null, "mode": "ok|fail|timeout|ignore_term|fork|truncated|flood|inet|io_uring|x32",
                "stdout": "text", "png": bool, "docs": {"<stem>": "ok|fail|timeout|damaged"}, "fls": "text"}}

A call whose argument vector is not in `expect` is a VIOLATION (written to `.violations.jsonl`, exit 99): "a fake that receives an
argument vector outside its case fails the journey". The fake is copied, not imported, so it has no access to the suite."""

SOURCE = r'''
import ctypes, json, os, resource, signal, socket, subprocess, sys, time

HERE = os.path.dirname(os.path.abspath(__file__))
NAME = os.path.basename(sys.argv[0])
ARGV = sys.argv[1:]
PNG = bytes.fromhex("89504e470d0a1a0a0000000d4948445200000001000000010806000000" "1f15c4890000000d49444154789c6360000002000001e221bc330000000049454e44ae426082")
PDF = b"%PDF-1.5\n1 0 obj\n<< /Type /Catalog >>\nendobj\ntrailer\n<< /Root 1 0 R >>\n%%EOF\n"


def beh():
    try:
        return json.load(open(os.path.join(HERE, ".behavior.json"))).get(NAME, {})
    except (OSError, ValueError):
        return {}


def append(fn, rec):
    with open(os.path.join(HERE, fn), "a") as fh:
        fh.write(json.dumps(rec) + "\n")


def errno_of(fn):
    try:
        fn()
        return 0
    except OSError as exc:
        return exc.errno or -1


def syscall_sock(nr, domain):
    libc = ctypes.CDLL(None, use_errno=True)
    r = libc.syscall(nr, domain, 1, 0)
    if r >= 0:
        os.close(r)
        return 0
    return ctypes.get_errno()


def limits():
    return {k: resource.getrlimit(getattr(resource, k))[0] for k in ("RLIMIT_AS", "RLIMIT_CPU", "RLIMIT_FSIZE", "RLIMIT_NOFILE", "RLIMIT_CORE")}


def status_field(name):
    try:
        for ln in open("/proc/self/status"):
            if ln.startswith(name + ":"):
                return ln.split(":", 1)[1].strip()
    except OSError:
        pass
    return None


def ancestors():
    out, pid = [], os.getppid()
    for _ in range(6):
        try:
            comm = open("/proc/%d/comm" % pid).read().strip()
            pp = int(open("/proc/%d/stat" % pid).read().rsplit(")", 1)[1].split()[1])
        except (OSError, ValueError, IndexError):
            break
        out.append(comm)
        if pp <= 1:
            break
        pid = pp
    return out


b = beh()
mode = b.get("mode", "ok")
try:
    stdin_target = os.readlink("/proc/self/fd/0")
except OSError:
    stdin_target = None
rec = {"name": NAME, "argv": ARGV, "env": dict(os.environ), "cwd": os.getcwd(), "stdin": stdin_target, "pid": os.getpid(), "ppid": os.getppid(),
       "sid": os.getsid(0), "pgid": os.getpgid(0), "limits": limits(), "nonewprivs": status_field("NoNewPrivs"), "seccomp": status_field("Seccomp"), "seccompFilters": status_field("Seccomp_filters"),
       "t": time.time(), "mode": mode, "anc": ancestors()}
exp = b.get("expect")
if exp is not None and [NAME] + ARGV not in exp and ARGV not in exp:
    rec["violation"] = True
    append(".violations.jsonl", rec)
    append(".log.jsonl", rec)
    sys.stderr.write("fake %s: argument vector outside the case\n" % NAME)
    sys.exit(99)
# the socket attempts of a hostile renderer
if mode in ("inet", "io_uring", "x32", "net"):
    rec["inet"] = errno_of(lambda: socket.socket(socket.AF_INET, socket.SOCK_STREAM))
    rec["unix"] = errno_of(lambda: socket.socket(socket.AF_UNIX, socket.SOCK_STREAM))
    if mode in ("io_uring", "net"):
        libc = ctypes.CDLL(None, use_errno=True)
        r = libc.syscall(425, 4, ctypes.c_void_p(0))
        rec["io_uring"] = 0 if r >= 0 else ctypes.get_errno()
    if mode in ("x32", "net"):
        rec["x32"] = syscall_sock(0x40000000 | 41, 2)
if NAME in ("tmux", "less", "aibox-copy") and stdin_target is not None and not stdin_target.startswith("/dev/null") and not os.isatty(0):
    data = sys.stdin.buffer.read()
    rec["stdinBytes"] = len(data)
    rec["stdinText"] = data[:200000].decode("utf-8", "replace")
append(".log.jsonl", rec)
if b.get("rc"):
    sys.exit(b["rc"])


def out_path():
    for i, a in enumerate(ARGV):
        if a in ("-o", "--output") and i + 1 < len(ARGV):
            return ARGV[i + 1]
        if a.startswith("-sOutputFile="):
            return a.split("=", 1)[1]
    return ARGV[-1] if ARGV else None


def write_png():
    p = out_path()
    if NAME == "pdftoppm":
        p = ARGV[-1] + ".png"
    if p and p.startswith("/"):
        with open(p, "wb") as fh:
            fh.write(PNG)


def sleep_forever(fork=False):
    if fork:
        child = subprocess.Popen(["/bin/sleep", "60"])
        append(".children.jsonl", {"name": NAME, "child": child.pid, "pid": os.getpid()})
    if mode == "ignore_term":
        signal.signal(signal.SIGTERM, signal.SIG_IGN)
    time.sleep(60)


if NAME in ("latexmk", "lualatex", "pdflatex", "xelatex", "tectonic"):
    outdir = None
    for i, a in enumerate(ARGV):
        if a.startswith("-outdir="):
            outdir = a.split("=", 1)[1]
        if a == "--outdir" and i + 1 < len(ARGV):
            outdir = ARGV[i + 1]
    src = ARGV[-1] if ARGV else ""
    stem = os.path.basename(src)[:-4] if src.endswith(".tex") else os.path.basename(src)
    dmode = (b.get("docs") or {}).get(stem, "ok")
    delay = (b.get("delays") or {}).get(stem, b.get("delay", 0))
    try:
        nprev = len(open(os.path.join(HERE, ".builds.jsonl")).read().splitlines())
    except OSError:
        nprev = 0
    seq = b.get("seq")
    if seq:
        ent = seq[min(nprev, len(seq) - 1)]
        dmode, delay = ent.get("mode", dmode), ent.get("delay", delay)
    rec2 = dict(rec, stem=stem, docmode=dmode, n=nprev)
    append(".builds.jsonl", rec2)
    if delay:
        time.sleep(delay)
    if dmode == "timeout":
        sleep_forever(fork=True)
    if dmode == "ignore_term":
        sleep_forever()
    if outdir:
        os.makedirs(outdir, exist_ok=True)
        if dmode != "fail":
            with open(os.path.join(outdir, stem + ".pdf"), "wb") as fh:
                fh.write(b"%PDF-1.5\nbroken\n" if dmode == "damaged" else PDF + ("%% build %d\n" % nprev).encode())
        with open(os.path.join(outdir, stem + ".log"), "w") as fh:
            fh.write(("! TeX error in %s.tex line 3\n" % stem) if dmode == "fail" else "This is fake TeX, no error\n")
        if b.get("fls") is not None:
            with open(os.path.join(outdir, stem + ".fls"), "w") as fh:
                fh.write(b["fls"])
    if b.get("spam"):
        for i in range(b["spam"]):
            sys.stdout.write("line %07d %s\n" % (i, "x" * 48))
        sys.stdout.flush()
    sys.stdout.write("fake %s build of %s: %s\n" % (NAME, stem, dmode))
    sys.exit(1 if dmode == "fail" else 0)

if mode == "fail":
    sys.stderr.write("fake %s fails\n" % NAME)
    sys.exit(3)
if mode in ("timeout", "fork"):
    sleep_forever(fork=True)
if mode == "ignore_term":
    sleep_forever()
if b.get("png"):
    write_png()
text = b.get("stdout", "fake %s output\n" % NAME)
if b.get("stdout_hex") is not None:
    sys.stdout.buffer.write(bytes.fromhex(b["stdout_hex"]))
    sys.stdout.buffer.flush()
    sys.exit(0)
if mode == "flood":
    chunk = b"x" * 65536 + b"\n"
    try:
        for _ in range(160):
            sys.stdout.buffer.write(chunk)
            sys.stdout.buffer.flush()
    except OSError:
        pass
    sys.exit(0)
if mode == "truncated":
    text = "line\n" * 5000
sys.stdout.write(text)
if NAME == "tmux":
    pass
sys.exit(0)
'''
