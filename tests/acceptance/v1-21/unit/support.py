"""Run cases of the suite against a stand-in."""

import os
import shutil
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
SUITE = os.path.dirname(HERE)
sys.path.insert(0, SUITE)
sys.dont_write_bytecode = True

import runner  # noqa: E402
from tb21 import registry  # noqa: E402


class Env:
    keep = False
    trtest = None

    def __init__(self, mode):
        os.umask(0o022)
        self.work = tempfile.mkdtemp(prefix="v121-unit-")
        os.chmod(self.work, 0o755)
        product = os.path.join(self.work, "standin")
        shutil.copy(os.path.join(HERE, "standin.py"), product)
        os.chmod(product, 0o755)
        with open(os.path.join(self.work, "mode"), "w") as fh:
            fh.write(mode)
        self.aibox = self.harness = product

    def close(self):
        shutil.rmtree(self.work, ignore_errors=True)


def run(mode, case_id):
    env = Env(mode)
    try:
        for cid, group, fn in registry.cases(env):
            if cid == case_id:
                return runner.run_case(env, cid, group, fn)
        raise KeyError(case_id)
    finally:
        env.close()


def failed_labels(result):
    return [f["label"] for f in result["failures"]]
