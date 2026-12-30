"""Preview changes and collect a user's choice before running a Git operation."""

import tkinter as tk
from tkinter import messagebox, scrolledtext, simpledialog

from sublime_mcp.assistant import commit_draft, diff_pages
from sublime_mcp.merge_widgets import bg, control, font, ink, label, row, surface


class ToolDialog:
    """Modal controls bound to the repository and worker of a single window."""

    def __init__(self, app, name):
        """Build a companion dialog for the selected repository tool.

        Args:
            app: Companion window that owns the dialog.
            name: Display name.
        """
        self.app = app
        self.project = app.project
        self.name = name
        win = app.win
        self.dialog = tk.Toplevel(win, bg=bg)
        self.dialog.title("Assistant  /  " + self.name)
        self.dialog.transient(win)
        self.dialog.geometry("600x420")
        self.dialog.minsize(460, 330)
        self.dialog.grab_set()
        title = row(self.dialog, padx=16, pady=12)
        label(title, self.name, ink, 14, "bold").pack(side="left")
        control(title, "Cancel", self.dialog.destroy).pack(side="right")
        self.dialog.bind("<Escape>", lambda event: self.dialog.destroy())
        self.footer = row(self.dialog, side="bottom", padx=14, pady=14)

    def execute(self, task, work):
        """Close the dialog before handing the task to the background worker.

        Args:
            task: Label for the background operation.
            work: Callable that performs the operation off the UI thread.
        """
        self.dialog.destroy()
        self.app.run(task, work)

    def add(self, text, callback):
        """Place an action button in the shared footer.

        Args:
            text: Text to display.
            callback: Function invoked when the button is pressed.
        """
        control(self.footer, text, callback, True).pack(side="left", padx=4)

    def description(self, text):
        """Add explanatory text above the next input.

        Args:
            text: Text to display.
        """
        label(self.dialog, text).pack(fill="x", padx=16, pady=5)

    def draft_preview(self, staged):
        """Require the staged snapshot to match the preview before sending it.

        Args:
            staged: Staged diff captured before generation.
        """
        pages = list(diff_pages(staged))
        self.description(
            f"Generate sends all pages to {self.app.provider_label()}. Check for sensitive data first."
        )
        if len(pages) > 1:
            self.description(
                f"{len(pages)} parts will be summarized separately, then combined."
            )
        preview = scrolledtext.ScrolledText(
            self.dialog,
            bg=surface,
            fg=ink,
            wrap="word",
            font=("Consolas", 10),
            relief="flat",
        )
        preview.pack(fill="both", expand=True, padx=16)

        def generate():
            """Start drafting a commit message from the reviewed staging area."""

            def draft():
                """Verify that the staged diff is unchanged before generating a draft.

                Returns:
                    Proposed commit message for the verified staged changes.

                Raises:
                    ValueError: The staging area changed after the preview was created.
                """
                if self.project.staged() != staged:
                    raise ValueError(
                        "The staging area changed. Reopen Commit draft to preview them."
                    )
                return commit_draft(self.app.repo, staged, pages, self.app.updates.put)

            self.execute("Commit draft", draft)

        self.add("Generate draft", generate)
        page = 0

        def display(index):
            """Show the selected page of the staged diff.

            Args:
                index: Zero-based page number.
            """
            nonlocal page
            page = index
            start, end = pages[page]
            preview.configure(state="normal")
            preview.delete("1.0", "end")
            preview.insert("end", staged[start:end])
            preview.yview_moveto(0)
            preview.configure(state="disabled")
            if len(pages) > 1:
                position.configure(text=f"{page+1}/{len(pages)}")
                previous.configure(state="normal" if page else "disabled")
                following.configure(
                    state="normal" if page + 1 < len(pages) else "disabled"
                )

        if len(pages) > 1:
            previous = control(self.footer, "Previous", lambda: display(page - 1))
            previous.pack(side="left")
            position = label(self.footer, "")
            position.pack(side="left", padx=6)
            following = control(self.footer, "Next", lambda: display(page + 1))
            following.pack(side="left")
        display(0)

    def picker(self, items):
        """Build a list and return a reader for the current selection.

        Args:
            items: Entries to show in the list.

        Returns:
            Callable returning the selected entry or None when nothing is selected.
        """
        box = tk.Listbox(
            self.dialog,
            bg=surface,
            fg=ink,
            selectbackground="#37566b",
            selectforeground="white",
            font=font,
            exportselection=False,
            activestyle="none",
            relief="flat",
            height=4,
        )
        scroll = tk.Scrollbar(self.dialog, orient="horizontal", command=box.xview)
        box.configure(xscrollcommand=scroll.set)
        box.pack(fill="both", expand=True, padx=16)
        scroll.pack(fill="x", padx=16)
        for item in items:
            box.insert("end", item)
        if items:
            box.selection_set(0)
        else:
            box.insert("end", "No entries available")
            box.configure(state="disabled")
        return lambda: items[box.curselection()[0]] if box.curselection() else None

    def compare_branches(self, values):
        """Select two distinct refs for a read-only diff.

        Args:
            values: Available branch references for both selectors.
        """
        self.description("From")
        first = self.picker(values)
        self.description("To")
        second = self.picker(values)

        def compare():
            """Compare the two selected branch references."""
            a, b = first(), second()
            if a and b and a != b:
                self.execute("Compare", lambda: self.project.compare(a, b))
            else:
                messagebox.showinfo(
                    self.name, "Select two different branches.", parent=self.dialog
                )

        self.add("Show diff", compare)

    def choose_entry(self, values):
        """Show commands applicable to the selected branch, stash or recovery point.

        Args:
            values: Branches, stashes or recovery entries for the current operation.
        """
        if self.name == "Checkout":
            self.description(
                "Local branches switch directly. Origin branches fetch and fast-forward."
            )
        elif self.name == "Stashes":
            self.description("Save includes untracked files. Restore keeps the stash.")
        else:
            self.description(
                "Create a rescue branch without changing your working tree."
            )
        selected = self.picker(values)

        def approved(text):
            """Ask the user to confirm the selected repository operation.

            Args:
                text: Text to display.

            Returns:
                Whether the user confirmed the operation.
            """
            return messagebox.askyesno(self.name, text, parent=self.dialog)

        def inspect():
            """Preview the selected stash or recovery entry."""
            if not selected():
                return
            oid = selected().split()[0]
            self.execute(
                "Inspect", lambda: self.project.inspect(oid, self.name == "Stashes")
            )

        if self.name == "Checkout":

            def switch():
                """Confirm and check out the selected branch."""
                ref = selected()
                if ref and approved("Switch to " + ref + "?"):
                    self.execute(self.name, lambda: self.project.checkout(ref))

            self.add("Switch branch", switch)
            return
        if values:
            self.add("Inspect", inspect)
        if self.name == "Stashes":

            def save():
                """Confirm and save the current working changes in a stash."""
                msg = simpledialog.askstring(
                    self.name,
                    "Name this stash (tracked and untracked files):",
                    parent=self.dialog,
                )
                if msg is not None and approved(
                    "Save and remove these changes from the working tree?"
                ):
                    self.execute("Save stash", lambda: self.project.save(msg))

            def restore():
                """Confirm and apply the selected stash."""
                item = selected()
                if item and approved(
                    "Apply this stash? Conflicts are possible.\n" + item
                ):
                    self.execute(
                        "Restore stash", lambda: self.project.apply(item.split()[0])
                    )

            self.add("Save changes", save)
            if values:
                self.add("Restore", restore)
        elif values:

            def recover():
                """Create a branch from the selected recovery entry after confirmation."""
                if not selected():
                    return
                oid = selected().split()[0]
                branch = simpledialog.askstring(
                    self.name,
                    "New branch at " + oid[:10],
                    initialvalue="rescue/" + oid[:10],
                    parent=self.dialog,
                )
                if branch:
                    self.execute("Recovery", lambda: self.project.recover(oid, branch))

            self.add("Create rescue branch", recover)
