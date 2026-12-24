from pathlib import Path
import os
import json
import shutil
import shlex
import sys

root = Path(__file__).resolve().parent
base = Path(os.environ["APPDATA"])
python = root / ".venv/Scripts/python.exe"


def install():
    if not python.exists():
        raise SystemExit("Set up the project virtual environment first.")
    for app in ("Sublime Text", "Sublime Merge"):
        package = base / app / "Packages/StudioAssistant"
        package.mkdir(parents=True, exist_ok=True)
        def write(name, data):
            (package / name).write_text(json.dumps(data, indent=2), encoding="utf-8")
        if app == "Sublime Text":
            shutil.copy2(root / "StudioAssistant.py", package)
            write("StudioAssistant.sublime-settings", {"root": str(root)})
            action = {"command": "studio_assistant"}
        else:
            launch = " ".join(shlex.quote(p.as_posix()) for p in (python, root / "assistant.py"))
            action = {"command": "git", "args": {"argv": [
                "-c", "alias.studiochat=!" + launch + " --launch", "studiochat"]}}
        write("Default.sublime-commands", [dict(action, caption="Codex: Ask Assistant")])
        write("Default (Windows).sublime-keymap", [dict(action, keys=["ctrl+alt+space"])])
        print("Installed", package)


if __name__ == "__main__":
    install()
