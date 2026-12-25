"""Keep unit tests away from a real DaVinci Resolve.

Import ``setUpModule`` / ``tearDownModule`` from here in any unit-test module
that reaches ``src.server.get_resolve()`` without mocking it. Unpatched, such a
test connects to a live Resolve when one answers, and when none does it runs
``open "DaVinci Resolve.app"`` (auto-launch) and polls for 60 s.
"""

from unittest import mock

_patcher = None


def setUpModule():  # noqa: N802 - unittest hook name
    global _patcher
    _patcher = mock.patch("src.server.get_resolve", return_value=None)
    _patcher.start()


def tearDownModule():  # noqa: N802 - unittest hook name
    global _patcher
    if _patcher is not None:
        _patcher.stop()
        _patcher = None
