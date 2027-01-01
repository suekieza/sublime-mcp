"""Build source and Windows archives without local settings or environments."""

import argparse
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile

ROOT = Path(__file__).resolve().parents[1]


def source_files():
    """Collect runtime, UI and test sources without traversing dependency trees."""
    for name in (
        "Install-Assistant.cmd",
        "Install-Assistant.sh",
        "Update-Assistant-UI.cmd",
        "Update-Merge-Assistant.cmd",
        "README.md",
        "docs/package-control.md",
        "docs/dependency-licenses.md",
        "package_control/README.md",
        "package_control/Setup.py",
        "package_control/Main.sublime-menu",
        "package_control/Default.sublime-commands",
        "package_control/install.txt",
        "package_control/channel-entry.json",
        "docs/images/assistant-ui-concept.png",
        "docs/images/merge-conflicts.png",
        "requirements.txt",
        "requirements-dev.txt",
        "pyproject.toml",
        "assistant.py",
        "server.py",
        "scripts/capture_assistant_ui.sh",
        "assistant_ui/README.md",
        "assistant_ui/Run-Demo.cmd",
        "assistant_ui/build.mjs",
        "assistant_ui/notices.mjs",
        "assistant_ui/manager/feather.ico",
        "assistant_ui/package.json",
        "assistant_ui/package-lock.json",
        "assistant_ui/requirements.txt",
        "assistant_ui/tsconfig.json",
    ):
        yield ROOT / name
    if (ROOT / "LICENSE").is_file():
        yield ROOT / "LICENSE"
    for folder in ("sublime_mcp", "plugins/sublime_text", "scripts", "tests"):
        yield from sorted((ROOT / folder).glob("*.py"))
    ui = ROOT / "assistant_ui"
    yield from sorted((ui / "host").glob("*.py"))
    yield from sorted((ui / "tests").glob("*.mjs"))
    yield from sorted((ui / "tests").glob("*.py"))
    for folder in ("src", "demo", "manager", "merge"):
        for extension in ("ts", "tsx", "css"):
            yield from sorted((ui / folder).glob("*." + extension))


def build(wheels=None):
    """Package the source and optional wheels, verifying the archive before publication.

    Args:
        wheels: Optional directory containing offline dependency wheels.

    Returns:
        Path to the verified release archive.

    Raises:
        ValueError: The wheel directory is empty or archive verification fails.
    """
    output = ROOT / "build"
    output.mkdir(exist_ok=True)
    filename = (
        "Sublime-Assistant-Windows-x64.zip"
        if wheels
        else "Sublime-Assistant-source.zip"
    )
    target = output / filename
    temp = target.with_suffix(".tmp")
    with ZipFile(temp, "w", compression=ZIP_DEFLATED) as archive:
        for path in source_files():
            archive.write(
                path, "Sublime-Assistant/" + path.relative_to(ROOT).as_posix()
            )
        if wheels:
            packages = sorted(wheels.glob("*.whl"))
            if not packages:
                raise ValueError(f"No wheels found in {wheels}")
            for path in packages:
                archive.write(path, "Sublime-Assistant/wheelhouse/" + path.name)
    with ZipFile(temp) as archive:
        if archive.testzip():
            raise ValueError("Archive verification failed.")
    temp.replace(target)
    return target


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--wheelhouse",
        type=Path,
        help="Windows x64 wheels for the target Python version",
    )
    print(build(parser.parse_args().wheelhouse))
