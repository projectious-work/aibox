"""The fake `devcontainer` and runtime of the V1-08 suite, extended with the `logs` command of the
`oi-logs-*` scenarios (schemas/oi-scenario.schema.json, `logsCall`).

The scenario's `logsCall` (argv, stdout, stderr, exit, hang, ignoreSigterm) is stored in the scenario's
`extra.logsCall` by the harness. `logs` is answered only for exactly that argument vector; any other
vector is recorded in unexpected.log (the journey fails). `logs` takes no state lock, so a hanging
call does not block the discovery calls of other reads.
"""

from __future__ import annotations

import os
import sys
import time

from v108 import fake_engine as fe


class Engine(fe.Engine):
    def docker(self, launcher: str, args: list[str]) -> int:
        if args[:1] == ["logs"]:
            return self._logs(launcher, args)
        return super().docker(launcher, args)

    def _logs(self, launcher: str, args: list[str]) -> int:
        lc = self.extra.get("logsCall")
        if not lc or args != lc["argv"][1:]:
            self.log("unexpected.log", [launcher] + args)
            sys.stderr.write("unexpected argv\n")
            return 125
        if lc.get("hang"):
            self._hang(bool(lc.get("ignoreSigterm")))
        delay = self.extra.get("logsDelayMillis")
        if delay:
            time.sleep(delay / 1000)
        sys.stdout.write(lc["stdout"])
        sys.stderr.write(lc["stderr"])
        return int(lc["exit"])


def main(role: str, sdir: str, launcher: str) -> None:
    eng = Engine(sdir)
    args = sys.argv[1:]
    entry = {"argv": [launcher] + args, "cwd": os.getcwd(), "env": sorted(os.environ),
             "start": time.time(), "pid": os.getpid(), "ppid": os.getppid(), "role": role,
             "path": os.environ.get("PATH")}
    eng.log("calls.log", entry)
    code = eng.docker(launcher, args) if role == "docker" else eng.devcontainer(launcher, args)
    eng.log("ends.log", {"argv": [launcher] + args, "end": time.time(), "pid": os.getpid()})
    sys.stdout.flush()
    sys.stderr.flush()
    os._exit(code)
