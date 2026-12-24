"""Native Sublime Text chat groups. AI calls run in a separate process."""

import difflib
import html
import json
import os
import signal
import subprocess
import threading
import time

import sublime  # pylint: disable=import-error  # supplied by Sublime Text
import sublime_plugin  # pylint: disable=import-error  # supplied by Sublime Text

panes = {}
sessions = {}
actions = {
    "Explain": "Explain how this code works and call out any surprising behavior.",
    "Review": "Review this code for bugs and edge cases. "
    "Include line references and suggested tests.",
    "Refactor": "Propose a simpler implementation preserving behavior. "
    "Show code and explain the tradeoffs.",
}


def split_layout(layout):
    """Keep the original group indices and append two groups on the right."""
    cols = [x * 0.65 for x in layout["cols"]] + [1.0]
    old = layout["rows"]
    rows = sorted(set(old + [0.72]))
    cells = [
        [a, rows.index(old[b]), c, rows.index(old[d])] for a, b, c, d in layout["cells"]
    ]
    left = len(cols) - 2
    mid = rows.index(0.72)
    cells.extend([[left, 0, left + 1, mid], [left, mid, left + 1, len(rows) - 1]])
    return {"cols": cols, "rows": rows, "cells": cells}


def source_context(window, source):
    """Collect the repository, display title and current nonempty selections."""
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
        title += " · {} selection(s)".format(len(regions))
        if sum(r.end() - r.begin() for r in regions) > 15000:
            title += " (first 15,000 characters)"
    elif source:
        title += " · shortcuts use full buffer"
    return repo, title, context


def contents(view):
    """Read the entire in-memory buffer including unsaved changes."""
    return view.substr(sublime.Region(0, view.size()))


def replace(view, text):
    """Update a chat view while preserving its read-only state."""
    locked = view.is_read_only()
    view.set_read_only(False)
    try:
        view.run_command("studio_chat_write", {"text": text})
    finally:
        view.set_read_only(locked)


class StudioChatWriteCommand(sublime_plugin.TextCommand):
    """Restrict renderer writes to assistant-owned scratch views."""

    def run(self, edit, text):
        """Replace the transcript or prompt inside a Sublime edit transaction."""
        if self.view.settings().get("studio_chat"):
            self.view.replace(edit, sublime.Region(0, self.view.size()), text)


def history_for(messages, budget=12000):
    """Select recent complete successful turns within the context budget."""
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
    """Bound retained messages without leaving an orphan response."""
    messages = session["messages"]
    del messages[:-40]
    total = sum(len(text) for _, text in messages)
    while total > 100000 and len(messages) > 2:
        total -= len(messages.pop(0)[1])
    while messages and messages[0][0] != "You":
        messages.pop(0)


def restored_layout(original, split, current):
    """Remove assistant groups while preserving the user's resized editor columns."""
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


class Job:
    """Manage the lifetime of one cancellable assistant subprocess."""

    def __init__(self, timeout):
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
    """Locate the private Python environment and launcher."""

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
    """Read the last explicit selection. Never silently change a broken profile."""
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
    """Validate the installation and decode a bounded-time JSON request."""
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
    """Invalidate pending callbacks before stopping a live request."""
    job = session.pop("job", None)
    if job:
        job.cancelled.set()
        session["busy"] = False
        session["messages"].append(("Error", "Request cancelled."))
        threading.Thread(target=job.terminate, daemon=True).start()


def parse_edits(original, answer):
    """Resolve unique, literal matches against the original scope, never a guessed location."""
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
    """Apply non-overlapping replacements from the end of the string."""
    for start, end, new in reversed(changes):
        text = text[:start] + new + text[end:]
    return text


def preview_diff(before, after, name):
    """Render the proposed changes with explicit final newline markers."""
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


class Proposal:
    """Track the source revision, editable region and individual approval decisions."""

    def __init__(self, view):
        if (
            not view
            or view.is_read_only()
            or view.settings().get("studio_chat") is True
        ):
            raise ValueError("Attach an editable source file first.")
        selections = [r for r in view.sel() if not r.empty()]
        if len(selections) > 1:
            raise ValueError(
                "For edits, select one region or clear all selections to use the whole file."
            )
        self.view = view
        self.file = view.file_name()
        self.revision = view.change_count()
        self.before = contents(view)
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

    def valid(self, window):
        """Verify that the reviewed source still matches the live editor buffer."""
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
        """Resolve replacement offsets relative to the attached region."""
        summary, matches = parse_edits(self.scope, answer)
        self.changes = [
            (a + self.offset, b + self.offset, text) for a, b, text in matches
        ]
        return summary

    def pending(self):
        """Return whether another decision is needed before the final preview."""
        return self.index < len(self.changes)

    def preview(self):
        """Show one pending change or the combined approved changes."""
        shown = [self.changes[self.index]] if self.pending() else self.accepted
        return preview_diff(self.before, edited(self.before, shown), self.name)

    def choose(self, approve):
        """Record the current decision and advance to the next change."""
        if approve:
            self.accepted.append(self.changes[self.index])
        self.index += 1


class StudioApplyApprovedCommand(sublime_plugin.TextCommand):
    """The request cannot supply a path, range or replacement to this command."""

    def run(self, edit):
        """Consume one authorization and apply only the reviewed edits."""
        window = self.view.window()
        pane = panes.get(window.id()) if window else None
        proposal = pane.authorized if pane else None
        if not proposal:
            return
        pane.authorized = None
        if (
            proposal is not pane.proposal
            or proposal.view != self.view
            or not pane.edit_mode
            or proposal.pending()
            or not proposal.accepted
            or not proposal.valid(window)
        ):
            return
        for start, end, text in reversed(proposal.accepted):
            self.view.replace(edit, sublime.Region(start, end), text)
        proposal.applied = True


class Chat:
    """Manage the chat and composer groups for one Sublime window."""

    def __init__(self, window, source):
        self.window = window
        self.source = source
        self.original = window.layout()
        self.layout = split_layout(self.original)
        self.session = None
        self.views = []
        self.log = self.prompt = self.controls = None
        self.repo = self.title = self.context = None
        self.had_selection = False
        self.closed = False
        self.edit_mode = False
        self.proposal = None
        self.authorized = None

    def create(self, name):
        """Allocate a scratch buffer in the next assistant group."""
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
        """Create the conversation and composer beside the existing layout."""
        self.window.set_layout(self.layout)
        self.log = self.create("Assistant")
        self.log.set_read_only(True)
        self.log.set_syntax_file("Packages/Markdown/Markdown.sublime-syntax")
        self.prompt = self.create("Ask Assistant")
        self.prompt.settings().set("studio_composer", True)
        self.controls = sublime.PhantomSet(self.prompt, "studio_controls")
        self.attach(self.source)

    def attach(self, source):
        """Select the session for the source and restore its unsent draft."""
        if self.proposal or (self.session and self.session["busy"]):
            sublime.status_message(
                "Finish or discard the current request before changing the attachment."
            )
            return
        self.edit_mode = False
        self.source = source
        self.repo, self.title, self.context = source_context(self.window, source)
        self.had_selection = "\nSelection starting at line " in self.context
        key = (
            self.window.id(),
            self.repo,
            source.id() if source and not source.file_name() else None,
        )
        current = sessions.setdefault(key, {"messages": [], "draft": "", "busy": False})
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
                self.session["draft"] = contents(self.prompt)
            self.session = current
            replace(self.prompt, current["draft"])
            self.prompt.sel().clear()
            self.prompt.sel().add(sublime.Region(self.prompt.size()))
        self.render()
        self.window.focus_view(self.prompt)

    def render(self):
        """Display the current transcript or diff with context-sensitive controls."""
        if self.closed:
            return
        messages = self.session["messages"]
        body = "\n\n---\n\n".join(
            "## {}\n\n{}".format(role, text) for role, text in messages
        )
        if not body:
            body = (
                "# Assistant\n\nAsk a question below or choose a shortcut.\n\n"
                "Select code in the editor and press **Ctrl+Alt+Space** to attach it.\n\n"
                "Enter adds a line. **Ctrl+Enter** sends your message.\n\n"
                "Choose Edit with approval to review proposed changes before applying them."
            )
        if self.session["busy"]:
            body += "\n\n*Thinking…*"
        if self.proposal:
            body = self.proposal.preview()
        syntax = (
            "Packages/Diff/Diff.sublime-syntax"
            if self.proposal
            else "Packages/Markdown/Markdown.sublime-syntax"
        )
        if self.log.settings().get("syntax") != syntax:
            self.log.set_syntax_file(syntax)
        replace(self.log, body + "\n")
        if self.proposal:
            self.log.show(0)
        elif messages and not self.session["busy"]:
            self.log.show(
                max(0, len(body) - len(messages[-1][1]) - len(messages[-1][0]) - 5)
            )
        else:
            self.log.show(self.log.size() if messages else 0)
        profile = self.session.get("provider", {"name": "Codex"})
        provider_label = "{} {}".format(
            profile["name"], profile.get("model", "")
        ).strip()
        links = ["Provider", "Explain", "Review", "Refactor", "Copy", "New", "Close"]
        toolbar = "".join(
            '<a href="{0}">{1}</a> '.format(
                name,
                {
                    "Provider": html.escape(provider_label),
                    "Copy": "Copy reply",
                    "New": "New chat",
                }.get(name, name),
            )
            for name in links
        )
        send = (
            '<a href="Stop">Stop</a>'
            if self.session["busy"]
            else '<a class="send" href="Send">Send ↗</a>'
        )
        mode = (
            "<b>Edit with approval</b> &nbsp; <a href='Mode'>Read-only</a>"
            if self.edit_mode
            else "<b>Read-only</b> &nbsp; <a href='Mode'>Edit with approval</a>"
        )
        if self.proposal:
            item = self.proposal
            if item.pending():
                mode = "Change {} of {} | {} approved".format(
                    item.index + 1, len(item.changes), len(item.accepted)
                )
                send = (
                    '<a class="send" href="Approve">Approve</a> <a href="Skip">Skip</a>'
                )
            else:
                mode = "Final diff | {} approved".format(len(item.accepted))
                send = '<a class="send" href="Apply">Apply approved</a>'
            toolbar = '<a href="Discard">Discard all</a>'
        elif self.edit_mode and not self.session["busy"]:
            send = '<a class="send" href="Send">Propose edits</a>'
        markup = (
            """<body id="studio"><style>
            #studio { padding: 0.4rem 0 0.7rem; }
            a { color: var(--bluish); text-decoration: none; padding-right: 0.55rem; }
            .send { background-color: var(--greenish); color: var(--background);
                    border-radius: 0.3rem; padding: 0.15rem 0.5rem; }
            div { padding: 0.25rem 0; }
            </style><div>"""
            + mode
            + "</div><div>"
            + send
            + " &nbsp; "
            + html.escape(self.title)
            + "</div><div>"
            + toolbar
            + "</div></body>"
        )
        self.controls.update(
            [
                sublime.Phantom(
                    sublime.Region(0), markup, sublime.LAYOUT_BLOCK, self.click
                )
            ]
        )
        self.prompt.set_status(
            "studio_chat", "Ctrl+Enter to send   ·   Enter for a new line"
        )

    def dismiss(self, message):
        """Clear pending edits and record the outcome in the transcript."""
        self.proposal = None
        self.authorized = None
        self.session["messages"].append(("Status", message))
        trim(self.session)
        self.render()

    def decide(self, action):
        """Process review choices and confirm the final approved batch."""
        proposal = self.proposal
        if not proposal:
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
            if not proposal.pending() and not proposal.accepted:
                self.dismiss("All changes skipped.")
            else:
                self.render()
            return
        if action != "Apply" or proposal.pending() or not proposal.accepted:
            return
        if not sublime.ok_cancel_dialog(
            "Apply {} approved change(s) to {}?\nAssistant will not run Save.".format(
                len(proposal.accepted), proposal.target
            ),
            "Apply approved",
        ):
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
                    len(proposal.accepted), proposal.name
                )
            )
            self.window.focus_view(proposal.view)
        else:
            self.dismiss(
                "The source changed. Nothing applied. Request a fresh proposal."
            )

    def choose_provider(self):
        """Run the shared settings dialog away from the editor UI thread."""
        session = self.session
        if session["busy"] or session.get("choosing"):
            return
        session["choosing"] = True
        root = sublime.load_settings("StudioAssistant.sublime-settings").get("root")
        current = session.get("provider", {"name": "Codex"})

        def finish(selected, error):
            session["choosing"] = False
            if error:
                sublime.error_message(error)
            elif selected and selected != current:
                session["provider"] = selected
                session["messages"] = []
                if not self.closed and self.session is session:
                    self.render()

        def worker():
            try:
                proc = subprocess.Popen(
                    assistant_command(root) + ["--provider", "--json"],
                    stdin=subprocess.PIPE,
                    stdout=subprocess.PIPE,
                    creationflags=0x08000000 if os.name == "nt" else 0,
                )
                out, _ = proc.communicate(json.dumps(current).encode("utf8"))
                selected = json.loads(out.decode("utf8"))
                error = None
            except (OSError, ValueError, subprocess.SubprocessError):
                selected = None
                error = "Unable to open AI settings. Check the Assistant installation."
            sublime.set_timeout(lambda: finish(selected, error), 0)

        sublime.set_timeout_async(worker, 0)

    def click(self, action):
        """Dispatch an action from the composer toolbar."""
        if self.closed:
            return
        if self.proposal and action != "Close":
            self.decide(action)
            return
        if action == "Provider":
            self.choose_provider()
        elif action == "Mode":
            if not self.session["busy"]:
                self.edit_mode = not self.edit_mode
                self.render()
        elif action == "Stop":
            cancel(self.session)
            self.render()
        elif action == "Close":
            self.close()
        elif action == "Copy":
            for role, text in reversed(self.session["messages"]):
                if role == "Assistant":
                    sublime.set_clipboard(text)
                    sublime.status_message("Assistant reply copied")
                    return
            sublime.status_message("No reply to copy yet")
        elif action == "New":
            if self.session["busy"]:
                sublime.status_message(
                    "Wait for the current reply before starting a new chat"
                )
                return
            self.session["messages"] = []
            self.render()
        elif action in actions:
            self.submit(actions[action])
        elif action == "Send":
            self.submit()

    def _refresh_source(self):
        """Reject a closed source or a selection that has unexpectedly vanished."""
        if self.source:
            if not self.source.is_valid() or self.source.window() != self.window:
                sublime.status_message(
                    "Source closed. Reattach a file with Ctrl+Alt+Space."
                )
                return False
            repo, title, context = source_context(self.window, self.source)
            selected = "\nSelection starting at line " in context
            if repo != self.repo or (self.had_selection and not selected):
                sublime.status_message(
                    "Source or selection changed. Reattach with Ctrl+Alt+Space."
                )
                return False
            self.title, self.context, self.had_selection = title, context, selected
        return True

    def _prepare_request(self, question, shortcut):
        """Bind a proposal to a snapshot before starting background work."""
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
                proposal = Proposal(self.source)
            except ValueError as exc:
                sublime.status_message(str(exc))
                return None, None
            payload.update(
                propose=True, context=proposal.target, buffer_text=proposal.scope
            )
        elif shortcut and self.source and not self.had_selection:
            payload["buffer_text"] = contents(self.source)
        return payload, proposal

    def submit(self, shortcut=None):
        """Refresh the source context and submit one asynchronous request."""
        if self.closed or self.proposal:
            return
        session = self.session
        question = shortcut or contents(self.prompt).strip()
        if session["busy"] or session.get("choosing") or not question:
            return
        if question == "/clear":
            replace(self.prompt, "")
            self.click("New")
            return
        if not self._refresh_source():
            return
        payload, proposal = self._prepare_request(question, shortcut)
        if payload is None:
            return
        settings = sublime.load_settings("StudioAssistant.sublime-settings")
        root = settings.get("root")
        timeout = settings.get("request_timeout_seconds", 300)
        if not isinstance(timeout, int) or timeout < 1:
            timeout = 300
        job = session["job"] = Job(timeout)
        session["busy"] = True
        session["messages"].append(("You", question))
        if not shortcut:
            replace(self.prompt, "")
        trim(session)
        self.render()
        window_id = self.window.id()

        def finish(role, answer):
            if session.get("job") is not job:
                return
            session.pop("job")
            session["busy"] = False
            if proposal and role == "Assistant":
                try:
                    if self.closed or not proposal.valid(self.window):
                        raise ValueError(
                            "Source changed. Nothing applied. Please retry."
                        )
                    answer = proposal.load(answer)
                    if proposal.changes:
                        self.proposal = proposal
                        answer += "\n\n{} change(s) proposed.".format(
                            len(proposal.changes)
                        )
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
        if self.session and self.prompt.is_valid():
            self.session["draft"] = contents(self.prompt)
        for view in self.views:
            if view.is_valid() and view.window() == self.window:
                self.window.focus_view(view)
                if self.window.active_view() == view:
                    self.window.run_command("close_file")
        restored = restored_layout(self.original, self.layout, self.window.layout())
        if restored:
            self.window.set_layout(restored)
        if (
            self.source
            and self.source.is_valid()
            and self.source.window() == self.window
        ):
            self.window.focus_view(self.source)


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
        pane = Chat(self.window, source)
        panes[self.window.id()] = pane
        try:
            pane.open()
        except Exception:
            pane.close()
            raise


class StudioChatSendCommand(sublime_plugin.TextCommand):
    """Send the composer contents from its scoped keyboard shortcut."""

    def run(self, _edit):
        """Schedule submission outside the current editor transaction."""
        window = self.view.window()
        if not window:
            return
        pane = panes.get(window.id())
        if pane and self.view == pane.prompt:
            sublime.set_timeout(pane.submit, 0)


class StudioChatEvents(sublime_plugin.EventListener):
    """Clean up assistant sessions when tabs or windows close."""

    def on_pre_close_window(self, window):
        """Cancel all requests owned by the closing window."""
        pane = panes.pop(window.id(), None)
        if pane:
            pane.closed = True
        for key in list(sessions):
            if key[0] == window.id():
                cancel(sessions.pop(key))

    def on_close(self, view):
        """Close both assistant groups when either tab is removed."""
        for pane in list(panes.values()):
            if view in pane.views:
                sublime.set_timeout(pane.close, 0)

    def on_pre_close(self, view):
        """Preserve an unsent draft while its view is still valid."""
        for pane in list(panes.values()):
            if pane.session and view == pane.prompt:
                pane.session["draft"] = contents(view)


def plugin_unloaded():
    """Release all windows and outstanding subprocesses before plugin reload."""
    for pane in list(panes.values()):
        pane.close()
    for session in sessions.values():
        cancel(session)
    sessions.clear()
