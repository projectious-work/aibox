"""The frozen contract of environment-lifecycle@v2, read from the repository.

Nothing here is a reading of the contract: values come from the spec files so a
change of the freeze is noticed. Interpretations live in READINGS.md.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

REPO = Path(__file__).resolve().parents[4]
SPEC = REPO / "docs" / "specs" / "environment-lifecycle" / "v2"
FIX = SPEC / "fixtures"
SCHEMAS = SPEC / "schemas"
CLI_ARCHIVE = REPO / "tools" / "vendor" / "devcontainer-cli-0.89.0.tgz"
EXAMPLE_MINIMAL = REPO / "examples" / "minimal"



def load(path: Path):
    return json.loads(path.read_text())


INTERFACES = load(SPEC / "interfaces.json")
INDEX = load(FIX / "INDEX.json")
# The credential file rows are those of environment-lifecycle@v4: a variable that is not passed on (environment.child)
# never reaches the Dev Container CLI, so the definition of v2 is refused and the one below HOME takes the approval.
V4 = REPO / "docs" / "specs" / "environment-lifecycle" / "v4"
CREDENTIAL_HOME = str(V4 / "fixtures" / "definitions" / "credential-file-bind-home")
EXPECTED_DEFS = [r for r in load(FIX / "definitions" / "expected.json") if not r["name"].startswith("credential-file-bind")] + [
    dict(r, source=str(V4 / r["source"])) for r in load(V4 / "fixtures" / "definitions" / "expected.json")
    if r["name"].startswith("credential-file-bind")]
GOLDEN = load(FIX / "devcontainer-id" / "golden.json")
IDS = INDEX["ids"]
C1, C2, C3, D1, D2 = (IDS[k] for k in ("C1", "C2", "C3", "D1", "D2"))
IMAGE_ID = "sha256:" + "e1" * 32
GOLDEN_HOME = GOLDEN["cases"][0]["homeVolume"]
ZERO_DIGEST = INDEX["normalization"]["inputDigest"]
FAKE_FINGERPRINT = IDS["endpointFingerprint"]
GAP = INTERFACES["delegation"]["gapProof"]
DEVCONTAINER = INTERFACES["delegation"]["devcontainer"]
NEVER_PASSED = DEVCONTAINER["neverPassed"]
RUNTIME_FORBIDDEN = INTERFACES["delegation"]["runtime"]["forbidden"]
HARNESSES = INTERFACES["output"]["attach"]["harnesses"]


def scenario(sid: str) -> dict:
    for p in sorted((FIX / "scenarios").glob(f"{sid}*.json")):
        return load(p)
    raise KeyError(sid)


def result_fixture(rel: str) -> dict:
    return load(FIX / rel)


def devcontainer_id(root: str, config: str) -> str:
    """Function Q_ of the pinned CLI, as LC-312 (f) states it."""
    labels = json.dumps({"devcontainer.config_file": config, "devcontainer.local_folder": root},
                        separators=(",", ":"))
    n = int.from_bytes(hashlib.sha256(labels.encode()).digest(), "big")
    digits = "0123456789abcdefghijklmnopqrstuv"
    out = ""
    while n:
        n, r = divmod(n, 32)
        out = digits[r] + out
    return out.rjust(52, "0")


def home_volume(root: str, config: str) -> str:
    return "aibox-home-" + devcontainer_id(root, config)


def endpoint_fingerprint(engine_id: str) -> str:
    return "sha256:" + hashlib.sha256(f"docker\n{engine_id}\n".encode()).hexdigest()


def journeys() -> list[tuple[str, str]]:
    """(id, title) of every journey of journeys.md, in file order."""
    import re
    out = []
    for m in re.finditer(r"^### (J-LC-\d\d): (.+)$", (SPEC / "journeys.md").read_text(), re.M):
        out.append((m.group(1), m.group(2)))
    return out


def journey_requirements() -> dict[str, list[str]]:
    import re
    text = (SPEC / "journeys.md").read_text()
    out: dict[str, list[str]] = {}
    parts = re.split(r"^### (J-LC-\d\d):", text, flags=re.M)
    for i in range(1, len(parts), 2):
        m = re.search(r"\*\*Verifies:\*\* ([^\n]+?)\.\s*$", parts[i + 1], re.M)
        out[parts[i]] = re.findall(r"LC-\d{3}", m.group(1)) if m else []
    return out
