"""Provider settings shared by the Merge window and the Text subprocess."""

import tkinter as tk
from tkinter import messagebox, ttk

import httpx

from sublime_mcp import agents, providers


class Picker:
    """Select a provider, keeping the active chat unchanged until confirmation."""

    def __init__(self, parent, current):
        """Initialize the provider picker with the current configuration.

        Args:
            parent: Parent Tk widget.
            current: Configuration to preselect when the picker opens.
        """
        self.result = None
        self.win = win = tk.Toplevel(parent)
        win.title("Assistant  /  AI provider")
        win.resizable(False, False)
        win.attributes("-topmost", True)
        panel = ttk.Frame(win, padding=20)
        panel.pack()
        self.current = current
        self.name = tk.StringVar(win, current.get("name", "Codex"))
        self.auth = tk.BooleanVar(win, current.get("auth", False))
        self.hint = tk.StringVar(win)
        self.effort = tk.StringVar(win, current.get("effort", "default"))
        ttk.Label(panel, text="AI provider", font=("TkDefaultFont", 13, "bold")).pack(
            anchor="w"
        )
        choices = ttk.Combobox(
            panel,
            textvariable=self.name,
            state="readonly",
            values=(*agents.TOOLS, *providers.DIRECT),
        )
        choices.pack(fill="x", pady=8)
        choices.bind("<<ComboboxSelected>>", self.refresh)
        self.fields = ttk.Frame(panel)
        self.fields.pack(fill="x")
        self.model = ttk.Combobox(self.fields, width=44)
        self.endpoint = ttk.Entry(self.fields)
        self.endpoint.insert(0, current.get("url", "http://127.0.0.1:1234/v1"))
        self.endpoint.bind("<KeyRelease>", lambda _: self.auth.set(False))
        ttk.Label(panel, textvariable=self.hint, wraplength=390).pack(
            anchor="w", pady=8
        )
        ttk.Label(
            panel,
            wraplength=390,
            text=(
                "Switching starts a fresh conversation. This becomes the default for new chats. "
                "Prompts, attached code and draft diffs go to the selected provider."
            ),
        ).pack(anchor="w", pady=6)
        buttons = ttk.Frame(panel)
        buttons.pack(fill="x", pady=6)
        ttk.Button(buttons, text="Use provider", command=self.apply).pack(side="right")
        ttk.Button(buttons, text="Cancel", command=win.destroy).pack(
            side="right", padx=6
        )
        win.bind("<Escape>", lambda _: win.destroy())
        self.refresh()
        win.grab_set()

    def refresh(self, _event=None):
        """Only query the local Ollama server when selected.

        Args:
            _event: Optional Tk event supplied by the binding.
        """
        name = self.name.get()
        for widget in self.fields.winfo_children():
            if widget in (self.model, self.endpoint):
                widget.pack_forget()
            else:
                widget.destroy()
        self.model.set(
            self.current.get("model", "") if name == self.current.get("name") else ""
        )
        self.model.configure(values=())
        ttk.Label(self.fields, text="Model").pack(anchor="w")
        self.model.pack(fill="x", pady=4)
        if name in agents.TOOLS:
            if name != "OpenCode":
                ttk.Label(self.fields, text="Reasoning effort").pack(anchor="w")
                ttk.Combobox(
                    self.fields,
                    textvariable=self.effort,
                    state="readonly",
                    values=("default", *agents.EFFORTS),
                ).pack(fill="x")
            self.hint.set(
                "Enter provider/model."
                if name == "OpenCode"
                else "Leave model blank to use the CLI default. Check authentication in Manager."
            )
        elif name == "Ollama":
            self.hint.set(
                "Local Ollama server on port 11434. Select an installed model."
            )
            try:
                names = providers.ollama_models()
                self.model.configure(values=names)
                if names and not self.model.get():
                    self.model.set(names[0])
                if not names:
                    self.hint.set(
                        "No models installed. Pull a model with Ollama first."
                    )
            except (httpx.HTTPError, ValueError, KeyError, TypeError):
                self.hint.set(
                    "Start Ollama and reopen the picker, or enter a model name."
                )
        elif name in providers.ENDPOINTS:
            self.hint.set(
                "Direct API · Set "
                + providers.ENDPOINTS[name][1]
                + " and restart Sublime."
            )
            ttk.Button(self.fields, text="Discover models", command=self.discover).pack(
                anchor="w"
            )
        else:
            ttk.Label(
                self.fields, text="OpenAI-compatible base URL including /v1"
            ).pack(anchor="w")
            self.endpoint.pack(fill="x", pady=4)
            ttk.Checkbutton(
                self.fields,
                text="Send SUBLIME_ASSISTANT_API_KEY to this URL",
                variable=self.auth,
            ).pack(anchor="w")
            self.hint.set(
                "Use a trusted Chat Completions server. Leave authentication off for local servers without a key."
            )

    def discover(self):
        """Query the selected provider only after an explicit catalog request."""
        from sublime_mcp.manager import catalog

        try:
            models = catalog({"name": self.name.get()})
            self.model.configure(values=models)
            self.hint.set(
                f"{len(models)} models returned. Choose a chat-capable model."
            )
        except (ValueError, httpx.HTTPError, KeyError) as exc:
            self.hint.set(str(exc)[:160])

    def apply(self):
        """Save the destination without reading or storing any API key."""
        try:
            self.result = providers.save(
                {
                    "name": self.name.get(),
                    "model": self.model.get(),
                    "url": self.endpoint.get(),
                    "auth": (
                        self.auth.get() if self.name.get() == "Compatible" else False
                    ),
                    "effort": (
                        self.effort.get()
                        if self.effort.get() != "default"
                        and self.name.get() in ("Pi", "Claude Code", "Codex")
                        else None
                    ),
                }
            )
        except (ValueError, OSError) as exc:
            messagebox.showerror("Provider settings", str(exc), parent=self.win)
            return
        self.win.destroy()


def choose(parent, profile):
    """Wait for selection using the existing Tk event loop.

    Args:
        parent: Parent Tk widget.
        profile: Provider settings, including the model and endpoint when applicable.

    Returns:
        Selected profile, or None if the user cancelled.
    """
    picker = Picker(parent, profile)
    parent.wait_window(picker.win)
    return picker.result


def standalone(profile):
    """Open settings from the Sublime Text helper or the command line.

    Args:
        profile: Provider settings, including the model and endpoint when applicable.

    Returns:
        Profile chosen in the standalone picker, or None on cancellation.
    """
    root = tk.Tk()
    root.withdraw()
    try:
        return choose(root, profile)
    finally:
        root.destroy()
