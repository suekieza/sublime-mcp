"""Protect existing installations when another checkout runs setup."""

import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from scripts import build_release
from scripts import install_assistant as setup


class RuntimeTests(unittest.TestCase):
    """Validate supported versions and offline compatibility before setup."""

    def test_release_sources(self):
        """Ship both UI entry points and their build inputs, never local installs."""
        files = {
            path.relative_to(setup.root).as_posix()
            for path in build_release.source_files()
        }
        for name in (
            "assistant_ui/host/companion.py",
            "assistant_ui/host/docking.py",
            "assistant_ui/host/window.py",
            "assistant_ui/src/Assistant.tsx",
            "assistant_ui/manager/Manager.tsx",
            "assistant_ui/merge/Merge.tsx",
            "assistant_ui/merge/merge.css",
            "assistant_ui/tests/merge.test.mjs",
            "sublime_mcp/merge_dashboard.py",
            "Update-Merge-Assistant.cmd",
            "assistant_ui/manager/feather.ico",
            "sublime_mcp/manager_dashboard.py",
            "assistant_ui/demo/Demo.tsx",
            "assistant_ui/package-lock.json",
            "assistant_ui/requirements.txt",
            "assistant_ui/tests/assistant.test.mjs",
            "assistant_ui/tests/smoke.py",
            "docs/images/assistant-ui-concept.png",
        ):
            self.assertIn(name, files)
        for path in files:
            self.assertTrue((setup.root / path).is_file(), path)
            self.assertFalse(
                set(Path(path).parts)
                & {"build", ".venv", "node_modules", "__pycache__"},
                path,
            )

    def test_supported_versions(self):
        """Allow the minimum and newer interpreters without an upper bound."""
        with self.assertRaisesRegex(RuntimeError, "3.11"):
            setup.check_version((3, 10, 15))
        for minor in (11, 12, 13, 14, 15):
            setup.check_version((3, minor, 0))

    def test_offline_versions(self):
        """Stable ABI wheels can coexist with interpreter-specific binaries."""
        with tempfile.TemporaryDirectory() as directory:
            folder = Path(directory)
            (folder / "lib-1-cp39-abi3-win_amd64.whl").touch()
            (folder / "other-1-py3-none-any.whl").touch()
            (folder / "native-1-cp313-cp313-win_amd64.whl").touch()
            setup.check_wheels(folder, (3, 13))
            with self.assertRaisesRegex(RuntimeError, "cp313"):
                setup.check_wheels(folder, (3, 11))
            (folder / "native-1-cp311-cp311-win_amd64.whl").touch()
            setup.check_wheels(folder, (3, 11))


class InstallerTests(unittest.TestCase):
    """Check installer ownership in an isolated profile."""

    def setUp(self):
        """Prepare an isolated installation directory for each test."""
        folder = self.enterContext(tempfile.TemporaryDirectory())
        self.base = Path(folder)
        override = patch.object(setup, "base", self.base)
        override.start()
        self.addCleanup(override.stop)

    def test_repair_and_uninstall(self):
        """Restore missing files without deleting customizations."""
        bridge = self.base / setup.BRIDGE
        bridge.parent.mkdir(parents=True)
        bridge.write_bytes(setup.files()[setup.BRIDGE])
        setup.install()
        targets = [self.base / f for f in setup.files() if f != setup.BRIDGE]
        targets[0].unlink()
        setup.install()
        self.assertTrue(targets[0].is_file())
        targets[1].write_text("custom")
        setup.uninstall()
        self.assertTrue(bridge.exists())
        self.assertEqual(targets[1].read_text(), "custom")
        self.assertFalse(targets[0].exists())

    def test_conflict_preserved(self):
        """A different bridge must block the installation before any writes."""
        path = self.base / setup.BRIDGE
        path.parent.mkdir(parents=True)
        path.write_text("personal changes")
        with self.assertRaises(RuntimeError):
            setup.install()
        self.assertEqual(path.read_text(), "personal changes")

    def test_registration_preserved(self):
        """Leave unrelated MCP registrations untouched."""
        existing = {
            "name": "sublime",
            "transport": {"type": "stdio", "command": "other"},
        }
        with (
            patch.object(setup, "registration", return_value=existing),
            patch.object(setup, "command") as cmd,
        ):
            with self.assertRaises(RuntimeError):
                setup.register()
            cmd.assert_not_called()

    def test_wheelhouse(self):
        """Offline repair must not query a package index."""
        (self.base / "wheelhouse").mkdir()
        with (
            patch.object(setup, "root", self.base),
            patch.object(setup, "verify_env"),
            patch.object(setup, "command") as cmd,
        ):
            setup.environment(True)
            self.assertIn("--no-index", cmd.call_args.args)
            self.assertIn("--force-reinstall", cmd.call_args.args)
