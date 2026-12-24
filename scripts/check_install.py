"""Exercise setup in a fresh, disposable source copy and user profile."""
from pathlib import Path
import os
import subprocess
import sys
import tempfile
from zipfile import ZipFile

from build_release import build


def check():
    with tempfile.TemporaryDirectory(prefix="Sublime clean ") as folder:
        home = Path(folder).resolve()
        with ZipFile(build()) as z:
            z.extractall(home)
        repo = home / "Sublime-Assistant"
        env = dict(os.environ, HOME=str(home), USERPROFILE=str(home),
                   APPDATA=str(home / "Roaming"), XDG_CONFIG_HOME=str(home / ".config"),
                   CODEX_HOME=str(home / "codex"), PIP_DISABLE_PIP_VERSION_CHECK="1")
        Path(env["CODEX_HOME"]).mkdir()
        env["PYTHON"] = sys.executable
        env["SUBLIME_GUI_TEST"] = "1"

        def run(*args):
            subprocess.run(args, env=env, cwd=repo, check=True)

        def setup(action):
            if os.name == "nt":
                run("cmd.exe", "/d", "/c", "Install-Assistant.cmd", action, "--no-login")
            else:
                run("sh", "Install-Assistant.sh", action, "--no-login")

        assert not (repo / ".venv").exists()
        setup("install")
        setup("update")
        python = repo / ".venv" / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
        run(python, "-m", "unittest", "discover", "-v")
        run(python, "-c", "from scripts import install_assistant as i; (i.base/i.bridge).unlink()")
        setup("repair")
        setup("diagnostics")
        setup("uninstall")
        run(python, "-c", "from scripts import install_assistant as i; assert not i.registration(); assert all(not (i.base/n).exists() for n in i.files())")
        print("Clean install, update, tests, repair and removal passed on", sys.platform)


if __name__ == "__main__":
    check()
