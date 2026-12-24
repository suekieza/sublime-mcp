"""Native Sublime Text chat groups. The external Python process runs Codex."""
import html
import json
import os
import subprocess
import signal
import threading
import time

import sublime
import sublime_plugin


panes = {}
sessions = {}
actions = {
    "Explain": "Explain how this code works and call out any surprising behavior.",
    "Review": "Review this code for bugs and edge cases. Include line references and suggested tests.",
    "Refactor": "Propose a simpler implementation preserving behavior. Show code and explain the tradeoffs.",
}


def split_layout(layout):
    """Keep the original group indices and append two groups on the right."""
    cols = [x * 0.65 for x in layout["cols"]] + [1.0]
    old = layout["rows"]
    rows = sorted(set(old + [0.72]))
    cells = [[a, rows.index(old[b]), c, rows.index(old[d])]
             for a, b, c, d in layout["cells"]]
    left = len(cols) - 2
    mid = rows.index(0.72)
    cells.extend([[left, 0, left + 1, mid], [left, mid, left + 1, len(rows) - 1]])
    return {"cols": cols, "rows": rows, "cells": cells}


def source_context(window, source):
    path = source.file_name() if source else None
    folders = window.folders()
    directory = os.path.dirname(path) if path else (folders or [os.path.expanduser("~")])[0]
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
            context += "\nSelection starting at line {}:\n".format(source.rowcol(start)[0]+1)
            context += source.substr(sublime.Region(start, end))
            remaining -= end - start
        title += " · {} selection(s)".format(len(regions))
        if sum(r.end() - r.begin() for r in regions) > 15000:
            title += " (first 15,000 characters)"
    elif source:
        title += " · shortcuts use full buffer"
    return repo, title, context


def contents(view):
    return view.substr(sublime.Region(0, view.size()))


def replace(view, text):
    locked = view.is_read_only()
    view.set_read_only(False)
    try:
        view.run_command("studio_chat_write", {"text": text})
    finally:
        view.set_read_only(locked)


class StudioChatWriteCommand(sublime_plugin.TextCommand):
    def run(self, edit, text):
        self.view.replace(edit, sublime.Region(0, self.view.size()), text)


def history_for(messages, budget=12000):
    turns = []
    for i in range(len(messages)-1, 0, -1):
        user, reply = messages[i-1], messages[i]
        if user[0] != "You" or reply[0] != "Assistant":
            continue
        turn = "You: {}\nAssistant: {}".format(user[1], reply[1])
        if len(turn) > budget:
            break
        turns.append(turn)
        budget -= len(turn) + 1
    return "\n".join(reversed(turns))


def trim(session):
    messages = session["messages"]
    del messages[:-40]
    total = sum(len(text) for _, text in messages)
    while total > 100000 and len(messages) > 2:
        total -= len(messages.pop(0)[1])
    while messages and messages[0][0] != "You":
        messages.pop(0)


def restored_layout(original, split, current):
    if current["cells"] != split["cells"]:
        return None
    width = current["cols"][-2]
    if width <= 0:
        return None
    return {"cells": original["cells"],
            "cols": [x / width for x in current["cols"][:-1]],
            "rows": [current["rows"][split["rows"].index(y)] for y in original["rows"]]}


class Job:
    def __init__(self, timeout):
        self.timeout = timeout
        self.proc = None
        self.cancelled = threading.Event()

    def terminate(self):
        proc = self.proc
        if proc is None or proc.poll() is not None:
            return
        try:
            if os.name == "nt":
                tool = os.path.join(os.environ["SystemRoot"], "System32", "taskkill.exe")
                subprocess.call([tool, "/PID", str(proc.pid), "/T", "/F"],
                                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                creationflags=0x08000000, timeout=5)
            else:
                os.killpg(proc.pid, signal.SIGKILL)
        except (OSError, subprocess.TimeoutExpired):
            pass
        if proc.poll() is None:
            proc.kill()


def request(root, payload, job):
    if not root or not os.path.isabs(root):
        raise ValueError("Assistant installation path missing. Run the installer again.")
    interpreter = "Scripts/python.exe" if os.name == "nt" else "bin/python"
    cmd = [os.path.join(root, ".venv", interpreter), os.path.join(root, "assistant.py"), "--ask-json"]
    for path in cmd[:2]:
        if not os.path.isfile(path) or not os.access(path, os.R_OK):
            raise ValueError("Missing or unreadable {}. Run Repair in the installer.".format(path))
    if not os.access(cmd[0], os.X_OK):
        raise ValueError("Python is not executable. Check permissions or run Repair.")
    if job.cancelled.is_set():
        raise ValueError("Cancelled")
    proc = job.proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                       stderr=subprocess.PIPE, start_new_session=os.name != "nt",
                                       creationflags=0x08000000 if os.name == "nt" else 0)
    try:
        if job.cancelled.is_set():
            job.terminate()
        out, err = proc.communicate(json.dumps(payload).encode("utf-8"), timeout=job.timeout)
    except subprocess.TimeoutExpired:
        job.terminate()
        proc.communicate(timeout=5)
        raise ValueError("Request timed out after {} seconds. Retry or select a smaller section.".format(job.timeout))
    if proc.returncode:
        detail = err.decode("utf-8", "replace").strip()
        raise ValueError("Assistant exited with code {}. {}".format(proc.returncode, detail[-1000:]))
    if not out.strip():
        raise ValueError("No response from Assistant. Check the installation and Codex sign-in.")
    result = json.loads(out.decode("utf-8"))
    if result.get("ok") is not True or not result.get("text", "").strip():
        raise ValueError(result.get("text") or "Empty response from Codex.")
    return result["text"]


def cancel(session):
    job = session.pop("job", None)
    if job:
        job.cancelled.set()
        session["busy"] = False
        session["messages"].append(("Error", "Request cancelled."))
        threading.Thread(target=job.terminate, daemon=True).start()


class Chat:
    def __init__(self, window, source):
        self.window = window
        self.source = source
        self.original = window.layout()
        self.layout = split_layout(self.original)
        self.session = None
        self.views = []
        self.closed = False

    def create(self, name):
        group = len(self.original["cells"]) + len(self.views)
        self.window.focus_group(group)
        view = self.window.new_file()
        self.views.append(view)
        view.set_scratch(True)
        view.set_name(name)
        self.window.set_view_index(view, group, 0)
        for setting, value in {"studio_chat": True, "word_wrap": True, "wrap_width": 0,
                               "gutter": False, "line_numbers": False, "margin": 14,
                               "draw_indent_guides": False, "highlight_line": False,
                               "auto_complete": False, "line_padding_top": 2,
                               "line_padding_bottom": 2, "spell_check": False}.items():
            view.settings().set(setting, value)
        return view

    def open(self):
        self.window.set_layout(self.layout)
        self.log = self.create("Assistant")
        self.log.set_read_only(True)
        self.log.set_syntax_file("Packages/Markdown/Markdown.sublime-syntax")
        self.prompt = self.create("Ask Assistant")
        self.prompt.settings().set("studio_composer", True)
        self.controls = sublime.PhantomSet(self.prompt, "studio_controls")
        self.attach(self.source)

    def attach(self, source):
        self.source = source
        self.repo, self.title, self.context = source_context(self.window, source)
        self.had_selection = "\nSelection starting at line " in self.context
        key = (self.window.id(), self.repo, source.id() if source and not source.file_name() else None)
        current = sessions.setdefault(key, {"messages": [], "draft": "", "busy": False})
        current["used"] = time.monotonic()
        idle = [k for k, v in sessions.items() if k[0] == key[0] and k != key and not v["busy"]]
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
        if self.closed:
            return
        messages = self.session["messages"]
        body = "\n\n---\n\n".join("## {}\n\n{}".format(role, text) for role, text in messages)
        if not body:
            body = ("# Assistant\n\nAsk a question below or choose a shortcut.\n\n"
                    "Select code in the editor and press **Ctrl+Alt+Space** to attach it.\n\n"
                    "Enter adds a line. **Ctrl+Enter** sends your message.\n\n"
                    "Suggestions are read-only. Your files stay unchanged.")
        if self.session["busy"]:
            body += "\n\n*Thinking…*"
        replace(self.log, body + "\n")
        if messages and not self.session["busy"]:
            self.log.show(max(0, len(body) - len(messages[-1][1]) - len(messages[-1][0]) - 5))
        else:
            self.log.show(self.log.size() if messages else 0)
        links = ["Explain", "Review", "Refactor", "Copy", "New", "Close"]
        toolbar = "".join('<a href="{0}">{1}</a> '.format(name, {"Copy": "Copy reply", "New": "New chat"}.get(name, name)) for name in links)
        send = '<a href="Stop">Stop</a>' if self.session["busy"] else '<a class="send" href="Send">Send ↗</a>'
        markup = ("""<body id="studio"><style>
            #studio { padding: 0.4rem 0 0.7rem; }
            a { color: var(--bluish); text-decoration: none; padding-right: 0.55rem; }
            .send { background-color: var(--greenish); color: var(--background);
                    border-radius: 0.3rem; padding: 0.15rem 0.5rem; }
            div { padding: 0.25rem 0; }
            </style><div>""" + send + " &nbsp; " + html.escape(self.title) +
            "</div><div>" + toolbar + "</div></body>")
        self.controls.update([sublime.Phantom(sublime.Region(0), markup, sublime.LAYOUT_BLOCK, self.click)])
        self.prompt.set_status("studio_chat", "Ctrl+Enter to send   ·   Enter for a new line")

    def click(self, action):
        if action == "Stop":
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
                sublime.status_message("Wait for the current reply before starting a new chat")
                return
            self.session["messages"] = []
            self.render()
        elif action in actions:
            self.submit(actions[action])
        elif action == "Send":
            self.submit()

    def submit(self, shortcut=None):
        if self.closed:
            return
        session = self.session
        question = shortcut or contents(self.prompt).strip()
        if session["busy"] or not question:
            return
        if question == "/clear":
            replace(self.prompt, "")
            self.click("New")
            return
        if self.source:
            if not self.source.is_valid() or self.source.window() != self.window:
                sublime.status_message("Source closed. Reattach a file with Ctrl+Alt+Space.")
                return
            repo, title, context = source_context(self.window, self.source)
            selected = "\nSelection starting at line " in context
            if repo != self.repo or (self.had_selection and not selected):
                sublime.status_message("Source or selection changed. Reattach with Ctrl+Alt+Space.")
                return
            self.title, self.context, self.had_selection = title, context, selected
        payload = dict(question=question, repo=self.repo, context=self.context,
                       history=history_for(session["messages"]))
        if shortcut and self.source and not self.had_selection:
            payload["buffer_text"] = contents(self.source)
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
        if self.closed:
            return
        self.closed = True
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
        if self.source and self.source.is_valid() and self.source.window() == self.window:
            self.window.focus_view(self.source)


class StudioAssistantCommand(sublime_plugin.WindowCommand):
    def run(self):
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
    def run(self, edit):
        window = self.view.window()
        if not window:
            return
        pane = panes.get(window.id())
        if pane and self.view == pane.prompt:
            sublime.set_timeout(pane.submit, 0)


class StudioChatEvents(sublime_plugin.EventListener):
    def on_pre_close_window(self, window):
        pane = panes.pop(window.id(), None)
        if pane:
            pane.closed = True
        for key in list(sessions):
            if key[0] == window.id():
                cancel(sessions.pop(key))

    def on_close(self, view):
        for pane in list(panes.values()):
            if view in pane.views:
                sublime.set_timeout(pane.close, 0)

    def on_pre_close(self, view):
        for pane in list(panes.values()):
            if pane.session and view == pane.prompt:
                pane.session["draft"] = contents(view)


def plugin_unloaded():
    for pane in list(panes.values()):
        pane.close()
    for session in sessions.values():
        cancel(session)
    sessions.clear()
