#!@PYTHON@ -IB
"""A fake `aibox` for the self-tests of the harness only. It is no reference for the product. DEFECT switches one wrong behaviour on."""
import base64
import hashlib
import json
import os
import re
import stat
import sys
from datetime import datetime, timezone
from pathlib import Path

REPO, DEFECT = Path("@REPO@"), "@DEFECT@"
SPEC = REPO / "docs/specs/target-handover/v1"
CATALOG = json.loads((SPEC / "interfaces.json").read_text())
NAMES = [f["name"] for f in CATALOG["files"]]
STATEMENT = ("Success confirms what the producer recorded. It does not prove that the infrastructure still exists unchanged. "
             "It gives no permission to use it.")
VALUED = {"--target-policy", "--project", "--request-id", "--format", "--color", "--log-level", "--log-format", "--log-file", "--timeout", "--settings-file", "--env-file"}
TIME = "%Y-%m-%dT%H:%M:%SZ"


class Refused(Exception):
    pass


def need(ok, code="handover_invalid", text=""):
    if not ok:
        raise Refused(code, text)


def usage(reason="usage_error", as_json=False):
    if as_json:
        print(json.dumps({"operation": "invalid_request", "outcome": "failed", "error": {"code": "invalid_input"}}))
    else:
        print(f"aibox: invalid_input: {reason}: see aibox help", file=sys.stderr)
    sys.exit(2)


def read(path, limit, link=False, private=False):
    try:
        info = os.stat(path) if link else os.lstat(path)
        need(stat.S_ISREG(info.st_mode) and info.st_size <= limit)
        if private:
            need(DEFECT == "mode" or not info.st_mode & 0o022)
            need(info.st_uid in (0, os.getuid()))
        with open(path, "rb", buffering=0) as handle:
            return handle.read(limit + 1) if DEFECT != "twice" else handle.read(limit + 1) + b"" * len(open(path, "rb").read())
    except OSError:
        raise Refused("handover_invalid", "") from None


def unique(pairs):
    need(DEFECT == "duplicates" or len({k for k, _ in pairs}) == len(pairs))
    return dict(pairs)


def moment(text):
    try:
        return datetime.strptime(text, TIME).replace(tzinfo=timezone.utc)
    except ValueError:
        raise Refused("handover_invalid", "") from None


def times(value):
    if isinstance(value, dict):
        for k, v in value.items():
            if k.endswith("At"):
                moment(v)
            times(v)
    elif isinstance(value, list):
        for v in value:
            times(v)


def valid(value, schema):
    import jsonschema
    error = next(jsonschema.Draft202012Validator(json.loads((SPEC / schema).read_text())).iter_errors(value), None)
    need(error is None, text=error.message if error and DEFECT == "leak" else "")


def load_policy(path, directory):
    import yaml
    need(not Path(path).resolve().is_relative_to(Path(directory).resolve()))
    data = read(path, 1 << 20, True, True)

    class Loader(yaml.SafeLoader):
        def compose_node(self, parent, index):
            need(not self.check_event(yaml.AliasEvent))
            return super().compose_node(parent, index)
    Loader.add_constructor("tag:yaml.org,2002:map", lambda loader, node: unique([(loader.construct_object(k, True), loader.construct_object(v, True)) for k, v in node.value]))
    try:
        policy = yaml.load(data, Loader)  # noqa: S506 - a safe loader
    except yaml.YAMLError:
        raise Refused("handover_invalid", "") from None
    valid(policy, "fixtures/ainfra/schemas/target-policy.schema.json")
    signers = policy.get("signers", [])
    for key in ("name", "publicKey"):
        need(len({s[key] for s in signers}) == len(signers))
    need(not signers or policy.get("threshold", 1) <= len(signers))
    for s in signers:
        start, end = (moment(s[k]) if k in s else None for k in ("notBefore", "notAfter"))
        need(not (start and end) or start < end)
    return data, policy


def references(name, target):
    shapes = json.loads((REPO / "docs/specs/settings-and-logging/v2/interfaces.json").read_text())["redaction"]["secretShapes"] + CATALOG["secretShapes"]["additional"]
    refs, text = target["references"], json.dumps([name, target])
    need(DEFECT == "secrets" or not any(re.search(s, text) for s in shapes))
    access = {a["protocol"]: a for a in CATALOG["access"]}
    for e in target["endpoints"]:
        a = access[e["protocol"]]
        need(refs["credentials"].get(e["credential"], {}).get("type") in a["credentials"] and refs["trust"].get(e["trust"], {}).get("type") in a["trust"])
        need(set(a["capabilities"]) & set(target["capabilities"]))
    need(DEFECT == "unused" or {e["credential"] for e in target["endpoints"]} == set(refs["credentials"]))
    need({e["trust"] for e in target["endpoints"]} == set(refs["trust"]))
    need({c["provider"] for c in refs["credentials"].values() if "provider" in c} == set(refs.get("providers", {})))
    offered = {c for e in target["endpoints"] for c in access[e["protocol"]]["capabilities"]}
    need(set(target["capabilities"]) <= offered)


def signatures(policy, raw, docs, completed):
    from cryptography.exceptions import InvalidSignature
    from cryptography.hazmat.primitives.serialization import load_der_public_key
    if not (policy.get("signers") and "provenance.dsse.json" in raw):
        need(policy.get("unsigned") == "allow" or DEFECT == "unsigned", "handover_untrusted")
        return []
    env = docs["provenance.dsse.json"]
    payload = base64.b64decode(env["payload"])
    need(payload == raw["provenance.json"], "handover_untrusted")
    message = b"DSSEv1 %d %s %d %s" % (len(env["payloadType"]), env["payloadType"].encode(), len(payload), payload)
    now = completed if DEFECT == "signer-time" else datetime.now(timezone.utc)
    names, hits = [], 0
    for s in policy["signers"]:
        if s.get("revoked") or ("notBefore" in s and moment(s["notBefore"]) > now) or ("notAfter" in s and moment(s["notAfter"]) < now):
            continue
        for signature in env["signatures"]:
            try:
                load_der_public_key(base64.b64decode(s["publicKey"])).verify(base64.b64decode(signature["sig"]), message)
            except InvalidSignature:
                continue
            hits += 1
            if s["name"] not in names:
                names.append(s["name"])
    need((hits if DEFECT == "count" else len(names)) >= policy.get("threshold", 1), "handover_untrusted")
    return names


def verify(directory, path):
    policy_data, policy = load_policy(path, directory)
    try:
        present = set(os.listdir(directory))
    except OSError:
        raise Refused("handover_invalid", "") from None
    need(DEFECT == "extra" or present <= set(NAMES))
    need(set(NAMES[:3]) <= present)
    raw = {n: read(os.path.join(directory, n), 16 << 20) for n in NAMES if n in present}
    lines = "".join(f"{hashlib.sha256(d).hexdigest()}  {n}\n" for n, d in [*raw.items(), ("policy", policy_data)])
    digest = "sha256:" + hashlib.sha256(lines.encode() if DEFECT != "digest" else lines.replace("  ", " ").encode()).hexdigest()
    try:
        docs = {}
        for n, data in raw.items():
            docs[n] = json.loads(data.decode(), object_pairs_hook=unique)
            valid(docs[n], next(f["schema"] for f in CATALOG["files"] if f["name"] == n))
            times(docs[n])
        result, target, statement = (docs[n] for n in NAMES[:3])
        need(result["schema_version"] == "2")
        for doc in (result, target):
            for name, t in doc["targets"].items():
                references(name, t)
        for subject in statement["subject"]:
            need(subject["digest"]["sha256"] == hashlib.sha256(raw[subject["name"]]).hexdigest(), "handover_untrusted")
        p = statement["predicate"]
        need(DEFECT == "agreement" or (target["targets"] == result["targets"] and target["result"]["digest"] == "sha256:" + hashlib.sha256(raw["result.json"]).hexdigest()
             and target["deployment"] == p["deployment"] and all(target["run"][k] == p["run"][k] for k in target["run"])
             and target["uri"] == f"ainfra://{p['deployment']['name']}/runs/{p['run']['id']}"), "handover_untrusted")
        completed = moment(target["run"]["completedAt"])

        def age():
            seconds = (datetime.now(timezone.utc) - completed).total_seconds()
            limit = int(policy["maximumAge"][:-1]) * {"m": 60, "h": 3600}[policy["maximumAge"][-1]]
            need(DEFECT == "age" or -300 <= seconds <= limit, "handover_stale")
        if DEFECT == "order":
            age()
        names = signatures(policy, raw, docs, completed)
        need(target["deployment"]["name"] in policy["deployments"], "handover_deployment_not_allowed")
        age()
        need(set(policy.get("capabilities", [])) <= {c for t in target["targets"].values() for c in t["capabilities"]}, "handover_capability_missing")
    except ValueError:
        raise Refused("handover_invalid", "", digest) from None
    except Refused as exc:
        raise Refused(*exc.args[:2], digest) from None
    return digest, {"infrastructure": {"uri": target["uri"], "deployment": target["deployment"]["name"], "runId": target["run"]["id"],
                                       "completedAt": target["run"]["completedAt"], "resultDigest": target["result"]["digest"]},
                    "trust": "signed" if names else "unsigned", "signers": names, "targets": target["targets"],
                    "observedAt": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")}


def target_verify(args):
    flags, operands, rest = {}, [], list(args)
    as_json = any(rest[i:i + 2] == ["--format", "json"] for i in range(len(rest)))
    while rest:
        word = rest.pop(0)
        if word in VALUED:
            if word in flags or not rest:
                usage(as_json=as_json)
            flags[word] = rest.pop(0)
        elif word.startswith("-"):
            usage(as_json=as_json)
        else:
            operands.append(word)
    if len(operands) != 1 or "--target-policy" not in flags:
        usage(as_json=as_json)
    project = os.path.realpath(flags.get("--project", "."))
    out = {"schemaVersion": "aibox.operation-result/v1", "operation": "verify_target", "requestId": flags.get("--request-id", "generated-1"),
           "actors": {"initiator": "user", "executor": "aibox"}, "outcome": "succeeded", "changedResources": [], "warnings": [], "evidence": [],
           "target": {"scope": "local", "workspaceRoot": project}}
    code = 0
    if DEFECT == "effects":
        os.system("true")
        Path(project, "trace").write_text("x")
        import socket
        socket.socket().connect_ex(("127.0.0.1", 9))
    try:
        out["inputDigest"], out["data"] = verify(operands[0], flags["--target-policy"])
        if out["data"]["trust"] == "unsigned" and DEFECT != "warning":
            out["warnings"].append(CATALOG["warnings"]["unsigned"])
    except Refused as exc:
        name, text, *digest = exc.args
        row = CATALOG["errors"][name]
        out.update(outcome=row["outcome"], error={"code": name, "category": row["category"], "message": "The handover was refused. " + text, "retryable": False, "nextAction": row["nextAction"]})
        if digest:
            out["inputDigest"] = digest[0]
        code = row["exit"] if DEFECT != "exit" else 1
    form = flags.get("--format", "human")
    if form == "json":
        print(json.dumps(out))
    elif form == "yaml":
        import yaml
        print(yaml.safe_dump(out))
    else:
        print("verify_target", out["outcome"], out.get("data", {}).get("trust"), out.get("error", {}).get("code"), "" if DEFECT == "statement" else STATEMENT)
    sys.exit(code)


def serve():
    for line in sys.stdin:
        message = json.loads(line)
        if "id" in message:
            tools = [{"name": "inspect_workspace", "inputSchema": {}}] + ([{"name": "verify_target", "inputSchema": {}}] if DEFECT == "tool" else [])
            print(json.dumps({"jsonrpc": "2.0", "id": message["id"], "result": {"tools": tools} if message["method"] == "tools/list" else {}}), flush=True)


def main(args):
    if any(n.startswith("AIBOX_") for n in os.environ):
        usage("unknown_environment_name")
    if args[:1] == ["help"] or "--help" in args:
        print("Examples:\n  aibox target verify ./handover --target-policy policy.yaml\n" + (" ".join(sorted(VALUED)) + "\n" + STATEMENT if "verify" in args else ""))
    elif args[:2] == ["target", "verify"]:
        if "--settings-file" in args and "target" in json.loads(Path(args[args.index("--settings-file") + 1]).read_text()):
            usage("unknown_key")
        target_verify(args[2:])
    elif args[:2] == ["mcp", "serve"] and "--target-policy" not in args:
        serve()
    elif args[0] in ("inspect", "doctor") and "--target-policy" not in args:
        print(json.dumps({"operation": {"inspect": "inspect_workspace", "doctor": "check_workspace"}[args[0]], "outcome": "succeeded"}))
    elif args[0] == "status" and "--target-policy" not in args:
        print(json.dumps({"outcome": "failed", "error": {"code": "not_authorized"}}))
        sys.exit(3)
    else:
        usage()


main(sys.argv[1:])
