"""Test support: a conforming fake repository (examples, recipe pages) and a fake aibox.

Nothing here is the contract. It is a minimal artifact that satisfies the checks of the
offline journeys, so that the harness can be run end to end without an implementation and
mutated to prove that each check can fail.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

SUITE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(SUITE))

from v107.contract import CONTRACT, REPO  # noqa: E402

TITLES = {"when_to_use": "When to use", "do_not_use_when": "Do not use when", "risk": "Risk",
          "visibility": "Visibility", "prerequisites": "Prerequisites", "review_card": "Review card",
          "configuration": "Configuration", "run": "Run", "failure_behavior": "Failure behavior",
          "cleanup": "Cleanup", "rotation": "Rotation", "revocation": "Revocation",
          "platform_support": "Platform support", "evidence": "Evidence"}

COMMON = ("Approval is a decision of the human operator outside the repository. A checked-in devcontainer.json, a "
          "Feature, a lifecycle hook or a request from inside the container cannot grant it, and a change of any "
          "input of the review card needs a new review. A request that inspect classifies as sensitive must not be "
          "approved without review. The delivered credential is a work-scoped credential that grants no access to the "
          "daemon host, and a credential that would grant it is not approvable.")
UNTESTED = ("Qualified: linux/amd64 with Docker. Untested: Docker Desktop on macOS, Podman, linux/arm64 and a remote daemon.")
CLEANUP = ("After a normal stop the container remains on the host. After a failed start no container remains. After "
           "removal the container is gone; the image and the home volume stay on the host.")

PER_MODE_TEXT = {
    "no-secret": "No credential is delivered.",
    "persistent-home": ("A credential that you establish inside the container stays in the named home after removal of "
                        "the container, and the home is not a host secret transfer. Moving a host auth directory needs "
                        "an explicit scoped migration. The entire home volume is sensitive data; its backups are "
                        "sensitive too. The owner and mode of $HOME and of the credential file are recorded; restrict "
                        "provider credential files to the container user."),
    "file-bind": ("Bind one named file with readonly. Prefer the target /run/secrets/<NAME>. A target inside the named "
                  "home volume makes Docker create root-owned stub directories and a stub file that persist in the "
                  "volume. Check target user access and the provider's permission rules. Give the real path and check "
                  "test ! -L <path>, because Docker follows a symlink in a bind source; aibox does not check it. The "
                  "file stays owned by the host user and is not removed by aibox cleanup. A bind source is resolved on "
                  "the daemon host; with a remote daemon the source is on another machine, and a remote daemon is "
                  "untested. With the custom-user example, target path, owner and mode follow containerUser. The "
                  "target is owned by the host user."),
    "agent-socket": ("Mount exactly one agent socket and set only SSH_AUTH_SOCK to /run/host-agent.sock. No private key "
                     "is copied into the container. Use a dedicated work key held with ssh-add -c, or a "
                     "destination-constrained key. A process with socket access can act as the user while connected. "
                     "No runtime socket such as docker.sock is mounted. A bind source is resolved on the daemon host."),
    "env-var": ("Status: manual. Other container processes, process descendants and runtime inspection can read the value. A file or an "
                "agent is preferred where available. The aibox process --env-file and AIBOX_ENV_FILE do not inject "
                "values into the container. inspect does not read Compose files or Feature metadata and reports them as "
                "not_inspected. No secret literal belongs in devcontainer.json. Variants containerEnv-localEnv, "
                "remoteEnv-localEnv and runArgs-env-file are not recommended and compose-env_file is unverified unless tested: this recipe is a manual "
                "native workflow; use file-bind or agent-socket. The value shows in docker inspect."),
    "sops-age": ("Only ciphertext stays in the project. The age key stays outside the project and the image. Decrypt "
                 "with sops decrypt --output as a manual step, never in initializeCommand, a Feature or aibox, and "
                 "never silently on up. Precheck: umask 077; the output directory is owned by you, has mode 0700 and "
                 "lies outside the project and Git. The output is mode 0600. The precheck, not sops, enforces the "
                 "directory mode. After a failed start, run the manual cleanup command, then check that the "
                 "plaintext is gone. Lifetime: until you remove it. A bind source is resolved on the daemon host."),
    "broker-openbao": ("This is a manual native workflow. aibox does not automate or advertise it. Not tested: "
                       "everything here. Use the broker's own agent with a workload identity and a lease. No operator "
                       "root token or broker credential is mounted or passed. An outage must be visible, never replaced "
                       "by stale plaintext. aibox ships no Feature or Compose fragment for it. See "
                       "https://openbao.org/docs/."),
    "buildkit": ("Declare the secret with RUN --mount=type=secret. Use no ARG, ENV or COPY for the secret. A build "
                 "secret is not a runtime credential. The selected branch is not yet recorded: the first host run decides it and writes buildkit-probe.json. Env-var status is pending the host run unless stated. Use "
                 'build.options ["--secret","id=<SECRET_NAME>,env=<NAME>"] and the native devcontainer build.'),
}
PREREQ = {"agent-socket": "ssh-agent and ssh-add are installed; check with `command -v ssh-add`.",
          "sops-age": "sops and age are installed; check with command -v sops age.",
          "buildkit": "BuildKit (buildx) is available; check with docker buildx version."}
VIS = {"file-bind": "Any process of the container user that can read the target.",
       "agent-socket": "Any process with access to the socket can sign as the user while connected.",
       "env-var": "Other container processes, process descendants and runtime inspection.",
       "sops-age": "The decrypted file, while it exists.", "broker-openbao": "The rendered file for the lease.",
       "buildkit": "The build step only.", "persistent-home": "Every process of the container user and every backup."}

CARD = {"file-bind": ("`${localEnv:EXAMPLE_CREDENTIAL_FILE}`", "`/run/secrets/example-credential`", "read-only"),
        "sops-age": ("`${localEnv:EXAMPLE_SOPS_OUTPUT}`", "`/run/secrets/example-credential`", "read-only"),
        "agent-socket": ("`${localEnv:SSH_AUTH_SOCK}`", "`/run/host-agent.sock`", "read-write"),
        "env-var": ("`${localEnv:EXAMPLE_API_TOKEN}`", "`EXAMPLE_API_TOKEN`", "not applicable")}


def example_devcontainer(name: str) -> str:
    ex = CONTRACT.credential_examples[name]
    ref = json.loads(__import__("v107.jsonc", fromlist=["x"]).strip((CONTRACT.spec / ex["referenceRequests"]).read_text()))
    region = ",\n".join(f"  {json.dumps(k)}: {json.dumps(v)}" for k, v in ref.items())
    return ('// Example (test fake)\n{\n  "name": "%s",\n  "build": {"dockerfile": "Dockerfile", "context": "."},\n'
            '  "containerUser": "aibox",\n  "remoteUser": "aibox",\n  // BEGIN recipe:%s\n%s\n  // END recipe:%s\n}\n'
            % (name, ex["mode"], region, ex["mode"]))


def snippet_of(name: str) -> str:
    text = example_devcontainer(name)
    lines = text.split("\n")
    a = next(i for i, ln in enumerate(lines) if ln.strip().startswith("// BEGIN"))
    b = next(i for i, ln in enumerate(lines) if ln.strip().startswith("// END"))
    return "\n".join(lines[a + 1:b])


def recipe_page(mode: str) -> str:
    info = CONTRACT.modes[mode]
    body: dict[str, str] = {k: f"{TITLES[k]} for {mode}. {COMMON}" for k in CONTRACT.sections}
    body["visibility"] = VIS.get(mode, "Nothing is delivered.")
    if mode in PREREQ:
        body["prerequisites"] = PREREQ[mode]
    ex = info.get("example")
    card = CARD.get(mode, ("none", "none", "not applicable"))
    rows = {"mode": f"`{mode}`", "hostSource": card[0], "containerTarget": card[1], "access": card[2],
            "permissions": "0600 owned by the host user", "lifetime": "until the container is removed",
            "providerCommand": "none", "devcontainerInput": "mounts", "cleanupStep": "remove the container",
            "revocationOwner": "the credential owner", "grantsHostAccess": "no"}
    body["review_card"] = "| Field | Value |\n|---|---|\n" + "\n".join(f"| `{k}` | {rows[k]} |" for k in CONTRACT.review_card)
    snippet = snippet_of(ex) if ex else "RUN --mount=type=secret,id=<SECRET_NAME> true"
    body["configuration"] = "```jsonc\n" + snippet + "\n```"
    body["cleanup"] = CLEANUP + (" The root-owned stub directories stay in the volume." if mode == "file-bind" else "")
    body["rotation"] = "The credential owner rotates it."
    body["revocation"] = "The credential owner revokes it."
    body["platform_support"] = UNTESTED
    body["do_not_use_when"] = COMMON + " " + PER_MODE_TEXT[mode]
    body["risk"] = f"{info['riskClass']}. {COMMON}"
    out = [f"---\ntitle: {info['title']}\n---\n", f"# {info['title']}\n"]
    for key in CONTRACT.sections:
        out.append(f"## {TITLES[key]}\n\n{body[key]}\n")
    return "\n".join(out)


def index_page() -> str:
    rows = ["| Mode | Status | Targets | Risk class |", "|---|---|---|---|"]
    for mode, info in CONTRACT.modes.items():
        status = info["status"] if mode != "env-var" else "manual"
        target = "linux/amd64 with Docker" if info["status"] != "manual" else "none, manual"
        rows.append(f"| `{mode}` | {status} | {target} | {info['riskClass']} |")
    kinds = ", ".join(CONTRACT.interfaces["sensitiveRequests"]["kinds"])
    return ("---\ntitle: Credentials\n---\n\n# Credentials\n\n" + "\n".join(rows) + "\n\n"
            "inspect does not read Compose files or Feature metadata and reports them as not_inspected. "
            "Until aibox mediates build and up (V1-08), the human who runs the native tool is the only enforcement point. "
            f"These requests are sensitive: {kinds}. See fixtures/malicious-project. "
            "Removing a container retains its named home and does not revoke provider tokens.\n\n"
            "## Cleanup checklist\n\nCover the delivered file or socket, the SOPS host plaintext, the named home volume, "
            "private backups of the home, saved docker inspect output, archive, retention and secure-delete (shred).\n")


def build_repo(root: Path, *, with_docs: bool = True, with_examples: bool = True) -> Path:
    """A fake checkout under `root`: real spec, schemas, templates, examples, Go sources, plus
    generated credential examples and recipe pages. Returns root."""
    root.mkdir(parents=True, exist_ok=True)
    for name in ("schemas", "templates", "docs", "cmd", "internal"):  # docs holds docs/specs
        if (REPO / name).exists():
            os.symlink(REPO / name, root / name)
    shutil.copy(REPO / "go.mod", root / "go.mod")
    # independent of the real repository's credential examples and recipe pages
    shutil.copytree(REPO / "examples", root / "examples",
                    ignore=shutil.ignore_patterns("credential-*"))
    docs_creds = root / "docs-site" / "content" / "docs" / "credentials"
    if docs_creds.exists():
        shutil.rmtree(docs_creds)
    (root / "scripts").mkdir()
    if with_examples:
        for name, ex in CONTRACT.credential_examples.items():
            d = root / ex["root"] / ".devcontainer"
            d.mkdir(parents=True)
            (d / "devcontainer.json").write_text(example_devcontainer(name))
            (d / "Dockerfile").write_text("FROM scratch\n")
            (d / ".gitignore").write_text("\n".join(ex["ignore"]) + "\n")
            if ex["mode"] == "sops-age":
                (d / "secret.enc").write_text("# ciphertext placeholder\nsops: {}\nvalue: ENC[AES256_GCM,data:PLACEHOLDER]\n")
    if with_docs:
        creds = root / "docs-site" / "content" / "docs" / "credentials"
        creds.mkdir(parents=True)
        (creds / "_index.md").write_text(index_page())
        for mode, info in CONTRACT.modes.items():
            (root / info["recipePath"]).write_text(recipe_page(mode))
    env = {"PATH": "/usr/bin:/bin", "HOME": str(root), "GIT_CONFIG_NOSYSTEM": "1"}
    for argv in (["git", "init", "-q"], ["git", "add", "-A"],
                 ["git", "-c", "user.name=t", "-c", "user.email=t@example.invalid", "commit", "-qm", "x"]):
        subprocess.run(argv, cwd=root, env=env, check=True, capture_output=True)
    return root


FAKE_AIBOX = r'''#!{python} -I
import importlib.util, json, sys, os
spec = importlib.util.spec_from_file_location("ref", {ref!r})
ref = importlib.util.module_from_spec(spec); spec.loader.exec_module(ref)
MODE = os.environ.get("FAKE_MODE", "")
LEAK = {leak!r}

SPEC = os.path.join({repo!r}, "docs", "specs", "credential-transfer", "v2")
BASE = ref.load(os.path.join(SPEC, "fixtures", "classification", "devcontainer.json"))
WANT = json.load(open(os.path.join(SPEC, "fixtures", "classification", "expected.json")))
WRONG = json.load(open(os.path.join(SPEC, "fixtures", "classification", "wrong-types.json")))


DERIVED = json.load(open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "derived-cases.json")))


def esc(k):
    return k.replace("~", "~0").replace("/", "~1")


def classify(doc):
    """A stand-in for the product: the v2 goldens for the fixtures and their variants, else the v1 reference."""
    if json.dumps(doc, sort_keys=True) == json.dumps(BASE, sort_keys=True):
        return WANT, False
    for c in WRONG:
        if json.dumps(doc, sort_keys=True) == json.dumps(c["definition"], sort_keys=True):    # 1 is not true
            return c["expected"], False
    for c in DERIVED:
        if json.dumps(doc, sort_keys=True) == json.dumps(c["definition"], sort_keys=True):
            return c["expected"], False
    rest = lambda d, k: {{a: b for a, b in d.items() if a != k}}
    if isinstance(doc.get("mounts"), str) and rest(doc, "mounts") == rest(BASE, "mounts"):
        return [e for e in WANT if not e["input"].startswith("/mounts")], False
    if isinstance(doc.get("containerEnv"), dict) and rest(doc, "containerEnv") == rest(BASE, "containerEnv"):
        extra = [k for k in doc["containerEnv"] if k not in BASE["containerEnv"]]
        entries = []
        for k in extra:
            e = {{"kind": "container_env", "class": "ordinary", "sourceForm": "literal", "target": k,
                 "access": "not_applicable", "input": "/containerEnv/" + esc(k)}}
            if len(k) > 512:
                e["target"] = k[:509] + "..."
            if len(e["input"]) > 256:
                e["input"] = e["input"][:253] + "..."
            entries.append(e)
        idx = max(i for i, e in enumerate(WANT) if e["input"].startswith("/containerEnv/"))
        full = WANT[:idx + 1] + entries + WANT[idx + 1:]
        return full[:256], len(full) > 256
    return ref.classify(doc)


def result(project, effective):
    path = os.path.join(project, ".devcontainer", "devcontainer.json")
    doc = ref.load(path)
    data = {{"state": "absent", "resources": [], "configuration": [], "observedAt": "2026-12-04T10:00:00Z"}}
    if effective:
        entries, truncated = classify(doc)
        data["settingsSources"] = []
        data["credentialDelivery"] = entries
        if truncated:
            data["credentialDeliveryTruncated"] = True
    return {{"schemaVersion": "aibox.operation-result/v1", "operation": "inspect_workspace", "requestId": "r" + str(os.getpid()),
            "actors": {{"initiator": "u", "executor": "aibox"}}, "outcome": "succeeded", "changedResources": [],
            "warnings": [], "evidence": [], "target": {{"scope": "local", "workspaceRoot": os.path.realpath(project)}},
            "inputDigest": "sha256:" + "0" * 64, "data": data}}

def main(argv):
    if argv[:2] == ["mcp", "serve"]:
        for line in sys.stdin:
            msg = json.loads(line)
            if msg.get("method") == "initialize":
                out = {{"jsonrpc": "2.0", "id": msg["id"], "result": {{"protocolVersion": "2025-06-18", "capabilities": {{}}, "serverInfo": {{"name": "fake", "version": "0"}}}}}}
            elif msg.get("method") == "tools/call":
                a = msg["params"]["arguments"]
                out = {{"jsonrpc": "2.0", "id": msg["id"], "result": {{"structuredContent": result(a["projectRoot"], bool(a.get("effectiveConfig"))), "content": []}}}}
            else:
                continue
            print(json.dumps(out), flush=True)
        return 0
    if argv[:1] != ["inspect"]:
        return 64
    project, effective, logfile, envfile = None, False, None, None
    i = 1
    while i < len(argv):
        a = argv[i]
        if a == "--project": project = argv[i + 1]; i += 1
        elif a == "--effective-config": effective = True
        elif a == "--log-file": logfile = argv[i + 1]; i += 1
        elif a == "--env-file": envfile = argv[i + 1]; i += 1
        elif a in ("--format", "--context", "--log-level", "--log-format"): i += 1
        i += 1
    if envfile:
        sys.stderr.write(json.dumps({{"event": "settings.rejected", "fields": {{"reason": "unknown_key"}}}}) + "\n")
        return 2
    if logfile:
        open(logfile, "w").write(json.dumps({{"event": "operation.started"}}) + "\n")
    res = result(project, effective)
    out = json.dumps(res)
    if MODE == "leak-stdout":
        out += "\n" + os.environ.get("EXAMPLE_API_TOKEN", "")
    if MODE == "leak-log" and logfile:
        open(logfile, "a").write(os.environ.get("EXAMPLE_FIXTURE_NOTE", "") + "\n")
    if MODE == "run-hook":
        open(os.path.join(project, "host-hook-ran"), "w").write("x")
    print(out)
    return 0

sys.exit(main(sys.argv[1:]))
'''


def write_fake_aibox(path: Path) -> str:
    ref = REPO / "scripts" / "spec" / "credential_delivery_reference.py"
    from v107.journeys_inspect import derived_cases
    (path.parent / "derived-cases.json").write_text(json.dumps(derived_cases()))
    path.write_text(FAKE_AIBOX.format(python=sys.executable, ref=str(ref), leak="", repo=str(REPO), suite=str(SUITE)))
    path.chmod(0o755)
    return str(path)
