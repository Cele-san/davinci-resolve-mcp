"""Connection-path health tests: a running-but-unresponsive Resolve must fail fast.

Everything Resolve-facing is mocked: the DaVinciResolveScript module, the
process probe, subprocess.Popen (so nothing is ever launched) and time.sleep.
"""

from __future__ import annotations

import contextlib
import io
import os
import subprocess
import sys
import threading
import time
import unittest
from unittest import mock

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if PROJECT_ROOT not in sys.path:
    sys.path.insert(0, PROJECT_ROOT)

from src import cli_runner  # noqa: E402
from src import server as s  # noqa: E402


class _NoneScriptApp:
    """DaVinciResolveScript whose scriptapp() answers None (scripting not reachable)."""

    def __init__(self):
        self.calls = 0

    def scriptapp(self, _name):
        self.calls += 1
        return None


class _BlockingScriptApp:
    """DaVinciResolveScript whose scriptapp() blocks like a hung Resolve."""

    def __init__(self, release: threading.Event):
        self.release = release

    def scriptapp(self, _name):
        self.release.wait(30)
        return None


class _HungHandle:
    """A cached Resolve handle whose root calls never return."""

    def __init__(self, release: threading.Event):
        self.release = release

    def GetVersion(self):
        self.release.wait(30)
        return None


def _process_probe(running: bool):
    """Fake safe_run: answers the Resolve process probe, refuses anything else."""
    calls = []

    def fake_safe_run(cmd, *args, **kwargs):
        calls.append(list(cmd))
        return subprocess.CompletedProcess(cmd, 0 if running else 1, stdout="", stderr="")

    fake_safe_run.calls = calls
    return fake_safe_run


class ConnectionHealthTests(unittest.TestCase):
    def setUp(self):
        self._saved_resolve = s.resolve
        self._saved_unresponsive = s._resolve_unresponsive
        s.resolve = None
        s._resolve_unresponsive = False
        self.popen = mock.MagicMock(name="Popen")
        self.sleep = mock.MagicMock(name="sleep")
        self._patches = [
            mock.patch.object(s.subprocess, "Popen", self.popen),
            mock.patch.object(s.time, "sleep", self.sleep),
            mock.patch.dict(os.environ, {"RESOLVE_MCP_CONNECT_TIMEOUT": "0.3"}),
        ]
        for p in self._patches:
            p.start()

    def tearDown(self):
        for p in reversed(self._patches):
            p.stop()
        s.resolve = self._saved_resolve
        s._resolve_unresponsive = self._saved_unresponsive

    def _call_bounded(self, fn, limit=5.0):
        box = {}

        def run():
            box["value"] = fn()

        worker = threading.Thread(target=run, daemon=True)
        started = time.monotonic()
        worker.start()
        worker.join(limit)
        return worker.is_alive(), box.get("value"), time.monotonic() - started

    def test_running_but_unresponsive_does_not_launch_or_wait(self):
        probe = _process_probe(running=True)
        with mock.patch.object(s, "dvr_script", _NoneScriptApp()), \
                mock.patch.object(s, "safe_run", probe):
            result = s.get_resolve()
        self.assertIsNone(result)
        self.popen.assert_not_called()  # never `open` (activate) a live Resolve
        self.sleep.assert_not_called()  # never sit in the 60 s launch poll

    def test_blocking_scriptapp_is_bounded(self):
        release = threading.Event()
        probe = _process_probe(running=True)
        try:
            with mock.patch.object(s, "dvr_script", _BlockingScriptApp(release)), \
                    mock.patch.object(s, "safe_run", probe):
                still_running, value, elapsed = self._call_bounded(s.get_resolve)
        finally:
            release.set()
        self.assertFalse(still_running, "get_resolve() hung on a blocking scriptapp()")
        self.assertIsNone(value)
        self.assertLess(elapsed, 3.0)
        self.popen.assert_not_called()

    def test_hung_cached_handle_is_bounded(self):
        release = threading.Event()
        probe = _process_probe(running=True)
        s.resolve = _HungHandle(release)
        try:
            with mock.patch.object(s, "dvr_script", _NoneScriptApp()), \
                    mock.patch.object(s, "safe_run", probe):
                still_running, value, _ = self._call_bounded(s.get_resolve)
        finally:
            release.set()
        self.assertFalse(still_running, "get_resolve() hung on a stale cached handle")
        self.assertIsNone(value)
        self.popen.assert_not_called()

    def test_unresponsive_error_names_the_cause(self):
        probe = _process_probe(running=True)
        with mock.patch.object(s, "dvr_script", _NoneScriptApp()), \
                mock.patch.object(s, "safe_run", probe):
            _, _, err = s._check()
        message = err["error"]["message"]
        self.assertIn("Not connected", message)
        self.assertIn("not answering", message)
        self.assertEqual(err["error"]["category"], "not_connected")

    def test_not_running_still_auto_launches(self):
        probe = _process_probe(running=False)
        with mock.patch.object(s, "dvr_script", _NoneScriptApp()), \
                mock.patch.object(s, "safe_run", probe), \
                mock.patch.object(s.platform, "system", return_value="Darwin"), \
                mock.patch.object(s.os.path, "exists", return_value=True):
            result = s.get_resolve()
        self.assertIsNone(result)
        self.popen.assert_called_once()
        self.assertEqual(self.popen.call_args[0][0][0], "open")


class CliExitCodeTests(unittest.TestCase):
    def _run_cli(self, argv):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = cli_runner.main(argv)
        return code, out.getvalue()

    def test_resolve_control_unreachable_exits_2(self):
        with mock.patch.object(s, "get_resolve", return_value=None):
            code, out = self._run_cli(["resolve_control", "get_version"])
        self.assertEqual(code, 2, out)

    def test_not_connected_category_maps_to_exit_2(self):
        result = s._err("Resolve went away", code="NOT_CONNECTED", category="not_connected")
        self.assertEqual(cli_runner._exit_for_result(result), 2)

    def test_other_errors_exit_1(self):
        self.assertEqual(cli_runner._exit_for_result(s._err("No current timeline")), 1)


if __name__ == "__main__":
    unittest.main()
