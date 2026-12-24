"""Shared platform paths, usable before the virtual environment exists."""
import os
from pathlib import Path
import shutil
import platform


def layout(platform, home, env):
    if platform == "win32":
        return Path(env["APPDATA"]), "Sublime Text", "Sublime Merge", "Windows", "Scripts/python.exe"
    if platform == "darwin":
        return home / "Library/Application Support", "Sublime Text", "Sublime Merge", "OSX", "bin/python"
    if platform.startswith("linux"):
        return Path(env.get("XDG_CONFIG_HOME") or home / ".config"), "sublime-text", "sublime-merge", "Linux", "bin/python"
    raise RuntimeError("Supported platforms are Windows, macOS and Linux.")


def codex_path():
    if os.name == "nt":
        local = Path(os.environ["LOCALAPPDATA"]) / "Programs/OpenAI/Codex/bin/codex.exe"
        direct = str(local) if local.is_file() else shutil.which("codex.exe")
        if direct:
            return direct
        shim = shutil.which("codex.cmd")
        if shim:
            package = Path(shim).parent / "node_modules/@openai/codex"
            arch = "aarch64" if platform.machine().lower() == "arm64" else "x86_64"
            for exe in package.rglob("codex.exe"):
                if arch + "-pc-windows-msvc" in exe.parts:
                    return str(exe)
        return None
    for folder in (Path.home() / ".local/bin", Path.home() / ".cargo/bin",
                   Path("/opt/homebrew/bin"), Path("/usr/local/bin")):
        exe = folder / "codex"
        if exe.is_file() and os.access(exe, os.X_OK):
            return str(exe)
    return shutil.which("codex")
