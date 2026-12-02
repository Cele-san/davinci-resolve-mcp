"""install.py must keep the venv on the MCP SDK v1 line.

src/server.py imports ``mcp.server.fastmcp``; mcp 2.x removed that module (it
raises ModuleNotFoundError on import). An unpinned ``pip install mcp[cli]`` now
resolves to 2.x, so a fresh install cannot start the server or the CLI runner,
and an existing venv that drifted to 2.x was reported as "Installed" because the
probe only ran ``import mcp``.
"""

import os
import sys
import tempfile
import textwrap
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import install  # noqa: E402


def _fake_mcp(root: Path, v2: bool) -> None:
    pkg = root / "mcp" / "server"
    pkg.mkdir(parents=True)
    (root / "mcp" / "__init__.py").write_text("")
    (pkg / "__init__.py").write_text("")
    if v2:
        body = "raise ModuleNotFoundError(\"No module named 'mcp.server.fastmcp'\", name=__name__)\n"
    else:
        body = "class FastMCP: pass\n"
    (pkg / "fastmcp.py").write_text(body)


class InstallDependencySpecTests(unittest.TestCase):
    def test_install_dependencies_pins_mcp_below_v2(self):
        calls = []

        def fake_run(cmd, **kwargs):
            calls.append([str(c) for c in cmd])
            return mock.Mock(returncode=0, stdout="", stderr="")

        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(install.subprocess, "run", fake_run):
            install.install_dependencies(Path(tmp) / "venv", Path(tmp))

        specs = [arg for cmd in calls for arg in cmd if arg.startswith("mcp")]
        self.assertTrue(specs, f"no mcp install spec in {calls}")
        for spec in specs:
            self.assertIn("<2", spec, f"mcp spec {spec!r} allows mcp 2.x")


class McpSdkProbeTests(unittest.TestCase):
    def _probe(self, v2: bool):
        with tempfile.TemporaryDirectory() as tmp:
            _fake_mcp(Path(tmp), v2=v2)
            env = {**os.environ, "PYTHONPATH": tmp, "PYTHONNOUSERSITE": "1"}
            with mock.patch.dict(os.environ, env, clear=True):
                return install.mcp_sdk_compatible(Path(sys.executable))

    def test_probe_rejects_mcp_v2_layout(self):
        self.assertFalse(self._probe(v2=True))

    def test_probe_accepts_mcp_v1_layout(self):
        self.assertTrue(self._probe(v2=False))


if __name__ == "__main__":
    unittest.main()
