"""Build a portable Package Control frontend without local paths or credentials."""

import json
from zipfile import ZIP_DEFLATED, ZipFile

from scripts import install_assistant as installer


def build():
    """Write the portable Text package and verify its members."""
    target = installer.root / "build" / "StudioAssistant.sublime-package"
    target.parent.mkdir(exist_ok=True)
    files = installer.files()
    prefix = installer.text_app + "/Packages/StudioAssistant/"
    keymap = json.loads(files[prefix + f"Default ({installer.keymap}).sublime-keymap"])
    with ZipFile(target, "w", compression=ZIP_DEFLATED) as archive:
        archive.writestr("StudioAssistant.py", files[prefix + "StudioAssistant.py"])
        commands = json.loads(files[prefix + "Default.sublime-commands"])
        commands.append(
            {
                "command": "studio_connect_backend",
                "caption": "Text Assistant: Connect Backend",
            }
        )
        archive.writestr("Default.sublime-commands", json.dumps(commands))
        archive.writestr("StudioAssistant.sublime-settings", '{"root": ""}')
        for platform in ("Windows", "Linux", "OSX"):
            keys = keymap[:2]
            if platform == "OSX":
                keys.append(dict(keys[1], keys=["super+enter"]))
            archive.writestr(f"Default ({platform}).sublime-keymap", json.dumps(keys))
        archive.writestr("README.md", (installer.root / "README.md").read_bytes())
    with ZipFile(target) as archive:
        if (
            archive.testzip()
            or json.loads(archive.read("StudioAssistant.sublime-settings"))["root"]
        ):
            raise ValueError("Package verification failed.")
    return target


if __name__ == "__main__":
    print(build())
