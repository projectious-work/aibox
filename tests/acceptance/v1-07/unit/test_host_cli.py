"""Safety refusals of the host harness entry point."""

from __future__ import annotations

import contextlib
import io
import unittest
from unittest import mock

from . import support  # noqa: F401
from v107 import host_cli, host_journeys as hj


def main(argv):
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        try:
            code = host_cli.main(argv)
        except SystemExit as exc:
            code = exc.code
    return code, out.getvalue() + err.getvalue()


class CliTests(unittest.TestCase):
    def test_a_run_without_confirmation_is_refused(self):
        code, _ = main(["--evidence", "/nonexistent/ev"])
        self.assertEqual(code, 2)

    def test_list_and_plan_do_not_need_a_host(self):
        for flag in ("--list", "--plan"):
            code, text = main([flag])
            self.assertEqual(code, 0, flag)
            self.assertIn("J-CT-10", text)

    def test_the_journeys_are_those_of_the_contract_host_set(self):
        from v107.contract import CONTRACT
        self.assertEqual(sorted(hj.HOST_JOURNEYS), sorted(CONTRACT.host_journeys))

    def test_root_is_refused(self):
        with mock.patch("os.geteuid", return_value=0):
            code, _ = main(["--confirm-disposable", "--evidence", "/nonexistent/ev", "--devcontainer", "/x"])
        self.assertEqual(code, 2)

    def test_a_tcp_docker_host_is_refused(self):
        code, _ = main(["--confirm-disposable", "--evidence", "/nonexistent/ev", "--devcontainer", "/x",
                        "--docker-host", "tcp://10.0.0.1:2375"])
        self.assertEqual(code, 2)


if __name__ == "__main__":
    unittest.main()
