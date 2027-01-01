"""Build a portable StudioAssistant package and a matching publication tree."""

import argparse
import hashlib
import json
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

from scripts import install_assistant as installer

ROOT = installer.root


def encoded(value):
    """Serialize resources with stable ordering and Unix newlines."""
    return (json.dumps(value, indent=2, sort_keys=True) + "\n").encode("utf8")


def runtime_files(root):
    """Allowlist backend sources, installer and prebuilt UI resources."""
    yield from (
        "assistant.py",
        "server.py",
        "requirements.txt",
        "scripts/__init__.py",
        "scripts/runtime_check.py",
        "scripts/install_assistant.py",
        "plugins/sublime_text/SublimeCodexBridge.py",
        "assistant_ui/requirements.txt",
        "assistant_ui/manager/feather.ico",
        "assistant_ui/host/companion.py",
        "assistant_ui/host/docking.py",
        "assistant_ui/host/window.py",
    )
    for path in sorted((root / "sublime_mcp").glob("*.py")):
        yield path.relative_to(root).as_posix()
    for page in ("assistant", "manager", "merge"):
        name = "build/assistant_ui/" + page + ".html"
        if not (root / name).is_file():
            raise ValueError(
                "Run npm --prefix assistant_ui run build before packaging."
            )
        yield name


def resources(root):
    """Keep settings portable and keyboard shortcuts scoped to the composer."""
    source = root / "package_control"
    files = {
        name: (source / name).read_bytes()
        for name in (
            "Setup.py",
            "README.md",
            "install.txt",
            "Main.sublime-menu",
            "Default.sublime-commands",
        )
    }
    files[".python-version"] = b"3.8\n"
    files[".gitattributes"] = b"* -text\n"
    files["StudioAssistant.py"] = (
        root / "plugins/sublime_text/StudioAssistant.py"
    ).read_bytes()
    files["StudioAssistant.sublime-settings"] = encoded(
        {"root": "", "desktop_ui": True, "package_control": True}
    )
    files["messages.json"] = encoded({"install": "install.txt"})
    for platform in ("Windows", "Linux", "OSX"):
        keys = ["ctrl+enter"] + (["super+enter"] if platform == "OSX" else [])
        files[f"Default ({platform}).sublime-keymap"] = encoded(
            [
                {
                    "keys": [key],
                    "command": "studio_chat_send",
                    "context": [{"key": "setting.studio_composer", "operand": True}],
                }
                for key in keys
            ]
        )
    manifest = {}
    for name in runtime_files(root):
        data = (root / name).read_bytes()
        files["backend/" + name] = data
        manifest[name] = hashlib.sha256(data).hexdigest()
    files["backend.json"] = encoded(manifest)
    files["LICENSE"] = (root / "LICENSE").read_bytes()
    files["DEPENDENCIES.md"] = (root / "docs/dependency-licenses.md").read_bytes()
    files["THIRD-PARTY-NOTICES.txt"] = (
        root / "build/assistant_ui/THIRD-PARTY-NOTICES.txt"
    ).read_bytes()
    return files


def build(root=ROOT, export=None):
    """Build the installable archive and optionally populate an empty release tree."""
    files = resources(root)
    if export is not None:
        export.mkdir(parents=True, exist_ok=True)
        if any(export.iterdir()):
            raise ValueError("Use an empty destination for the publication tree.")
    target = root / "build" / "StudioAssistant.sublime-package"
    target.parent.mkdir(exist_ok=True)
    temp = target.with_suffix(".tmp")
    with ZipFile(temp, "w") as archive:
        for name, data in sorted(files.items()):
            archive.writestr(ZipInfo(name), data, compress_type=ZIP_DEFLATED)
    with ZipFile(temp) as archive:
        if archive.testzip() or set(archive.namelist()) != set(files):
            raise ValueError("Package verification failed.")
        if export is not None:
            archive.extractall(export)
    temp.replace(target)
    return target


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--export", type=Path, help="Empty directory for the GitHub package root"
    )
    print(build(export=parser.parse_args().export))
