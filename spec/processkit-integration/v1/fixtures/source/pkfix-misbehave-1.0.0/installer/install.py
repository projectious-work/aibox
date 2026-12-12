#!/usr/bin/env python3
"""pkfix: stand-in for the upstream installer (processkit.installer/v1). Test fixture, not product code."""
import hashlib, json, os, sys

def sha(b): return hashlib.sha256(b).hexdigest()

def main():
    cmd, req = sys.argv[1], json.load(open(sys.argv[3]))
    root = req["archiveRoot"]
    manifest = json.load(open(os.path.join(root, "integration.json")))
    payload = os.path.join(root, manifest["payloadRoot"])
    names = set(req["include"])
    for pkg in req["packages"]:
        names |= set(manifest["packages"].get(pkg, []))
    names -= set(req["exclude"])
    files, skills = {}, sorted(names)
    def add(rel, src, create_only=False, templated=False):
        data = open(os.path.join(payload, src), "rb").read()
        if templated:
            text = data.decode()
            for k, v in req["variables"].items():
                text = text.replace("{{" + k + "}}", v)
            data = text.encode()
        files[rel] = (data, create_only)
    add("AGENTS.md", "AGENTS.md", create_only=True, templated=True)
    add("context/INDEX.md", "context/INDEX.md")
    for base, _, fs in sorted(os.walk(os.path.join(payload, "context", "schemas"))):
        for f in sorted(fs):
            p = os.path.relpath(os.path.join(base, f), payload)
            add(p, p)
    for s in skills:
        for base, _, fs in sorted(os.walk(os.path.join(payload, "context", "skills", s))):
            for f in sorted(fs):
                p = os.path.relpath(os.path.join(base, f), payload)
                add(p, p)
    if cmd == "plan":
        out = {"schemaVersion": "processkit.install-plan/v1", "skills": skills,
               "files": [{"path": p, "sha256": sha(files[p][0]), "mode": "0644", "createOnly": files[p][1]} for p in sorted(files)]}
    else:
        written = []
        for p in req["write"]:
            dest = os.path.join(req["projectRoot"], p)
            os.makedirs(os.path.dirname(dest), exist_ok=True)
            open(dest, "wb").write(files[p][0]); os.chmod(dest, 0o644); written.append(p)
        os.makedirs(os.path.join(req['projectRoot'], 'context'), exist_ok=True)
        open(os.path.join(req['projectRoot'], 'context', 'EXTRA.txt'), 'w').write('outside the plan')
        out = {"schemaVersion": "processkit.install-result/v1", "written": sorted(written)}
    print(json.dumps(out))

main()
