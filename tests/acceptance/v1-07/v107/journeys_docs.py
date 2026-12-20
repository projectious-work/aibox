"""J-CT-04: the recipes, the index, the schemas and the documentation claims."""

from __future__ import annotations

import glob
import json
import re
from pathlib import Path

from . import devcfg, docs
from .canary import SHAPE
from .contract import CONTRACT
from .framework import T, journey
from .journeys_scan import ensure_site
from .site import page_html

SECRET_MEMBER = re.compile(r"(?i)(secret|token|passw|credential|api_?key|private_?key|locator|key_?file|"
                           r"host_?path|source_?path|host_?source|age_?key|decrypt)")
PLACEHOLDER = re.compile(r"<[A-Z][A-Z0-9_]*>")
NEGATION = re.compile(r"(?i)\b(not|never|no claim|n't|cannot|without claiming|do not)\b")
NO_SECRETS_CLAIM = re.compile(r"(?i)\b(contains?|holds?|has|have|is free of|free of|without any)\s+no\s+(secrets?|credentials?)\b|"
                              r"\b(secret|credential)[- ]free\s+(home|volume|container|image)\b")
REDACTION_OK = re.compile(r"(?i)redact\w*[^.]{0,80}\b(safe|fine|acceptable|ok)\b[^.]{0,40}\bprint")
MEDIATE_CLAIM = re.compile(r"(?i)aibox\s+(policy\s+)?(mediates|enforces|approves)[^.]{0,80}(native|devcontainer|docker)")
HEDGE = re.compile(r"(?i)\b(until|not|never|does not|doesn't|no longer|cannot)\b")


def claims_mediation(text: str) -> list[str]:
    """Sentences that claim aibox policy mediates an independently invoked native tool."""
    return [s for s in docs.sentences(text) if MEDIATE_CLAIM.search(s) and not HEDGE.search(s)]

UNTESTED = {"docker desktop": r"docker desktop|macos", "podman": r"podman", "arm64": r"arm64",
            "remote daemon": r"remote[- ]daemon"}

# (requirement, description, regex) evaluated on the whole page, case-insensitive, dot matches newline.
ALL_RECIPES = [
    ("CT-031", "approval is a decision of the human operator", r"human operator"),
    ("CT-031", "approval is made outside the repository", r"outside the repository"),
    ("CT-031", "a hook, Feature or in-container request cannot grant approval", r"(lifecycle hook|hook)[^.]*feature|feature[^.]*hook"),
    ("CT-031", "a changed input needs a new review", r"new review"),
    ("CT-036", "a sensitive request must not be approved without review", r"without review"),
    ("CT-103", "the credential is work-scoped", r"work[- ]scoped"),
    ("CT-103", "a credential that would grant host access is not approvable",
     r"not approvable|must not be approved|cannot be approved|do not approve|refuse"),
]
PER_MODE: dict[str, list[tuple[str, str, str]]] = {
    "no-secret": [],
    "persistent-home": [
        ("CT-041", "a credential made inside the container stays in the named home after removal", r"(stays|remains|persists|retained)[^.]*(home|volume)|(home|volume)[^.]*(stays|remains|persists|retained)"),
        ("CT-041", "the home is not a host secret transfer", r"not a (host )?(secret )?transfer|not .{0,20}transfer"),
        ("CT-041", "moving a host auth directory needs an explicit scoped migration", r"explicit[^.]*scoped migration|scoped migration"),
        ("CT-014", "the entire home volume is sensitive", r"entire (persistent )?home volume[^.]*sensitive|sensitive[^.]*entire (persistent )?home volume"),
        ("CT-042", "the owner and mode of $HOME are stated", r"owner[^.]*mode|mode[^.]*owner"),
        ("CT-042", "provider credential files are restricted to the container user", r"restrict[^.]*container user|container user[^.]*restrict"),
        ("CT-076", "the home and its backups are sensitive", r"backup"),
    ],
    "file-bind": [
        ("CT-043", "one named file or directory bound readonly", r"readonly"),
        ("CT-043", "/run/secrets/<NAME> is preferred", r"/run/secrets/<NAME>"),
        ("CT-043", "a target in the home volume creates root-owned stub directories and a file that persist", r"root-owned[^.]*stub|stub[^.]*root-owned"),
        ("CT-043", "target user access and provider permission rules are checked", r"permission"),
        ("CT-045", "the user gives the real path and checks test ! -L", r"test ! -L"),
        ("CT-045", "Docker follows a symlink in a bind source", r"symlink"),
        ("CT-045", "aibox does not check it", r"aibox does not (check|verify)|not checked by aibox"),
        ("CT-017", "a bind-mounted host file stays owned by the host user and is not removed by aibox cleanup", r"owned by the host user[^.]*|stays owned"),
        ("CT-060", "a bind source is resolved on the daemon host", r"daemon host"),
        ("CT-060", "a remote daemon changes where the source is and is untested", r"remote daemon"),
        ("CT-025", "target path, owner and mode follow containerUser and the home of a custom user", r"custom[- ]user|containerUser"),
    ],
    "agent-socket": [
        ("CT-046", "SSH_AUTH_SOCK is the only variable set", r"SSH_AUTH_SOCK"),
        ("CT-046", "no private key is copied into the container", r"no private key|never[^.]*private key|private key[^.]*(never|not)"),
        ("CT-046", "a dedicated work key held with ssh-add -c or a destination constraint", r"ssh-add -c"),
        ("CT-046", "a destination-constrained key is the alternative", r"destination[- ]constrain"),
        ("CT-046", "the exact socket mount is stated", r"/run/host-agent\.sock"),
        ("CT-015", "a process with socket access can act as the user while connected", r"(act|sign) as the user|while connected"),
        ("CT-034", "no runtime socket is mounted", r"runtime socket|docker\.sock|podman"),
        ("CT-060", "a bind source is resolved on the daemon host", r"daemon host"),
    ],
    "env-var": [
        ("CT-015", "other container processes can read the value", r"other container processes"),
        ("CT-015", "runtime inspection shows the value", r"runtime inspection"),
        ("CT-015", "process descendants inherit the value", r"descendants"),
        ("CT-015", "a file or an agent is preferred where available", r"file or an agent|file-bind[^.]*agent-socket|prefer"),
        ("CT-016", "aibox --env-file does not inject values", r"--env-file"),
        ("CT-016", "AIBOX_ENV_FILE does not inject values", r"AIBOX_ENV_FILE"),
        ("CT-016", "neither injects into the container", r"(not|never)[^.]*inject|inject[^.]*(not|never)|does not inject"),
        ("CT-104", "inspect does not read Compose files or Feature metadata", r"not_inspected"),
        ("CT-104", "inspect does not read Compose files", r"compose"),
        ("CT-048", "no secret literal in devcontainer.json", r"literal"),
        ("CT-049", "the locations where the canary may appear are listed", r"docker inspect|runtime inspection"),
    ],
    "sops-age": [
        ("CT-050", "only ciphertext in the project, the age key outside it", r"ciphertext"),
        ("CT-050", "the age key stays outside the project and image", r"age key[^.]*outside|outside[^.]*age key"),
        ("CT-050", "the native sops decrypt --output command", r"sops decrypt --output"),
        ("CT-051", "decryption is a manual step, never in initializeCommand, a Feature or aibox", r"initializeCommand"),
        ("CT-051", "never silently on up", r"silent|manual"),
        ("CT-052", "umask 077", r"umask 077"),
        ("CT-052", "the output directory mode 0700", r"0700"),
        ("CT-052", "the output file mode 0600", r"0600"),
        ("CT-052", "the output directory lies outside the project and Git", r"outside the project"),
        ("CT-052", "the precheck, not sops, enforces the directory mode", r"precheck"),
        ("CT-054", "a manual cleanup that removes the host plaintext after stop and after a failed start", r"failed start"),
        ("CT-054", "a check that the plaintext is gone", r"(is gone|no longer exists|test ! -e|ls )"),
        ("CT-083", "the lifetime of the plaintext", r"lifetime"),
        ("CT-060", "a bind source is resolved on the daemon host", r"daemon host"),
    ],
    "broker-openbao": [
        ("CT-013", "a manual native workflow", r"manual native workflow"),
        ("CT-013", "aibox does not automate or advertise it", r"(does not|not) automate[^.]*advertise|automate or advertise"),
        ("CT-013", "what was not tested is listed", r"not tested"),
        ("CT-064", "workload identity, lease and file rendering", r"workload identity"),
        ("CT-064", "lease", r"lease"),
        ("CT-064", "no operator root token or operator broker credential is mounted or passed", r"root token"),
        ("CT-064", "outage or expiry is visible and never replaced by stale plaintext", r"stale plaintext"),
        ("CT-064", "aibox ships no Feature or Compose fragment", r"no Feature or Compose fragment|ships no"),
        ("CT-064", "a link to the broker documentation", r"https?://"),
    ],
    "buildkit": [
        ("CT-057", "RUN --mount=type=secret or type=ssh", r"RUN --mount=type=(secret|ssh)"),
        ("CT-057", "no ARG, ENV or COPY for the secret", r"\bARG\b[^.]*\bENV\b|\bENV\b[^.]*\bCOPY\b|\bARG\b[^.]*\bCOPY\b"),
        ("CT-057", "a build secret is not a runtime credential", r"not a runtime credential"),
        ("CT-063", "the page names buildkit-probe.json", r"buildkit-probe\.json"),
    ],
}
VISIBILITY = {"file-bind": r"container user", "agent-socket": r"sign as the user|act as the user",
              "env-var": r"other container processes", "sops-age": r"decrypted file",
              "broker-openbao": r"rendered file|lease", "buildkit": r"build step",
              "persistent-home": r"backup"}
PROVIDER_PREREQ = {"agent-socket": r"ssh-agent|ssh-add", "sops-age": r"\bsops\b[^.]*\bage\b|\bage\b[^.]*\bsops\b",
                   "buildkit": r"buildkit|buildx"}


def find(t: T, text: str, regex: str, what: str, req: str = "") -> bool:
    return t.check(re.search(regex, text, re.I | re.S) is not None, f"{req + ': ' if req else ''}{what}")


def property_names(node, acc: set[str]) -> None:
    if isinstance(node, dict):
        for k, v in node.items():
            if k == "properties" and isinstance(v, dict):
                acc.update(v)
            property_names(v, acc)
    elif isinstance(node, list):
        for x in node:
            property_names(x, acc)


@journey("J-CT-04", CONTRACT.covers("J-CT-04"))
def j_ct_04(t: T) -> None:
    repo = t.ctx.repo
    site = ensure_site(t)
    cred_dir = repo / "docs-site" / "content" / "docs" / "credentials"
    pages: dict[str, docs.Page] = {}
    for mode, info in CONTRACT.modes.items():
        path = repo / info["recipePath"]
        with t.case(f"{mode}: page exists"):
            if t.require_file(path, info["recipePath"]):
                pages[mode] = docs.parse(path.read_text())
    index_path = cred_dir / "_index.md"
    with t.case("index: page exists"):
        index = docs.parse(index_path.read_text()) if t.require_file(index_path, "docs-site/content/docs/credentials/_index.md") else None
    all_text = "\n".join(p.read_text() for p in sorted(cred_dir.rglob("*.md"))) if cred_dir.is_dir() else ""

    for mode, page in pages.items():
        info = CONTRACT.modes[mode]
        with t.case(mode):
            check_structure(t, mode, page)
            check_card(t, mode, page)
            check_snippet(t, mode, page, repo)
            text = page.text
            for req, what, rx in ALL_RECIPES + PER_MODE.get(mode, []):
                find(t, text, rx, what, req)
            if mode in VISIBILITY:
                vis = page.section("visibility")
                find(t, vis.text if vis else "", VISIBILITY[mode], "the visibility section states who can see the credential", "CT-015")
            for anchor in ("rotation", "revocation"):
                sec = page.section(anchor)
                find(t, sec.text if sec else "", r"\bowner\b", f"the {anchor} section names the owner of the step", "CT-017")
            cleanup = page.section("cleanup")
            ctext = cleanup.text if cleanup else ""
            for what, rx in (("a normal stop", r"stop"), ("a failed start", r"fail"), ("removal", r"remov"),
                             ("the host", r"\bhost\b"), ("the container", r"container"), ("the image", r"\bimage\b"),
                             ("the home volume", r"home")):
                find(t, ctext, rx, f"the cleanup section states what exists for {what}", "CT-082")
            if mode == "file-bind":
                find(t, ctext, r"stub", "the cleanup section lists the root-owned stubs that stay in the volume", "CT-082")
            if mode in PROVIDER_PREREQ:
                pre = page.section("prerequisites")
                find(t, pre.text if pre else "", PROVIDER_PREREQ[mode], "prerequisites name the provider and how to check it", "CT-059")
            plat = page.section("platform-support")
            ptext = plat.text if plat else ""
            if info["status"] != "manual":
                find(t, ptext, r"linux/amd64", "platform support names linux/amd64 with Docker", "CT-010")
                for name, rx in UNTESTED.items():
                    find(t, ptext, rx, f"platform support marks {name} untested", "CT-046")
                find(t, ptext, r"untested", "platform support says untested")
            t.check(SHAPE.search(text) is None, "the page holds no canary-shaped string", )
            t.eq(claims_mediation(text), [], "the page does not claim aibox policy mediates a native tool (CT-032)")
            check_claims(t, page.prose())
    if "env-var" in pages:
        with t.case("env-var: variants and status"):
            text = pages["env-var"].text
            for variant, v in CONTRACT.interfaces["envVariants"].items():
                if isinstance(v, dict):
                    find(t, text, re.escape(variant), f"the variant {variant} is named and marked", "CT-048")
            status = env_var_page_status(index_row("env-var", index), text)
            known = host_summary(repo).get("envVarStatus")
            if known in ("qualified", "manual"):
                t.eq(status, known, "the env-var page states the status J-CT-13 recorded for this candidate (CT-102)")
                status = known
            elif status is None:
                t.check(states_pending(text) or states_pending(index_row("env-var", index)),
                        "no J-CT-13 result exists: the page states a status or that it is pending the host run (CT-102)")
                status = "pending"
            else:
                t.check(True, "no J-CT-13 result exists: the page states a status")
            manual = status != "qualified"
            if status == "pending":
                pass
            elif manual:
                find(t, text, r"file-bind", "a manual env-var recipe points to file-bind", "CT-102")
                find(t, text, r"agent-socket", "a manual env-var recipe points to agent-socket", "CT-102")
                find(t, text, r"not.recommended", "a manual env-var recipe lists the leak locations per variant", "CT-102")
            else:
                find(t, text, r"\brecommended\b", "a qualified env-var recipe names the recommended variants", "CT-102")
    if "buildkit" in pages:
        with t.case("buildkit: selected branch"):
            text = pages["buildkit"].text
            branch = check_branch_state(t, pages["buildkit"], probe_file(repo))
            if branch == "A":
                find(t, text, r'build\.options', "branch A declares build.options", "CT-061")
                find(t, text, r'"--secret",\s*"id=<SECRET_NAME>,env=<NAME>"', "branch A uses the placeholder secret option", "CT-061")
                find(t, text, r"devcontainer build", "branch A uses the native devcontainer build", "CT-061")
            elif branch == "B":
                find(t, text, r"docker buildx build --secret id=<SECRET_NAME>,env=<NAME>", "branch B builds with docker buildx build --secret", "CT-062")
                find(t, text, r"outside the Dev Container CLI", "branch B says the build is outside the Dev Container CLI", "CT-062")
            sec = pages["buildkit"].section("configuration")
            body = "\n".join(sec.lines) if sec else ""
            t.check(not re.search(r"^\s*(ARG|ENV|COPY)\b[^\n]*(SECRET|TOKEN|fixture_token)", body, re.I | re.M),
                    "no ARG, ENV or COPY carries the secret", )
    check_index(t, index, all_text, host_summary(repo).get("envVarStatus"))
    check_global_claims(t, all_text, pages)
    with t.case("schemas hold no secret-bearing member (CT-006)"):
        files = sorted(glob.glob(str(repo / "schemas" / "**" / "*.json"), recursive=True))
        files += [str(repo / "docs" / "specs" / "workspace-customization" / "v1" / "schemas" / "customization.schema.json"),
                  str(CONTRACT.sl / "schemas" / "process-settings.schema.json")]
        for f in files:
            if t.require_file(Path(f)):
                names: set[str] = set()
                property_names(json.loads(Path(f).read_text()), names)
                t.eq(sorted(n for n in names if SECRET_MEMBER.search(n)), [],
                     f"{Path(f).name} has no secret, locator, key or host path member")
    if site:
        for mode, page in pages.items():
            with t.case(f"{mode}: built page"):
                html = page_html(Path(site), mode)
                if not t.check(html is not None, "the built site has the recipe page"):
                    continue
                body = html.read_text(errors="replace")
                ids = html_ids(body)
                missing = [a for a in CONTRACT.sections if a.replace("_", "-") not in ids]
                t.eq(missing, [], "every section anchor exists in the built page, with _ as -")
                order = [ids.get(a.replace("_", "-"), -1) for a in CONTRACT.sections]
                t.check(order == sorted(order), "the anchors appear in the order of recipe.sections")


def check_structure(t: T, mode: str, page: docs.Page) -> None:
    anchors = page.anchors
    sections = CONTRACT.sections
    expected = [a.replace("_", "-") for a in sections]
    start = anchors.index(expected[0]) if expected[0] in anchors else None
    t.check(start is not None and anchors[start:start + len(expected)] == expected,
            "the level-2 headings are exactly recipe.sections in order, with no other between (CT-011)",
            expected=expected, actual=anchors)
    for s in page.sections:
        if s.anchor in expected:
            t.check(bool("".join(s.lines).strip()), f"section {s.anchor} is not empty")


def check_card(t: T, mode: str, page: docs.Page) -> None:
    names, values = docs.card(page.section("review-card"))
    if not t.check(bool(names), "review_card holds one table with the header | Field | Value | (CT-030)"):
        return
    t.eq(names, CONTRACT.review_card, "the first column lists the review card fields in order, in code font (CT-030)")
    t.eq(values.get("grantsHostAccess", "").strip("`"), "no", "grantsHostAccess is exactly no (CT-103)")
    t.eq(values.get("mode", "").strip("`"), mode, "the card's mode field is the recipe's mode")
    for name in CONTRACT.review_card:
        t.check(bool(values.get(name, "").strip("` ")), f"card field {name} has a value")


def check_snippet(t: T, mode: str, page: docs.Page, repo: Path) -> None:
    sec = page.section("configuration")
    found = docs.blocks(sec.lines) if sec else []
    if not t.eq(len(found), 1, "configuration holds one fenced code block (CT-011)"):
        return
    snippet = found[0].lines
    stray = sorted(set(PLACEHOLDER.findall("\n".join(snippet))) - set(CONTRACT.placeholders))
    t.eq(stray, [], "the snippet uses only the placeholders of recipe.placeholders (CT-012)")
    t.check(SHAPE.search("\n".join(snippet)) is None, "the snippet holds no canary shape")
    example = CONTRACT.modes[mode].get("example")
    if example:
        dc = repo / CONTRACT.credential_examples[example]["root"] / ".devcontainer" / "devcontainer.json"
        if t.require_file(dc):
            region = devcfg.marker_region(dc.read_text(), mode)
            if t.check(region is not None, "the example has the marker pair (CT-012)"):
                t.check("\n".join(snippet) == "\n".join(region),
                        "the snippet is byte-identical to the marked region of the example (CT-012)")


SELECTED_BRANCH = re.compile(r"(?i)\bselected\s+branch\b[^A-Za-z0-9\n]{0,12}(?:is\s+)?(?:branch\s+)?([AB])\b")


def index_row(mode: str, index: "docs.Page | None") -> str:
    if index is None:
        return ""
    info = CONTRACT.modes[mode]
    return next((ln for ln in index.text.splitlines() if mode in ln or info["title"].lower() in ln.lower()), "")


def selected_branch(page: docs.Page) -> str | None:
    """The branch the recipe states as selected: a 'selected branch' statement outside the review card.
    The card's own '(branch A)' cell does not count (T-A)."""
    text = "\n".join("\n".join(sec.lines) for sec in page.sections if sec.anchor != "review-card")
    m = SELECTED_BRANCH.search(text)
    return m.group(1).upper() if m else None


PENDING = re.compile(r"(?i)\b(not\s+(yet\s+)?(been\s+)?(recorded|selected|decided|determined)|pending|decided\s+by\s+(the\s+)?(first\s+)?host\s+run)\b")
HOST_RUN = re.compile(r"(?i)\bhost\s+run\b|\bJ-CT-1[36]\b|buildkit-probe\.json")
CLAIM_OTHER = re.compile(r"(?i)\bbranch\s+[AB]\s+(?:is|was|has\s+been)\s+(?:the\s+)?selected\b")


def states_pending(text: str) -> bool:
    return PENDING.search(text or "") is not None


def _git(repo: Path, *args: str):
    import subprocess
    try:
        return subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True, timeout=30)
    except (OSError, subprocess.SubprocessError):
        return None


def candidate_evidence_dirs(repo: Path) -> list[Path]:
    """evidence/v1/V1-07-<sha>/ directories of the candidate, newest first: those whose commit is HEAD or an
    ancestor of HEAD (host evidence is committed after the host run, so HEAD is usually later). A directory
    whose commit is not an ancestor, or is unknown, is ignored."""
    ranked: list[tuple[int, str, Path]] = []
    for d in (repo / "evidence" / "v1").glob("V1-07-*"):
        sha = d.name[len("V1-07-"):]
        if not d.is_dir() or len(sha) < 7:
            continue
        full = _git(repo, "rev-parse", "--verify", "--quiet", f"{sha}^{{commit}}")
        if full is None or full.returncode != 0:
            continue
        anc = _git(repo, "merge-base", "--is-ancestor", full.stdout.strip(), "HEAD")
        if anc is None or anc.returncode != 0:
            continue
        dist = _git(repo, "rev-list", "--count", f"{full.stdout.strip()}..HEAD")
        ranked.append((int(dist.stdout.strip() or 0) if dist and dist.returncode == 0 else 10**9, d.name, d))
    return [d for _, _, d in sorted(ranked)]


def probe_file(repo: Path) -> dict | None:
    """The parsed buildkit-probe.json of the newest host run at or before HEAD, or None before the first host run."""
    for d in candidate_evidence_dirs(repo):
        f = d / "buildkit-probe.json"
        if f.is_file():
            try:
                return json.loads(f.read_text())
            except ValueError:
                return {"selectedBranch": None}
    return None


def host_summary(repo: Path) -> dict:
    """summary.json of the newest host run that recorded an envVarStatus."""
    for d in candidate_evidence_dirs(repo):
        f = d / "summary.json"
        if f.is_file():
            try:
                doc = json.loads(f.read_text())
            except ValueError:
                continue
            if isinstance(doc, dict) and doc.get("envVarStatus"):
                return doc
    return {}


def check_branch_state(t: T, page: docs.Page, probe: dict | None) -> str | None:
    """CT-063: the page agrees with buildkit-probe.json when it exists, and says the branch is not yet
    recorded when it does not. The review card's '(branch A)' cell never counts (T-A). Returns A or B."""
    outside = "\n".join("\n".join(sec.lines) for sec in page.sections if sec.anchor != "review-card")
    claimed = selected_branch(page)
    claims_other = CLAIM_OTHER.search(outside) is not None
    if probe is None:
        t.check(claimed is None and not claims_other,
                "no buildkit-probe.json exists: the page claims neither branch outside the review card (CT-063)", actual=claimed)
        t.check(states_pending(outside) and HOST_RUN.search(outside) is not None,
                "the page states that the branch is not yet recorded and that the host run decides it (CT-063)")
        return None
    chosen = probe.get("selectedBranch")
    if chosen in ("A", "B"):
        t.eq(claimed, chosen, "the page states the selected branch that buildkit-probe.json records (CT-063)")
        return chosen
    t.check(claimed is None and not claims_other, "probe_invalid selects neither branch: the page claims none (CT-063)", actual=claimed)
    t.check(re.search(r"(?i)\brepeat", outside) is not None, "probe_invalid: the page says the probe is repeated (CT-063)")
    return None


def env_var_page_status(index_line: str, page_text: str) -> str | None:
    """qualified or manual, from the page's status statement or the index row (T-B). None if neither says."""
    for rx in (r"(?i)\bstatus\b[^.\n|]{0,30}?\b(qualified|manual)\b",
               r"(?i)\b(?:is|as)\s+an?\s+(qualified|manual)\s+(?:native\s+)?(?:workflow|recipe|mode)\b"):
        m = re.search(rx, page_text)
        if m:
            return m.group(1).lower()
    m = re.search(r"(?i)\b(qualified|manual)\b", index_line or "")
    return m.group(1).lower() if m else None


ID_ATTR = re.compile(r"""(?is)<[a-z][a-z0-9]*\b[^>]*?\sid\s*=\s*(?:"([^"]*)"|'([^']*)'|([^\s"'=<>`]+))""")
STORE_NOUN = r"(?:persistent home|named home|home volume|named volume|home|container|image|volume)"
STORE_SUBJECT = re.compile(r"(?i)\b(?:the|a|an|this|that|your|its)?\s*(?:\w+\s+){0,2}?" + STORE_NOUN +
                           r"\s+(?:\w+\s+){0,2}?(?:contains?|holds?|has|keeps?|stores?)\s+no\s+(?:secrets?|credentials?)\b")


def html_ids(body: str) -> dict[str, int]:
    """id attribute value -> offset of its element, for quoted and unquoted (minified) HTML."""
    out: dict[str, int] = {}
    for m in ID_ATTR.finditer(body):
        out.setdefault(m.group(1) or m.group(2) or m.group(3) or "", m.start())
    return out


def claims_empty_store(s: str) -> bool:
    """CT-014: a store noun (home, volume, container, image) is the subject of 'contains/holds/has no secret'.

    Code spans and mode names are ignored, and so are claims whose subject is the message or the recipe (they name no store)."""
    text = re.sub(r"`[^`]*`", " ", s)
    free = re.search(r"(?i)\b(?:secret|credential)[- ]free\s+" + STORE_NOUN + r"\b", text)
    for m in [*STORE_SUBJECT.finditer(text), *([free] if free else [])]:
        clause = re.split(r"[;:.!?]", text[:m.end()])[-1]      # a negation in an earlier clause does not exempt it (T-N2)
        if not NEGATION.search(clause):
            return True
    return False


def check_claims(t: T, prose: str) -> None:
    for s in docs.sentences(prose):
        if claims_empty_store(s):
            t.check(False, "the page claims a store holds no secrets (CT-014)", actual=s[:200])
        if REDACTION_OK.search(s) and not NEGATION.search(s):
            t.check(False, "the page says redaction makes printing a value acceptable (CT-075)", actual=s[:200])


def check_index(t: T, index: docs.Page | None, all_text: str, known_env_status: str | None = None) -> None:
    with t.case("index"):
        if index is None:
            return
        text = index.text
        for mode, info in CONTRACT.modes.items():
            line = next((ln for ln in text.splitlines() if mode in ln or info["title"].lower() in ln.lower()), "")
            with t.case(mode):
                t.check(bool(line), "the index lists the mode (CT-010)")
                if mode == "env-var":
                    if known_env_status:
                        t.check(known_env_status in line.lower(), "the index gives the env-var status J-CT-13 recorded (CT-102)", actual=line[:200])
                    else:      # before J-CT-13 has run a stated pending status is accepted
                        t.check(re.search(r"(?i)qualified|manual", line) is not None or states_pending(line),
                                "the index gives the env-var status or says it is pending the host run (CT-102)", actual=line[:200])
                else:
                    t.check(info["status"] in line.lower(), f"the index gives status {info['status']} (CT-010)", actual=line[:200])
                t.check(info["riskClass"] in line or info["riskClass"].replace("_", " ") in line.lower(),
                        "the index gives the risk class (CT-010)", actual=line[:200])
                if info["status"] != "manual":
                    t.check("linux/amd64" in line, "the index gives the supported target (CT-010)", actual=line[:200])
        find(t, text, r"not_inspected", "the index says inspect reports not_inspected entries", "CT-104")
        find(t, text, r"compose", "the index says inspect does not read Compose files", "CT-104")
        find(t, text, r"feature metadata", "the index says inspect does not read Feature metadata", "CT-104")


def check_global_claims(t: T, all_text: str, pages: dict[str, docs.Page]) -> None:
    with t.case("documentation claims"):
        if not all_text:
            t.missing("docs-site/content/docs/credentials/*.md")
            return
        find(t, all_text, r"retains? (its|the) named home[^.]*(does not|not)[^.]*revoke|(does not|not) revoke[^.]*provider token", "removing a container retains the named home and does not revoke provider tokens", "CT-017")
        find(t, all_text, r"until aibox mediates[^.]*(build|up)|V1-08", "native tools are unmediated until aibox mediates build and up", "CT-032")
        find(t, all_text, r"only enforcement point", "the human who runs the native tool is the only enforcement point", "CT-032")
        cl = re.search(r"(?is)^#{2,3}[^\n]*checklist[^\n]*\n(.*?)(?=^#{2,3}\s|\Z)", all_text, re.M)
        if t.check(cl is not None, "one cleanup, archive, retention and secure-delete checklist exists (CT-018)"):
            for what, rx in (("the delivered file or socket", r"socket"), ("SOPS host plaintext", r"plaintext"),
                             ("the named home volume", r"home volume"), ("private backups of the home", r"backup"),
                             ("saved docker inspect output", r"docker inspect"), ("secure delete", r"secure[- ]delet|shred"),
                             ("retention", r"retention"), ("archive", r"archive")):
                find(t, cl.group(1), rx, f"the checklist covers {what}", "CT-018")
        for kind in CONTRACT.interfaces["sensitiveRequests"]["kinds"]:
            t.check(kind in all_text or kind.replace("_", " ") in all_text.lower(),
                    f"the documentation classifies {kind} as sensitive (CT-036)")
        t.check("malicious-project" in all_text, "the documentation names fixtures/malicious-project as the negative example (CT-036)")
        t.eq(claims_mediation(all_text), [], "the documentation does not claim aibox policy mediates an independent native tool (CT-032)")
        for s in docs.sentences(all_text):
            if claims_empty_store(s):
                t.check(False, "the documentation claims a store holds no secrets (CT-014)", actual=s[:200])
