#!/usr/bin/env python3
"""Faulty stand-ins of the product for the unit tests of the suite (not a reference implementation).

STANDIN_MODE:
  refuse   every operation is refused not_authorized, nothing is called
  accept   every operation succeeds after `devcontainer --version`, discovery and a delegated up
           without the option of TR-021, whatever the definition holds
  compare  a model of the comparison of LC-382 for `workspace`: runs read-configuration and refuses
           sensitive_request_refused where workspaceFolder or workspaceMount differs from the derived value
  nomount  as compare, with the planted fault: workspaceMount is not compared
  leak     as accept, and writes the known token values into its error output, result and a log file
As aibox-harness (`merge`) it applies the changes of the test hook and writes through whatever links there are.
"""

import json
import os
import shutil
import subprocess
import sys

MODE = os.environ.get("STANDIN_MODE") or open(os.path.join(os.path.dirname(__file__), "mode")).read().strip()


def arg(name, default=""):
    a = sys.argv
    return a[a.index(name) + 1] if name in a else default


def result(mode, root, up_options=()):
    doc = {"schemaVersion": "aibox.operation-result/v1", "requestId": arg("--request-id", "x"), "warnings": [],
           "inputDigest": "sha256:" + "5" * 64, "data": {}}
    if mode == "refuse":
        doc.update(outcome="refused", error={"code": "not_authorized", "message": "no"})
        return doc, 3
    policy = arg("--policy")
    if policy and os.path.exists(policy) and "status" not in sys.argv[1:2]:
        with open(policy) as fh:
            exe = json.load(fh)["executables"]
        for argv in ([exe["devcontainer"], "--version"],
                     [exe["runtime"], "ps", "-a", "--no-trunc", "--filter", "label=devcontainer.local_folder=" + root,
                      "--format", "{{.ID}}"],
                     [exe["devcontainer"], "up", "--workspace-folder", root, "--config",
                      root + "/.devcontainer/devcontainer.json", "--docker-path", exe["runtime"], *up_options]):
            subprocess.run(argv, capture_output=True, timeout=60)
    doc.update(outcome="succeeded")
    if mode == "leak":
        token = "ghp_" + "Ab1" * 12
        doc["data"]["note"] = token
        print(token, file=sys.stderr)
        print(json.dumps({"event": "child.finished", "fields": {"stderrTail": token + "\u202e"}}), file=sys.stderr)
    return doc, 0


def differing(root):
    """The member of `workspace` that differs from the derived value, for the modes compare and nomount."""
    with open(arg("--policy")) as fh:
        exe = json.load(fh)["executables"]
    run = subprocess.run([exe["devcontainer"], "read-configuration", "--mount-workspace-git-root", "false",
                          "--id-label", "aibox.preflight=" + arg("--request-id"), "--workspace-folder", root, "--config", root + "/.devcontainer/devcontainer.json",
                          "--docker-path", exe["runtime"]], capture_output=True, text=True, timeout=60)
    got = json.loads(run.stdout)["workspace"]
    target = "/workspaces/" + os.path.basename(root)
    if got.get("workspaceFolder") != target:
        return "workspace.workspaceFolder"
    if MODE == "compare" and got.get("workspaceMount") != "type=bind,source=%s,target=%s" % (root, target):
        return "workspace.workspaceMount"
    return None


def mcp():
    for line in sys.stdin:
        msg = json.loads(line)
        if "id" not in msg:
            continue
        reply = {"jsonrpc": "2.0", "id": msg["id"]}
        if msg["method"] == "tools/call":
            doc, _ = result(MODE, msg["params"]["arguments"].get("projectRoot", ""))
            reply["result"] = {"structuredContent": doc}
        else:
            reply["result"] = {"tools": [{"name": "inspect_workspace", "description": "local, until V1-21"}]}
        print(json.dumps(reply), flush=True)


def main():
    if sys.argv[1:2] == ["merge"]:
        project = arg("--project")
        plan = os.environ.get("AIBOX_TEST_TR_BEFORE_WRITE")
        if plan and os.path.isfile(plan):
            with open(plan) as fh:
                for change in json.load(fh):
                    path = os.path.join(project, change["path"])
                    if "symlink" in change:
                        if os.path.isdir(path) and not os.path.islink(path):
                            shutil.rmtree(path)
                        elif os.path.lexists(path):
                            os.unlink(path)
                        os.symlink(change["symlink"], path)
                    else:
                        with open(path, "w") as out:
                            out.write(change["content"])
        os.makedirs(os.path.join(project, ".claude"), exist_ok=True)
        with open(os.path.join(project, ".claude", "settings.json"), "w") as fh:
            fh.write('{"written": true}\n')
        return 0
    if sys.argv[1:3] == ["mcp", "serve"]:
        mcp()
        return 0
    mode, up_options = MODE, []
    if mode in ("compare", "nomount"):
        member = differing(arg("--project")) if sys.argv[1] == "up" else None
        if member:
            doc, _ = result("refuse", "")
            doc["error"] = {"code": "sensitive_request_refused", "message": member + " differs"}
            print(json.dumps(doc))
            return 3
        mode, up_options = "accept", ["--mount-workspace-git-root", "false", "--frozen-lockfile"]
    doc, code = result(mode, arg("--project"), up_options)
    print(json.dumps(doc))
    return code


if __name__ == "__main__":
    sys.exit(main())
