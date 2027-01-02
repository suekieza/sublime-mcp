"""Sublime Text assistant with a desktop companion and a native chat fallback."""

import copy
import difflib
import glob
import hashlib
import html
import json
import os
import queue
import re
import signal
import subprocess
import sys
import tempfile
import threading
import time
import uuid
import webbrowser
from collections import namedtuple
from urllib.parse import urlsplit

import sublime  # pylint: disable=import-error  # supplied by Sublime Text
import sublime_plugin  # pylint: disable=import-error  # supplied by Sublime Text

panes = {}
sessions = {}
DESKTOP_HOST = os.path.join("assistant_ui", "host", "companion.py")
DESKTOP_PAGE = os.path.join("build", "assistant_ui", "assistant.html")
actions = {
    "Explain": "Explain how this code works and call out any surprising behavior.",
    "Review": "Review this code for bugs and edge cases. "
    "Include line references and suggested tests.",
    "Refactor": "Propose a simpler implementation preserving behavior. "
    "Show code and explain the tradeoffs.",
}


def split_layout(layout):
    """Append independent controls, transcript and composer groups on the right.

    Args:
        layout: Current window geometry with columns, rows and group cells.

    Returns:
        New window layout with the original groups and three assistant groups.
    """
    cols = [x * 0.60 for x in layout["cols"]] + [1.0]
    old = layout["rows"]
    boundaries = [0.0, 0.31, 0.69, 1.0]
    rows = sorted(set(old + boundaries))
    cells = [
        [a, rows.index(old[b]), c, rows.index(old[d])] for a, b, c, d in layout["cells"]
    ]
    left = len(cols) - 2
    for top, bottom in zip(boundaries, boundaries[1:]):
        cells.append([left, rows.index(top), left + 1, rows.index(bottom)])
    return {"cols": cols, "rows": rows, "cells": cells}


def source_context(window, source):
    """Collect repository and selection context from a Sublime Text view.

    Search parent directories for a Git repository, falling back to the
    starting directory if none is found. Include up to 15,000 characters
    of selected text across all nonempty selections.

    Args:
        window (sublime.Window): Window providing the project folders.
        source (sublime.View or None): Source view containing the current
            selections, or None if no view is available.

    Returns:
        tuple[str, str, str]: A tuple containing the repository root or
            fallback directory, a human-readable display title, and the
            file path or Untitled label followed by any selected text
            and its starting line numbers.
    """
    path = source.file_name() if source else None
    folders = window.folders()
    directory = (
        os.path.dirname(path) if path else (folders or [os.path.expanduser("~")])[0]
    )
    repo = directory
    while not os.path.exists(os.path.join(repo, ".git")):
        parent = os.path.dirname(repo)
        if parent == repo:
            repo = directory
            break
        repo = parent
    context = path or "Untitled"
    title = os.path.basename(path) if path else "Untitled"
    regions = [r for r in source.sel() if not r.empty()] if source else []
    if regions:
        remaining = 15000
        for region in regions:
            start = region.begin()
            end = min(region.end(), start + remaining)
            if end == start:
                break
            context += "\nSelection starting at line {}:\n".format(
                source.rowcol(start)[0] + 1
            )
            context += source.substr(sublime.Region(start, end))
            remaining -= end - start
        if len(regions) == 1:
            first = source.rowcol(regions[0].begin())[0] + 1
            last = source.rowcol(regions[0].end() - 1)[0] + 1
            title += (
                " · Line {}".format(first)
                if first == last
                else (" · Lines {}–{}".format(first, last))
            )
        else:
            title += " · {} selections".format(len(regions))
        if sum(r.end() - r.begin() for r in regions) > 15000:
            title += " (first 15,000 characters)"
    elif source:
        title += " · No selection"
    return repo, title, context


def contents(view):
    """Read the entire in-memory buffer including unsaved changes.

    Args:
        view: Sublime view associated with the operation.

    Returns:
        Full buffer text, including unsaved changes.
    """
    return view.substr(sublime.Region(0, view.size()))


def composer_text(view):
    """Remove only the leading line reserved for the composer controls.

    Args:
        view: Sublime view associated with the operation.

    Returns:
        Draft text without the reserved first line.
    """
    text = contents(view)
    return text[1:] if text.startswith("\n") else text


def replace(view, text):
    """Update a chat view while preserving its read-only state.

    Args:
        view: Sublime view associated with the operation.
        text: New contents of the assistant scratch view.
    """
    locked = view.is_read_only()
    view.set_read_only(False)
    try:
        view.run_command("studio_chat_write", {"text": text})
    finally:
        view.set_read_only(locked)


class StudioChatWriteCommand(sublime_plugin.TextCommand):
    """Restrict renderer writes to assistant-owned scratch views."""

    def run(self, edit, text):
        """Replace the transcript or prompt inside a Sublime edit transaction.

        Args:
            edit: Sublime edit token for the current transaction.
            text: Replacement text for the requested buffer range.
        """
        if self.view.settings().get("studio_chat"):
            self.view.replace(edit, sublime.Region(0, self.view.size()), text)
            # Explicitly collapse the selection after replacing a scratch
            # buffer. Otherwise native Sublime may select the inserted text.
            end = self.view.size() if self.view.settings().get("studio_composer") else 0
            self.view.sel().clear()
            self.view.sel().add(sublime.Region(end))


def history_file(repo):
    """Locate the optional local transcript store for a checkout.

    Args:
        repo: Repository or workspace directory.

    Returns:
        Path outside the checkout, keyed by its canonical location.
    """
    key = os.path.normcase(os.path.realpath(repo)).encode("utf8")
    return os.path.join(
        os.path.expanduser("~/.sublime-assistant/history"),
        hashlib.sha256(key).hexdigest() + ".json",
    )


def read_history(path):
    """Read saved conversations without placing them in the active model context.

    Args:
        path: Local history file for the attached repository.

    Returns:
        A list of saved chat records ordered from oldest to newest.

    Raises:
        ValueError: A saved record has an invalid shape.
    """
    with open(path, encoding="utf8") as stream:
        records = json.load(stream)
    if not isinstance(records, list):
        raise ValueError("Invalid history file")
    for row in records:
        if not (
            isinstance(row, list)
            and len(row) == 3
            and isinstance(row[0], str)
            and isinstance(row[1], str)
            and isinstance(row[2], list)
            and all(
                isinstance(turn, list)
                and len(turn) == 2
                and all(isinstance(v, str) for v in turn)
                for turn in row[2]
            )
        ):
            raise ValueError("Invalid conversation record")
    return records[-6:]


def chat_label(session):
    """Return the conversation number and provider shown in History.

    Args:
        session: Active workspace conversation.
    """
    profile = session.get("provider", {"name": "Codex"})
    return "Chat {} · {} {}".format(
        session.get("chat_number", 1), profile["name"], profile.get("model", "")
    ).rstrip()


def save_history(session, enable=False):
    """Checkpoint sent messages only when the workspace has opted in.

    Args:
        session: Current workspace conversation and its bounded archive.
        enable: Create the history file on the user's first explicit opt-in.
    """
    path = session.get("history_file")
    if not path or not (enable or session.get("local_history")):
        return
    turns = session["messages"]
    stamp = (session.get("chat_number", 1), len(turns), turns[-1] if turns else None)
    if not enable and session.get("saved_stamp") == stamp:
        return
    try:
        if not enable and not os.path.isfile(path):
            session["local_history"] = False
            return
        records = read_history(path) if os.path.isfile(path) else []
        if enable:
            for label, messages in session.get("archive", []):
                sent = [turn for turn in messages if turn[0] != "Unsent draft"]
                if sent:
                    records.append([uuid.uuid4().hex, label, sent])
        if turns:
            key = session.setdefault("chat_id", uuid.uuid4().hex)
            records = [row for row in records if row[0] != key]
            records.append([key, chat_label(session), turns])
        os.makedirs(os.path.dirname(path), mode=0o700, exist_ok=True)
        with tempfile.NamedTemporaryFile(
            "w", encoding="utf8", dir=os.path.dirname(path), delete=False
        ) as stream:
            json.dump(records[-6:], stream, ensure_ascii=False)
        os.replace(stream.name, path)
        session["saved_stamp"] = stamp
        session["local_history"] = True
    except (OSError, ValueError) as exc:
        session["local_history"] = False
        sublime.status_message("Could not save local history: " + str(exc))


def history_messages(session):
    """Build a read-only transcript including the active conversation.

    Args:
        session: Workspace conversation and its previous chats.

    Returns:
        Display rows kept separate from the messages used for inference.
    """
    messages = []
    if session["messages"]:
        messages.append(("Current · " + chat_label(session), ""))
        messages.extend(session["messages"])
    for label, turns in archived_chats(session):
        messages.append((label, ""))
        messages.extend(turns)
    return messages


def archived_chats(session):
    """Return recent saved and in-memory conversations without the active chat.

    Args:
        session: Current conversation and its local history settings.

    Returns:
        Up to five prior chats ordered from newest to oldest.
    """
    previous = list(session.get("archive", []))
    if session.get("local_history"):
        try:
            saved = read_history(session["history_file"])
            older = []
            for key, label, turns in saved:
                if key == session.get("chat_id"):
                    continue
                if any(
                    label == title
                    and [tuple(t) for t in turns]
                    == [tuple(t) for t in rows if t[0] != "Unsent draft"]
                    for title, rows in previous
                ):
                    continue
                older.append((label, turns))
            previous = older + previous
        except (OSError, ValueError) as exc:
            sublime.status_message("History unavailable: " + str(exc))
    return list(reversed(previous[-5:]))


def history_for(messages, budget=12000):
    """Select recent complete successful turns within the context budget.

    Args:
        messages: Chronological sequence of speaker and message pairs.
        budget: Maximum characters to retain from completed turns.

    Returns:
        Completed user and assistant turns in chronological order.
    """
    turns = []
    for i in range(len(messages) - 1, 0, -1):
        user, reply = messages[i - 1], messages[i]
        if user[0] != "You" or reply[0] != "Assistant":
            continue
        turn = "You: {}\nAssistant: {}".format(user[1], reply[1])
        if len(turn) > budget:
            break
        turns.append(turn)
        budget -= len(turn) + 1
    return "\n".join(reversed(turns))


def trim(session):
    """Bound retained messages without leaving an orphan response.

    Args:
        session: Mutable conversation state for the attached source.
    """
    messages = session["messages"]
    del messages[:-40]
    total = sum(len(text) for _, text in messages)
    while total > 100000 and len(messages) > 2:
        total -= len(messages.pop(0)[1])
    while messages and messages[0][0] != "You":
        messages.pop(0)


def restored_layout(original, split, current):
    """Remove assistant groups while preserving the user's resized editor columns.

    Args:
        original: Layout captured before opening the assistant.
        split: Layout created when the assistant opened.
        current: Current window layout after any manual resizing.

    Returns:
        Restored editor geometry, or None if the group layout no longer matches.
    """
    if current["cells"] != split["cells"]:
        return None
    width = current["cols"][-2]
    if width <= 0:
        return None
    return {
        "cells": original["cells"],
        "cols": [x / width for x in current["cols"][:-1]],
        "rows": [current["rows"][split["rows"].index(y)] for y in original["rows"]],
    }


# Minihtml is Sublime's native, deliberately limited HTML renderer. Keep every
# user/provider/model string escaped; only these fixed actions become links.
CHAT_STYLE = """
<style>
body { padding: 0.25rem 0 0.45rem; color: var(--foreground);
    font-family: sans-serif; font-size: 0.9rem; }
.studio-card { background-color: color(var(--foreground) blend(var(--background) 6%));
    border-radius: 0.35rem; border: 1px solid
    color(var(--foreground) blend(var(--background) 17%)); padding: 0.55rem 0.65rem; }
.studio-row { padding: 0.32rem 0; }
.studio-actions { line-height: 2.15rem; padding: 0; }
.studio-clearance { font-size: 0.8rem; line-height: 0.85rem; }
.studio-slot { white-space: nowrap; }
.studio-field { white-space: nowrap; }
.studio-title { font-size: 1.05rem; font-weight: bold; }
.studio-muted { font-size: 0.88rem;
    color: color(var(--background) blend(var(--foreground) 25%)); }
.studio-btn { display: inline-block; text-decoration: none;
    color: var(--foreground); padding: 0.14rem 0.5rem;
    line-height: 1.2rem; border-radius: 0.3rem;
    background-color: color(var(--foreground) blend(var(--background) 10%));
    border: 1px solid color(var(--foreground) blend(var(--background) 22%)); }
.studio-primary { background-color: #ff9e29; color: #202124; font-weight: bold; }
.studio-selected { border-color: #ff9e29;
    color: color(#ff9e29 min-contrast(var(--background) 4.5)); }
.studio-toggle { border-radius: 0.85rem; padding: 0.14rem 0.45rem; }
.studio-approve { background-color: #285c3a; color: #ffffff; font-weight: bold; }
.studio-route { padding: 0.28rem 0; color: var(--foreground); font-weight: bold; }
.studio-accent { color: color(#ff9e29 min-contrast(var(--background) 4.5)); }
</style>
"""


BUTTON_GAP = "&nbsp;&nbsp; "


def ui_button(action, label, style=""):
    """Build a fixed internal action with an escaped, single-line label.

    Args:
        action: Operation selected by the user.
        label: Button text to escape before inserting into minihtml.
        style: Additional CSS class for the control.

    Returns:
        Escaped minihtml link with space for the next control.
    """
    # Reserve actual text width between links. Nested inline-blocks and
    # margins left adjacent hit areas touching in Sublime on Windows.
    link = '<span class="studio-slot"><a class="studio-btn {}" href="{}">{}</a></span>'
    return link.format(style, html.escape(action), html.escape(label)) + BUTTON_GAP


def ui_toggle(action, label, enabled):
    """Render a toggle with matching filled and hollow circles.

    Args:
        action: Action to dispatch when clicked.
        label: Visible text beside the indicator.
        enabled: Whether this option is currently on.

    Returns:
        A minihtml link with a stable label in both states.
    """
    marker = "●" if enabled else "○"
    style = "studio-toggle studio-selected" if enabled else "studio-toggle"
    return ui_button(action, marker + "\u00a0" + label, style)


def ui_row(content, buttons=False):
    """Reserve space above and below each line of wrapped controls.

    Args:
        content: Minihtml markup for the enclosed controls.
        buttons: Whether to reserve extra space for a row of controls.

    Returns:
        Minihtml row with extra clearance for button borders when needed.
    """
    if buttons or 'class="studio-slot"' in content:
        if content.endswith(BUTTON_GAP):
            content = content[: -len(BUTTON_GAP)]
        # Minihtml adds extra line height above the baseline. A real line
        # below the links keeps their borders clear of the next block.
        return (
            '<div class="studio-actions">{}</div>'
            '<div class="studio-clearance">&nbsp;</div>'
        ).format(content)
    return '<div class="studio-row">{}</div>'.format(content)


def ui_card(content):
    """Wrap the controls in a theme-aware native phantom.

    Args:
        content: Minihtml markup for the enclosed controls.

    Returns:
        Styled minihtml document for a native phantom.
    """
    return '<body>{}<div class="studio-card">{}</div></body>'.format(
        CHAT_STYLE, content
    )


def provider_route(profile):
    """Describe the configured destination, not a tested connection or privacy guarantee.

    Args:
        profile: Provider settings, including the model and endpoint when applicable.

    Returns:
        Description of the configured route, without testing connectivity.
    """
    name = profile.get("name")
    if name == "Ollama":
        return "Local endpoint · model may use cloud"
    if name == "Compatible":
        try:
            host = urlsplit(profile.get("url", "")).hostname
        except (TypeError, ValueError):
            host = None
        if host in ("localhost", "127.0.0.1", "::1"):
            return "Local endpoint · forwarding depends on server"
        return "Remote endpoint" if host else "Configure endpoint"
    if name in ("OpenAI", "OpenRouter", "Anthropic", "Gemini"):
        return "Remote API"
    if name in ("Claude Code", "Pi", "OpenCode"):
        return name + " CLI · text requests"
    if name == "Codex":
        return "Codex CLI · may use network"
    return "Provider not configured"


def chat_header(proposal):
    """Present the conversation or review state above the selectable native buffer.

    Args:
        proposal: Pending edit review, or None for ordinary chat.

    Returns:
        Minihtml for the chat title or the current proposal summary.
    """
    if not proposal:
        return ui_card(
            '<div class="studio-title"><span class="studio-accent">◆</span> '
            "Text Assistant</div>"
            '<div class="studio-muted">Chat</div>'
        )
    summary = " ".join(proposal.summary.split())
    label = (
        "Proposed edit · Change {} of {}".format(
            proposal.index + 1, len(proposal.changes)
        )
        if proposal.pending()
        else "Combined diff · {} approved".format(proposal.approved_count)
    )
    if isinstance(proposal, Batch) and proposal.pending():
        label = "File {} of {}".format(proposal.index + 1, len(proposal.changes))
    # Keep a large model summary from consuming the entire review viewport.
    if len(summary) > 280:
        summary = summary[:280] + "…"
    return ui_card(
        '<div class="studio-title">{}</div>'.format(html.escape(label))
        + ui_row(
            html.escape(
                proposal.name
                if isinstance(proposal, Batch)
                else os.path.basename(proposal.name)
            )
        )
        + ui_row(html.escape(summary))
        + '<div class="studio-muted">Review the diff below. '
        "Apply writes approved changes to unsaved buffers.</div>"
    )


CLI_AGENTS = ("Codex", "Claude Code", "OpenCode", "Pi")
DIRECT_SERVICES = (
    "Ollama",
    "OpenAI",
    "Anthropic",
    "OpenRouter",
    "Gemini",
    "Compatible",
)
PROVIDERS = CLI_AGENTS + DIRECT_SERVICES


def chat_toolbar(profile, title, locked, history, number=1):
    """Keep the destination and attachment visible above the conversation.

    Args:
        profile: Provider settings, including the model and endpoint when applicable.
        title: Source filename and selection description.
        locked: Whether to disable navigation during an operation.
        history: Whether the History tab is active.
        number: Current conversation number within this session.

    Returns:
        Minihtml with provider, model, history and attachment controls.
    """

    def button(key, label, style=""):
        """Render a control as plain text while the toolbar is locked.

        Args:
            key: Action to dispatch when the link is clicked.
            label: Visible text for the control.
            style: Additional CSS class for the control.

        Returns:
            Escaped label when locked, otherwise a clickable minihtml link.
        """
        return html.escape(label) if locked else ui_button(key, label, style)

    def field(label, action, value):
        """Keep each destination label with its selector when the row wraps."""
        return '<span class="studio-field">{}&nbsp;&nbsp;{}</span> '.format(
            label, button(action, value + " ▾").rstrip()
        )

    model = profile.get("model") or (
        "CLI default" if profile["name"] in CLI_AGENTS else "Choose"
    )
    return ui_card(
        ui_row(
            '<span class="studio-title"><span class="studio-accent">◆</span> Text Assistant</span>&nbsp;&nbsp; '
            + (
                ""
                if locked
                else ui_button("New", "+ New chat")
                + ui_button("Manager", "Manager")
                + ui_button("Close", "×")
            )
        )
        + ui_row(
            field(
                "Agent" if profile["name"] in CLI_AGENTS else "Provider",
                "Provider",
                profile["name"],
            )
            + field("Model", "Model", model)
        )
        + '<div class="studio-route">'
        + html.escape(provider_route(profile))
        + "</div>"
        + ui_row(
            button(
                "Chat", "Chat {}".format(number), "" if history else "studio-selected"
            )
            + (" · " if locked else "")
            + button("History", "History", "studio-selected" if history else "")
            + (
                ""
                if locked
                else ui_button("Copy", "Copy history" if history else "Copy reply")
            ),
            True,
        )
        + ui_row("▤  " + html.escape(title or "Untitled"))
    )


MODES = {
    "Read": "Read-only",
    "Plan": "Plan",
    "Mode": "Edit with approval",
    "Agent": "Agent",
}


def composer_controls(profile, title, state, mode, proposal):
    """Render only the actions available in the current state.

    Args:
        profile: Provider settings, including the model and endpoint when applicable.
        title: Source filename and selection description.
        state: Conversation flags controlling request and picker availability.
        mode: The single active mode action in MODES.
        proposal: Pending edit review, or None for ordinary chat.

    Returns:
        Minihtml for the actions permitted in the current state.
    """
    busy, choosing = state["busy"], state.get("choosing", False)
    destination = ui_row(
        html.escape(
            profile.get("name", "") + " · " + profile.get("model", "CLI default")
        )
    )
    attachment = ui_row(html.escape(title or "Untitled"))
    if busy:
        return ui_card(
            ui_row(
                html.escape(state.get("progress", "Waiting for reply…"))
                + " "
                + ui_button("Stop", "Stop")
                + ui_button("Close", "Close")
            )
        )
    if isinstance(proposal, Batch):
        if proposal.applying:
            return ui_card("Applying approved files…")
        if proposal.overview:
            return ui_card(
                ui_row(
                    ui_button("Summary", "Back to review")
                    + ui_button("Discard", "Discard all")
                )
            )
        choices = (
            ui_button("Approve", "Approve file", "studio-approve")
            + ui_button("Skip", "Skip file")
            if proposal.pending()
            else ui_button("Apply", "Apply all approved", "studio-primary")
        )
        return ui_card(
            ui_row(
                "{} files checked · {} approved · {} skipped".format(
                    len(proposal.names),
                    proposal.approved_count,
                    sum(row.startswith("Skipped: ") for row in proposal.results),
                )
            )
            + ui_row(
                choices
                + (ui_button("Summary", "Files") if proposal.pending() else "")
                + ui_button("Discard", "Discard all")
            )
        )
    if proposal:
        count = "{} approved · {} skipped".format(
            proposal.approved_count, proposal.index - len(proposal.accepted)
        )
        if proposal.pending():
            decision = ui_button("Approve", "✓ Approve", "studio-approve") + ui_button(
                "Skip", "Skip"
            )
            hint = "Approve or skip this change; your source is untouched."
        else:
            decision = ui_button("Apply", "Apply approved", "studio-primary")
            hint = "Send another edit request or apply the approved changes together."
        return ui_card(
            destination
            + attachment
            + ui_row("<b>{}</b>".format(count))
            + ui_row(
                decision
                + ui_button("Discard", "Discard all")
                + ui_button("Close", "Close"),
                buttons=True,
            )
            + '<div class="studio-muted">{}</div>'.format(hint)
        )

    if choosing:
        return ui_card(ui_row("Saving settings… " + ui_button("Close", "Close")))
    toggles = "".join(
        ui_toggle(action, label, action == mode) for action, label in MODES.items()
    )
    detail = ""
    if mode == "Mode":
        detail = ui_row(
            ui_button("Scope", "Scope · " + state.get("scope", "Auto") + " ↻")
        )
    elif mode == "Agent":
        detail = ui_row(
            '<span class="studio-muted">Attach read-only context: '
            "@git:status · @git:diff · @git:staged · @git:branches</span>"
        )
    return ui_card(
        ui_row(
            "".join(
                ui_button(name, icon + "  " + name)
                for name, icon in zip(actions, ("‹ ›", "⌕", "✎"))
            ),
            True,
        )
        + ui_row("Mode&nbsp;&nbsp; " + toggles)
        + detail
    )


def send_controls(edit_mode):
    """Place submission below the editable text.

    Args:
        edit_mode: Whether the user has enabled edits with approval.

    Returns:
        Minihtml for the keyboard hint and submission button.
    """
    label = "Propose edits" if edit_mode else "Send ↗"
    return ui_card(
        ui_row(
            '<span class="studio-muted">Ctrl+Enter to send</span>&nbsp;&nbsp; '
            + ui_button("Send", label, "studio-primary")
        )
    )


class Job:
    """Manage the lifetime of one cancellable assistant subprocess."""

    def __init__(self, timeout):
        """Initialize cancellation and timeout tracking for one request.

        Args:
            timeout: Maximum duration of the request in seconds.
        """
        self.timeout = timeout
        self.proc = None
        self.cancelled = threading.Event()

    def terminate(self):
        """Stop the process tree so children cannot hold the chat pipes open."""
        proc = self.proc
        if proc is None or proc.poll() is not None:
            return
        try:
            if os.name == "nt":
                tool = os.path.join(
                    os.environ["SystemRoot"], "System32", "taskkill.exe"
                )
                subprocess.call(
                    [tool, "/PID", str(proc.pid), "/T", "/F"],
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    creationflags=0x08000000,
                    timeout=5,
                )
            else:
                # Both symbols exist on POSIX only.
                kill_group = os.killpg  # pylint: disable=no-member
                kill_group(proc.pid, signal.SIGKILL)  # pylint: disable=no-member
        except (OSError, subprocess.TimeoutExpired):
            pass
        if proc.poll() is None:
            proc.kill()


def assistant_command(root):
    """Locate the private Python environment and launcher.

    Args:
        root: Installation directory containing the launcher and virtual environment.

    Returns:
        Argument list containing the Python executable and launcher path.

    Raises:
        ValueError: The installation path, interpreter or launcher is missing or
            unusable.
    """

    if not root or not os.path.isabs(root):
        raise ValueError(
            "Assistant installation path missing. Run the installer again."
        )
    interpreter = "Scripts/python.exe" if os.name == "nt" else "bin/python"
    cmd = [
        os.path.join(root, ".venv", interpreter),
        os.path.join(root, "assistant.py"),
    ]
    for path in cmd[:2]:
        if not os.path.isfile(path) or not os.access(path, os.R_OK):
            raise ValueError(
                "Missing or unreadable {}. Run Repair in the installer.".format(path)
            )
    if not os.access(cmd[0], os.X_OK):
        raise ValueError("Python is not executable. Check permissions or run Repair.")
    return cmd


def provider_default():
    """Read the last explicit selection. Never silently change a broken profile.

    Returns:
        Saved profile, Codex on first use, or a selection prompt for invalid settings.
    """
    path = os.path.expanduser("~/.sublime-assistant/provider.json")
    try:
        with open(path, encoding="utf8") as stream:
            profile = json.load(stream)
            if isinstance(profile, dict) and isinstance(profile.get("name"), str):
                return profile
    except FileNotFoundError:
        return {"name": "Codex"}
    except (OSError, ValueError):
        pass
    return {"name": "Select provider"}


def request(root, payload, job):
    """Validate the installation and decode a bounded-time JSON request.

    Args:
        root: Installation directory containing the launcher and virtual environment.
        payload: Editor request containing the prompt, context and provider.
        job: Request state used for cancellation and timeouts.

    Returns:
        Response text from the assistant subprocess.

    Raises:
        ValueError: The request was cancelled, timed out or returned an invalid
            response.
    """
    cmd = assistant_command(root) + ["--ask-json"]
    if job.cancelled.is_set():
        raise ValueError("Cancelled")
    proc = job.proc = subprocess.Popen(
        cmd,
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        start_new_session=os.name != "nt",
        creationflags=0x08000000 if os.name == "nt" else 0,
    )
    try:
        if job.cancelled.is_set():
            job.terminate()
        out, err = proc.communicate(
            json.dumps(payload).encode("utf-8"), timeout=job.timeout
        )
    except subprocess.TimeoutExpired as exc:
        job.terminate()
        proc.communicate(timeout=5)
        raise ValueError(
            "Request timed out after {} seconds. Retry or select a smaller section.".format(
                job.timeout
            )
        ) from exc
    if proc.returncode:
        detail = err.decode("utf-8", "replace").strip()
        raise ValueError(
            "Assistant exited with code {}. {}".format(proc.returncode, detail[-1000:])
        )
    if not out.strip():
        raise ValueError(
            "No response from Assistant. Check installation and provider settings."
        )
    result = json.loads(out.decode("utf-8"))
    if result.get("ok") is not True or not result.get("text", "").strip():
        raise ValueError(result.get("text") or "Empty response from Assistant.")
    return result["text"]


def cancel(session):
    """Invalidate pending callbacks before stopping a live request.

    Args:
        session: Mutable conversation state for the attached source.
    """
    job = session.pop("job", None)
    if job:
        job.cancelled.set()
        session["busy"] = False
        session.pop("progress", None)
        session["messages"].append(("Error", "Request cancelled."))
        threading.Thread(target=job.terminate, daemon=True).start()


def parse_edits(original, answer):
    """Resolve unique, literal matches against the original scope, never a guessed location.

    Args:
        original: Source text against which each replacement must match exactly once.
        answer: Response text returned by the selected provider.

    Returns:
        Summary and validated replacements expressed as start, end and text triples.

    Raises:
        ValueError: The response cannot be matched unambiguously to the original text.
    """
    try:
        data = json.loads(answer)
        if set(data) != {"summary", "edits"} or not isinstance(data["summary"], str):
            raise ValueError()
        if not isinstance(data["edits"], list):
            raise ValueError()
        changes = []
        for item in data["edits"]:
            if set(item) != {"old", "new"}:
                raise ValueError()
            old, new = item["old"], item["new"]
            if (
                not isinstance(old, str)
                or not isinstance(new, str)
                or "\x00" in new
                or "\r" in new
            ):
                raise ValueError()
            new.encode("utf8")
            start = original.find(old)
            if (
                (not old and original)
                or start < 0
                or original.find(old, start + 1) >= 0
            ):
                raise ValueError()
            if old != new:
                changes.append((start, start + len(old), new))
        changes.sort()
        for left, right in zip(changes, changes[1:]):
            if left[1] > right[0] or left[0] == right[0]:
                raise ValueError()
        return data["summary"], changes
    except (KeyError, TypeError, ValueError) as exc:
        raise ValueError(
            "Could not match the proposed edits exactly. Nothing changed. Try a narrower selection."
        ) from exc


def edited(text, changes):
    """Apply non-overlapping replacements from the end of the string.

    Args:
        text: Original contents of the editable region.
        changes: Nonoverlapping replacements with start and end offsets.

    Returns:
        Text after applying the replacements from right to left.
    """
    for start, end, new in reversed(changes):
        text = text[:start] + new + text[end:]
    return text


def preview_diff(before, after, name):
    """Render the proposed changes with explicit final newline markers.

    Args:
        before: Original contents of the edit scope.
        after: Contents with the proposed changes applied.
        name: Display name.

    Returns:
        Unified diff suitable for a read-only review buffer.
    """
    lines = difflib.unified_diff(
        before.splitlines(True),
        after.splitlines(True),
        "Original / " + name,
        "Proposed / " + name,
    )
    return "".join(
        line if line.endswith("\n") else line + "\n\\ No newline at end of file\n"
        for line in lines
    )


SCOPES = ("Auto", "Selection", "File", "Folder", "Repository")
SOURCE_EXTENSIONS = set(
    ".py .pyi .pyw .js .jsx .ts .tsx .java .kt .go .rs .rb .php .cs .cpp .c "
    ".h .hpp .swift .lua .sh .ps1 .html .css .scss .vue .svelte .md .rst".split()
)


def edit_scope(question, scope):
    """Resolve explicit choices before interpreting a broad request.

    Args:
        question: User instruction for the proposed edit.
        scope: Scope selected in the composer.

    Returns:
        Effective scope, with Auto retaining the existing selection behavior.
    """
    if scope != "Auto":
        return scope
    if re.search(r"\b(?:this|current) (?:file|buffer)\b", question, re.I):
        return "Auto"
    if re.search(
        r"\b(?:whole|entire|this|current) (?:folder|directory)\b", question, re.I
    ):
        return "Folder"
    if re.search(
        r"\b(?:(?:whole|entire|full|across (?:the|this)|throughout (?:the|this)) "
        r"(?:repo(?:sitory)?|project|codebase|workspace)|"
        r"(?:repo(?:sitory)?|project|codebase|workspace)[ -]wide|"
        r"all (?:the )?(?:python |source )?files|all (?:the )?docstrings|"
        r"(?:in|across|throughout) (?:this |the |my )?(?:repo(?:sitory)?|project|codebase))\b",
        question,
        re.I,
    ):
        return "Repository"
    return scope


def source_files(repo, folder, question):
    """List tracked source files without following links or traversing submodules.

    Args:
        repo: Root of the attached Git checkout.
        folder: Directory limiting the operation, or the repository root.
        question: Request used to constrain Python and docstring edits.

    Returns:
        Sorted repository-relative paths eligible for review.
    """
    if not os.path.exists(os.path.join(repo, ".git")):
        raise ValueError("Attach a source file in a Git checkout first.")
    extensions = SOURCE_EXTENSIONS
    if re.search(r"\b(?:docstrings?|python)\b", question, re.I):
        extensions = {".py", ".pyi", ".pyw"}
    raw = subprocess.check_output(
        ["git", "-C", repo, "ls-files", "--cached", "--stage", "-z"],
        timeout=20,
        stderr=subprocess.PIPE,
        creationflags=0x08000000 if os.name == "nt" else 0,
    )
    names = set()
    for entry in raw.decode("utf8").split("\0"):
        metadata, _, name = entry.partition("\t")
        if not metadata.startswith(("100644 ", "100755 ")) or not metadata.endswith(
            " 0"
        ):
            continue
        if os.path.splitext(name)[1].lower() not in extensions:
            continue
        if any(
            part.lower() in (".venv", "venv", "node_modules", "__pycache__", ".git")
            for part in name.split("/")
        ):
            continue
        path = os.path.abspath(os.path.join(repo, name))
        if (
            os.path.commonpath([path, repo]) != repo
            or os.path.commonpath([path, folder]) != folder
        ):
            continue
        if os.path.normcase(os.path.realpath(path)) != os.path.normcase(path):
            continue
        if os.path.isfile(path):
            names.add(name)
    return sorted(names)


REFERENCE = re.compile(
    r'(?<![\w@])@(?:"([^"\n]+)"|([\w./-]+\.[a-zA-Z0-9]+))'
    r"(?:#L(\d+)(?:-L?(\d+))?)?(?![\w/#-])"
)


def referenced_text(window, repo, question):
    """Resolve explicit tracked references from live buffers or UTF-8 files.

    Args:
        window: Editor window containing the attached checkout.
        repo: Active Git root.
        question: User text with @path or @path#Lstart-end references.

    Returns:
        Bounded labelled excerpts for this request only.

    Raises:
        ValueError: A path is ambiguous, unavailable, oversized or outside the checkout.
    """
    matches = list(REFERENCE.finditer(question))
    if not matches:
        return ""
    if len(matches) > 8:
        raise ValueError("Attach up to eight file references per request.")
    root = os.path.realpath(repo)
    tracked = source_files(root, root, "")
    excerpts = []
    for ref in matches:
        name = ref[1] or ref[2]
        candidates = (
            [name]
            if name in tracked
            else [path for path in tracked if os.path.basename(path) == name]
        )
        if len(candidates) != 1:
            raise ValueError("Use a unique tracked source path for @" + name)
        relative = candidates[0]
        path = os.path.normpath(os.path.join(root, relative))
        view = window.find_open_file(path)
        if view:
            if view.is_loading() or view.size() > 500000:
                raise ValueError("Source unavailable or too large: " + relative)
            text = contents(view)
        else:
            with open(path, encoding="utf-8-sig") as stream:
                text = stream.read(500001)
        if len(text) > 500000 or "\x00" in text:
            raise ValueError("Binary or oversized reference: " + relative)
        lines = text.splitlines(keepends=True)
        start = int(ref[3] or 1)
        end = int(ref[4] or ref[3] or max(1, len(lines)))
        if not 1 <= start <= end <= max(1, len(lines)):
            raise ValueError("Invalid line range for " + relative)
        excerpts.append(
            "{} lines {}-{}\n{}".format(
                relative, start, end, "".join(lines[start - 1 : end])
            )
        )
    result = "\n\n".join(excerpts)
    if len(result) > 60000:
        raise ValueError("Limit references to 60,000 characters using #Lstart-end.")
    return result


class FileEdit:
    """Bind one provider response to a locally chosen file and source snapshot."""

    def __init__(self, name, before, revision, response, previous=None):
        """Validate replacements against the exact text sent for this file.

        Args:
            name: Repository-relative filename chosen by the plugin.
            before: Full text, including unsaved edits if open.
            revision: Open buffer identity and revision, or None for disk input.
            response: Structured provider response for this file.
            previous: Earlier approvals for the same original file, if any.
        """
        self.name, self.before, self.revision = name, before, revision
        self.prior = previous.prior + (previous.edits,) if previous else ()
        self.base = previous.after if previous else before
        self.summary, self.edits = parse_edits(self.base, response)
        self.after = edited(self.base, self.edits)

    def preview(self, combined=False):
        """Show only this turn while reviewing, then the full result."""
        return preview_diff(
            self.before if combined else self.base, self.after, self.name
        )


class Batch:
    """Collect file decisions independently of single-view edit authorization."""

    def __init__(self, repo, names, scope="Repository", previous=None):
        """Initialize the review queue and outcome log.

        Args:
            repo: Root of the attached checkout.
            names: Tracked paths included in the confirmed request.
            scope: Folder or repository scope to retain across follow-ups.
            previous: Completed review to build on without mutating it.
        """
        self.repo = repo
        self.names = names
        self.scope = scope
        self.changes = []
        self.accepted = list(previous.accepted) if previous else []
        self.index = 0
        self.results = []
        self.applying = False
        self.overview = False

    @property
    def approved_count(self):
        """Count all approved file decisions, including earlier requests."""
        return sum(
            item.approved_count if isinstance(item, Proposal) else len(item.prior) + 1
            for item in self.accepted
        )

    def pending(self):
        """Return whether a file still needs a decision."""
        return self.index < len(self.changes)

    @property
    def name(self):
        """Return the current file or the label for the combined preview."""
        return self.changes[self.index].name if self.pending() else "Approved files"

    @property
    def summary(self):
        """Return the provider summary or final review instructions."""
        if self.pending():
            return self.changes[self.index].summary
        return "Review all approved files. Changes will remain unsaved in Sublime."

    def preview(self):
        """Return one file diff during review or all accepted diffs before apply."""
        if self.pending():
            return self.changes[self.index].preview()
        return "\n".join(
            (
                item.preview()
                if isinstance(item, Proposal)
                else item.preview(combined=True)
            )
            for item in self.accepted
        )

    def choose(self, approve):
        """Record one file decision.

        Args:
            approve: Include this file in the final review when true.
        """
        item = self.changes[self.index]
        if approve:
            self.accepted = [old for old in self.accepted if old.name != item.name]
            self.accepted.append(item)
        else:
            self.results.append("Skipped: " + item.name)
        self.index += 1

    def report(self):
        """Return file counts and individual outcomes for the conversation."""
        counts = [
            "{} {}".format(
                sum(row.startswith(label + ":") for row in self.results), label.lower()
            )
            for label in ("Applied", "Skipped", "Failed", "No edits")
        ]
        return "{} files checked. {} proposed. {}.\n{}".format(
            len(self.names),
            len(self.changes),
            ", ".join(counts),
            "\n".join(self.results),
        )


def run_batch(batch, snapshots, payload, root, job, progress):
    """Generate bounded, independent proposals without letting the model choose paths.

    Args:
        batch: File queue and review results.
        snapshots: Open buffer contents and revision tokens captured on the UI thread.
        payload: Request fields shared by all files.
        root: Launcher installation directory.
        job: Cancellation and subprocess state.
        progress: Callback receiving the current filename and position.
    """
    approved = {item.name: item for item in batch.accepted}
    for index, name in enumerate(batch.names, 1):
        if job.cancelled.is_set():
            return
        progress("Processing {} of {} · {}".format(index, len(batch.names), name))
        try:
            path = os.path.join(batch.repo, name)
            if name in snapshots:
                before, revision = snapshots[name]
            else:
                revision = None
                if os.path.normcase(os.path.realpath(path)) != os.path.normcase(
                    os.path.abspath(path)
                ):
                    raise ValueError("Path changed or became a link.")
                with open(path, encoding="utf-8-sig") as stream:
                    before = stream.read(250001)
            if before is None or len(before) > 250000 or "\x00" in before:
                batch.results.append(
                    "Skipped: {} (unavailable, binary or oversized)".format(name)
                )
                continue
            previous = approved.get(name)
            if previous and (
                before != previous.before
                or (previous.revision is not None and revision != previous.revision)
            ):
                raise ValueError("File changed since the earlier approval.")
            fields = dict(
                payload,
                context=name,
                buffer_text=previous.after if previous else before,
                propose=True,
                question=payload["question"]
                + "\nThis is one file in a multi-file task. "
                "Complete the requested edits for this entire file only. "
                "Other files are processed separately.",
            )
            response = request(root, fields, job)
            item = FileEdit(name, before, revision, response, previous)
            if item.edits:
                batch.changes.append(item)
            else:
                batch.results.append(
                    "No edits: {} — {}".format(name, item.summary[:200])
                )
        except Exception as exc:
            batch.results.append("Failed: {} — {}".format(name, str(exc)[:240]))


def map_region(start, end, changes):
    """Map a live selection through one round of approved replacements."""
    left, right = start, end
    for a, b, text in changes:
        delta = len(text) - (b - a)
        if b <= start and a < start:
            left += delta
            right += delta
        elif start <= a and b <= end:
            right += delta
        elif a < end:
            raise ValueError(
                "This selection cuts through an approved edit. Select the whole edit or another range."
            )
    return left, right


class Proposal:
    """Track the source revision, editable region and individual approval decisions."""

    def __init__(self, view, whole=False):
        """Capture the source revision and selection before proposing edits.

        Args:
            view: Sublime view associated with the operation.
            whole: Ignore existing selections and snapshot the full file.

        Raises:
            ValueError: The view is unavailable, read-only, reserved for chat or has
                multiple selections.
        """
        if (
            not view
            or view.is_read_only()
            or view.settings().get("studio_chat") is True
        ):
            raise ValueError("Attach an editable source file first.")
        selections = [] if whole else [r for r in view.sel() if not r.empty()]
        if len(selections) > 1:
            raise ValueError(
                "For edits, select one region or clear all selections to use the whole file."
            )
        self.view = view
        self.file = view.file_name()
        self.revision = view.change_count()
        self.before = contents(view)
        self.base = self.before
        self.prior = ()
        self.offset = selections[0].begin() if selections else 0
        self.scope = view.substr(selections[0]) if selections else self.before
        self.name = self.file or "Untitled"
        self.target = self.name
        if selections:
            self.target += " (selection starting at line {})".format(
                view.rowcol(self.offset)[0] + 1
            )
        self.index = 0
        self.accepted = []
        self.changes = []
        self.applied = False
        self.summaries = []
        self.retargeted = False

    @property
    def summary(self):
        """Keep each pending diff paired with its original request."""
        return self.summaries[self.index] if self.pending() and self.summaries else ""

    @property
    def approved_count(self):
        """Count only accepted replacements from this and earlier requests."""
        return sum(map(len, self.prior)) + len(self.accepted)

    def followup(self):
        """Start a new review from the approved text, retaining the live snapshot."""
        proposal = copy.copy(self)
        proposal.base = edited(self.base, self.accepted)
        proposal.offset, end = map_region(
            self.offset, self.offset + len(self.scope), self.accepted
        )
        proposal.scope = proposal.base[proposal.offset : end]
        if self.accepted:
            proposal.prior = self.prior + (tuple(self.accepted),)
        proposal.index = 0
        proposal.changes = [
            map_region(a, b, self.accepted) + (text,)
            for a, b, text in self.changes[self.index :]
        ]
        proposal.summaries = self.summaries[self.index :]
        proposal.accepted = []
        return proposal

    def retarget(self, original):
        """Pin a newly attached live selection to the existing approved version."""
        start, end = self.offset, self.offset + len(self.scope)
        for changes in original.prior + (original.accepted,):
            start, end = map_region(start, end, changes)
        staged = original.followup()
        self.prior, self.base = staged.prior, staged.base
        self.offset, self.scope = start, staged.base[start:end]
        self.changes, self.summaries = staged.changes, staged.summaries
        # Pending edits outside this range can be reviewed after the new request.
        if any((a < end and start < b) or a == b == start for a, b, _ in self.changes):
            raise ValueError(
                "Approve or skip overlapping edits first, or attach a different selection."
            )
        self.retargeted = True

    def valid(self, window):
        """Verify that the reviewed source still matches the live editor buffer.

        Args:
            window: Sublime window that owns the assistant views.

        Returns:
            Whether the view is still editable and matches the captured revision.
        """
        view = self.view
        return (
            view.is_valid()
            and view.window() == window
            and not view.is_read_only()
            and view.file_name() == self.file
            and view.change_count() == self.revision
            and contents(view) == self.before
        )

    def load(self, answer):
        """Resolve replacement offsets relative to the attached region.

        Args:
            answer: Response text returned by the selected provider.

        Returns:
            Provider summary for the parsed changes.

        Raises:
            ValueError: The proposed replacements do not match the captured source.
        """
        summary, matches = parse_edits(self.scope, answer)
        incoming = [(a + self.offset, b + self.offset, text) for a, b, text in matches]
        self.changes = incoming + self.changes
        self.summaries = [summary] * len(incoming) + self.summaries
        self.retargeted = False
        return summary

    def pending(self):
        """Return whether another decision is needed before the final preview.

        Returns:
            Whether any proposed changes still need a decision.
        """
        return self.index < len(self.changes)

    def preview(self):
        """Show one pending change or the combined approved changes.

        Returns:
            Unified diff for the pending change or the approved batch.
        """
        shown = [self.changes[self.index]] if self.pending() else self.accepted
        return preview_diff(
            self.base if self.pending() else self.before,
            edited(self.base, shown),
            os.path.basename(self.name),
        )

    def choose(self, approve):
        """Record the current decision and advance to the next change.

        Args:
            approve: Whether to include this change in the final diff.
        """
        if approve:
            self.accepted.append(self.changes[self.index])
            self.accepted.sort()
        self.index += 1


class StudioApplyApprovedCommand(sublime_plugin.TextCommand):
    """The request cannot supply a path, range or replacement to this command."""

    def run(self, edit):
        """Consume one authorization and apply only the reviewed edits.

        Args:
            edit: Sublime edit token for the current transaction.
        """
        window = self.view.window()
        pane = panes.get(window.id()) if window else None
        proposal = pane.authorized if pane else None
        if not proposal:
            return
        pane.authorized = None
        if (
            (
                proposal is not pane.proposal
                and not (isinstance(pane.proposal, Batch) and pane.proposal.applying)
            )
            or proposal.view != self.view
            or not pane.edit_mode
            or proposal.pending()
            or not proposal.approved_count
            or not proposal.valid(window)
        ):
            return
        # Each turn uses offsets in the result of the preceding turn.
        for changes in proposal.prior + (proposal.accepted,):
            for start, end, text in reversed(changes):
                self.view.replace(edit, sublime.Region(start, end), text)
        proposal.applied = True


class Chat:
    """Manage the chat and composer groups for one Sublime window."""

    def __init__(self, window, source):
        """Capture the original layout and initialize the conversation controls.

        Args:
            window: Sublime window that owns the assistant views.
            source: Active source view, or None if no file is open.
        """
        self.window = window
        self.source = source
        self.original = self.layout = None
        self.session = None
        self.views = []
        self.toolbar = self.log = self.prompt = self.controls = self.header = None
        self.repo = self.title = self.context = None
        self.had_selection = False
        self.closed = False
        self.footer = None
        self.menu = None
        self.history = False
        self.resume_options = []
        self.scope = "Auto"
        self.mode = "Read"
        self.plan = None
        self.proposal = None
        self.authorized = None

    @property
    def edit_mode(self):
        """Whether the user selected edit with approval."""
        return self.mode == "Mode"

    def can_follow_up(self):
        """Keep the current source and provider pinned until Apply or Discard."""
        proposal = self.proposal
        return bool(
            self.edit_mode
            and proposal
            and not proposal.pending()
            and proposal.approved_count
            and not getattr(proposal, "applying", False)
            and not self.session["busy"]
        )

    @property
    def planning(self):
        """Whether the next request should produce a plan."""
        return self.mode == "Plan"

    @property
    def agent_mode(self):
        """Whether to offer confirmed Git context."""
        return self.mode == "Agent"

    def create(self, name):
        """Allocate a scratch buffer in the next assistant group.

        Args:
            name: Display name.

        Returns:
            Scratch view in the newly allocated assistant group.
        """
        group = len(self.original["cells"]) + len(self.views)
        self.window.focus_group(group)
        view = self.window.new_file()
        self.views.append(view)
        view.set_scratch(True)
        view.set_name(name)
        self.window.set_view_index(view, group, 0)
        for setting, value in {
            "studio_chat": True,
            "word_wrap": True,
            "wrap_width": 0,
            "gutter": False,
            "rulers": [],
            "line_numbers": False,
            "margin": 14,
            "draw_indent_guides": False,
            "highlight_line": False,
            "auto_complete": False,
            "line_padding_top": 2,
            "line_padding_bottom": 2,
            "spell_check": False,
        }.items():
            view.settings().set(setting, value)
        return view

    def open(self):
        """Keep the toolbar visible while the conversation scrolls."""
        self.original = self.window.layout()
        self.layout = split_layout(self.original)
        self.window.set_layout(self.layout)
        self.toolbar = self.create("Text Assistant")
        self.toolbar.set_read_only(True)
        self.toolbar.settings().set("scroll_past_end", False)
        self.header = sublime.PhantomSet(self.toolbar, "studio_header")
        self.log = self.create("Conversation")
        self.file_links = sublime.PhantomSet(self.log, "studio_files")
        self.log.set_read_only(True)
        self.log.set_syntax_file("Packages/Markdown/Markdown.sublime-syntax")
        self.prompt = self.create("Ask Text Assistant")
        self.prompt.settings().set("studio_composer", True)
        self.prompt.settings().set("spell_check", True)
        self.prompt.settings().set("highlight_line", True)
        self.prompt.settings().set("line_padding_bottom", 5)
        self.controls = sublime.PhantomSet(self.prompt, "studio_controls")
        self.footer = sublime.PhantomSet(self.prompt, "studio_send")
        self.attach(self.source)

    def draft(self):
        """Read the current composer, excluding native controls."""
        return composer_text(self.prompt)

    def set_draft(self, text):
        """Replace the current composer contents."""
        replace(self.prompt, "\n" + text)

    def restore_draft(self, text):
        """Move the native caret to the end of a restored draft."""
        self.set_draft(text)
        self.prompt.sel().clear()
        self.prompt.sel().add(sublime.Region(self.prompt.size()))

    def focus_prompt(self):
        """Return keyboard focus to the native composer."""
        self.window.focus_view(self.prompt)

    def attach(self, source):
        """Select the session for the source and restore its unsent draft.

        Args:
            source: Active source view, or None if no file is open.
        """
        if (
            self.menu
            or self.proposal
            or (self.session and (self.session["busy"] or self.session.get("choosing")))
        ):
            sublime.status_message(
                "Finish or discard the current request before changing the attachment."
            )
            return
        self.scope = "Auto"
        self.mode = "Read"
        self.plan = None
        self.history = False
        self.source = source
        self.repo, self.title, self.context = source_context(self.window, source)
        self.had_selection = "\nSelection starting at line " in self.context
        key = (
            self.window.id(),
            self.repo,
            source.id() if source and not source.file_name() else None,
        )
        current = sessions.setdefault(key, {"messages": [], "draft": "", "busy": False})
        if key[2] is None and "history_file" not in current:
            path = current["history_file"] = history_file(self.repo)
            current["local_history"] = os.path.isfile(path)
            if current["local_history"]:
                try:
                    current["chat_number"] = 1 + max(
                        (int(label.split()[1]) for _, label, _ in read_history(path)),
                        default=0,
                    )
                except (OSError, ValueError, IndexError):
                    sublime.status_message("Could not load saved chat numbers.")
        if "provider" not in current:
            current["provider"] = provider_default()
        current["used"] = time.monotonic()
        idle = [
            k
            for k, v in sessions.items()
            if k[0] == key[0] and k != key and not v["busy"]
        ]
        for old in sorted(idle, key=lambda k: sessions[k]["used"])[:-9]:
            del sessions[old]
        if current is not self.session:
            if self.session is not None:
                self.session["draft"] = (
                    self.menu["draft"] if self.menu else self.draft()
                )
            self.session = current
            self.restore_draft(current["draft"])
        self.render()
        self.focus_prompt()

    def render(self):
        """Display the current transcript or diff with context-sensitive controls."""
        if self.closed:
            return
        profile = self.session.get("provider", {"name": "Codex"})
        number = self.session.get("chat_number", 1)
        save_history(self.session)
        messages = (
            history_messages(self.session) if self.history else self.session["messages"]
        )
        body = "\n\n---\n\n".join(
            "## {}\n\n{}".format(role, text) for role, text in messages
        )
        if not body:
            body = (
                (
                    "## History\n\nNo messages yet for this workspace. "
                    "Send a message in Chat to see it here."
                    + (
                        ""
                        if self.session.get("local_history")
                        else "\n\nSession history clears when Sublime closes or the plugin reloads."
                    )
                )
                if self.history
                else (
                    "## Chat {}\n\nAsk a question below, or select code and press "
                    "Ctrl+Alt+Space to attach it.\n\nExplain, Review and Refactor "
                    "use the selection or entire buffer."
                ).format(number)
            )
        if self.session["busy"]:
            body += "\n\n" + self.session.get("progress", "*Thinking…*")
        if self.proposal:
            body = self.proposal.preview()
        syntax = (
            "Packages/Diff/Diff.sublime-syntax"
            if self.proposal
            else "Packages/Markdown/Markdown.sublime-syntax"
        )
        if self.log.settings().get("syntax") != syntax:
            self.log.set_syntax_file(syntax)
        overview = isinstance(self.proposal, Batch) and self.proposal.overview
        replace(self.log, ("\n" if overview else body) + "\n")
        if getattr(self, "file_links", None):
            links = []
            if overview:
                batch = self.proposal
                rows = []
                for i in range(batch.index, len(batch.changes)):
                    item = batch.changes[i]
                    diff = item.preview().splitlines()[2:]
                    added = sum(line.startswith("+") for line in diff)
                    removed = sum(line.startswith("-") for line in diff)
                    rows.append(
                        ui_row(
                            ui_button("File" + str(i), item.name)
                            + " +{}  −{}".format(added, removed)
                        )
                    )
                links.append(
                    sublime.Phantom(
                        sublime.Region(0),
                        ui_card("Pending files" + "".join(rows)),
                        sublime.LAYOUT_BLOCK,
                        self.click,
                    )
                )
            self.file_links.update(links)
        self.header.update(
            [
                sublime.Phantom(
                    sublime.Region(0),
                    (
                        chat_header(self.proposal)
                        if self.proposal
                        else chat_toolbar(
                            profile,
                            self.title,
                            self.session["busy"]
                            or self.menu is not None
                            or self.session.get("choosing"),
                            self.history,
                            number,
                        )
                    ),
                    sublime.LAYOUT_BLOCK,
                    self.click,
                )
            ]
        )
        if self.proposal or self.history:
            self.log.show(0)
        elif messages and not self.session["busy"]:
            self.log.show(
                max(0, len(body) - len(messages[-1][1]) - len(messages[-1][0]) - 4)
            )
        else:
            self.log.show(self.log.size() if messages else 0)
        profile = self.session.get("provider", {"name": "Codex"})
        markup = composer_controls(
            profile,
            self.title,
            dict(self.session, scope=self.scope),
            self.mode,
            self.proposal,
        )
        if (
            self.plan
            and not self.history
            and not self.session["busy"]
            and not self.menu
        ):
            markup = ui_card(
                ui_row(
                    ui_button("ApprovePlan", "Approve plan", "studio-approve")
                    + ui_button("ModifyPlan", "Modify")
                    + ui_button("CancelPlan", "Cancel")
                )
                + ui_row(
                    "Approval prepares an edit request. Review each diff before applying."
                )
            )
        if self.menu and not self.session.get("choosing"):
            markup = self.picker_markup()
        elif self.history:
            buttons = ui_button("Chat", "← Back to chat")
            if self.session.get("history_file"):
                buttons += ui_toggle(
                    "LocalHistory", "Local history", self.session.get("local_history")
                )
            if self.session["messages"]:
                buttons += ui_button("Rewind", "Rewind last turn")
            self.resume_options = archived_chats(self.session)
            links = "".join(
                ui_button("Resume" + str(i), "Resume " + title.split(" · ")[0])
                for i, (title, _) in enumerate(self.resume_options)
            )
            markup = ui_card(ui_row(buttons) + (ui_row(links) if links else ""))
        self.controls.update(
            [
                sublime.Phantom(
                    sublime.Region(0), markup, sublime.LAYOUT_BLOCK, self.click
                )
            ]
        )
        self.refresh_footer()
        self.prompt.set_status(
            "studio_chat",
            (
                "Configure provider · Cancel restores your draft"
                if self.menu
                else "Ctrl+Enter to send   ·   Enter for a new line"
            ),
        )

    def refresh_footer(self):
        """Anchor the send row below multiline drafts and clear the empty hint on typing."""
        if self.closed or not self.footer or not self.session:
            return
        items = []
        if not (
            self.menu
            or self.history
            or (self.proposal and not self.can_follow_up())
            or self.plan
            or self.session["busy"]
        ):
            end = sublime.Region(self.prompt.size())
            if self.prompt.size() == 1 and not self.draft():
                hint = (
                    "<body>"
                    + CHAT_STYLE
                    + '<span class="studio-muted">Ask anything, or describe a change…</span></body>'
                )
                items.append(sublime.Phantom(end, hint, sublime.LAYOUT_INLINE))
            items.append(
                sublime.Phantom(
                    end, send_controls(self.edit_mode), sublime.LAYOUT_BLOCK, self.click
                )
            )
        self.footer.update(items)

    def dismiss(self, message):
        """Clear pending edits and record the outcome in the transcript.

        Args:
            message: Message to display.
        """
        self.proposal = None
        self.authorized = None
        self.session["messages"].append(("Status", message))
        trim(self.session)
        self.render()

    def decide(self, action):
        """Process review choices and apply approved changes on the final click.

        Args:
            action: Operation selected by the user.
        """
        proposal = self.proposal
        if not proposal:
            return
        if isinstance(proposal, Batch):
            self.decide_batch(proposal, action)
            return
        if action == "Discard":
            self.dismiss("Proposal discarded. Nothing changed.")
            return
        if not proposal.valid(self.window):
            self.dismiss(
                "Source changed or closed. Nothing applied. Request a new proposal."
            )
            return
        if action in ("Approve", "Skip") and proposal.pending():
            proposal.choose(action == "Approve")
            if not proposal.pending() and not proposal.approved_count:
                self.dismiss("All changes skipped.")
            else:
                self.render()
            return
        if action != "Apply" or proposal.pending() or not proposal.approved_count:
            return
        if self.closed or self.proposal is not proposal or not self.edit_mode:
            return
        self.authorized = proposal
        try:
            proposal.view.run_command("studio_apply_approved")
        finally:
            self.authorized = None
        if proposal.applied:
            self.dismiss(
                "Applied {} change(s) to {}. Use Undo in the source to revert.".format(
                    proposal.approved_count, proposal.name
                )
            )
            self.window.focus_view(proposal.view)
        else:
            self.dismiss(
                "The source changed. Nothing applied. Request a fresh proposal."
            )

    def toggle_history(self):
        """Confirm before saving transcripts locally or removing the saved copy."""
        path = self.session.get("history_file")
        if not path:
            return
        if self.session.get("local_history"):
            if not sublime.ok_cancel_dialog(
                "Turn off local history and delete saved chats for this workspace? "
                "Current in-memory messages will remain available.",
                "Delete saved chats",
            ):
                return
            try:
                if os.path.isfile(path):
                    os.remove(path)
            except OSError as exc:
                sublime.error_message("Could not delete local history: " + str(exc))
                return
            for session in sessions.values():
                if session.get("history_file") == path:
                    session["local_history"] = False
            self.session["local_history"] = False
        elif sublime.ok_cancel_dialog(
            "Save recent messages and replies for this workspace as plain text on this "
            "computer? They may contain code. Unsent drafts stay in memory.\n\n" + path,
            "Save locally",
        ):
            save_history(self.session, enable=True)
        self.render()

    def archive_chat(self, draft=""):
        """Start a numbered conversation without sending old turns to the model.

        Args:
            draft: Unsent text to retain in read-only history for the previous chat.
        """
        number = self.session.get("chat_number", 1)
        turns = list(self.session["messages"])
        if draft.strip():
            turns.append(("Unsent draft", draft))
        if turns:
            archive = self.session.setdefault("archive", [])
            archive.append((chat_label(self.session), turns))
            save_history(self.session)
            del archive[:-5]
        self.plan = None
        self.session.pop("chat_id", None)
        self.session.update(messages=[], chat_number=number + 1)
        self.history = False

    def new_chat(self):
        """Archive the current chat and focus a blank composer on the same source."""
        draft = self.draft()
        self.archive_chat("" if draft.strip() == "/clear" else draft)
        self.session["draft"] = ""
        self.set_draft("")
        self.render()
        self.focus_prompt()
        sublime.status_message("Started chat {}".format(self.session["chat_number"]))

    def resume_chat(self, index):
        """Fork an archived conversation after confirming its destination.

        Args:
            index: Index of the transcript displayed in History.
        """
        if index >= len(self.resume_options):
            return
        label, rows = self.resume_options[index]
        profile = self.session.get("provider", {"name": "Codex"})
        destination = " · ".join(
            filter(None, [profile["name"], profile.get("model"), profile.get("url")])
        )
        if not sublime.ok_cancel_dialog(
            "Resume {} with {}? Previous turns will accompany your next request. "
            "The current file stays attached in read-only mode.".format(
                label, destination
            ),
            "Resume chat",
        ):
            return
        self.archive_chat(self.draft())
        messages = [(a, b) for a, b in rows if a != "Unsent draft"]
        draft = next((b for a, b in rows if a == "Unsent draft"), "")
        self.session.update(messages=messages, draft=draft)
        self.mode = "Read"
        self.scope = "Auto"
        self.set_draft(draft)
        self.render()
        self.focus_prompt()

    def rewind(self):
        """Fork the conversation before the last prompt without undoing file edits."""
        turns = self.session["messages"]
        index = next(
            (i for i in reversed(range(len(turns))) if turns[i][0] == "You"), None
        )
        if index is None:
            return
        self.archive_chat(self.draft())
        self.session.update(messages=turns[:index], draft=turns[index][1])
        self.mode = "Read"
        self.scope = "Auto"
        self.set_draft(turns[index][1])
        self.render()
        self.focus_prompt()
        sublime.status_message("Last prompt restored. File edits are unchanged.")

    def picker_markup(self):
        """Use fixed links and the native editor for settings input.

        Returns:
            Minihtml for the provider choices or the current configuration field.
        """
        menu = self.menu
        field = menu["field"]
        profile = menu["profile"]
        agent_row = ""
        if field == "Provider":
            agent_row = ui_row(
                "Agents&nbsp;&nbsp; "
                + "".join(ui_button(name, name) for name in CLI_AGENTS)
            )
            choices = "Assistant Direct&nbsp;&nbsp; " + "".join(
                ui_button(name, name) for name in DIRECT_SERVICES
            )
        else:
            choices = "<b>" + html.escape(profile["name"]) + " · " + field + "</b> "
            if field == "Model":
                choices += ui_button("Use", "Use model", "studio-primary")
                if profile["name"] in ("Codex", "Claude Code", "Pi"):
                    choices += ui_button("Default", "CLI default")
                    choices += ui_button(
                        "Effort", "Effort · " + profile.get("effort", "default")
                    )
                if profile["name"] in DIRECT_SERVICES and profile["name"] != "Ollama":
                    choices += ui_button("Discover", "Discover models")
                if profile["name"] == "Compatible":
                    choices += ui_button("Endpoint", "Endpoint")
            else:
                choices += ui_toggle(
                    "Auth", "API key", profile.get("auth")
                ) + ui_button("Use", "Next")
        models = menu.get("models", [])
        offset = menu.get("offset", 0)
        options = "".join(
            ui_button("pick" + str(i), name)
            for i, name in enumerate(models[offset : offset + 6], offset)
        )
        if offset:
            options += ui_button("PrevModels", "← Previous")
        if offset + 6 < len(models):
            options += ui_button("NextModels", "Next →")
        return ui_card(
            agent_row
            + ui_row(choices + ui_button("Cancel", "Cancel"), True)
            + (ui_row(options, True) if options else "")
            + ui_row(html.escape(menu["hint"]))
            + '<div class="studio-muted">Changing destination starts a new chat and saves the default.</div>'
        )

    def input_field(self, field):
        """Edit one value below the toolbar without overwriting the chat draft.

        Args:
            field: Provider setting to edit in the composer.
        """
        menu = self.menu
        profile = menu["profile"]
        endpoint = field == "Endpoint"
        menu.update(
            field=field,
            models=[],
            offset=0,
            hint=(
                "Base URL below · API key uses SUBLIME_ASSISTANT_API_KEY"
                if endpoint
                else "Type a model ID below and press Ctrl+Enter."
            ),
        )
        value = (
            profile.get("url", "http://127.0.0.1:1234/v1")
            if endpoint
            else profile.get("model", "")
        )
        self.set_draft(value)
        self.focus_prompt()
        self.render()
        if profile["name"] == "Ollama":
            self.provider_task(True)

    def provider_task(self, listing=False):
        """Discover installed Ollama models or persist a validated profile.

        Args:
            listing: Whether to query local models instead of saving the profile.
        """
        menu, session = self.menu, self.session
        manager = menu["field"] == "Manager"
        root = sublime.load_settings("StudioAssistant.sublime-settings").get("root")
        if listing:
            menu["hint"] = "Discovering models… or type a model ID below."
        else:
            session["choosing"] = True
        self.render()
        data = json.dumps(menu["profile"]).encode("utf8")

        def finish(result):
            """Deliver the background result to the originating session.

            Args:
                result: Decoded provider settings response or error.
            """
            if not listing:
                session["choosing"] = False
            if self.closed or self.menu is not menu or self.session is not session:
                return
            if listing and session.get("choosing"):
                return
            if manager and "error" in result:
                self.end_picker()
                sublime.error_message(result["error"])
                return
            if "error" in result:
                menu["hint"] = result["error"]
            elif listing:
                menu["models"] = result["models"]
                menu["offset"] = 0
                menu["hint"] = (
                    "{} models found. Choose one or type an ID below.".format(
                        len(menu["models"])
                    )
                )
            else:
                if result["profile"] != session.get("provider"):
                    self.archive_chat()
                    session["provider"] = result["profile"]
                self.end_picker()
                return
            self.render()

        def worker():
            """Perform the request off the UI thread and schedule delivery."""
            try:
                args = ["--save-provider"]
                if manager:
                    args = ["--manager", "--json"]
                elif listing:
                    args = [
                        (
                            "--list-local"
                            if menu["profile"]["name"] == "Ollama"
                            else "--list-models"
                        )
                    ]
                out = subprocess.check_output(
                    assistant_command(root) + args,
                    input=data,
                    timeout=None if manager else 15,
                    creationflags=0x08000000 if os.name == "nt" else 0,
                )
                result = json.loads(out.decode("utf8"))
            except (OSError, ValueError, subprocess.SubprocessError):
                result = {"error": "Check the Assistant installation."}
            sublime.set_timeout(lambda: finish(result), 0)

        sublime.set_timeout_async(worker, 0)

    def end_picker(self):
        """Restore the exact unsent message after cancellation or save."""
        self.set_draft(self.menu["draft"])
        self.menu = None
        self.render()
        self.focus_prompt()

    def pick(self, action):
        """Handle inline provider, endpoint and model choices.

        Args:
            action: Operation selected by the user.
        """
        menu = self.menu
        profile = menu["profile"]
        if action == "Cancel":
            self.end_picker()
            return
        if action in PROVIDERS:
            if profile.get("name") != action:
                menu["profile"] = {"name": action}
            self.input_field("Endpoint" if action == "Compatible" else "Model")
            return
        if action in ("NextModels", "PrevModels"):
            offset = menu.get("offset", 0) + (6 if action == "NextModels" else -6)
            if 0 <= offset < len(menu.get("models", [])):
                menu["offset"] = offset
                self.render()
            return
        if action == "Discover":
            self.provider_task(True)
            return
        if action == "Effort":
            levels = ("default", "low", "medium", "high")
            level = levels[
                (levels.index(profile.get("effort", "default")) + 1) % len(levels)
            ]
            if level == "default":
                profile.pop("effort", None)
            else:
                profile["effort"] = level
            self.render()
            return
        if action == "Endpoint":
            profile["model"] = self.draft().strip()
            self.input_field("Endpoint")
            return
        if action == "Auth":
            profile["auth"] = not profile.get("auth")
            menu["authorized_url"] = self.draft().strip()
            self.render()
            return
        if menu["field"] == "Provider":
            return
        if action == "Use" and menu["field"] == "Endpoint":
            url = self.draft().strip()
            if url != menu.get("authorized_url", profile.get("url")):
                profile["auth"] = False
            profile["url"] = url
            self.input_field("Model")
            return
        if action == "Default":
            profile.pop("model", None)
        elif action == "Use":
            profile["model"] = self.draft().strip()
        elif (
            action.startswith("pick")
            and action[4:].isdigit()
            and int(action[4:]) < len(menu["models"])
        ):
            profile["model"] = menu["models"][int(action[4:])]
        else:
            return
        self.provider_task()

    def click(self, action):
        """Dispatch an action from the composer toolbar.

        Args:
            action: Operation selected by the user.
        """
        if self.closed or (isinstance(self.proposal, Batch) and self.proposal.applying):
            return
        if self.session.get("choosing") and action != "Close":
            return
        if self.session["busy"] and action not in ("Stop", "Close"):
            return
        if self.proposal and action not in ("Close", "Stop"):
            if action == "Send" and self.can_follow_up():
                self.submit()
            else:
                self.decide(action)
            return
        if self.menu and action != "Close":
            self.pick(action)
            return
        if action == "Manager":
            self.menu = {
                "field": "Manager",
                "draft": self.draft(),
                "profile": dict(self.session.get("provider", {"name": "Codex"})),
            }
            self.provider_task()
        elif action in ("Provider", "Model"):
            profile = dict(self.session.get("provider", {"name": "Codex"}))
            self.menu = {
                "field": "Provider",
                "profile": profile,
                "draft": self.draft(),
                "hint": "Choose where to send prompts and attached code.",
            }
            if action == "Model" and profile["name"] in PROVIDERS:
                self.input_field("Model")
            else:
                self.render()
        elif self.history and action.startswith("Resume") and action[6:].isdigit():
            self.resume_chat(int(action[6:]))
        elif self.history and action == "Rewind":
            self.rewind()
        elif action == "LocalHistory" and self.history:
            self.toggle_history()
        elif action in ("Chat", "History"):
            self.history = action == "History"
            self.render()
        elif action == "Scope" and self.edit_mode:
            self.scope = SCOPES[(SCOPES.index(self.scope) + 1) % len(SCOPES)]
            self.render()
        elif action in MODES:
            # Switching off a mode must never enable more permissions.
            self.mode = "Read" if action == self.mode else action
            self.plan = None
            self.render()
        elif action in ("ApprovePlan", "ModifyPlan", "CancelPlan") and self.plan:
            question, answer = self.plan
            self.plan = None
            self.mode = {
                "ModifyPlan": "Plan",
                "ApprovePlan": "Mode",
                "CancelPlan": "Read",
            }[action]
            draft = self.draft()
            if self.edit_mode:
                draft = (
                    (question + "\n" + draft).rstrip() + "\n\nApproved plan:\n" + answer
                )
            elif self.planning:
                draft = "Revise the plan for " + question + "\n" + draft
            self.set_draft(draft)
            self.render()
            self.focus_prompt()
        elif action == "Stop":
            cancel(self.session)
            self.session.pop("progress", None)
            self.render()
        elif action == "Close":
            self.close()
        elif action == "Copy":
            if self.history:
                sublime.set_clipboard(contents(self.log))
                return
            for role, text in reversed(self.session["messages"]):
                if role == "Assistant":
                    sublime.set_clipboard(text)
                    sublime.status_message("Assistant reply copied")
                    return
            sublime.status_message("No reply to copy yet")
        elif action == "New":
            self.new_chat()
        elif action in actions:
            self.submit(actions[action])
        elif action == "Send":
            self.submit()

    def _refresh_source(self, whole=False):
        """Reject a closed source or a selection that has unexpectedly vanished.

        Args:
            whole: Whether the request explicitly ignores the current selection.

        Returns:
            Whether the attached context can safely be used for the next request.
        """
        if self.source:
            if not self.source.is_valid() or self.source.window() != self.window:
                sublime.status_message(
                    "Source closed. Reattach a file with Ctrl+Alt+Space."
                )
                return False
            repo, title, context = source_context(self.window, self.source)
            selected = "\nSelection starting at line " in context
            if repo != self.repo or (not whole and self.had_selection and not selected):
                sublime.status_message(
                    "Source or selection changed. Reattach with Ctrl+Alt+Space."
                )
                return False
            self.title, self.context, self.had_selection = title, context, selected
        return True

    def _prepare_request(self, question, shortcut):
        """Bind a proposal to a snapshot before starting background work.

        Args:
            question: User request or editor shortcut instruction.
            shortcut: Preset instruction, or None to use the typed question.

        Returns:
            Request payload and optional review snapshot, or two None values on failure.
        """
        payload = {
            "question": question,
            "repo": self.repo,
            "context": self.context,
            "provider": self.session.get("provider", {"name": "Codex"}),
            "history": history_for(self.session["messages"]),
        }
        proposal = None
        if self.edit_mode and (not shortcut or shortcut == actions["Refactor"]):
            try:
                proposal = (
                    self.proposal.followup()
                    if self.proposal
                    else Proposal(self.source, whole=self.scope == "File")
                )
                if self.scope == "Selection" and not self.had_selection:
                    raise ValueError("Select text first or change the edit scope.")
            except ValueError as exc:
                sublime.status_message(str(exc))
                return None, None
            payload.update(
                propose=True, context=proposal.target, buffer_text=proposal.scope
            )
        elif shortcut and self.source and not self.had_selection:
            payload["buffer_text"] = contents(self.source)
        return payload, proposal

    def start_batch(self, scope, question, shortcut, root, timeout, references=""):
        """Discover candidate files and ask before sending source to the provider.

        Args:
            scope: Folder or Repository.
            question: Original editing instruction.
            shortcut: Preset action, or None for a typed request.
            root: Assistant installation directory.
            timeout: Maximum provider time per file in seconds.
            references: Explicit context shared with every reviewed file.
        """
        session = self.session
        repo = os.path.realpath(self.repo)
        folder = repo
        if scope == "Folder":
            if not self.source or not self.source.file_name():
                sublime.status_message("Attach a saved file to choose its folder.")
                return
            folder = os.path.dirname(os.path.realpath(self.source.file_name()))
        profile = dict(session.get("provider", {"name": "Codex"}))
        payload = dict(repo=repo, question=question, provider=profile, history="")
        if references:
            payload["references"] = references
        job = session["job"] = Job(timeout)
        session["busy"] = True
        session["progress"] = "Finding tracked source files…"
        self.render()

        def active():
            """Return whether this request still belongs to the active pane."""
            return (
                not self.closed
                and session.get("job") is job
                and not job.cancelled.is_set()
            )

        def finish(message, batch=None):
            """Publish the review queue or a discovery error.

            Args:
                message: Status to show, or empty when cancelled.
                batch: Completed file review queue, if available.
            """
            if not active():
                return
            session.pop("job")
            session.pop("progress", None)
            session["busy"] = False
            if batch and batch.changes:
                self.proposal = batch
            if message:
                if batch is None:
                    session["messages"].append(("You", question))
                session["messages"].append(("Status", message))
                trim(session)
            self.render()

        def progress(message):
            """Update progress without moving focus out of the composer.

            Args:
                message: File position and relative path.
            """
            if active():
                session["progress"] = message
                self.render()

        def confirm(names):
            """Capture live buffers only after the user confirms the scope.

            Args:
                names: Eligible paths relative to the checkout.
            """
            if not active():
                return
            if not names:
                finish("No matching tracked source files in " + folder)
                return
            destination = profile["name"] + " " + profile.get("model", "CLI default")
            if profile.get("url"):
                destination += " (" + profile["url"] + ")"
            details = "\n".join(names[:10])
            if len(names) > 10:
                details += "\n… and {} more".format(len(names) - 10)
            if not sublime.ok_cancel_dialog(
                "{} · {}\n\nSend {} tracked files, including open drafts, to {}?\n"
                "Selections are ignored. Review each diff before applying.\n\n{}".format(
                    scope, folder, len(names), destination, details
                ),
                "Send for review",
            ):
                finish("")
                return
            if not active():
                return
            snapshots = {}
            for name in names:
                view = self.window.find_open_file(
                    os.path.normpath(os.path.join(repo, name))
                )
                if view:
                    text = None
                    if (
                        not view.is_loading()
                        and not view.is_read_only()
                        and view.size() <= 250000
                    ):
                        text = contents(view)
                    snapshots[name] = (text, (view.buffer_id(), view.change_count()))
            batch = Batch(repo, names, scope, self.proposal)
            session["messages"].append(("You", question))
            if not shortcut and self.draft().strip() == question:
                self.set_draft("")

            def worker():
                """Process the confirmed paths sequentially off the editor thread."""
                run_batch(
                    batch,
                    snapshots,
                    payload,
                    root,
                    job,
                    lambda msg: sublime.set_timeout(lambda: progress(msg), 0),
                )
                sublime.set_timeout(lambda: finish(batch.report(), batch), 0)

            sublime.set_timeout_async(worker, 0)

        def discover():
            """Resolve tracked files away from the UI thread."""
            try:
                names = source_files(repo, folder, question)
            except Exception as exc:
                sublime.set_timeout(
                    lambda error=str(exc): finish("Discovery failed: " + error), 0
                )
                return
            sublime.set_timeout(lambda: confirm(names), 0)

        sublime.set_timeout_async(discover, 0)

    def decide_batch(self, batch, action):
        """Review file diffs and apply only the explicitly approved snapshots.

        Args:
            batch: Current multi-file review.
            action: Review button clicked by the user.
        """
        if batch.applying:
            return
        if action == "Summary" and batch.pending():
            batch.overview = not batch.overview
            self.render()
            return
        if batch.overview and action.startswith("File") and action[4:].isdigit():
            index = int(action[4:])
            if batch.index <= index < len(batch.changes):
                batch.changes.insert(batch.index, batch.changes.pop(index))
                batch.overview = False
                self.render()
            return
        if action == "Discard":
            self.dismiss("Discarded all proposed files. Nothing applied.")
            return
        if action in ("Approve", "Skip") and batch.pending():
            batch.choose(action == "Approve")
            if not batch.pending() and not batch.accepted:
                self.dismiss("All proposals skipped.\n" + batch.report())
            else:
                self.render()
            return
        if action != "Apply" or batch.pending() or not batch.accepted:
            return
        if self.closed or self.proposal is not batch or not self.edit_mode:
            return
        batch.applying = True
        self.render()
        self.apply_next(batch, 0)

    def apply_next(self, batch, index, attempt=0):
        """Load and revalidate a file before applying its approved replacements.

        Args:
            batch: Confirmed batch bound to this pane.
            index: Position in the approved file list.
            attempt: Number of waits for Sublime to finish loading the target.
        """
        if (
            self.closed
            or self.proposal is not batch
            or not batch.applying
            or not self.edit_mode
        ):
            return
        if index == len(batch.accepted):
            count = sum(line.startswith("Applied: ") for line in batch.results)
            self.dismiss(
                "Applied {} of {} approved files. Save reviewed buffers when ready.\n{}".format(
                    count, len(batch.accepted), batch.report()
                )
            )
            self.focus_prompt()
            return
        item = batch.accepted[index]
        if isinstance(item, Proposal):
            # Paperclip attachments retain their exact views, including untitled
            # buffers. Never reopen a closed target or find a replacement by name.
            try:
                if not item.valid(self.window):
                    raise ValueError("Buffer changed or closed.")
                self.authorized = item
                item.view.run_command("studio_apply_approved")
                if not item.applied:
                    raise ValueError("Editor rejected the change.")
                batch.results.append("Applied: " + item.name)
            except Exception as exc:
                batch.results.append("Failed: {} — {}".format(item.name, exc))
            finally:
                self.authorized = None
            sublime.set_timeout(lambda: self.apply_next(batch, index + 1), 0)
            return
        path = os.path.normpath(os.path.join(batch.repo, item.name))
        try:
            if not os.path.isfile(path) or os.path.normcase(
                os.path.realpath(path)
            ) != os.path.normcase(path):
                raise ValueError("File removed or redirected.")
            view = self.window.find_open_file(path)
            if not view:
                if item.revision is not None:
                    raise ValueError("Original buffer closed.")
                self.window.focus_group(0)
                view = self.window.open_file(path)
            if view.is_loading() and attempt < 200:
                sublime.set_timeout(
                    lambda: self.apply_next(batch, index, attempt + 1), 50
                )
                return
            if (
                view.is_loading()
                or not view.is_valid()
                or not view.file_name()
                or os.path.normcase(os.path.normpath(view.file_name()))
                != os.path.normcase(path)
                or (
                    item.revision is not None
                    and (view.buffer_id(), view.change_count()) != item.revision
                )
            ):
                raise ValueError("Buffer changed or unavailable.")
            proposal = Proposal(view, whole=True)
            if proposal.before != item.before:
                raise ValueError("Source changed after review.")
            proposal.accepted = item.edits
            proposal.prior = item.prior
            self.authorized = proposal
            try:
                view.run_command("studio_apply_approved")
            finally:
                self.authorized = None
            if not proposal.applied:
                raise ValueError("Editor rejected the change.")
            batch.results.append("Applied: " + item.name)
        except Exception as exc:
            batch.results.append("Failed: {} — {}".format(item.name, exc))
        sublime.set_timeout(lambda: self.apply_next(batch, index + 1), 0)

    def submit(self, shortcut=None):
        """Refresh the source context and submit one asynchronous request.

        Args:
            shortcut: Preset instruction, or None to use the typed question.
        """
        if self.closed or (self.proposal and (shortcut or not self.can_follow_up())):
            return
        session = self.session
        if self.menu:
            self.click("Use")
            return
        if self.history:
            return
        if self.plan:
            sublime.status_message("Choose Approve plan, Modify or Cancel first.")
            return
        question = shortcut or self.draft().strip()
        if session["busy"] or session.get("choosing") or not question:
            return
        if question == "/clear":
            if self.proposal:
                sublime.status_message(
                    "Apply or discard approved changes before clearing chat."
                )
                return
            self.new_chat()
            return
        editing = self.edit_mode and (not shortcut or shortcut == actions["Refactor"])
        # Only user-written instructions can expand scope or attach context.
        instructions = question.partition("\n\nApproved plan:\n")[0]
        scope = edit_scope(instructions, self.scope) if editing else "Auto"
        if (
            not editing
            and not self.planning
            and not self.agent_mode
            and not shortcut
            and edit_scope(instructions, "Auto") in ("Folder", "Repository")
            and re.search(
                r"\b(?:update|add|fix|edit|change|rewrite|refactor|convert|replace)\b",
                question,
                re.I,
            )
        ):
            if not sublime.ok_cancel_dialog(
                "Read-only mode cannot edit multiple files. Switch to Edit with approval and review the scope?",
                "Switch to edit mode",
            ):
                return
            self.mode = "Mode"
            self.scope = "Auto"
            scope = edit_scope(instructions, self.scope)
        if isinstance(self.proposal, Proposal):
            if not self.proposal.valid(self.window):
                self.dismiss(
                    "Source changed or closed. Nothing applied. Request a new proposal."
                )
                return
            # Use the original scope, including its approved changes. Never
            # expand a selection when the user moves the caret between turns.
            scope = self.scope
        elif isinstance(self.proposal, Batch):
            scope = self.proposal.scope
            if not self._refresh_source(True):
                return
        elif not self._refresh_source(scope in ("File", "Folder", "Repository")):
            return
        settings = sublime.load_settings("StudioAssistant.sublime-settings")
        root = settings.get("root")
        timeout = settings.get("request_timeout_seconds", 300)
        if not isinstance(timeout, int) or timeout < 1:
            timeout = 300
        try:
            references = referenced_text(self.window, self.repo, instructions)
        except (ValueError, OSError, subprocess.SubprocessError) as exc:
            sublime.error_message("File reference: " + str(exc))
            return
        if scope in ("Folder", "Repository"):
            self.start_batch(scope, question, shortcut, root, timeout, references)
            return
        payload, proposal = self._prepare_request(question, shortcut)
        if payload is None:
            return
        planning = self.planning and not shortcut
        if references:
            payload["references"] = references
        if planning:
            payload["plan"] = True
            self.plan = None
        if self.agent_mode:
            tools = sorted(
                set(
                    re.findall(
                        r"(?<!\w)@git:(status|diff|staged|branches|log|conflicts)\b",
                        instructions,
                    )
                )
            )
            if tools:
                if not sublime.ok_cancel_dialog(
                    "Include Git "
                    + ", ".join(tools)
                    + " from "
                    + self.repo
                    + " in the request to "
                    + payload["provider"]["name"]
                    + "?",
                    "Include Git context",
                ):
                    return
            payload["reviews"] = tools
        job = session["job"] = Job(timeout)
        session["busy"] = True
        session["messages"].append(("You", question))
        if not shortcut:
            self.set_draft("")
        trim(session)
        self.render()
        window_id = self.window.id()

        def finish(role, answer):
            """Deliver the background result to the originating session.

            Args:
                role: Transcript label indicating success or failure.
                answer: Response text returned by the selected provider.
            """
            if session.get("job") is not job:
                return
            session.pop("job")
            session["busy"] = False
            if planning and role == "Assistant":
                self.plan = (question, answer)
            if proposal and role == "Assistant":
                try:
                    if self.closed or not proposal.valid(self.window):
                        raise ValueError(
                            "Source changed. Nothing applied. Please retry."
                        )
                    waiting = len(proposal.changes)
                    answer = proposal.load(answer)
                    new_count = len(proposal.changes) - waiting
                    if new_count:
                        self.proposal = proposal
                        answer += "\n\n{} change(s) proposed.".format(new_count)
                    else:
                        answer += "\n\nNo edits proposed."
                except ValueError as exc:
                    role, answer = "Error", str(exc)
            session["messages"].append((role, answer))
            trim(session)
            pane = panes.get(window_id)
            if pane and pane.session is session:
                pane.render()

        def worker():
            """Perform the request off the UI thread and schedule delivery."""
            try:
                role, answer = "Assistant", request(root, payload, job)
            except Exception as exc:
                role, answer = "Error", str(exc)
            sublime.set_timeout(lambda: finish(role, answer), 0)

        sublime.set_timeout_async(worker, 0)

    def close(self):
        """Cancel outstanding work and restore the editor layout."""
        if self.closed:
            return
        self.closed = True
        self.proposal = self.authorized = None
        panes.pop(self.window.id(), None)
        if self.session:
            cancel(self.session)
        if self.session and self.prompt is not None and self.prompt.is_valid():
            self.session["draft"] = self.menu["draft"] if self.menu else self.draft()
        for view in self.views:
            if view.is_valid() and view.window() == self.window:
                self.window.focus_view(view)
                if self.window.active_view() == view:
                    self.window.run_command("close_file")
        if self.original is None:
            return
        restored = restored_layout(self.original, self.layout, self.window.layout())
        if restored:
            self.window.set_layout(restored)
        if (
            self.source
            and self.source.is_valid()
            and self.source.window() == self.window
        ):
            self.window.focus_view(self.source)


ReviewTarget = namedtuple(
    "ReviewTarget", "proposal source repo title context had_selection scope"
)


class DesktopChat(Chat):
    """Use the same session, request and approval logic with a private stdio UI."""

    def __init__(self, window, source):
        super().__init__(window, source)
        self.outbox = queue.Queue()
        self.process = None
        self.text = ""
        self.epoch = self.revision = 0
        self.notice = ""
        self.parked = []

    def current_target(self):
        """Keep each review bound to its own buffer and selection."""
        return ReviewTarget(
            self.proposal,
            self.source,
            self.repo,
            self.title,
            self.context,
            self.had_selection,
            self.scope,
        )

    def select_target(self, target):
        """Change the next edit target without switching conversations or drafts."""
        (
            self.proposal,
            self.source,
            self.repo,
            self.title,
            self.context,
            self.had_selection,
            self.scope,
        ) = target
        self.notice = ""
        self.render()
        self.focus_prompt()

    def can_follow_up(self):
        """Allow an attached target to receive edits while other reviews wait."""
        if not self.proposal or self.session["busy"] or not self.edit_mode:
            return False
        if isinstance(self.proposal, Batch):
            return not self.parked and super().can_follow_up()
        return bool(
            self.proposal.retargeted
            or (
                not self.proposal.pending()
                and (self.proposal.approved_count or self.parked)
            )
        )

    def attach(self, source):
        """Attach a live editor selection, retaining pending and approved work."""
        if not self.proposal:
            super().attach(source)
            return
        if (
            self.closed
            or self.session["busy"]
            or self.session.get("choosing")
            or self.menu
            or getattr(self.proposal, "applying", False)
        ):
            return
        try:
            self.attach_for_review(source)
        except ValueError as exc:
            self.notice = str(exc)
            self.render()

    def attach_for_review(self, source):
        """Use the current editor view, never a path supplied by the frontend."""
        if (
            not source
            or not source.is_valid()
            or source.window() != self.window
            or source.is_loading()
        ):
            raise ValueError("Select an editable tab in Sublime and try again.")
        proposal = Proposal(source)
        repo, title, context = source_context(self.window, source)
        selected = "\nSelection starting at line " in context
        targets = self.parked + [self.current_target()]
        keep = []
        for target in targets:
            other = target.proposal
            if isinstance(other, Batch):
                paths = other.accepted + other.changes[other.index :]
                if proposal.file and any(
                    os.path.normcase(
                        os.path.realpath(os.path.join(other.repo, item.name))
                    )
                    == os.path.normcase(os.path.realpath(proposal.file))
                    for item in paths
                ):
                    raise ValueError(
                        "This file already belongs to the folder or repository review."
                    )
            elif other.view.buffer_id() == source.buffer_id():
                if not other.valid(self.window):
                    raise ValueError(
                        "This buffer changed since review. Revisit its earlier proposal first."
                    )
                proposal.retarget(other)
                continue
            if other.approved_count or other.pending():
                keep.append(target)
        self.parked = keep
        self.select_target(
            ReviewTarget(
                proposal,
                source,
                repo,
                title,
                context,
                selected,
                "Selection" if selected else "File",
            )
        )

    def dismiss(self, message):
        """Skipping or invalidating one attachment must not drop the others."""
        if self.parked:
            self.session["messages"].append(("Status", message))
            trim(self.session)
            self.authorized = None
            self.select_target(self.parked.pop())
        else:
            super().dismiss(message)

    def decide(self, action):
        """Route decisions to the active diff and apply only fully reviewed targets."""
        if action == "Discard":
            self.parked.clear()
        if action != "Apply" or not self.parked:
            super().decide(action)
            return
        targets = self.parked + [self.current_target()]
        if not self.edit_mode or any(t.proposal.pending() for t in targets):
            return
        batch = next(
            (t.proposal for t in targets if isinstance(t.proposal, Batch)), None
        )
        if not batch:
            batch = Batch(self.repo, [])
        for target in targets:
            item = target.proposal
            if isinstance(item, Proposal) and item.approved_count and item.preview():
                batch.names.append(item.name)
                batch.changes.append(item)
                batch.index += 1
                batch.accepted.append(item)
        if batch.accepted:
            self.parked.clear()
            self.proposal = batch
            self.decide_batch(batch, "Apply")

    def open(self):
        """Launch a single companion owned by this Sublime window."""
        settings = sublime.load_settings("StudioAssistant.sublime-settings")
        root = settings.get("root")
        python = assistant_command(root)[0]
        command = [python, "-I", os.path.join(root, DESKTOP_HOST)]
        if os.name == "nt":
            command.extend(
                [
                    str(self.window.hwnd()),
                    "dock" if settings.get("dock_assistant", True) else "float",
                ]
            )
        self.process = subprocess.Popen(
            command,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            creationflags=0x08000000 if os.name == "nt" else 0,
        )
        for target in (self.write_states, self.read_actions):
            threading.Thread(target=target, daemon=True).start()
        self.attach(self.source)

    def write_states(self):
        """Keep pipe backpressure off the editor thread."""
        try:
            with self.process.stdin as pipe:
                for state in iter(self.outbox.get, None):
                    pipe.write((json.dumps(state) + "\n").encode("utf8"))
                    pipe.flush()
        except OSError:
            pass

    def read_actions(self):
        """Marshal UI actions onto Sublime's main thread."""
        try:
            with self.process.stdout as pipe:
                for line in pipe:
                    try:
                        event = json.loads(line.decode("utf8"))
                    except ValueError:
                        continue
                    if isinstance(event, dict):
                        sublime.set_timeout(lambda data=event: self.receive(data), 0)
        finally:
            exit_code = self.process.wait()
            sublime.set_timeout(lambda: self.disconnected(exit_code), 0)

    def disconnected(self, exit_code):
        """Release jobs and restore the native fallback after startup failure."""
        if self.closed:
            return
        self.close()
        if exit_code:
            sublime.error_message(
                "Text Assistant window exited ({}). Check pywebview or set desktop_ui to false "
                "in StudioAssistant.sublime-settings.".format(exit_code)
            )

    def draft(self):
        """Return the most recent desktop input."""
        return self.text

    def set_draft(self, text):
        """Invalidate any queued typing from the old composer."""
        self.text = text
        self.epoch += 1

    restore_draft = set_draft

    def focus_prompt(self):
        """Bring the companion forward when the shortcut reattaches a file."""
        self.outbox.put({"focus": True})

    def close(self):
        """Signal EOF so the companion restores the window and exits."""
        if self.closed:
            return
        if self.session:
            self.session["draft"] = self.menu["draft"] if self.menu else self.text
        self.outbox.put(None)
        super().close()

    def receive(self, event):
        """Reject stale controls, especially duplicate approvals and submissions."""
        if self.closed or event.get("epoch") != self.epoch:
            return
        action = event.get("action")
        text = event.get("text")
        if not isinstance(action, str) or not isinstance(text, str):
            return
        if action == "Draft":
            self.text = text
            return
        if event.get("revision") != self.revision:
            return
        self.text = text
        previous = self.revision
        self.notice = ""
        try:
            self.dispatch(action)
        except (ValueError, OSError, subprocess.SubprocessError) as exc:
            self.notice = str(exc)
        if self.revision == previous:
            self.render()

    def dispatch(self, action):
        """Only accept named chat operations. Never forward arbitrary editor commands."""
        if action == "Help":
            readme = "https://github.com/suekieza/sublime-mcp/blob/main/README.md"
            if not webbrowser.open_new_tab(readme):
                self.notice = "Could not open the browser. Visit " + readme
            return
        if self.menu:
            if action in (
                "Cancel",
                "Use",
                "Default",
                "Discover",
                "Effort",
                "Auth",
                "Endpoint",
            ):
                self.click(action)
            return
        if self.session["busy"] or self.session.get("choosing"):
            if action == "Stop":
                self.click(action)
            return
        if action == "Attach":
            self.attach(self.window.active_view())
            return
        if self.proposal:
            if getattr(self.proposal, "applying", False):
                return
            if action.startswith("Target") and action[6:].isdigit():
                index = int(action[6:])
                if index < len(self.parked):
                    target = self.parked.pop(index)
                    if self.proposal.pending() or self.proposal.approved_count:
                        self.parked.append(self.current_target())
                    self.select_target(target)
                return
            if action in ("Approve", "Skip", "Apply", "Discard", "Send"):
                self.click(action)
            return
        if action in PROVIDERS:
            self.click("Provider")
            self.click(action)
        elif action == "Detach":
            self.source = None
            self.context = self.title = ""
            self.had_selection = False
            self.mode, self.scope, self.plan = "Read", "Auto", None
        elif action in SCOPES and self.edit_mode:
            self.scope = action
        elif action in MODES and self.mode != action:
            self.click(action)
        elif action.startswith("Resume") and action[6:].isdigit():
            self.click(action)
        elif action in (
            "New",
            "Send",
            "Explain",
            "Review",
            "Refactor",
            "Model",
            "Manager",
            "History",
            "Chat",
            "Rewind",
            "LocalHistory",
            "Copy",
            "ModifyPlan",
            "ApprovePlan",
            "CancelPlan",
        ):
            if action == "Refactor" and not self.edit_mode:
                self.notice = "Choose Edit with approval to request a refactor."
                return
            if action in actions and not self.source:
                self.notice = "Attach a file or selection first."
                return
            self.click(action)
            if (
                action in ("Send", "Explain", "Review", "Refactor")
                and not self.session["busy"]
            ):
                self.notice = (
                    "Request not sent. Check the attachment and Sublime status bar."
                )

    def render(self):
        """Send display state only. Source text stays in Sublime until requested."""
        if self.closed:
            return
        session = self.session
        save_history(session)
        profile = session["provider"]
        self.resume_options = archived_chats(session) if self.history else []
        proposal = self.proposal
        review = None
        if proposal:
            targets = self.parked + [self.current_target()]
            diff = (
                proposal.preview()
                if proposal.pending()
                else "\n".join(
                    t.proposal.preview()
                    for t in targets
                    if not t.proposal.pending() and t.proposal.approved_count
                )
            )
            review = {
                "diff": diff,
                "summary": proposal.summary,
                "index": proposal.index,
                "total": len(proposal.changes),
                "approved": sum(t.proposal.approved_count for t in targets),
                "otherTargets": [
                    {
                        "title": (
                            t.proposal.scope
                            if isinstance(t.proposal, Batch)
                            else t.title
                        ),
                        "pending": t.proposal.pending(),
                        "approved": t.proposal.approved_count,
                    }
                    for t in self.parked
                ],
                "canFollowUp": self.can_follow_up(),
                "scope": proposal.scope if isinstance(proposal, Batch) else self.scope,
                "applying": getattr(proposal, "applying", False),
            }
        picker = None
        if self.menu:
            picker = {
                "field": self.menu["field"],
                "hint": self.menu.get("hint", ""),
                "models": self.menu.get("models", []),
                "name": self.menu["profile"]["name"],
                "auth": self.menu["profile"].get("auth", False),
                "effort": self.menu["profile"].get("effort", "default"),
            }
        self.revision += 1
        self.outbox.put(
            {
                "revision": self.revision,
                "epoch": self.epoch,
                "text": self.text,
                "provider": profile["name"],
                "model": profile.get("model") or "CLI default",
                "route": provider_route(profile),
                "providers": PROVIDERS,
                "title": self.title if self.source else "",
                "mode": self.mode,
                "scope": self.scope,
                "scopes": SCOPES,
                "plan": bool(self.plan),
                "messages": list(session["messages"]),
                "busy": session["busy"],
                "progress": session.get("progress", "Thinking…"),
                "notice": self.notice,
                "picker": picker,
                "choosing": bool(session.get("choosing")),
                "history": self.history,
                "chats": [label for label, _ in self.resume_options],
                "number": session.get("chat_number", 1),
                "local": (
                    session.get("local_history")
                    if session.get("history_file")
                    else None
                ),
                "review": review,
            }
        )


class StudioConnectBackendCommand(sublime_plugin.WindowCommand):
    """Connect a packaged frontend to an existing trusted Assistant backend."""

    def run(self):
        """Prompt for a local checkout without downloading or executing code."""
        current = sublime.load_settings("StudioAssistant.sublime-settings").get(
            "root", ""
        )
        self.window.show_input_panel(
            "Trusted Assistant backend folder", current, self.connect, None, None
        )

    def connect(self, value):
        """Validate the launcher and remember its root in user settings.

        Args:
            value: Path containing assistant.py and the virtual environment.
        """
        root = os.path.expanduser(value.strip().strip('"'))
        try:
            assistant_command(root)
        except ValueError as exc:
            sublime.error_message(str(exc))
            return
        if not sublime.ok_cancel_dialog(
            "Assistant will run Python code here. Only connect a trusted checkout.\n"
            + root,
            "Connect backend",
        ):
            return
        name = "StudioAssistant.sublime-settings"
        sublime.load_settings(name).set("root", root)
        sublime.save_settings(name)
        sublime.status_message("Assistant backend connected")
        if sublime.load_settings(name).get("package_control"):
            self.window.run_command("studio_setup")


class StudioManagerCommand(sublime_plugin.WindowCommand):
    """Launch the shared manager with or without an active assistant pane."""

    def run(self):
        """Apply destination changes to the open pane when available."""
        pane = panes.get(self.window.id())
        if pane:
            pane.click("Manager")
            return
        settings = sublime.load_settings("StudioAssistant.sublime-settings")
        root = settings.get("root")
        if not root and settings.get("package_control"):
            self.window.run_command("studio_setup")
            return
        try:
            subprocess.Popen(
                assistant_command(root) + ["--manager"],
                creationflags=0x08000000 if os.name == "nt" else 0,
            )
        except (OSError, ValueError) as exc:
            sublime.error_message(str(exc))


def desktop_available(root):
    """Check the backend venv without importing its modules into Sublime."""
    if not root or not all(
        os.path.isfile(os.path.join(root, path))
        for path in (DESKTOP_PAGE, DESKTOP_HOST)
    ):
        return False
    venv = os.path.join(root, ".venv")
    if os.name == "nt":
        sites = [os.path.join(venv, "Lib", "site-packages")]
    else:
        sites = glob.glob(
            os.path.join(glob.escape(venv), "lib", "python3.*", "site-packages")
        )
    packages = (
        ("webview", "qtpy", "PySide6") if sys.platform == "linux" else ("webview",)
    )
    return any(
        all(os.path.isdir(os.path.join(site, name)) for name in packages)
        for site in sites
    )


class StudioAssistantCommand(sublime_plugin.WindowCommand):
    """Open the assistant or update the source attached to an existing pane."""

    def run(self):
        """Toggle the panel when focused or attach the active editor."""
        source = self.window.active_view()
        pane = panes.get(self.window.id())
        if pane:
            if source in pane.views:
                pane.close()
            else:
                pane.attach(source)
            return
        settings = sublime.load_settings("StudioAssistant.sublime-settings")
        root = settings.get("root") or ""
        if not root and settings.get("package_control"):
            self.window.run_command("studio_setup")
            return
        desktop = settings.get("desktop_ui", True) and desktop_available(root)
        pane = (DesktopChat if desktop else Chat)(self.window, source)
        panes[self.window.id()] = pane
        try:
            pane.open()
        except Exception:
            pane.close()
            raise


class StudioChatSendCommand(sublime_plugin.TextCommand):
    """Send the composer contents from its scoped keyboard shortcut."""

    def run(self, _edit):
        """Schedule submission outside the current editor transaction.

        Args:
            _edit: Unused edit token supplied by Sublime.
        """
        window = self.view.window()
        if not window:
            return
        pane = panes.get(window.id())
        if pane and self.view == pane.prompt:
            sublime.set_timeout(pane.submit, 0)


class StudioChatEvents(sublime_plugin.EventListener):
    """Clean up assistant sessions when tabs or windows close."""

    def on_modified(self, view):
        """Keep the send control below the last line of the draft.

        Args:
            view: Sublime view associated with the operation.
        """
        if view.settings().get("studio_composer") and view.window():
            pane = panes.get(view.window().id())
            if pane and pane.prompt == view:
                pane.refresh_footer()

    def on_pre_close_window(self, window):
        """Cancel all requests owned by the closing window.

        Args:
            window: Sublime window that owns the assistant views.
        """
        pane = panes.pop(window.id(), None)
        if pane:
            if isinstance(pane, DesktopChat):
                pane.close()
            else:
                pane.closed = True
        for key in list(sessions):
            if key[0] == window.id():
                cancel(sessions.pop(key))

    def on_close(self, view):
        """Close all assistant groups when any assistant tab is removed.

        Args:
            view: Sublime view associated with the operation.
        """
        for pane in list(panes.values()):
            if view in pane.views:
                sublime.set_timeout(pane.close, 0)

    def on_pre_close(self, view):
        """Preserve an unsent draft while its view is still valid.

        Args:
            view: Sublime view associated with the operation.
        """
        for pane in list(panes.values()):
            if pane.session and view == pane.prompt:
                pane.session["draft"] = (
                    pane.menu["draft"] if pane.menu else composer_text(view)
                )


def plugin_unloaded():
    """Release all windows and outstanding subprocesses before plugin reload."""
    for pane in list(panes.values()):
        pane.close()
    for session in sessions.values():
        cancel(session)
    sessions.clear()
