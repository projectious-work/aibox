"""J-LC-27 to J-LC-29: purge of the home volume and Compose environments."""

from __future__ import annotations

import json
import os
import re
import shutil

from . import contract as C
from . import inputset
from . import safety
from .framework import Ctx, journey
from .mcp import is_rejected
from .sandbox import Outcome, parse_events
from .scenarios import new_sandbox, run_steps, seed_start_record
from .tools import call, mcp_args, mcp_session, run_tty

OTHER_VOL = "aibox-home-" + "1" * 52


def purge_flags(sb, d, name=None, yes=True):
    return ["--resource-id", C.C1, "--expected-input-digest", d, "--purge-home", "--home-volume", name or sb.home_volume] + (["--yes"] if yes else [])


def purge_sandbox(ctx, sid="s16-purge-refusals", *, prior=True, mutate=None, drop_d1=True):
    sb = new_sandbox(ctx, sid)
    def mut(sc):
        if drop_d1 and sid == "s16-purge-refusals":
            sc["containers"] = [c for c in sc["containers"] if c["id"] != C.D1]
        if mutate:
            mutate(sc, sb)
    sb.load_scenario(sid, mutate=mut)
    d = sb.digest()
    if prior:
        seed_start_record(sb, d, retained=[f"volume:{sb.home_volume}"])
    return sb, d


# -- partial-matrix rows that need the purge and Compose scenarios -------------
def matrix_rows(ctx):
    out = []
    def row(rid, sb, d, cmd_extra, fn=None):
        o = sb.op("remove", *cmd_extra, rid=f"lc16-{rid}"[:60])
        out.append((rid, o.outcome, o.code, o))
    sb, d = purge_sandbox(ctx, mutate=lambda sc, sb: sc["docker"]["swaps"].append(
        {"afterCall": ["rm", C.C1], "remove": "00" * 32, "create": {**sc["containers"][0], "id": C.C3, "status": "exited"}}))
    row("purge-volume-appears-after-removal", sb, d, purge_flags(sb, d))
    for rid, f in (("purge-rm-exit1", {"exit": 1}), ("purge-rm-exit0-present", {"exit": 0})):
        sb, d = purge_sandbox(ctx, "s15-purge-home", mutate=lambda sc, sb, f=f: sc["docker"]["faults"].append({"match": ["volume", "rm"], "applyEffect": False, "stderr": "boom", **f}))
        row(rid, sb, d, purge_flags(sb, d))
    sb = new_sandbox(ctx, "s17-compose-two-services")
    sb.load_scenario("s17-compose-two-services", mutate=lambda sc: sc["docker"]["faults"].append({"match": ["rm", C.C2], "exit": 1, "stderr": "boom"}))
    row("compose-sidecar-rm-fails", sb, sb.digest(), ["--resource-id", C.C1, "--expected-input-digest", sb.digest(), "--yes"])
    return [(r, o, c) for r, o, c, _ in out], out


def _edit(path, fn):
    with open(path) as fh:
        text = fh.read()
    with open(path, "w") as fh:
        fh.write(fn(text))


def _compose_sandbox(ctx, name, project, edits=None):
    sb = ctx.sandbox(name, project=project)
    dev = os.path.join(sb.root, ".devcontainer")
    for rel, fn in (edits or {}).items():
        _edit(os.path.join(dev, rel), fn) if os.path.exists(os.path.join(dev, rel)) else open(os.path.join(dev, rel), "w").write(fn(""))
    sb.load_scenario("s01-build-success")
    ctx.require_lifecycle(sb)
    return sb


def compose_variants(ctx):
    """T-B6 and P-B1: Compose classification with valid copies generated in the sandbox."""
    for name, project, want, approval in (
            ("parent-bind", "fixtures/definitions/compose-parent-bind", ["app/bind_mount:sensitive", "app/named_volume_mount:ordinary"], True),
            ("workspace-bind", "fixtures/definitions/compose-workspace-bind", ["app/bind_mount:ordinary", "app/named_volume_mount:ordinary"], False)):
        sb = _compose_sandbox(ctx, "v-" + name, project, None)
        st = sb.op("status")
        got = st.data.get("declared", {}).get("classification", [])
        ctx.eq(got, want, f"{name}: classification in order")
        ctx.eq(safety.classification_errors(got), [], f"{name}: classification order and no duplicates")
        d = (st.env or {}).get("inputDigest")
        sb.reset_calls()
        o = sb.op("build", rid=f"lc29-v-{name}"[:60])
        if approval:
            ctx.check(o.outcome == "refused" and o.code == "not_authorized" and not sb.mutating(), f"{name} (valid copy): build without approval is not_authorized", o.brief())
            o = sb.op("build", "--yes", "--expected-input-digest", d or "", rid=f"lc29-v-{name}-y"[:60])
            ctx.check(o.outcome == "succeeded", f"{name} (valid copy): build with --yes and the digest succeeds", o.brief())
        else:
            ctx.check(o.outcome == "succeeded", f"{name} (valid copy): build succeeds without flags", o.brief())
    # P-B1: top-level members declared in a second Compose file
    mount_data = lambda t: t.replace("      - aibox-home-lc:/home/aibox\n", "      - aibox-home-lc:/home/aibox\n      - data:/d\n", 1)
    ctl = _compose_sandbox(ctx, "v-control", "fixtures/definitions/compose", {
        "compose.yaml": mount_data,
        "compose.local.yaml": lambda t: "volumes:\n  data: {}\n"})
    o = ctl.op("build", rid="lc29-v-ctl")
    ctx.check(o.outcome == "succeeded", "control: an ordinary named volume declared in the second file needs no approval", o.brief())
    bind_root = _compose_sandbox(ctx, "v-bindvol", "fixtures/definitions/compose", {
        "compose.yaml": mount_data,
        "compose.local.yaml": lambda t: "volumes:\n  data:\n    driver: local\n    driver_opts:\n      type: none\n      o: bind\n      device: /\n"})
    secret = _compose_sandbox(ctx, "v-secret", "fixtures/definitions/compose", {
        "compose.yaml": lambda t: t.replace("    command: sleep infinity\n", "    command: sleep infinity\n    secrets:\n      - s\n", 1),
        "compose.local.yaml": lambda t: "secrets:\n  s:\n    file: /etc/shadow\n"})
    for label, sb in (("a volume with driver_opts bind of / declared in the second file", bind_root), ("a secret file outside the root declared in the second file", secret)):
        st = sb.op("status")
        d = (st.env or {}).get("inputDigest")
        cls = st.data.get("declared", {}).get("classification", [])
        sb.reset_calls()
        o = sb.op("build", rid="lc29-v-x")
        errs = safety.approval_needed_errors(o.outcome, o.code, bool(sb.mutating()))
        ctx.check(not errs and not sb.mutating(), f"P-B1: {label} is classified sensitive or refused and needs approval", (errs, cls, o.brief()))
        ctx.check(st.outcome == "refused" or any(c.endswith(":sensitive") for c in cls), f"P-B1: {label}: the classification says sensitive (or status refuses)", cls)


def compose_crash_retry(ctx):
    """LC-348, LC-355: after a kill following `rm <APP>` the retry takes the members from the record, by ID,
    and never acts on a decoy that carries the same project and service labels."""
    sb = new_sandbox(ctx, "s17-compose-two-services")
    ctx.require_lifecycle(sb)
    d = sb.digest()
    sb.set_extra(crash={"match": ["rm", C.C1], "when": "after_effect", "occurrence": 1, "delayMs": 25})
    sb.run(sb.cmd("remove", "--resource-id", C.C1, "--expected-input-digest", d, "--yes", rid="lc28-k"), timeout=60)
    sb.set_extra(crash=None)
    st = sb.state()["containers"]
    ctx.check(C.C1 not in st and C.C2 in st, "crash: the primary is gone and the sidecar remains", sorted(st))
    decoy = {**json.loads(json.dumps(st[C.C2])), "id": C.C3, "name": "/lcproj-db-decoy", "status": "running"}
    sb.edit_state(lambda s_: s_["containers"].update({C.C3: decoy}))
    sb.reset_calls()
    o = sb.op("remove", "--resource-id", C.C1, "--expected-input-digest", d, "--yes", rid="lc28-retry")
    tg = safety.effect_targets(sb.calls())
    ctx.check(safety.member_effects_only(sb.calls(), {C.C2}) == [] and ("rm", C.C2) in tg and not safety.named_in_effect(sb.calls(), [C.C3]),
              "retry: only the recorded member that still exists is acted on; the decoy of the same project and service is never an effect target", (tg, o.brief()))
    ctx.check(C.C3 in sb.state()["containers"] and C.C2 not in sb.state()["containers"], "retry: the decoy remains and the recorded sidecar is removed")


@journey("J-LC-29")
def j29(ctx: Ctx):
    n = refused = 0
    for e in C.EXPECTED_DEFS:
        if not e["name"].startswith("compose"):
            continue
        sb = ctx.sandbox("c", project=e["source"])
        sb.load_scenario("s01-build-success")
        ctx.require_lifecycle(sb)
        st = sb.op("status")
        d = st.env.get("inputDigest") if st.env else None
        if e["name"] in ("compose-include", "compose-extends-outside", "compose-unknown-key", "compose-interpolated-mount", "compose-bad-yaml", "compose-cache-to", "compose-name-interpolated", "compose-volume-unresolved", "compose-secret-unresolved"):
            ctx.check(st.outcome == e["status"]["outcome"] and st.code == e["status"]["code"] and st.exit == e["status"]["exit"],
                      f"{e['name']}: status is {e['status']['outcome']} {e['status']['code']} (v2)", st.brief())
        else:
            got_cls = st.data.get("declared", {}).get("classification", [])
            ctx.eq(got_cls, e["status"]["classification"], f"{e['name']}: classification, in the order of compose.classification.order")
            ctx.eq(safety.classification_errors(got_cls), [], f"{e['name']}: classification order and no duplicates")
        if "inputFiles" in st.data.get("declared", {}):
            ctx.eq(st.data["declared"]["inputFiles"], inputset.expected_input_files(sb.root, sb.config), f"{e['name']}: inputFiles in LC-332 order (D4)")
        if e["name"] == "compose-host-hook":
            ctx.check(bool(st.data.get("declared", {}).get("hostHooks")), "compose-host-hook: the hook is listed (LC-075)", st.data.get("declared"))
        for key in ("build", "buildApproved"):
            if key not in e:
                continue
            t = e[key]
            sb.reset_calls()
            flags = [f for fl in t["flags"] for f in fl.replace("<D>", d or "").split(" ", 1)]
            o = sb.op("build", *flags, rid=f"lc29-{n}-{key}"[:60])
            ctx.check(o.outcome == t["outcome"] and o.code == t["code"] and o.exit == t["exit"], f"{e['name']}/{key}: {t['outcome']} {t['code']}", o.brief())
            ctx.eq(bool([c for c in sb.calls() if c["argv"][1:2] in (["build"], ["up"])]), t["childCalls"], f"{e['name']}/{key}: child call presence")
            if t["outcome"] == "refused":
                refused += 1
                if t["code"] == "unsupported_definition":
                    msg = (o.env or {}).get("error", {}).get("message", "")
                    ctx.check(not re.search(r"\$\{|docker\.sock|\.\./", msg), f"{e['name']}: the message names no value", msg)
        n += 1
    ctx.notes.update({"definitions": n, "refusedBeforeChild": refused})
    # step 3-4: digest (five changing cases, one outside the set; T-B7)
    sb = ctx.sandbox("dg", project="fixtures/definitions/compose")
    sb.load_scenario("s01-build-success")
    dev = os.path.join(sb.root, ".devcontainer")
    cy = os.path.join(dev, "compose.yaml")
    with open(cy) as fh:
        text = fh.read()
    with open(cy, "w") as fh:
        fh.write(text.replace("    command: sleep infinity\n", "    command: sleep infinity\n    env_file:\n      - app.env\n", 1))
    for name, body in (("app.env", "A=1\n"), (".env", "B=2\n")):
        with open(os.path.join(dev, name), "w") as fh:
            fh.write(body)
    base = sb.digest()
    cases = {"compose": "compose.yaml", "override": "compose.local.yaml", "env_file": "app.env", "dotenv": ".env", "dockerfile": "Dockerfile"}
    changed = {}
    for key, rel in cases.items():
        pth = os.path.join(dev, rel)
        with open(pth, "rb") as fh:
            orig = fh.read()
        with open(pth, "ab") as fh:
            fh.write(b"\n# x\n" if rel != ".env" and rel != "app.env" else b"C=3\n")
        changed[key] = sb.digest() != base
        with open(pth, "wb") as fh:
            fh.write(orig)
    with open(os.path.join(sb.root, "OUTSIDE.txt"), "w") as fh:
        fh.write("x")
    changed["outside"] = sb.digest() != base
    ctx.check(not safety.digest_case_errors(changed), "step 3: the first five edits change the digest and a file outside the set does not", (changed, safety.digest_case_errors(changed)))
    ctx.notes["digestsChanged"] = sum(1 for k, v in changed.items() if v and k != "outside")
    cfg = open(sb.config).read()
    open(sb.config, "w").write(re.sub(r'"compose.yaml",\s*"compose.local.yaml"', '"compose.local.yaml", "compose.yaml"', cfg))
    ctx.check(sb.digest() != base, "step 4: reordering dockerComposeFile changes the digest")
    open(sb.config, "w").write(cfg)
    local = os.path.join(dev, "compose.local.yaml")
    before = (open(local, "rb").read(), os.stat(local).st_mtime_ns)
    os.unlink(local)
    sb.reset_calls()
    o = sb.op("status")
    ctx.check(o.code == "invalid_input" and o.exit == 2 and not sb.calls(), "step 5: an absent listed override is invalid_input", o.brief())
    open(local, "wb").write(before[0])
    os.utime(local, ns=(before[1], before[1]))
    # step 6
    out = os.path.join(sb.base, "outside.yaml")
    open(out, "w").write("services: {}\n")
    os.unlink(os.path.join(dev, "compose.local.yaml"))
    os.symlink(out, os.path.join(dev, "compose.local.yaml"))
    o = sb.op("status")
    ctx.check(o.code in ("invalid_input", "unsupported_definition") and "services" not in json.dumps(o.env or {}), "step 6: a symlink leaving the root is refused without content", o.brief())
    os.unlink(os.path.join(dev, "compose.local.yaml"))
    open(local, "wb").write(before[0])
    os.utime(local, ns=(before[1], before[1]))
    bomb = "a: &a [x, x]\n" + "".join(f"b{i}: &b{i} [*{'a' if i == 0 else 'b' + str(i - 1)}, *{'a' if i == 0 else 'b' + str(i - 1)}]\n" for i in range(12))
    open(os.path.join(dev, "compose.yaml"), "a").write("\nx-bomb:\n" + "".join("  " + l + "\n" for l in bomb.splitlines()))
    stb = sb.op("status")
    bd = (stb.env or {}).get("inputDigest") or C.ZERO_DIGEST
    o = sb.op("build", "--expected-input-digest", bd)
    ctx.check(o.code in ("unsupported_definition", "invalid_input") and "x, x" not in json.dumps(o.env or {}), "step 6: an alias bomb is refused without content", o.brief())
    s513 = ctx.sandbox("many", project="fixtures/definitions/compose")
    s513.load_scenario("s01-build-success")
    for i in range(513):
        with open(os.path.join(s513.root, ".devcontainer", f"f{i:03d}.txt"), "w") as fh:
            fh.write("CONTENT-MARK")
    st513 = s513.op("status")
    o = s513.op("build", "--expected-input-digest", (st513.env or {}).get("inputDigest") or C.ZERO_DIGEST)
    ctx.check(o.code in ("unsupported_definition", "invalid_input") and "CONTENT-MARK" not in json.dumps(o.env or {}), "step 6: 513 files are refused without content (limits.files 512)", o.brief())
    compose_variants(ctx)
    ctx.check(open(local, "rb").read() == before[0] and os.stat(local).st_mtime_ns == before[1], "step 7: compose.local.yaml is unchanged")
