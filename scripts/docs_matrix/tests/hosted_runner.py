"""Run `docs-matrix deploy` with the network replaced by a recording fake (used by test_deploy for the hosted-remote paths).

PROBE_LOG   file that receives every URL the deployment asked for
PROBE_MODE  ok (200 and the pushed manifest), stale (200 and another manifest) or down (every request fails)
PROBE_GIT   bare repository that holds the pushed publication branch
Nothing here reaches a real host: urllib.request.urlopen and time.sleep are replaced before the tool starts."""
from __future__ import annotations

import io
import os
import runpy
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
LOG, MODE, BARE = os.environ["PROBE_LOG"], os.environ["PROBE_MODE"], os.environ["PROBE_GIT"]


class Reply(io.BytesIO):
    status = 200

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


def fake(req, timeout=None):
    url = req if isinstance(req, str) else req.full_url
    with open(LOG, "a", encoding="utf-8") as fh:
        fh.write(url + "\n")
    if MODE == "down":
        raise urllib.error.URLError("fake network is down")
    if url.endswith("releases.json"):
        if MODE == "stale":
            return Reply(b"{}")
        return Reply(subprocess.run(["git", "-C", BARE, "show", "gh-pages:releases.json"], capture_output=True, check=True).stdout)
    return Reply(b"<html></html>")


urllib.request.urlopen = fake
time.sleep = lambda _s: None
sys.argv = [str(ROOT / "scripts/docs-matrix"), "deploy", *sys.argv[1:]]
runpy.run_path(str(ROOT / "scripts/docs-matrix"), run_name="__main__")
