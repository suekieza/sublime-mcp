"""Shared platform paths, usable before the virtual environment exists."""

import os
import shutil
from pathlib import Path
from platform import machine


def layout(platform, home, env):
    """Return per-user application folders, keymap suffix and interpreter path.

    Args:
        platform: Operating system identifier from sys.platform.
        home: User home directory.
        env: Environment variables used to locate application data.

    Returns:
        Configuration directory, Text and Merge directory names, keymap platform and
        interpreter path.

    Raises:
        RuntimeError: The operating system has no supported installation layout.
    """
    if platform == "win32":
        return (
            Path(env["APPDATA"]),
            "Sublime Text",
            "Sublime Merge",
            "Windows",
            "Scripts/python.exe",
        )
    if platform == "darwin":
        return (
            home / "Library/Application Support",
            "Sublime Text",
            "Sublime Merge",
            "OSX",
            "bin/python",
        )
    if platform.startswith("linux"):
        return (
            Path(env.get("XDG_CONFIG_HOME") or home / ".config"),
            "sublime-text",
            "sublime-merge",
            "Linux",
            "bin/python",
        )
    raise RuntimeError("Supported platforms are Windows, macOS and Linux.")


def codex_path():
    """Find a native Codex binary even when the editor lacks a shell PATH.

    Returns:
        Path to the Codex CLI, or None if no executable was found.
    """
    if os.name == "nt":
        local = Path(os.environ["LOCALAPPDATA"]) / "Programs/OpenAI/Codex/bin/codex.exe"
        direct = str(local) if local.is_file() else shutil.which("codex.exe")
        if direct:
            return direct
        shim = shutil.which("codex.cmd")
        if shim:
            package = Path(shim).parent / "node_modules/@openai/codex"
            arch = "aarch64" if machine().lower() == "arm64" else "x86_64"
            for exe in package.rglob("codex.exe"):
                if arch + "-pc-windows-msvc" in exe.parts:
                    return str(exe)
        return None
    for folder in (
        Path.home() / ".local/bin",
        Path.home() / ".cargo/bin",
        Path("/opt/homebrew/bin"),
        Path("/usr/local/bin"),
    ):
        exe = folder / "codex"
        if exe.is_file() and os.access(exe, os.X_OK):
            return str(exe)
    return shutil.which("codex")
