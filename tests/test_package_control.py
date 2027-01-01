"""Exercise the portable frontend without a real editor or a package index."""

import ast
import importlib.util
import json
import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch
from zipfile import ZipFile

from scripts import build_package
from scripts import install_assistant as installer


def load_setup():
    """Use the package wizard with a stubbed Sublime API."""
    spec = importlib.util.spec_from_file_location(
        "studio_setup_test", installer.root / "package_control/Setup.py"
    )
    module = importlib.util.module_from_spec(spec)
    with patch.dict(
        sys.modules, sublime=Mock(), sublime_plugin=Mock(WindowCommand=object)
    ):
        spec.loader.exec_module(module)
    return module


class PackageTests(unittest.TestCase):
    """Verify portable builds, user consent and isolated integration actions."""

    def setUp(self):
        self.base = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.setup = load_setup()

    def fixture(self):
        """Use placeholder pages only in tests that run before the UI build."""
        root = self.base / "source"
        for path in (
            "package_control",
            "plugins/sublime_text",
            "sublime_mcp",
            "scripts",
            "assistant_ui/host",
        ):
            shutil.copytree(
                installer.root / path,
                root / path,
                ignore=shutil.ignore_patterns("__pycache__"),
            )
        for name in (
            "LICENSE",
            "assistant.py",
            "server.py",
            "requirements.txt",
            "assistant_ui/requirements.txt",
            "assistant_ui/manager/feather.ico",
            "docs/dependency-licenses.md",
        ):
            (root / name).parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(installer.root / name, root / name)
        dest = root / "build/assistant_ui"
        dest.mkdir(parents=True)
        for name in (
            "assistant.html",
            "manager.html",
            "merge.html",
            "THIRD-PARTY-NOTICES.txt",
        ):
            source = installer.root / "build/assistant_ui" / name
            (dest / name).write_bytes(
                source.read_bytes() if source.is_file() else b"fixture"
            )
        return root

    def test_archive(self):
        """The package, export tree and extracted runtime must agree."""
        root = self.fixture()
        export = self.base / "publication"
        archive = build_package.build(root, export)
        first = archive.read_bytes()
        self.assertEqual(build_package.build(root).read_bytes(), first)
        with self.assertRaisesRegex(ValueError, "empty"):
            build_package.build(root, export)
        with ZipFile(archive) as package:
            for name in package.namelist():
                self.assertEqual(package.read(name), (export / name).read_bytes())
                self.assertNotIn(Path.home().as_posix().encode(), package.read(name))
                self.assertNotIn(
                    Path.home().as_posix().replace("/", "\\").encode(),
                    package.read(name),
                )
                self.assertNotIn(Path(name).suffix, (".exe", ".whl", ".dll", ".pyc"))
                if name.endswith(
                    (".sublime-commands", ".sublime-keymap", ".sublime-menu", ".json")
                ):
                    json.loads(package.read(name))
            for name in ("Setup.py", "StudioAssistant.py"):
                ast.parse(package.read(name), feature_version=(3, 8))
            self.assertIn(b"MIT License", package.read("LICENSE"))
            self.assertTrue(package.read("THIRD-PARTY-NOTICES.txt"))
            self.assertFalse(
                json.loads(package.read("StudioAssistant.sublime-settings"))["root"]
            )
            self.assertNotIn("SublimeCodexBridge.py", package.namelist())
            self.setup.sublime.load_binary_resource.side_effect = (
                lambda key: package.read(key.removeprefix(self.setup.PREFIX))
            )
            with (
                patch.object(self.setup, "base_python", return_value=["python"]),
                patch.object(self.setup, "invoke") as invoke,
            ):
                runtime = self.setup.create_runtime(
                    self.base / "private", "prepare-package"
                )
            invoke.assert_called_once_with(runtime, ["python"], "prepare-package")
            for name in (
                "assistant.py",
                "server.py",
                "scripts/install_assistant.py",
                "plugins/sublime_text/StudioAssistant.py",
                "build/assistant_ui/merge.html",
            ):
                self.assertEqual(
                    (runtime / name).read_bytes(), (root / name).read_bytes()
                )

    def test_bad_resources(self):
        """A changed or unsafe manifest must fail before any installer runs."""
        for name in ("../other", "/abs", "C:/temp", "assistant.py"):
            with self.subTest(name=name), patch.object(self.setup, "invoke") as invoke:
                self.setup.sublime.load_binary_resource.side_effect = [
                    json.dumps({name: "bad"}).encode(),
                    b"modified",
                ]
                with self.assertRaises(ValueError):
                    self.setup.create_runtime(self.base / "private", "prepare-native")
                invoke.assert_not_called()
                self.assertFalse(list((self.base / "private").iterdir()))

    def test_consent(self):
        """Opening the wizard and declining installation must not run code."""
        wizard = self.setup.StudioSetupCommand()
        wizard.window = Mock()
        self.setup.sublime.load_settings.return_value = {}
        self.setup.sublime.ok_cancel_dialog.return_value = False
        with patch.object(self.setup.threading, "Thread") as worker:
            wizard.run()
            options, select = wizard.window.show_quick_panel.call_args.args
            self.assertEqual(len(options), 3)
            select(0)
            worker.assert_not_called()
            select(2)
            wizard.window.run_command.assert_called_once_with("studio_connect_backend")

    def test_optional_integrations(self):
        """A packed setup never installs a second copy of the Text plugin."""
        self.enterContext(patch.object(installer, "python", Path(sys.executable)))
        with (
            patch.object(installer, "base", self.base),
            patch.object(installer, "environment"),
            patch.object(installer, "command"),
        ):
            installer.prepare_package(desktop=False)
            self.assertFalse(any(self.base.iterdir()))
            installer.install(bridge_only=True)
            self.assertTrue((self.base / installer.BRIDGE).is_file())
            self.assertFalse((self.base / installer.merge_app).exists())
            installer.install(merge_only=True)
            self.assertTrue(
                (
                    self.base
                    / installer.merge_app
                    / "Packages/StudioAssistant/Branch.sublime-menu"
                ).is_file()
            )
            self.assertFalse(
                (self.base / installer.text_app / "Packages/StudioAssistant").exists()
            )
