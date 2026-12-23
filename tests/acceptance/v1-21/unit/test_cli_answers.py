"""The fake `read-configuration` answers as the recordings of the pinned CLI in the specification
(fixtures/cli-answers of environment-lifecycle@v4) say. Skipped where the specification has none."""

import json
import os
import tempfile
import unittest
from pathlib import Path

from support import SUITE  # noqa: F401

from tb21 import fake, spec as S

ANSWERS = sorted((S.FIX / "cli-answers").glob("*.json"))


class Stub:
    def __init__(self, root):
        self.cfg = {"root": root, "config": os.path.join(root, ".devcontainer", "devcontainer.json")}

    def log(self, *a):
        pass

    def command_number(self):
        return 1


def moved(value, old, new):
    return json.loads(json.dumps(value).replace(old, new))


@unittest.skipUnless(ANSWERS, "the specification holds no recorded answers of the CLI")
class CliAnswers(unittest.TestCase):
    def test_the_fake_answers_as_the_cli_did(self):
        for path in ANSWERS:
            case = S.load(path)
            with self.subTest(path.stem), tempfile.TemporaryDirectory() as tmp:
                root = os.path.join(os.path.realpath(tmp), os.path.basename(case["root"]))
                for rel, value in case["files"].items():
                    target = Path(root) / rel
                    target.parent.mkdir(parents=True, exist_ok=True)
                    target.write_bytes((value if isinstance(value, str) else json.dumps(value)).encode())
                argv = [moved(a, case["root"], root) for a in case["command"][1:]]
                if "--override-config" in argv:
                    pinned = os.path.join(tmp, "pinned.json")
                    Path(pinned).write_text(json.dumps(case["override"]))
                    argv[argv.index("--override-config") + 1] = pinned
                saved = dict(os.environ)
                try:
                    os.environ.clear()
                    os.environ.update(moved(case["environment"], case["root"], root))
                    code, out, _ = fake.read_configuration(Stub(root), argv, None)
                finally:
                    os.environ.clear()
                    os.environ.update(saved)
                got = json.loads(out)
                got["configuration"].pop("configFilePath")
                self.assertEqual(code, case["exitCode"])
                self.assertEqual(got["configuration"], moved(case["configuration"], case["root"], root))
                self.assertEqual(got["workspace"], moved(case["workspace"], case["root"], root))
                self.assertEqual("mergedConfiguration" in got, "--include-merged-configuration" in argv)


if __name__ == "__main__":
    unittest.main()
