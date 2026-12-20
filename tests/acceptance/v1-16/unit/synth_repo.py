"""A synthetic repository for the self-test: the clone plus what the implementation of V1-16 adds, written from the contract only
(guide pages, templates/knowledge, examples/doctor-fault, docs-site/guide-lint.json). It stands in for the candidate commit."""
from __future__ import annotations

import json
import os
import shutil
import sys
from pathlib import Path

SKIP = {".git", "node_modules", ".gocache", "public"}


def copy_tree(src: Path, dst: Path):
    def cp(s, d):
        try:
            os.link(s, d)
        except OSError:
            shutil.copy2(s, d)
    shutil.copytree(src, dst, symlinks=True, ignore=lambda d, names: [n for n in names if n in SKIP], copy_function=cp)


def relwrite(path: Path, text: str, mode=None):
    if path.exists() or path.is_symlink():
        path.unlink()           # never write through a hard link shared with the clone
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)
    if mode:
        os.chmod(path, mode)


def page(g, facts, codes_by_guide, titles):
    f = facts.get(g["id"], {})
    files = ", ".join(f"`{x}`" for x in f.get("files", [])) or "the project files"
    val = "\n".join(f"   ```sh\n   {v}\n   ```" for v in f.get("validate", [])) or ""
    codes = ", ".join(f"`{c}`" for c in sorted(set(f.get("doctorCodes", [])) | set(codes_by_guide.get(g["id"], [])))) or "none"
    related = "\n".join(f"- [{titles[r]}]({r}.md)" for r in g["related"])
    fm = f"---\ntitle: {g['title']}\ndescription: {g['summary']}\nweight: 10\n"
    extra = ""
    if g["id"] == "doctor":
        fm += "examples:\n  - command: aibox doctor --context local --project examples/doctor-fault --format json\n    exit: 2\n"
        extra = "\n   ```sh\n   aibox doctor --context local --project examples/doctor-fault --format json\n   ```\n"
    fm += "---\n\n"
    steps = [f"Edit {files}. The actor is {f.get('actor', 'the user')}.", f"Activation: {f.get('activation', 'none')}. Apply the change that way.{extra}", "Validate the result:\n" + val]
    if g["id"] == "themes":
        steps.append("The project default is set in the definition; a personal override is set in your own settings and shadows the project default.")
    if g["id"] == "features":
        steps.append("Copy the template `feature` and read the guide `adapt-feature` to adapt a Feature of aibox.")
    if g["id"] == "adapt-feature":
        steps = ["(R1) Copy the directory of the Feature to `.devcontainer/features/<id>`; the files are `.devcontainer/features/<id>/devcontainer-feature.json`, `.devcontainer/features/<id>/lib/catalog.sh`, `.devcontainer/features/<id>/install.sh` and `.devcontainer/devcontainer.json`. Doctor codes: `feature.adaptation`, `feature.dependencies`, `feature.ownership`.",
                 "(R2) In devcontainer-feature.json set `id` and `name` to `<id>` and add the new version to the enum of options.version, in ascending version order.",
                 "(R3) In lib/catalog.sh replace the generated-file header by an ownership note, set `AIBOX_FEATURE_ID` to `local/<id>` and add the version to AIBOX_FEATURE_VERSIONS.",
                 "(R4) In install.sh add one line per architecture for the version with the SHA-256 of the producer's archive, ascending by version, amd64 before arm64.",
                 "(R5) In .devcontainer/devcontainer.json select the copy as `./features/<id>` with the option version.",
                 "(R6) Rewrite a dependsOn reference to the copy where another Feature of the project depends on the original.",
                 "(R7) Run `aibox doctor --context local --project . --format json` and read the guide named by each remediation.",
                 "(R8) Rebuild with the Dev Container CLI (activation: rebuild); the aibox executable is not needed."]
    body = "".join(f"{i}. {s}\n" for i, s in enumerate(steps, 1))
    stat = ""
    if g["id"] == "adapt-feature":
        stat = ("\nA copy of a Feature belongs to the project, which maintains its pins. A header that says do not edit describes the generated source of aibox, not the copy. "
                "The recipe needs no aibox executable to build.\n")
    return (fm + f"# {g['title']}\n\n## applies-to\n\n{g['summary']} It applies to aibox 1.x. Actor: {f.get('actor', 'user')}.\n\n## prerequisites\n\n- The `aibox` executable and a project with a native definition.\n"
            f"- Doctor codes: {codes}.\n\n## procedure\n\n{body}\n## validation\n\nThe expected result: no finding of severity error or warning fails.{stat}\n## undo\n\nUndo the edit with your version control.\n\n## related\n\n{related}\n")


def make(src: Path, dst: Path) -> Path:
    copy_tree(src, dst)
    cat = json.loads((src / "docs/specs/guidance/v1/fixtures/catalog.golden.json").read_text())
    facts = json.loads((src / "docs/specs/guidance/v1/interfaces.json").read_text())["taskFacts"]
    doc = json.loads((src / "docs/specs/doctor/v1/interfaces.json").read_text())["registry"]["checks"]
    by = {}
    for c in doc:
        by.setdefault(c["guide"], []).append(c["code"])
    titles = {g["id"]: g["title"] for g in cat["guides"]}
    for g in cat["guides"]:
        p = dst / g["source"]
        relwrite(p, page(g, facts, by, titles))
    gf = src / "docs/specs/guidance/v1/fixtures"
    for t in ("feature", "local-feature"):
        for f in (gf / "templates" / t).rglob("*"):
            if f.is_file():
                relwrite(dst / "templates/knowledge" / t / f.relative_to(gf / "templates" / t), f.read_text(), 0o755 if f.suffix == ".sh" else None)
    relwrite(dst / "templates/knowledge/feature/lib/aibox-feature.sh", (src / "features/lib/aibox-feature.sh").read_text())
    shutil.rmtree(dst / "examples/doctor-fault", ignore_errors=True)
    copy_tree(src / "docs/specs/doctor/v1/fixtures/projects/fault", dst / "examples/doctor-fault")
    stale = json.loads((gf / "guides/profile.json").read_text())
    relwrite(dst / "docs-site/guide-lint.json", json.dumps(stale, indent=2) + "\n")
    dd = json.loads((src / "docs/specs/doctor/v1/interfaces.json").read_text())["docs"]
    gold = (src / "docs/specs/doctor/v1/fixtures/reference-table.golden.md").read_text()
    for pg in dd["pages"]:
        body = f"---\ntitle: {pg['title']}\ndescription: {pg['title']}\nweight: 10\n---\n\n"
        for sec in pg["sections"]:
            body += f"## {sec}\n\n"
            if sec == "registry-table":
                body += gold + "\n"
            elif sec == "read-only-guarantee":
                body += "".join(f"{x}.\n\n" for x in dd["requiredStatements"])
            else:
                body += f"Text of {sec}.\n\n"
        relwrite(dst / pg["path"], body)
    rp = dst / "docs-site/content/docs/interfaces/resources.md"
    old = (src / "docs-site/content/docs/interfaces/resources.md").read_text() if (src / "docs-site/content/docs/interfaces/resources.md").exists() else "# Resources\n"
    tab = "\n## Guide index\n\n| topic | title |\n|---|---|\n" + "".join(f"| `{g['id']}` | {g['title']} |\n" for g in cat["guides"])
    tab += "\n## Template index\n\n| template |\n|---|\n" + "".join(f"| `{t['id']}` |\n" for t in cat["templates"])
    tab += "\nThe resources are optional. Reserved identifiers: " + ", ".join(f"`{k}`" for k in json.loads((src / "docs/specs/guidance/v1/interfaces.json").read_text())["reserved"]) + ".\n"
    relwrite(rp, old + tab)
    return dst


if __name__ == "__main__":
    make(Path(sys.argv[1]), Path(sys.argv[2]))
