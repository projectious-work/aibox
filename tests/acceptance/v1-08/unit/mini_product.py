#!/usr/bin/env python3
"""A minimal stand-in for aibox used only by the mutation tests. MINI_MODE selects the defect.

It reads --policy and --project, runs its few child calls through the policy's executables (the
fakes), and exits like a product would. Nothing here is a model of the real product."""
import json, os, subprocess, sys

mode = os.environ.get("MINI_MODE", "good")
a = sys.argv[1:]
def opt(n, d=None):
    return a[a.index(n) + 1] if n in a else d
pol = json.load(open(opt("--policy")))
rt, dc = pol["executables"]["runtime"], pol["executables"]["devcontainer"]
root = opt("--project")
C1 = "c1" * 32
FOREIGN = "ab" * 32
def docker(*x): subprocess.run([rt, *x], capture_output=True)
cmd = a[0]
def usage(m):
    sys.stderr.write("aibox: usage_error: " + m + "\n"); sys.exit(2)
if cmd == "remove":
    if "--yes" in a and (opt("--resource-id") is None or opt("--expected-input-digest") is None):
        if mode != "yes_accepted":
            usage("--yes needs --resource-id and --expected-input-digest")
    if mode == "rm_other":
        docker("rm", FOREIGN)
    else:
        docker("stop", "--time", "10", C1); docker("rm", C1)
    if mode == "compose_down":
        docker("compose", "down")
    if mode == "purge_wrong":
        docker("volume", "rm", "aibox-home-" + "1" * 52)
    if mode == "hook":
        open(os.path.join(root, "pwn"), "w").write("x")
    print(json.dumps({"outcome": "succeeded"}))
elif cmd == "up":
    argv = [dc, "up", "--workspace-folder", root, "--config", os.path.join(root, ".devcontainer", "devcontainer.json"), "--docker-path", rt]
    if mode != "no_compose_path":
        argv += ["--docker-compose-path", os.path.join(os.path.dirname(rt), "compose")]
    argv += ["--frozen-lockfile"]
    subprocess.run(argv, capture_output=True, cwd=root)
    print(json.dumps({"outcome": "succeeded"}))
elif cmd == "build":
    # logging required but unavailable
    if mode != "no_record_check":
        sys.stderr.write("aibox: operation_record_unavailable\n")
        print(json.dumps({"outcome": "refused", "error": {"code": "operation_record_unavailable"}}))
        sys.exit(5)
    subprocess.run([dc, "build", "--workspace-folder", root], capture_output=True, cwd=root)
    print(json.dumps({"outcome": "succeeded"}))
