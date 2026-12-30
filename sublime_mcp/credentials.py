"""Store explicitly saved direct-provider keys in the Windows user's credential store."""

import sys

if sys.platform == "win32":
    import pywintypes  # pylint: disable=import-error  # Windows-only pywin32
    import win32cred  # pylint: disable=import-error  # Windows-only pywin32
else:
    pywintypes = win32cred = None


def _target(name):
    # Keep the original storage identifier so existing Windows keys still work.
    return "Sublime MCP Assistant/" + name


def read(name):
    """Read only this assistant's credential for a built-in provider."""
    if win32cred is None:
        return ""
    try:
        item = win32cred.CredRead(_target(name), win32cred.CRED_TYPE_GENERIC)
    except pywintypes.error as exc:
        if exc.winerror == 1168:  # ERROR_NOT_FOUND
            return ""
        raise RuntimeError("Cannot access Windows Credential Manager.") from exc
    # pywin32 writes Unicode strings and returns the underlying UTF-16LE bytes.
    blob = item["CredentialBlob"]
    return blob if isinstance(blob, str) else blob.decode("utf-16-le")


def update(name, key):
    """Save or explicitly remove the selected application's own credential."""
    if win32cred is None:
        raise RuntimeError("Windows Credential Manager is unavailable.")
    if key is None:
        win32cred.CredDelete(_target(name), win32cred.CRED_TYPE_GENERIC)
        return
    if not isinstance(key, str) or not key.strip() or not key.strip().isprintable():
        raise ValueError("Enter a valid API key.")
    win32cred.CredWrite(
        {
            "Type": win32cred.CRED_TYPE_GENERIC,
            "TargetName": _target(name),
            "UserName": name,
            "CredentialBlob": key.strip(),
            "Persist": win32cred.CRED_PERSIST_LOCAL_MACHINE,
        }
    )
