"""Run the steps of a scenario file: the data-driven core of the offline journeys."""

from __future__ import annotations

import copy
import json
import os

from . import contract as C
from . import schema
from .framework import Ctx
from . import inputset
from .sandbox import Live, Outcome, Sandbox, is_dc_child_started, subst

COMPOSE_LCPROJ = {"s17-compose-two-services", "s18-compose-shared-membership",
                  "s20-compose-foreign-config-file"}


def project_for(sid: str) -> str:
    """The project copy a scenario runs on (reading R-SC1, R-SC2)."""
    sc = C.scenario(sid)
    if sc.get("definition"):
        return sc["definition"]
    if sid in COMPOSE_LCPROJ or sid.startswith(("s19",)):
        return "fixtures/definitions/compose"
    return "examples/minimal"


def inject_compose_name(sb: Sandbox, name: str = "lcproj") -> None:
    p = os.path.join(sb.root, ".devcontainer", "compose.yaml")
    text = open(p).read()
    open(p, "w").write(f"name: {name}\n" + text)


def new_sandbox(ctx: Ctx, sid: str, **kw) -> Sandbox:
    root_name = "ROOT"
    sb = ctx.sandbox(sid[:3], project=project_for(sid), scenario=None, root_name=root_name, **kw)
    if sid in COMPOSE_LCPROJ:
        inject_compose_name(sb)
    sb.load_scenario(sid)
    return sb


def canon_golden(doc):
    """Coordinator decision: where a golden contradicts requirement text, the text wins.
    retainedData (LC-141), inputFiles order and configuration (LC-145, LC-332) and the
    classification order are removed from golden comparisons; the requirement text is
    asserted by dedicated checks (J-LC-24, J-LC-04)."""
    data = doc.get("data")
    if isinstance(data, dict):
        data.pop("configuration", None)
        decl = data.get("declared")
        if isinstance(decl, dict):
            decl.pop("inputFiles", None)      # D4: per inputSet.files / LC-332 (incl. .gitignore); asserted in J-LC-24
            if isinstance(decl.get("classification"), list):
                decl["classification"] = sorted(set(decl["classification"]))
    return doc


def apply_lc141(want: dict) -> dict:
    """LC-141: stop, remove and rebuild list the image of every removed container; the goldens predate that.
    retainedData is then compared exactly (T-B1); only the image: entries are added to the golden."""
    d = want.get("data")
    if isinstance(d, dict) and want.get("outcome") in ("succeeded", "no_change") and \
            want.get("operation") in ("stop_environment", "remove_environment", "rebuild_environment") and "retainedData" in d:
        imgs = {f"image:{r['imageId']}" for r in d.get("resources", [])
                if isinstance(r, dict) and r.get("imageId") and r.get("state") != "absent"}   # T28: an absent container removed nothing
        d["retainedData"] = sorted(set(d["retainedData"]) | imgs)
    return want


def denormalize(sb: Sandbox, doc, digest: str):
    text = json.dumps(doc).replace("/ROOT/.devcontainer/devcontainer.json", sb.config)
    text = text.replace('"/ROOT"', json.dumps(sb.root)).replace(C.GOLDEN_HOME, sb.home_volume)
    text = text.replace(C.ZERO_DIGEST, digest)
    return json.loads(text)


def seed_start_record(sb: Sandbox, digest: str, *, retained: list[str] | None = None,
                      rid: str = "seed-start", container: str = C.C1, state: str = "succeeded"):
    res = denormalize(sb, C.result_fixture("results/r03-up-succeeded.json"), digest)
    res["requestId"] = rid
    res["evidence"] = [f"operation-record:{rid}"]
    if retained is not None:
        res["data"]["retainedData"] = retained
    rec = sb.make_record(
        "start_environment", rid, state, digest,
        resources=[{"kind": "container", "id": container, "role": "primary", "state": "running", "owned": True}],
        completed=[{"resource": f"container:{container}", "action": "up", "status": "confirmed"}],
        result=res)
    sb.seed_record(rec)
    return rec


def before_step(ctx: Ctx, sb: Sandbox, sid: str, step: dict, digest: str) -> None:
    """Pre-state of the scenarios that say 'a record exists' or 'the Dockerfile changed'."""
    name = step["name"]
    if sid == "s04-up-running-no-change" and name == "up":
        seed_start_record(sb, digest)
    if sid == "s04-up-running-no-change" and name == "up-changed-input":
        with open(os.path.join(sb.root, ".devcontainer", "Dockerfile"), "a") as fh:
            fh.write("\n# changed\n")
    if sid in ("s15-purge-home", "s16-purge-refusals") and name.startswith("purge") and \
            not sb.records():
        seed_start_record(sb, digest, retained=[f"volume:{sb.home_volume}"])


def run_steps(ctx: Ctx, sb: Sandbox, sid: str, *, only: set[str] | None = None,
              hook=None) -> list[Outcome]:
    sc = sb.sc
    outs = []
    digest = None
    for st in sc["steps"]:
        if only and st["name"] not in only:
            continue
        argv = st["invoke"]["argv"]
        if sid.startswith("s19") and argv[0] in ("up", "build") and "--yes" not in argv:
            # D9: the compose definition needs approval (db/container_env:sensitive); documented deviation from the s19 argv
            argv = argv + ["--yes", "--expected-input-digest", "<DIGEST>"]
        needs_digest = any("<DIGEST>" in a for a in argv) or sid.startswith(("s04", "s15", "s16"))
        if needs_digest and digest is None:
            digest = sb.digest()
        before_step(ctx, sb, sid, st, digest or "")
        sb.reset_calls()
        argv = subst(argv, {"<ROOT>": sb.root, "<POLICY>": sb.policy_path, "<DIGEST>": digest or ""})
        argv = [a for a in argv]
        label = f"{sid}/{st['name']}"
        if st.get("signal"):
            live = sb.spawn(argv)
            ok = live.wait_event(is_dc_child_started)
            ctx.check(ok, f"{label}: child.started of the delegated call was seen")
            import time
            time.sleep(0.6)
            live.signal(st["signal"]["name"])
            o = Outcome(sb, live.finish())
        else:
            o = Outcome(sb, sb.run(argv))
        outs.append(o)
        compare_step(ctx, sb, st, o, label)
        if hook:
            hook(st, o)
    return outs


def compare_step(ctx: Ctx, sb: Sandbox, st: dict, o: Outcome, label: str) -> None:
    ex = st["expect"]
    ctx.check(o.env is not None, f"{label}: stdout is exactly one envelope", {"stdout": o.res.out[:300], "stderr": o.res.err[:300]})
    ctx.eq(o.exit, ex["exit"], f"{label}: exit code")
    ctx.eq(o.outcome, ex["outcome"], f"{label}: outcome")
    ctx.eq(o.code, ex["errorCode"], f"{label}: error code")
    if o.env is not None:
        ctx.eq(sorted(o.warnings or []), sorted(ex["warnings"]), f"{label}: warnings")
        errs = schema.validate("operation-result", o.env)
        ctx.check(not errs, f"{label}: envelope is valid against the result schema", errs[:3])
        got_files = ((o.env.get("data") or {}).get("declared") or {}).get("inputFiles")
        if got_files is not None:
            errs_f = inputset.input_files_errors(inputset.expected_input_files(sb.root, sb.config), got_files)
            ctx.check(not errs_f, f"{label}: inputFiles equal the declared input set (inputSet.files, LC-332)", errs_f)
        want = copy.deepcopy(C.result_fixture(ex["result"]))
        got = sb.normalize(o.env)
        for d in (want, got):
            d.get("error", {}).pop("message", None)
            canon_golden(d)
        apply_lc141(want)
        if ex["result"].startswith(("results/r18", "results/r29", "results/r38")) or want.get("operation") == "inspect_environment":
            want["evidence"] = []         # D4/D5: a read or a refusal before the lock leaves no record (LC-088, LC-100, LC-103)
        if ex["result"].startswith("results/r29"):
            want["data"]["declared"]["classification"] = sorted({"db/named_volume_mount:ordinary", "app/named_volume_mount:ordinary", "db/container_env:sensitive"})
        ctx.check(got == want, f"{label}: envelope equals {ex['result']} after normalization",
                  {"got": got, "want": want})
    want_calls = [] if label.startswith("s22-") else sb.norm_expected(st["expectCalls"])  # definition refusals precede any call (LC-075)
    img_ls = ["<RUNTIME>", "image", "ls", "--no-trunc", "--format", "{{.ID}}"]
    if label.startswith(("s02-", "s10-")):
        want_calls = want_calls + [img_ls]   # D2: inspection after the failed build proves no new image (LC-015, LC-161)
    if label == "s15-purge-home/purge-again":
        # D3: the under-lock discovery of LC-103; the extra under-lock volume inspect calls are a product defect
        want_calls = want_calls + [["<RUNTIME>", "ps", "-a", "--no-trunc", "--filter", "label=devcontainer.local_folder=<ROOT>", "--format", "{{.ID}}"]]
    ctx.eq(sb.norm_calls(), want_calls, f"{label}: calls.log argument vectors")
    ctx.eq(sb.unexpected(), [], f"{label}: unexpected.log is empty")
