"""J-PV-20: recipes and the exposure analysis of `aibox-tex check`."""

from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path

from .lib import Box, T, journey, pv, tex_project, tree_files, write
from .j_latex import jres

SEVERITY_ERRORS = None


def reference(t: T):
    """The reference model of the specification (spec tooling, not product code): only the YAML renderer is used."""
    p = t.tools.repo / "scripts" / "spec" / "workspace_preview_reference.py"
    if not p.is_file():
        from .lib import MissingInput
        raise MissingInput(str(p))
    if str(p.parent) not in sys.path:
        sys.path.insert(0, str(p.parent))
    spec = importlib.util.spec_from_file_location("pv_reference", p)
    m = importlib.util.module_from_spec(spec)
    sys.modules["pv_reference"] = m
    spec.loader.exec_module(m)
    return m


def exposure_box(t: T, ec: dict, compose: dict, ref) -> Box:
    box = Box(t, label="expo", fakes=["latexmk", "lualatex"], seccomp=None)
    tex_project(box, {"engine": "lualatex", "documents": [{"name": "a", "source": "a.tex"}]},
                extra_def={"dockerComposeFile": ["docker-compose.yml"], "service": "workspace", "workspaceFolder": "/workspaces/project"})
    write(box.ws / ec["composeDir"] / "docker-compose.yml", ref.to_yaml(compose) + "\n")
    return box


@journey("J-PV-20", "offline", ["PV-121", "PV-170", "PV-171", "PV-172", "PV-173", "PV-174", "PV-187", "PV-189"])
def j20(t: T) -> None:
    c = pv(t)
    I = c.interfaces
    ref = reference(t)
    for name in ("compose-loopback", "compose-loopback-port-18765", "compose-loopback-test-registry", "compose-forward-port"):
        with t.case("valid recipe " + name):
            rec = c.fixture(f"recipes/{name}.json")
            t.eq(c.validate("preview-recipe", rec), [], "the recipe validates against preview-recipe.schema.json", reqs="PV-171")
            for k in I["previewSite"]["requiredServiceMembers"]["forbidden"]:
                t.check(k not in rec, f"the recipe has no member {k}", reqs=["PV-172", "PV-189"])
            t.check(rec.get("read_only") is True and rec.get("user") == "65532:65532" and rec.get("cap_drop") == ["ALL"] and rec.get("mem_limit") == "128m" and rec.get("pids_limit") == 64,
                    "read-only root, user 65532, all capabilities dropped, 128 MiB, 64 processes", reqs="PV-172", actual={k: rec.get(k) for k in ("read_only", "user", "cap_drop", "mem_limit", "pids_limit")})
            vols = rec.get("volumes", [])
            t.check(len(vols) == 1 and vols[0].get("read_only") is True and vols[0].get("target") == "/preview", "exactly one read-only mount at /preview", reqs="PV-172", actual=vols)
            t.check("@sha256:" in rec.get("image", ""), "the image is referenced by digest", reqs="PV-171")
            if name != "compose-forward-port":
                ports = rec.get("ports", [])
                t.check(len(ports) == 1 and ports[0].get("host_ip") in ("127.0.0.1", "::1") and ports[0].get("target") == 8765, "one loopback publication of the target port 8765", reqs="PV-173", actual=ports)
    base = c.fixture("recipes/compose-loopback.json")
    t.eq(c.validate("preview-recipe", {**base, "ports": [{**base["ports"][0], "published": "18765"}]}), [], "a published port other than 8765 is valid", reqs="PV-173")
    t.check(c.validate("preview-recipe", {**base, "ports": [{**base["ports"][0], "host_ip": "0.0.0.0"}]}) != [], "a publication on all interfaces is not a valid recipe", reqs="PV-173")
    inv = ["r01-public-host-ip", "r02-writable-mount", "r03-root-user", "r04-privileged", "r05-tag-not-digest", "r06-two-volumes", "r07-ports-and-expose", "r08-mounts-parent", "r09-cap-add",
           "r10-rootfs-writable", "r11-environment", "r12-no-ports-no-expose", "r13-security-opt", "r14-other-registry", "r15-published-port-low"]
    for n in inv:
        with t.case("invalid recipe " + n):
            t.check(c.validate("preview-recipe", c.fixture(f"recipes/invalid/{n}.json")) != [], "the invalid recipe is rejected by the schema", reqs=["PV-171", "PV-172"])
    with t.case("rendered YAML"):
        for name in ("compose-loopback", "compose-forward-port"):
            want = c.path(f"fixtures/recipes/rendered/{name}.yml").read_text()
            got = ref.to_yaml({"services": {I["previewSite"]["serviceName"]: c.fixture(f"recipes/{name}.json")}}) + "\n"
            t.eq(got, want, f"the reference renderer gives rendered/{name}.yml", reqs="PV-170")
    with t.case("lifecycle classification (environment-lifecycle@v2)"):
        p = t.tools.repo / "docs" / "specs" / "environment-lifecycle" / "v2" / "interfaces.json"
        txt = p.read_text() if p.is_file() else ""
        rows = json.loads(txt)["compose"]["classification"]["map"] if txt else []
        t.check(any("security_opt (any)" in r["key"] and r.get("kind") == "privileged" for r in rows), "environment-lifecycle@v2 classifies security_opt as privileged", reqs=["PV-172", "PV-189"])
        t.check(any("volumes" in r["key"] and "bind_mount" in r["rule"] for r in rows), "and a relative bind mount by its mount rules (bind_mount: sensitive)", reqs="PV-189")
    # the exposure analysis through aibox-tex check
    ec = c.fixture("recipes/exposure-cases.json")
    gold = c.fixture("recipes/exposure.golden.json")
    classes = {k: v[0] for k, v in I["findings"].items()}
    for case in ec["cases"]:
        with t.case(case["id"]):
            box = exposure_box(t, ec, case["compose"], ref)
            before = tree_files(box.ws)
            r = box.tex(["check", "--project", str(box.ws), "--format", "json"], timeout=40)
            doc = jres(r)
            if not t.check(doc is not None and r.exit == 0, "check exits 0 and prints JSON", reqs="PV-187", result=r):
                continue
            ids = [f["id"] for f in doc["findings"]]
            want = gold[case["id"]]
            got = sorted(i for i in ids if i.startswith("preview_") and i not in ("preview_lifecycle_approval", "preview_cache_dir_missing"))
            t.eq(got, sorted(want), "the exposure findings equal exposure.golden.json", reqs=["PV-173", "PV-187"], result=r)
            t.eq([f["id"] for f in doc["findings"]], sorted(ids), "findings are reported as a sorted list", reqs="PV-187")
            has_err = any(classes[i] == "error" for i in want)
            txt = box.tex(["check", "--project", str(box.ws)], timeout=40).out
            line = "preview exposure: not read-only loopback" if has_err else "preview exposure: loopback, read-only"
            t.check(line in txt.splitlines(), f"the printed line is `{line}`", reqs="PV-187", actual=txt[-300:])
            if case["id"] in ("e01-loopback-recipe", "e29-published-other-port", "e30-test-registry-digest"):
                t.check("preview_lifecycle_approval" in ids, "the notice preview_lifecycle_approval is reported (relative bind mount)", reqs="PV-189", actual=ids)
            t.eq({k: v for k, v in tree_files(box.ws).items() if not k.startswith(".latex-cache")}, {k: v for k, v in before.items() if not k.startswith(".latex-cache")},
                 "aibox-tex check writes no Compose file and no file of the project", reqs=["PV-173", "PV-132"])
    with t.case("preview keys are not LaTeX configuration"):
        for key in ("bind", "port", "enabled", "engine", "allow_public"):
            box = Box(t, label="pk", fakes=["latexmk", "lualatex"], seccomp=None)
            tex_project(box, {"documents": [{"name": "a", "source": "a.tex"}], "preview": {key: "x"}})
            r = box.tex(["list", "--project", str(box.ws), "--format", "json"])
            t.eq((r.exit, sorted(f["id"] for f in (jres(r) or {}).get("findings", []))), (4, ["unknown_member"]), f"preview.{key} is unknown_member", reqs=["PV-121", "PV-173"], result=r)
    with t.case("in-container variant and the preview command"):
        box = Box(t, label="pv", fakes=["latexmk"], seccomp=None)
        r = box.tex(["preview", "--help"], timeout=15)
        t.check(r.exit in (0, 2) and ("--port" in r.out + r.err and "--allowed-host" in r.out + r.err), "aibox-tex preview takes --port and --allowed-host", reqs="PV-174", result=r)
