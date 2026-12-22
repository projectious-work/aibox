"""J-MG-01 to J-MG-05: preview, apply and repeat; a full conversion; the digest; harnesses; processkit."""

from __future__ import annotations

import json
import re

from . import checks as K
from . import model as M
from . import schema as jschema
from .core import journey
from .proj import case_box

TIME = re.compile(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d")


def golden_envelope(t, out, box, golden_rel: str, reqs) -> bool:
    """The envelope of a call against a golden of results/ after the symbols /ROOT, /STATE are put back; the digest-bearing
    members belong to the golden's symbolic root and are replaced by the run's own (their arithmetic is checked elsewhere)."""
    want = json.loads(json.dumps(t.c.json(golden_rel)))
    got = box.norm(out.env) if out.env else None
    if got is None:
        return t.check(False, "the call prints an envelope to compare with %s" % golden_rel, reqs=reqs, result=out)
    if "inputDigest" in want:
        d_want, p_want = want["inputDigest"], want["data"]["planId"]
        d_got, p_got = got.get("inputDigest"), (got.get("data") or {}).get("planId")
        txt = json.dumps(want).replace(d_want, str(d_got)).replace(p_want, str(p_got))
        want = json.loads(txt)
    want["requestId"] = got.get("requestId")
    want["actors"]["executor"] = "aibox"  # AM-23: the three goldens hold `operator`
    ok = t.check(jschema.equal(got, want), "the envelope equals the golden %s (paths, digest and request id substituted)" % golden_rel, reqs=reqs,
                 expected=want if len(json.dumps(want)) < 3000 else "see golden", actual=got if len(json.dumps(got)) < 3000 else "see output", result=out)
    return ok


def expected_dockerfile(t, local: str) -> str:
    """The Dockerfile with Dockerfile.local: the Template, then the tail that the golden of c23 shows, with that case's local text replaced."""
    tmpl = t.c.text("outputs/c01-minimal/.devcontainer/Dockerfile")
    gold = t.c.text("outputs/c23-root-user-and-layers/.devcontainer/Dockerfile")
    local23 = "RUN apt-get update && apt-get install -y jq\n"
    return tmpl + gold[len(tmpl):].replace(local23, local)


@journey("J-MG-01", ["MG-003", "MG-011", "MG-013", "MG-015", "MG-028", "MG-041", "MG-053", "MG-085", "MG-089"], "A minimal v0 project: preview, apply, repeat")
def j01(t):
    if not (t.need_aibox() and t.need_mgtest()):
        return
    box = case_box(t, "c01-minimal")
    before = box.everything()
    # 1. preview writes nothing and starts nothing (MG-003, MG-085)
    pv = box.preview()
    K.envelope_ok(t, pv, "migrate_preview", reqs="MG-013")
    K.preview_matches_case(t, "c01-minimal", pv, reqs="MG-013")
    K.tree_unchanged(t, box, before, "after preview", "MG-003")
    t.check(not box.shim_calls(), "preview starts no engine, Dev Container or network client (MG-003, MG-085)", reqs=["MG-003", "MG-085"], actual=box.shim_calls())
    t.check(not (box.migrations).exists(), "preview creates no migration state (not even the manifest)", reqs="MG-003")
    gp = box.call("preview", [], mg=True, request="req-1")
    golden_envelope(t, gp, box, "results/preview-succeeded.json", "MG-015")
    pv2 = box.preview()
    t.check(pv2.digest == pv.digest and pv2.planid == pv.planid, "two previews give the same plan id and digest", reqs="MG-010")
    # 2. apply
    ap = box.apply()
    K.envelope_ok(t, ap, "migrate_apply", reqs="MG-013")
    t.eq([ap.outcome, ap.exit, ap.activated], ["succeeded", 0, True], "apply with the digest succeeds, exit 0, data.activated true", reqs="MG-013", result=ap)
    t.check(not box.shim_calls(), "apply starts no container, build, pull or Dev Container CLI (MG-085)", reqs="MG-085", actual=box.shim_calls())
    t.eq(ap.manifest, str(box.plan_dir() / "manifest.json"), "data.manifest is the absolute path <state>/aibox/migrations/<planId>/manifest.json", reqs="MG-110")
    after_files = K.changed_files(before["project"], box.project_tree())
    out_paths = set(K.case_summary(t, "c01-minimal")["outputs"])
    t.eq(sorted(after_files), sorted(out_paths), "exactly the five planned files changed in the project; every other v0 file is untouched (MG-028)", reqs="MG-028")
    K.compare_golden_outputs(t, box, "c01-minimal", "MG-041")
    K.plan_equals_golden(t, box, "c01-minimal", "MG-011")
    man = box.manifest_doc() or {}
    t.check(not TIME.search(json.dumps(man)), "the plan holds no time value", reqs="MG-012")
    v0 = man.get("v0", {})
    t.eq([v0.get("apiVersion"), v0.get("kind"), v0.get("configSchema"), v0.get("pinnedVersion"), v0.get("imageVersion")],
         ["aibox.projectious.work/v1", "AiboxProject", "1.0.0", "0.35.6", "latest"], "the manifest records apiVersion, kind, config schema, pinned v0 version and image version", reqs="MG-053")
    dropped = {r["id"] for r in man.get("coverage", {}).get("rows", []) if r.get("disposition") == "dropped"}
    t.check({"CFG:aibox.profile", "CFG:aibox.config_schema"} <= dropped, "aibox.profile and the config schema are dropped with the reason of the catalogue", reqs="MG-053", actual=sorted(dropped))
    dev = K.json_file(t, box, ".devcontainer/devcontainer.json") or {}
    t.check("image" not in dev and "dockerComposeFile" not in dev, "no v0 member (image, dockerComposeFile) survives in the native definition", reqs="MG-041")
    t.check(not any(k in dev for k in ("containerEnv", "runArgs", "postCreateCommand", "forwardPorts")), "no default is written: absent settings stay absent", reqs="MG-041", actual=sorted(dev))
    # 3. the repeat
    snap = box.everything()
    rp = box.apply()
    t.eq([rp.outcome, rp.exit], ["no_change", 0], "the same apply again is no_change, exit 0", reqs="MG-089", result=rp)
    K.tree_unchanged(t, box, snap, "after the repeated apply", "MG-089")
    # negative: a source without aibox.toml
    nb = case_box(t, "b09-not-v0")
    npv = nb.preview()
    K.preview_matches_case(t, "b09-not-v0", npv, reqs="MG-013")
    golden_envelope(t, npv, nb, "results/preview-failed.json", "MG-013")


@journey("J-MG-02", ["MG-040", "MG-041", "MG-042", "MG-043", "MG-044", "MG-046", "MG-049", "MG-056", "MG-083"], "A full v0 project converts completely")
def j02(t):
    if not (t.need_aibox() and t.need_mgtest()):
        return
    box = case_box(t, "c02-full")
    pv = box.preview()
    K.preview_matches_case(t, "c02-full", pv, reqs="MG-040")
    t.check("v0_defaults_not_carried" in pv.codes, "the information about the v0 defaults that are not carried is present", reqs="MG-056", actual=sorted(pv.codes))
    ap = box.apply()
    t.eq([ap.outcome, ap.exit], ["succeeded", 0], "apply succeeds", reqs="MG-040", result=ap)
    K.compare_golden_outputs(t, box, "c02-full", ["MG-042", "MG-044", "MG-045", "MG-046", "MG-049"])
    dev = K.json_file(t, box, ".devcontainer/devcontainer.json") or {}
    ws = ((dev.get("customizations") or {}).get("aibox") or {})
    errs = jschema.validate(ws, t.c.foreign_schema("workspace-customization/v1/schemas/customization.schema.json"))
    t.check(not errs, "customizations.aibox validates against customization.schema.json", reqs=["MG-044", "MG-083"], actual=errs[:4])
    text = json.dumps(ws)
    t.check("gruvbox" in text and "dark" in text and "gruvbox-dark" not in text, "the theme gruvbox-dark is family gruvbox and mode dark", reqs="MG-044")
    t.check("powerline-pastel" in text and "pastel-powerline" not in text, "the prompt pastel-powerline is powerline-pastel", reqs="MG-044")
    t.check("extended" in text, "the tmux status alias is extended", reqs="MG-044")
    df = (box.project / ".devcontainer/Dockerfile").read_text()
    tmpl = t.c.text("outputs/c01-minimal/.devcontainer/Dockerfile")
    local = (box.project / ".devcontainer/Dockerfile.local").read_text()
    t.check(df.startswith(tmpl), "the Dockerfile is the Template Dockerfile first", reqs="MG-043")
    t.eq(df, expected_dockerfile(t, local), "Dockerfile.local follows the Template between `USER root` and `USER ${USERNAME}`, verbatim (form of the golden c23)", reqs="MG-043")
    t.check(not (box.project / ".devcontainer/docker-compose.yml").is_file() or json.dumps(dev).find("docker-compose") < 0, "the v0 Compose file stays unreferenced", reqs="MG-043")
    m = K.json_file(t, box, ".devcontainer/aibox-migration/managed-entries.json") or {}
    t.check(m.get("owner") == "migration" and all("env" not in s for s in m.get("mcpServers", [])), "the team MCP server is in managed-entries.json with owner migration and envPassthrough names only", reqs="MG-049", actual=m)
    t.check(not (box.project / ".devcontainer/private").exists(), "no private output lies in the project", reqs="MG-063")


@journey("J-MG-03", ["MG-010", "MG-011", "MG-012", "MG-080", "MG-081"], "The confirmation is bound to the digest; the plan is deterministic")
def j03(t):
    if not (t.need_aibox() and t.need_mgtest()):
        return
    box = case_box(t, "c02-full")
    a = box.call("preview", [], mg=True, seams={"AIBOX_TEST_CLOCK": "2026-12-20T12:00:00Z"})
    b = box.call("preview", [], mg=True, seams={"AIBOX_TEST_CLOCK": "2031-01-01T00:00:00Z"})
    t.check(a.digest and a.digest == b.digest and a.planid == b.planid, "a preview under another clock gives the same plan id and digest", reqs=["MG-010", "MG-012"], actual=[a.digest, b.digest])
    t.check(a.evidence == b.evidence, "the plan evidence (outputs, acknowledgements, digest) is equal under another clock", reqs="MG-010")
    ta = {c.get("observedAt") for c in a.conflicts}
    tb = {c.get("observedAt") for c in b.conflicts}
    t.check(ta != tb and ta and tb, "the observedAt of the findings is added by the envelope and follows the clock", reqs="MG-012", actual=[sorted(ta), sorted(tb)])
    pv = box.preview()
    ap = box.apply()
    t.eq(ap.outcome, "succeeded", "apply with the digest of the preview", reqs="MG-080", result=ap)
    man = box.manifest_doc() or {}
    t.eq(M.plan_digest(man) if man else None, pv.digest, "the digest is the sha256 of the canonical plan without exactly planId and confirmation.digest (computed independently)", reqs="MG-012")
    t.check(not TIME.search(json.dumps(man)), "the plan holds no time value", reqs="MG-012")
    t.eq(sorted(man.get("confirmation", {}).get("acknowledges", [])), sorted(pv.acknowledges), "confirmation.acknowledges lists the acknowledgement codes of the preview", reqs="MG-081")
    t.check(set(man.get("confirmation", {}).get("acknowledges", [])) >= {"backup_may_hold_private_data", "gitignore_changed"}, "the plan lists the acknowledgements; --yes with the digest acknowledges all of them", reqs="MG-081")
    # one source byte changes the digest; the old digest is refused and nothing is written
    box2 = case_box(t, "c02-full", "c02-changed")
    old = box2.preview()
    box2.write("README.md", box2.read("README.md") + "x")
    same = box2.preview()
    t.check(old.digest == same.digest, "a file that is no source (README.md) does not change the digest", reqs="MG-010")
    box2.write("aibox.toml", box2.read("aibox.toml") + "\n# one more byte\n")
    new = box2.preview()
    t.check(new.digest and new.digest != old.digest, "a change of one source byte gives another digest", reqs="MG-080", actual=[old.digest, new.digest])
    snap = box2.everything()
    stale = box2.apply(digest=old.digest, planid=old.planid)
    t.eq([stale.outcome, stale.code, stale.exit], ["refused", "input_changed", 2], "apply with the old digest is refused with input_changed, exit 2", reqs="MG-080", result=stale)
    K.tree_unchanged(t, box2, snap, "after the refused apply", "MG-080")
    t.check(not box2.migrations.exists(), "the refused apply writes no state", reqs="MG-080")
    bad = box2.apply(digest="sha256:" + "1" * 64)
    t.eq([bad.outcome, bad.code, bad.exit], ["refused", "input_changed", 2], "apply with a wrong digest is input_changed", reqs="MG-080", result=bad)
    nop = box2.call("apply", ["--yes"], mg=True)
    t.eq([nop.exit, nop.outcome, nop.code, (nop.env or {}).get("operation"), "reason=usage_error" in nop.res.err], [2, "failed", "invalid_input", "invalid_request", True],
         "--yes without --plan-id and --digest is a usage error, exit 2, with the invalid_request envelope of --format json (AM-22)", reqs="MG-081", result=nop)
    plain = box2.raw(["migrate", "apply", "--yes"], mg=True)
    t.eq([plain.exit, plain.res.out.strip() == ""], [2, True], "the same without --format is a usage error, exit 2, nothing on stdout (grammar g40)", reqs="MG-081", result=plain)


@journey("J-MG-04", ["MG-045", "MG-056"], "A harness-only project with a host-only harness; install and profile")
def j04(t):
    if not (t.need_aibox() and t.need_mgtest()):
        return
    def feats(box):
        d = K.json_file(t, box, ".devcontainer/devcontainer.json") or {}
        return d, sorted(k.split("aibox-features/")[-1].rsplit(":", 1)[0] for k in d.get("features", {}))
    def harness(d):
        return ((d.get("customizations") or {}).get("aibox") or {}).get("harnesses") or {}
    box = case_box(t, "c03-harness-only")
    pv = box.preview()
    K.preview_matches_case(t, "c03-harness-only", pv, reqs="MG-045")
    ap = box.apply()
    t.eq(ap.outcome, "succeeded", "c03 applies", reqs="MG-045", result=ap)
    d, fs = feats(box)
    t.check("ai/codex" in fs and "ai/claude" in fs and not any("cursor" in f or "openai" in f for f in fs), "openai becomes codex; cursor has no Feature", reqs="MG-045", actual=fs)
    order = harness(d).get("order", [])
    t.check("codex" in order and "claude" in order and order.index("codex") < order.index("claude") and "openai" not in json.dumps(harness(d)), "the order of ai.harness_order is kept with openai as codex", reqs="MG-045", actual=order)
    t.reading("AM-04")
    t.check("processkit_recommendation" in pv.codes, "c03 sets [context]: MG-051 and the golden summary give processkit_recommendation (journeys.md says none: AM-04)", reqs="MG-051", actual=sorted(pv.codes))
    t.check(not any("processkit" in k for k in d.get("features", {})), "no processkit Feature is invented for c03", reqs="MG-051")
    t.check("context.mode" not in json.dumps(d), "context.mode = harness-only is dropped", reqs="MG-040")
    box = case_box(t, "c24-profile-and-install-false")
    pv = box.preview()
    K.preview_matches_case(t, "c24-profile-and-install-false", pv, reqs="MG-045")
    t.check({"profile_headless_runner", "harness_install_false"} <= pv.codes, "profile headless-runner and install = false are information findings", reqs=["MG-045", "MG-056"])
    box.apply()
    d, fs = feats(box)
    t.check("ai/claude" not in fs and "ai/codex" in fs, "a harness with install = false gets no Feature; `enable` is accepted for `enabled`", reqs="MG-045", actual=fs)
    t.check("workspace/terminal" in fs and "headless-runner" not in json.dumps(d).lower(), "the definition stays interactive", reqs="MG-056")
    box = case_box(t, "c35-continue-and-mistral")
    pv = box.preview()
    K.preview_matches_case(t, "c35-continue-and-mistral", pv, reqs="MG-045")
    box.apply()
    d, fs = feats(box)
    t.check("ai/continue" in fs, "the v0 harness continue converts to the Feature ai/continue", reqs="MG-045", actual=fs)
    h = harness(d)
    t.check("mistral" not in json.dumps(h.get("order", [])) and "mistral" not in json.dumps(h.get("launch", {})), "mistral is in neither order nor launch", reqs="MG-045", actual=h)
    t.check(not any("mistral" in f for f in fs), "mistral gets no Feature", reqs="MG-045")
    box = case_box(t, "c28-atomic-group-and-mistral")
    pv = box.preview()
    t.check("harness_mistral_manual" in pv.acknowledges, "a project that selects mistral gets the acknowledgement harness_mistral_manual", reqs="MG-045", actual=pv.acknowledges)


@journey("J-MG-05", ["MG-051"], "A processkit project becomes a recommendation")
def j05(t):
    if not (t.need_aibox() and t.need_mgtest()):
        return
    box = case_box(t, "c04-processkit")
    keep = {r: M.tree(box.project / r) if (box.project / r).is_dir() else (box.project / r).read_bytes() for r in ("context", "AGENTS.md", "CLAUDE.md", "aibox.toml", "aibox.lock")}
    pv = box.preview()
    K.preview_matches_case(t, "c04-processkit", pv, reqs="MG-051")
    rec = [c for c in pv.conflicts if c.get("code") == "processkit_recommendation"]
    t.check(bool(rec), "the plan has the acknowledgement processkit_recommendation", reqs="MG-051", actual=sorted(pv.codes))
    blob = json.dumps(rec)
    t.reading("AM-05")
    t.check(all(str(c.get("source", "")).startswith("v0:") for c in rec) and "processkit" in blob, "the acknowledgement names its v0 source (the golden finding does not hold the version: AM-05)", reqs="MG-051", actual=blob[:400])
    if "v0.19.0" not in blob:
        t.note("AM-05: MG-051 says the acknowledgement names the v0 source and version; the finding does not hold the version v0.19.0")
    box.apply()
    dev = K.json_file(t, box, ".devcontainer/devcontainer.json") or {}
    t.check(not any("processkit" in k for k in dev.get("features", {})) and "processkit" not in json.dumps((dev.get("customizations") or {}).get("aibox", {})), "no processkit Feature or reference is invented", reqs="MG-051")
    now = {r: M.tree(box.project / r) if (box.project / r).is_dir() else (box.project / r).read_bytes() for r in keep}
    t.check(now == keep, "context/, AGENTS.md, CLAUDE.md, aibox.toml and aibox.lock stay unchanged", reqs=["MG-051", "MG-028"])
    t.check(("0123456789abcdef0123456789abcdef01234567" not in json.dumps(dev)) and ("1" * 64 not in json.dumps(dev)), "no digest is invented from the lock", reqs="MG-051")
    # the decisions file supplies a reference
    box = case_box(t, "c04b-processkit-owner-reference")
    pv = box.preview()
    K.preview_matches_case(t, "c04b-processkit-owner-reference", pv, reqs="MG-051")
    box.apply()
    dev = K.json_file(t, box, ".devcontainer/devcontainer.json") or {}
    ref = [k for k in dev.get("features", {}) if "processkit" in k]
    t.eq(ref, ["ghcr.io/example/processkit/processkit:1"], "with the decisions file the definition holds exactly that reference", reqs="MG-051", result=box.last)
    # negative: an invalid reference
    bad = case_box(t, "c04b-processkit-owner-reference", "c04b-invalid")
    bad.decisions = {"schemaVersion": "aibox.migration-decisions/v1", "processkitFeature": "NOT A REFERENCE"}
    bad.init()
    pv = bad.preview()
    t.check("decisions_invalid" in pv.blockers and pv.outcome == "refused" and pv.exit == 6, "an invalid reference in the decisions file is decisions_invalid", reqs=["MG-051", "MG-065"], result=pv)
