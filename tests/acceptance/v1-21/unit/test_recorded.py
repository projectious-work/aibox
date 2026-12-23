"""The fakes read the recorded inputs as the real tools did (recorded/*.json, written by recorded/record.py)."""

import json
import os
import re
import tempfile
import unittest

from support import SUITE

from tb21 import clibuild, fake, spec as S

RECORDED = os.path.join(SUITE, "recorded")


def cases(tool):
    return S.load(os.path.join(RECORDED, tool + ".json"))["cases"]


def lay_out(tmp, files):
    root = os.path.join(tmp, "p", "ROOT")
    os.makedirs(root)
    for rel, value in files.items():
        path = os.path.join(root, rel)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", newline="") as fh:
            fh.write(value if isinstance(value, str) else json.dumps(value))
    return root


class Recorded(unittest.TestCase):
    def test_the_recordings_name_the_pinned_tools(self):
        with open(os.path.join(SUITE, "recorded", "cli.json")) as fh:
            doc = json.load(fh)
        lc = S.interfaces()["delegation"]["devcontainer"]
        self.assertEqual((doc["version"], doc["archiveSha256"]), (lc["version"], lc["archiveSha256"]))
        self.assertEqual(S.load(os.path.join(RECORDED, "compose.json"))["version"], "v2.17.0")

    def test_the_stand_in_cli_writes_the_image_user_as_the_cli_did(self):
        ours = [dict(c, id=c["name"]) for c in cases("image-user")]
        theirs = [dict(c, user=c["writtenUser"], base=c["writtenBase"])
                  for c in S.load(S.FIX / "cli-generated" / "image-user.json")["cases"]]
        self.assertGreater(min(len(ours), len(theirs)), 40)
        for case in theirs + ours:
            with self.subTest(case["id"]):
                try:
                    got = clibuild.written(case["dockerfile"], case["images"], case.get("args"), case.get("target"))
                except clibuild.NoImage:
                    got = (None, None)
                self.assertEqual(got, (case["user"], case["base"]))

    def test_a_value_that_brings_lines_or_keys_is_unexplained(self):
        for bad in ("root\n    privileged: true", "a\x85privileged:", "a\u2028b", "a\u2029b", "x: y", "[a]", "a #"):
            self.assertEqual(clibuild.unexplained([bad]), [bad])
        self.assertEqual(clibuild.unexplained(["app", "1000:1000", "/a:/b", "seccomp=unconfined", "stage-1"]), [])

    def test_the_fake_parses_a_definition_as_the_cli_did(self):
        seen = 0
        for name, case in cases("cli").items():
            if "stdout" not in case:
                continue
            with self.subTest(name), tempfile.TemporaryDirectory() as tmp:
                root = lay_out(tmp, case["files"])
                want = dict(case["stdout"]["configuration"])
                want.pop("configFilePath")
                self.assertEqual(fake.load_json(os.path.join(root, ".devcontainer", "devcontainer.json")), want)
                seen += 1
        self.assertGreaterEqual(seen, 4)

    def test_a_reader_that_ends_a_comment_at_lf_only_reads_something_else(self):
        text = cases("cli")["cr-hook"]["files"][".devcontainer/devcontainer.json"]
        self.assertNotIn("initializeCommand", json.loads(re.sub(r"//[^\n]*", "", text.replace(IMG, "i"))))

    def test_the_fake_resolves_compose_files_as_compose_go_did(self):
        for name, case in cases("compose").items():
            with self.subTest(name), tempfile.TemporaryDirectory() as tmp:
                root = lay_out(tmp, case["files"])
                base, home = os.path.realpath(tmp), os.path.join(tmp, "home")
                want = set()
                for line in case["answer"]:
                    m = re.match(r"\s+(?:- )?(?:source|device|path): (.*/.*)$", line)
                    if m:
                        want.add(m.group(1).replace("<root>", root).replace("<base>", base).replace("<home>", home))
                model = fake.compose_model([os.path.join(root, f) for f in case["order"]], home)
                got = {m["Source"] for s in model["services"].values() for m in s["mounts"] if m["Type"] == "bind"}
                got |= {e for s in model["services"].values() for e in s["envFiles"]}
                got |= {v["driver_opts"]["device"] for v in model["volumes"].values() if v.get("driver_opts")}
                self.assertEqual(got, want)


IMG = S.IMAGE
