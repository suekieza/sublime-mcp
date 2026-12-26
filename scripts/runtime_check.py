"""Probe candidate interpreters before creating the Assistant environment."""

import sys
from pathlib import Path

MINIMUM = (3, 11)


def check_version(version):
    """Reject unsupported interpreters even when Python runs with -O.

    Args:
        version: Python version to check against the runtime requirements.

    Raises:
        RuntimeError: The interpreter is older than the supported minimum.
    """
    if version < MINIMUM:
        raise RuntimeError("Assistant requires Python 3.11 or newer.")


def check_wheels(folder, version):
    """Reject incompatible CPython-specific wheel sets before invoking pip.

    Args:
        folder: Directory containing the offline wheel files.
        version: Python version to check against the runtime requirements.

    Raises:
        RuntimeError: The offline package does not support the requested Python version.
    """
    tag = f"cp{version[0]}{version[1]}"
    supported = {}
    for wheel in folder.glob("*.whl"):
        package, python, abi, _ = wheel.stem.rsplit("-", 3)
        if python.startswith("cp") and abi.startswith("cp"):
            supported.setdefault(package, set()).update(python.split("."))
    for package, versions in supported.items():
        if tag not in versions:
            raise RuntimeError(
                f"Offline package {package} needs {', '.join(sorted(versions))}, "
                f"but this interpreter is {tag}. Use matching Python or wheels."
            )


if __name__ == "__main__":
    try:
        check_version(sys.version_info)
        if sys.argv[1:] not in (["uninstall"], ["diagnostics"], ["update-text"]):
            check_wheels(Path("wheelhouse"), sys.version_info)
            __import__("tkinter")
            __import__("venv")
    except (RuntimeError, ImportError) as exc:
        sys.exit(str(exc))
