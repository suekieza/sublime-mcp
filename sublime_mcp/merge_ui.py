"""Sublime Merge companion window, background requests and live reports."""

import queue
import subprocess
import threading
import tkinter as tk
from contextlib import nullcontext
from tkinter import messagebox, scrolledtext
from typing import Callable, NamedTuple

from sublime_mcp import providers, server
from sublime_mcp.provider_ui import choose
from sublime_mcp.assistant import ask, branch_report, pull, trace
from sublime_mcp.merge_dialogs import ToolDialog
from sublime_mcp.merge_tools import Repo
from sublime_mcp.merge_widgets import bg, control, ink, label, mint, muted, row, surface


class LiveReport(NamedTuple):
    """A repeatable report and the last result displayed for it."""

    read: Callable
    value: str
    style: str


class Companion:
    """Coordinate a single repository window. Only the Tk thread updates widgets."""

    def __init__(self, repo):
        """Initialize the companion window and repository state.

        Args:
            repo: Working directory of the Git checkout.
        """
        self.repo = repo
        self.project = Repo(self.repo)
        self.win = tk.Tk()
        self.win.title("Assistant")
        self.win.geometry("660x720")
        self.win.configure(bg=bg)
        self.win.attributes("-topmost", True)
        self.live = None
        self.refresh_queue = queue.Queue()
        self.refreshing = False

        self.answers = queue.Queue()
        self.updates = queue.Queue()
        self.history = []
        self.busy = False
        header = row(self.win, padx=20, pady=(18, 0))
        self.provider = providers.load()
        self.picker = control(header, self.provider_label(), self.choose_provider)
        self.picker.pack(side="left")
        control(header, "Manager", self.open_manager).pack(side="left", padx=5)

        self.pin_button = control(header, "Unpin", self.pin)
        self.pin_button.pack(side="right")
        label(self.win, "Assistant", ink, 18, "bold").pack(fill="x", padx=20)
        label(self.win, self.repo, muted, 9).pack(fill="x", padx=20, pady=(0, 14))
        self.badge = label(self.win, "Checking branch...", mint, 10, "bold")
        self.badge.pack(fill="x", padx=20, pady=(0, 10))
        tools = row(self.win, padx=17)
        for column in range(5):
            tools.columnconfigure(column, weight=1, uniform="tools")

        toolbar = row(self.win, padx=20, pady=(16, 8))
        self.state = label(toolbar, "Activity", ink, 11, "bold")
        self.state.pack(side="left")
        composer = row(self.win, surface, side="bottom", padx=20, pady=(12, 18))
        self.entry = tk.Entry(
            composer,
            font=("Segoe UI", 11),
            bg=surface,
            fg=ink,
            insertbackground=mint,
            relief="flat",
            bd=0,
            width=12,
        )
        self.entry.pack(side="left", fill="x", expand=True, padx=14, pady=13)
        self.log = scrolledtext.ScrolledText(
            self.win,
            wrap="word",
            bg=surface,
            fg=ink,
            font=("Consolas", 10),
            padx=16,
            pady=14,
            spacing1=2,
            bd=0,
            relief="flat",
            selectbackground="#405574",
            width=1,
            height=1,
            state="disabled",
        )
        self.log.pack(fill="both", expand=True, padx=20)
        self.log.tag_configure(
            "heading", foreground=mint, font=("Segoe UI", 11, "bold"), spacing3=5
        )
        self.log.tag_configure("error", foreground="#ffaca6")
        self.log.tag_configure("added", foreground="#8ce3b0")
        self.log.tag_configure("removed", foreground="#ffaca6")
        self.log.tag_configure("section", foreground="#9ebfff")
        self.bind_controls(header, tools, toolbar, composer)

    def bind_controls(self, header, tools, toolbar, composer):
        """Wire the toolbar buttons and keyboard shortcuts.

        Args:
            header: Container for the window title and provider controls.
            tools: Container for repository tools.
            toolbar: Container for action buttons.
            composer: Container for the question input and send controls.
        """
        control(toolbar, "Clear output", self.clear).pack(side="right")
        actions = (
            "Branch check",
            "Branches",
            "Incoming",
            "Outgoing",
            "Fetch origin",
            "Status",
            "Diff",
            "Staged",
            "Log",
            "Conflicts",
        )
        for i, name in enumerate(actions):
            control(tools, name, lambda n=name: self.dispatch(n)).grid(
                row=i // 5, column=i % 5, sticky="ew", padx=3, pady=3
            )
        for i, name in enumerate(
            ("Checkout", "Compare", "Stashes", "Recovery", "Pre-push")
        ):
            control(tools, name, lambda n=name: self.open_tool(n)).grid(
                row=2, column=i, sticky="ew", padx=3, pady=3
            )
        control(toolbar, "Commit draft", lambda: self.open_tool("Commit draft")).pack(
            side="right", padx=6
        )
        control(header, "Safe pull", self.confirm).pack(side="right", padx=8)
        control(header, "Refresh", self.refresh).pack(side="right")
        self.include_status = tk.BooleanVar(self.win, False)
        tk.Checkbutton(
            composer,
            text="Git status",
            variable=self.include_status,
            bg=surface,
            fg=muted,
            selectcolor=bg,
            activebackground=surface,
            activeforeground=ink,
            highlightthickness=0,
        ).pack(side="left")
        control(composer, "Ask", self.send, True).pack(side="right", padx=6, pady=6)
        self.win.update_idletasks()
        self.win.minsize(tools.winfo_reqwidth() + 34, 490)
        self.entry.bind("<Return>", self.send)
        self.entry.focus_set()
        self.win.bind("<F5>", self.refresh)
        self.win.bind(
            "<FocusIn>",
            lambda event: self.refresh() if event.widget == self.win else None,
        )

    def start(self, ready, view=None, ref=None):
        """Report startup once the window has entered the Tk event loop.

        Args:
            ready: Optional path to touch when the window is ready.
        """
        self.poll()
        if view == "draft":
            self.open_tool("Commit draft")
            self.refresh()
        elif view == "inspect" and ref:
            from sublime_mcp.merge_dashboard import MergeBridge

            bridge = MergeBridge(self.repo, view, ref)

            def inspect():
                state = bridge.perform("status")
                if "error" in state:
                    return state["error"]
                sync = state["sync"]
                if "reason" in sync:
                    return sync["reason"]
                return (
                    f"{state['branch']} compared with {sync['target']}\n"
                    f"{sync['ahead']} ahead / {sync['behind']} behind"
                )

            self.run("Inspect branch", inspect, watch=True)
        else:
            self.dispatch("Branch check")
        self.win.after(2500, self.tick)

        def initialized():
            """Signal that the companion window has finished starting."""
            trace("Window state: " + self.win.state())
            if ready is not None and ready.parent.exists():
                ready.touch()

        self.win.after(200, initialized)
        self.win.mainloop()
        trace("Closed")

    def pin(self):
        """Toggle whether the companion stays above other windows."""
        pinned = not bool(self.win.attributes("-topmost"))
        self.win.attributes("-topmost", pinned)
        self.pin_button.configure(text="Unpin" if pinned else "Pin")

    def clear(self):
        """Clear the visible log and stop updating its last result."""
        self.live = None
        self.state.configure(text="Activity", fg=ink)
        self.log.configure(state="normal")
        self.log.delete("1.0", "end")
        self.log.configure(state="disabled")

    def show(self, value, style="", replace=False):
        """Append styled output or replace a live report without moving the viewport.

        Args:
            value: Text to display.
            style: Transcript tag used to format the output.
            replace: Whether to clear the transcript before displaying the text.
        """
        self.log.configure(state="normal")
        if replace:
            top = self.log.index("@0,0")
            self.log.delete("live_start", "end-1c")
        start = self.log.index("end-1c")
        for line in str(value).splitlines() or ["No changes"]:
            tag = style
            if style == "diff":
                tag = (
                    "added"
                    if line.startswith("+")
                    else (
                        "removed"
                        if line.startswith("-")
                        else "section" if line.startswith("@@") else ""
                    )
                )
            self.log.insert("end", line + "\n", tag)
        self.log.insert("end", "\n")
        self.log.configure(state="disabled")
        if replace:
            self.log.yview(top)
            return
        self.log.see("end")
        if style != "heading":
            self.log.see(start)

    def run(self, caption, work, *, chat=False, watch=False):
        """Schedule one background task and queue its result for the Tk thread.

        Args:
            caption: Label shown while the operation runs.
            work: Callable that performs the operation off the UI thread.
            chat: Whether the result belongs to the chat history.
            watch: Whether to retain the operation for automatic refresh.
        """
        if self.busy:
            return
        self.live = None
        self.busy = True
        self.state.configure(text="Working...", fg=mint)
        self.show(caption if chat else caption[0].upper() + caption[1:], "heading")

        destination = self.provider

        def worker():
            """Run the selected task and enqueue its result or error."""
            try:
                ai_request = chat or caption == "Commit draft"
                with providers.use(destination) if ai_request else nullcontext():
                    result = str(work())
                style = (
                    "diff"
                    if caption in ("diff", "staged", "Compare", "Inspect")
                    else ""
                )
            except Exception as exc:
                result, style = str(exc), "error"
            try:
                health = self.project.health(details=True)
            except (ValueError, OSError, subprocess.SubprocessError):
                health = ("amber", "Branch status unavailable")
            self.answers.put(
                (
                    result,
                    chat and style != "error",
                    style,
                    health,
                    work if watch else None,
                )
            )

        threading.Thread(target=worker, daemon=True).start()

    def set_badge(self, health):
        """Update the branch indicator with its severity and summary.

        Args:
            health: Status color and message returned by the repository check.
        """
        level, summary = health
        self.badge.configure(
            text="\u25cf  " + summary,
            fg={"red": "#ff938e", "amber": "#ffcd79", "green": mint}[level],
        )

    def refresh(self, _event=None):
        """Refresh the badge and any active read-only report in the background.

        Args:
            _event: Optional Tk event supplied by the binding.
        """
        if self.busy or self.refreshing:
            return
        self.refreshing = True
        target = self.live

        def read():
            """Refresh repository health on a background thread."""
            try:
                health = self.project.health(details=True)
                value = str(target.read()) if target else None
            except (ValueError, OSError, subprocess.SubprocessError):
                health, value = ("amber", "Refresh failed. Retrying..."), None
            self.refresh_queue.put((target, health, value))

        threading.Thread(target=read, daemon=True).start()

    def tick(self):
        """Pause periodic refresh while minimized."""
        if self.win.state() != "iconic":
            self.refresh()
        self.win.after(2500, self.tick)

    def poll(self):
        """Drain worker queues and reject results for superseded reports."""
        if not self.refresh_queue.empty():
            target, health, value = self.refresh_queue.get()
            self.refreshing = False
            if not self.busy and target is self.live:
                self.set_badge(health)
                if target and value is not None and value != target.value:
                    self.show(value, target.style, replace=True)
                    self.live = target._replace(value=value)
        while not self.updates.empty():
            self.state.configure(text=self.updates.get())
        if not self.answers.empty():
            value, chat, style, health, work = self.answers.get()
            self.set_badge(health)
            self.state.configure(
                text="Live" if work and style != "error" else "Activity", fg=ink
            )
            if work and style != "error":
                self.log.mark_set("live_start", "end-1c")
                self.log.mark_gravity("live_start", "left")
                self.live = LiveReport(work, value, style)
            self.show(value, style)
            if chat:
                self.history.append(value)
            self.busy = False
        self.win.after(120, self.poll)

    def provider_label(self):
        """Show which provider will receive the next request.

        Returns:
            Short label for the current provider and model.
        """
        return ("AI: " + self.provider["name"] + " " + self.provider.get("model", ""))[
            :32
        ]

    def open_manager(self):
        """Manage optional agents, privacy and model tests without changing Git state."""
        from sublime_mcp import manager, manager_dashboard

        if not self.busy:
            show = (
                manager_dashboard.from_merge
                if manager_dashboard.available()
                else manager.show
            )
            self.select_profile(show(self.win, self.provider))

    def choose_provider(self):
        """Never forward previous messages when switching models."""
        if self.busy:
            return
        self.select_profile(choose(self.win, self.provider))

    def select_profile(self, selected):
        """Clear prior messages when the active destination changes.

        Args:
            selected: Profile chosen by the user, or None on cancellation.
        """
        if selected and selected != self.provider:
            self.provider = selected
            self.history.clear()
            self.include_status.set(False)
            self.picker.configure(text=self.provider_label())
            self.show("New chat  /  " + self.provider_label(), "heading")

    def send(self, _event=None):
        """Send the prompt with earlier messages from this window.

        Args:
            _event: Optional Tk event supplied by the binding.
        """
        question = self.entry.get().strip()
        if question and not self.busy:
            self.entry.delete(0, "end")
            prior = "\n".join(self.history)
            self.history.append(question)
            include = self.include_status.get()

            def respond():
                """Request a reply using the captured prompt and conversation.

                Returns:
                    Assistant reply for the captured question.
                """
                context = (
                    server.git(self.repo, "status", "--short", "--branch")
                    if include
                    else ""
                )
                return ask(self.repo, question, prior, context)

            self.run(question, respond, chat=True)

    def confirm(self):
        """Confirm the current branch and remote before pulling."""
        if self.busy:
            return
        branch = server.git(self.repo, "branch", "--show-current").strip()
        if branch and messagebox.askyesno(
            "Fast-forward only",
            "Fetch and update " + branch + " from origin/" + branch + "?",
            parent=self.win,
        ):
            self.run("Pull", lambda: pull(self.repo, branch))
        elif not branch:
            self.show("Detached HEAD. Select a branch first.")

    def dispatch(self, name):
        """Map a toolbar action to a Git report and its refresh policy.

        Args:
            name: Label of the selected repository action.
        """
        if name in ("Status", "Diff", "Staged", "Log"):
            args = {
                "Status": ("status", "-sb"),
                "Log": ("log", "--oneline", "--decorate", "-40"),
                "Diff": ("diff", "--no-ext-diff"),
                "Staged": ("diff", "--cached", "--no-ext-diff"),
            }
            self.run(
                name.lower(),
                lambda: self.project.preview(
                    self.project.git("--no-optional-locks", *args[name])
                ),
                watch=True,
            )
        else:
            self.run(
                name,
                lambda: branch_report(self.repo, name),
                watch=name != "Fetch origin",
            )

    def open_tool(self, name):
        """Load the choices for a modal action before displaying the dialog.

        Args:
            name: Label of the selected repository action.
        """
        if self.busy:
            return
        if name == "Pre-push":
            self.run("Pre-push review", self.project.review)
            return
        try:
            if name in ("Checkout", "Compare"):
                values = self.project.branches()
                if name == "Checkout":
                    values = [
                        v
                        for v in values
                        if v.startswith(("refs/heads/", "refs/remotes/origin/"))
                    ]
            elif name == "Stashes":
                values = self.project.stashes()
            elif name == "Recovery":
                values = self.project.recovery()
            else:
                values = []
            staged = self.project.staged() if name == "Commit draft" else ""
        except (ValueError, OSError, subprocess.SubprocessError) as exc:
            self.show(exc, "error")
            return
        dialog = ToolDialog(self, name)
        if staged:
            dialog.draft_preview(staged)
        elif name == "Compare":
            dialog.compare_branches(values)
        else:
            dialog.choose_entry(values)
