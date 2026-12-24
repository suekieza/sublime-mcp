"""Protect existing installations when another checkout runs setup."""
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from scripts import install_assistant as setup


class InstallerTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.base = Path(folder.name)
        override = patch.object(setup, "base", self.base)
        override.start()
        self.addCleanup(override.stop)

    def test_repair_and_uninstall(self):
        bridge = self.base / setup.bridge
        bridge.parent.mkdir(parents=True)
        bridge.write_bytes(setup.files()[setup.bridge])
        setup.install()
        targets = [self.base / f for f in setup.files() if f != setup.bridge]
        targets[0].unlink()
        setup.install()
        self.assertTrue(targets[0].is_file())
        targets[1].write_text("custom")
        setup.uninstall()
        self.assertTrue(bridge.exists())
        self.assertEqual(targets[1].read_text(), "custom")
        self.assertFalse(targets[0].exists())

    def test_conflict_preserved(self):
        path = self.base / setup.bridge
        path.parent.mkdir(parents=True)
        path.write_text("personal changes")
        with self.assertRaises(RuntimeError):
            setup.install()
        self.assertEqual(path.read_text(), "personal changes")

    def test_registration_preserved(self):
        existing = dict(name="sublime", transport={"type": "stdio", "command": "other"})
        with patch.object(setup, "registration", return_value=existing), patch.object(setup, "command") as cmd:
            with self.assertRaises(RuntimeError):
                setup.register()
            cmd.assert_not_called()

    def test_wheelhouse(self):
        (self.base / "wheelhouse").mkdir()
        with patch.object(setup, "root", self.base), patch.object(setup, "verify_env"), patch.object(setup, "command") as cmd:
            setup.environment(True)
            self.assertIn("--no-index", cmd.call_args.args)
            self.assertIn("--force-reinstall", cmd.call_args.args)
