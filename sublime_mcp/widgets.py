"""Tk components shared by the companion and review dialogs."""

import tkinter as tk

bg, surface, button = "#101319", "#191e27", "#242b37"
ink, muted, mint = "#eff3fa", "#abb8cc", "#75e1c1"
font = ("Segoe UI", 10)


def row(parent, color=bg, **options):
    """Pack a horizontal container in the given parent."""
    frame = tk.Frame(parent, bg=color)
    frame.pack(fill="x", **options)
    return frame


def label(parent, text, color=muted, size=10, weight="normal"):
    """Create a left-aligned label that inherits the container color."""
    return tk.Label(
        parent,
        text=text,
        font=("Segoe UI", size, weight),
        fg=color,
        bg=parent.cget("bg"),
        anchor="w",
        bd=0,
    )


def control(parent, text, command, primary=False):
    """Create a button with hover feedback and optional primary styling."""
    base, hover = (mint, "#a1f4da") if primary else (button, "#354154")
    fg = bg if primary else ink
    widget = tk.Button(
        parent,
        text=text,
        command=command,
        fg=fg,
        bg=base,
        activebackground=hover,
        activeforeground=fg,
        relief="flat",
        bd=0,
        cursor="hand2",
        padx=9,
        pady=7,
        font=("Segoe UI", 10, "bold" if primary else "normal"),
    )
    widget.bind("<Enter>", lambda e: widget.configure(bg=hover))
    widget.bind("<Leave>", lambda e: widget.configure(bg=base))
    return widget
