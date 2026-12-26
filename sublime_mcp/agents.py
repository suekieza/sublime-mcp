"""Agent launch policies and explicit, user-initiated lifecycle operations."""

import json
import os
import re
import shutil
import subprocess
import tempfile
from pathlib import Path

from sublime_mcp.platforms import codex_path

TOOLS = {
    "Codex": ("codex", "@openai/codex"),
    "Claude Code": ("claude", "@anthropic-ai/claude-code"),
    "OpenCode": ("opencode", "opencode-ai"),
    "Pi": ("pi", "@earendil-works/pi-coding-agent"),
}
HIDDEN = getattr(subprocess, "CREATE_NO_WINDOW", 0)
EFFORTS = ("low", "medium", "high")


def executable(name):
    """Resolve an installed agent from the user's executable search path.

    Args:
        name: Agent name from the CLI catalog.

    Returns:
        Executable path, or None when the CLI cannot be located.
    """
    if name == "Codex":
        return codex_path()
    return shutil.which(TOOLS[name][0])


def version(name):
    """Return the reported CLI version without sharing workspace contents.

    Args:
        name: Agent name from the CLI catalog.

    Returns:
        First version line or an indication that the CLI is absent.
    """
    path = executable(name)
    if not path:
        return "Not installed"
    with tempfile.TemporaryDirectory() as folder:
        result = subprocess.run(
            [path, "--version"],
            cwd=folder,
            capture_output=True,
            timeout=8,
            text=True,
            creationflags=HIDDEN,
        )
    if result.returncode or not result.stdout.strip():
        raise RuntimeError("Version unavailable")
    return result.stdout.strip().splitlines()[0][:90]


def maintain(name, operation):
    """Run a fixed npm operation for the selected catalog entry after UI confirmation.

    Args:
        name: Agent name from the CLI catalog.
        operation: Confirmed npm action for the selected CLI.

    Returns:
        Completion message for the confirmed npm operation.
    """
    npm = shutil.which("npm")
    if not npm:
        raise RuntimeError("Install Node.js and npm first, then restart Sublime.")
    if operation not in ("install", "uninstall", "update"):
        raise ValueError("Unknown agent operation.")
    package = TOOLS[name][1]
    args = [npm, "uninstall" if operation == "uninstall" else "install", "-g", package]
    with tempfile.TemporaryDirectory() as folder:
        result = subprocess.run(
            args, cwd=folder, capture_output=True, timeout=300, creationflags=HIDDEN
        )
    if result.returncode:
        raise RuntimeError(
            "npm failed. Check npm permissions and registry connectivity."
        )
    return "npm finished. Refresh detection. Restart Sublime if PATH changed."


def external(profile, data, schema):
    """Request text only in a disposable directory with tool access disabled.

    Args:
        profile: Validated agent or direct provider configuration.
        data: Prompt, history and source context for this request.
        schema: Optional JSON schema for structured edit proposals.

    Returns:
        Plain response text from the selected CLI.
    """
    name = profile["name"]
    path = executable(name)
    if not path:
        raise RuntimeError(f"{name} is unavailable. Open Assistant Manager.")
    model = profile.get("model")
    effort = profile.get("effort")
    system = (
        "Use only the supplied data. Never run tools or claim to have changed files."
    )
    if schema:
        system += " Output only JSON matching this schema: " + json.dumps(schema)
    prompt = system + "\n" + json.dumps(data, ensure_ascii=False)
    with tempfile.TemporaryDirectory() as folder:
        env = os.environ.copy()
        if name == "Claude Code":
            args = [
                path,
                "-p",
                "--bare",
                "--tools",
                "",
                "--no-session-persistence",
                "--disable-slash-commands",
                "--output-format",
                "text",
            ]
        elif name == "Pi":
            args = [
                path,
                "--print",
                "--no-tools",
                "--no-mcp",
                "--no-extensions",
                "--no-skills",
                "--no-context-files",
                "--no-prompt-templates",
                "--no-session",
            ]
        elif name == "OpenCode":
            # V1 and V2 interpret permission configuration differently.
            if not re.search(r"^(?:opencode\s+)?v?2\.\d+\.", version(name)):
                raise RuntimeError(
                    "OpenCode requires a verified v2 CLI for deny-all permissions."
                )
            if not model or "/" not in model:
                raise ValueError("Specify an OpenCode provider/model.")
            env = {k: v for k, v in env.items() if not k.startswith("OPENCODE_")}
            env.update(
                HOME=folder,
                USERPROFILE=folder,
                XDG_CONFIG_HOME=folder,
                XDG_DATA_HOME=folder,
                XDG_CACHE_HOME=folder,
                XDG_STATE_HOME=folder,
                APPDATA=folder,
                LOCALAPPDATA=folder,
            )
            policy = {
                "permissions": [{"action": "*", "resource": "*", "effect": "deny"}]
            }
            (Path(folder) / "opencode.json").write_text(
                json.dumps(policy), encoding="utf8"
            )
            args = [path, "--standalone", "run", "--format", "json"]
        else:
            raise ValueError("Unknown external agent.")
        if model:
            args.extend(["--model", model])
        if effort:
            args.extend(["--thinking" if name == "Pi" else "--effort", effort])
        proc = subprocess.run(
            args,
            input=prompt,
            cwd=folder,
            env=env,
            capture_output=True,
            encoding="utf8",
            timeout=240,
            creationflags=HIDDEN,
        )
    if proc.returncode:
        raise RuntimeError(
            f"{name} failed. Check authentication, model and CLI flags in Manager."
        )
    answer = proc.stdout.strip()
    if name == "OpenCode":
        events = [json.loads(line) for line in answer.splitlines() if line.strip()]
        if any(event.get("type") in ("error", "tool_use") for event in events):
            raise RuntimeError("OpenCode failed or requested a tool.")
        answer = "\n".join(
            event["part"]["text"] for event in events if event.get("type") == "text"
        )
    if not answer.strip():
        raise RuntimeError(f"{name} returned no text.")
    return answer.strip()
