"""Build a source or Windows archive from source, without local settings or environments."""

import argparse
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile

ROOT = Path(__file__).resolve().parents[1]


def build(wheels=None):
    """Package the source and optional wheels, verifying the archive before publication.

    Args:
        wheels: Optional directory containing offline dependency wheels.

    Returns:
        Path to the verified release archive.

    Raises:
        ValueError: The wheel directory is empty or archive verification fails.
    """
    sources = [
        ROOT / name
        for name in (
            "Install-Assistant.cmd",
            "Install-Assistant.sh",
            "README.md",
            "requirements.txt",
            "requirements-dev.txt",
            "pyproject.toml",
            "assistant.py",
            "server.py",
        )
    ]
    for folder in ("sublime_mcp", "plugins/sublime_text", "scripts", "tests"):
        sources.extend(sorted((ROOT / folder).glob("*.py")))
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
        for path in sources:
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
