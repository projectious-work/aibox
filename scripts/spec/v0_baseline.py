"""The v0 commit that the frozen v1 contracts were inventoried from.

lts/v0 moves with every v0 fix. A contract check that compares recorded v0 blobs therefore reads this
commit (the frozen interfaces name the same one, for example workspace-review@v2 v0Mapping.commit),
never the tip of the branch.
"""
import subprocess
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
COMMIT = "7d5b9310d4448785498742d53f30759afda61573"


def _git(*args):
    return subprocess.run(["git", "-C", str(REPO), *args], capture_output=True, text=True)


def available():
    """True where the clone holds the commit. Raises where origin/lts/v0 exists and does not contain it."""
    if _git("cat-file", "-e", f"{COMMIT}^{{commit}}").returncode:
        return False
    if _git("rev-parse", "--verify", "-q", "origin/lts/v0^{commit}").returncode == 0:
        assert _git("merge-base", "--is-ancestor", COMMIT, "origin/lts/v0").returncode == 0, \
            f"{COMMIT} is not in the history of origin/lts/v0"
    return True


def blob(path):
    """The blob id of path in the baseline, or an empty string."""
    return _git("rev-parse", "--verify", "-q", f"{COMMIT}:{path}").stdout.strip()
