"""Shared outbound checks for editor, companion and model diagnostics."""

import json
import re
import subprocess
import sys
from pathlib import Path

import httpx

from sublime_mcp import providers

POLICY = Path.home() / ".sublime-assistant" / "privacy.json"
MODES = ("Cloud allowed", "Ask before sharing", "Local only")
SECRET = re.compile(
    r"-----BEGIN (?:[A-Z0-9 ]+ )?PRIVATE KEY-----|"
    r"\b(?:sk-[\w-]{20,}|gh[pousr]_[\w]{25,}|AKIA[A-Z0-9]{16})\b|"
    r"(?i:\b(?:password|api[_-]?key|secret|access[_-]?token)['\"]?\s*[:=]\s*['\"]?[^\s'\";,]{12,})"
)


def mode():
    """Read the global policy on every request, rejecting corrupt settings."""
    try:
        value = json.loads(POLICY.read_text(encoding="utf8"))["mode"]
    except FileNotFoundError:
        return MODES[0]
    if value not in MODES:
        raise ValueError("Invalid privacy policy. Open Assistant Manager.")
    return value


def save(value):
    """Save the selected policy outside every checkout.

    Args:
        value: Global sharing mode for Sublime Text and Merge.
    """
    if value not in MODES:
        raise ValueError("Unknown privacy setting.")
    POLICY.parent.mkdir(parents=True, exist_ok=True)
    tmp = POLICY.with_suffix(".tmp")
    tmp.write_text(json.dumps({"mode": value}), encoding="utf8")
    tmp.replace(POLICY)


def _check_content(value, section="request"):
    """Check original strings so JSON escapes cannot merge separate lines."""
    if isinstance(value, dict):
        labels = {
            "previous": "chat history",
            "question": "prompt",
            "context": "attached context",
            "references": "references",
            "read_only_references": "references",
            "editable_text": "editable text",
            "source": "source",
        }
        for key, item in value.items():
            _check_content(key, section)
            _check_content(item, labels.get(key, section))
    elif isinstance(value, (list, tuple)):
        for item in value:
            _check_content(item, section)
    elif isinstance(value, str):
        match = SECRET.search(value)
        if match:
            line = value.count("\n", 0, match.start()) + 1
            raise ValueError(
                f"Possible secret in {section} at line {line}. "
                "Remove it or use Local only."
            )


def check(profile, data):
    """Block disallowed routes and require consent for exact outbound content.

    Args:
        profile: Validated agent or direct provider configuration.
        data: Prompt, history and source context for this request.

    Returns:
        Privacy mode applied to this request.
    """
    policy = mode()
    name = profile["name"]
    if policy == "Local only":
        if name != "Ollama" or "cloud" in profile.get("model", "").lower():
            raise ValueError("Local only requires an installed local Ollama model.")
        response = httpx.post(
            providers.OLLAMA + "/api/show",
            json={"model": profile["model"]},
            trust_env=False,
            timeout=8,
            follow_redirects=False,
        )
        response.raise_for_status()
        info = response.json()
        if (
            info.get("remote_model")
            or info.get("remote_host")
            or not info.get("model_info")
        ):
            raise ValueError("Cannot verify this Ollama model as local.")
        return policy
    _check_content(data)
    if policy == "Ask before sharing":
        text = json.dumps(data, ensure_ascii=False, indent=2)
        destination = " · ".join(
            filter(None, [name, profile.get("model"), profile.get("url")])
        )
        result = subprocess.run(
            [
                sys.executable,
                str(Path(__file__).resolve().parents[1] / "assistant.py"),
                "--preview-context",
            ],
            input=(destination + "\n\n" + text).encode("utf8"),
            timeout=180,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        if result.returncode:
            raise ValueError("Sharing cancelled. No request sent.")
    return policy


def preview():
    """Display the request in a separate process so worker threads never touch Tk."""
    import tkinter as tk
    from tkinter.scrolledtext import ScrolledText

    win = tk.Tk()
    win.title("Assistant · Review outgoing context")
    win.attributes("-topmost", True)
    body = ScrolledText(win, width=95, height=30, wrap="word")
    body.pack(fill="both", expand=True)
    body.insert("1.0", sys.stdin.buffer.read().decode("utf8"))
    body.configure(state="disabled")
    approved = tk.BooleanVar(win, False)

    def allow():
        """Accept only the displayed request."""
        approved.set(True)
        win.quit()

    win.protocol("WM_DELETE_WINDOW", win.quit)
    tk.Button(win, text="Cancel", command=win.quit).pack(side="left", padx=12, pady=12)
    tk.Button(win, text="Send once", command=allow).pack(side="right", padx=12)
    win.mainloop()
    accepted = approved.get()
    win.destroy()
    raise SystemExit(0 if accepted else 1)
