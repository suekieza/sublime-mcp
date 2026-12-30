"""Tk components shared by the companion and review dialogs."""

import tkinter as tk

bg, surface, button = "#101319", "#191e27", "#242b37"
ink, muted, mint = "#eff3fa", "#abb8cc", "#75e1c1"
font = ("Segoe UI", 10)


def row(parent, color=bg, **options):
    """Pack a horizontal container in the given parent.

    Args:
        parent: Parent Tk widget.
        color: Color used for the widget.
        **options: Additional packing options for the frame.

    Returns:
        Frame configured with the requested layout options.
    """
    frame = tk.Frame(parent, bg=color)
    frame.pack(fill="x", **options)
    return frame


def label(parent, text, color=muted, size=10, weight="normal"):
    """Create a left-aligned label that inherits the container color.

    Args:
        parent: Parent Tk widget.
        text: Text to display.
        color: Color used for the widget.
        size: Font size for the label.
        weight: Font weight for the label.

    Returns:
        Configured Tk label.
    """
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
    """Create a button with hover feedback and optional primary styling.

    Args:
        parent: Parent Tk widget.
        text: Text to display.
        command: Callback invoked when the button is pressed.
        primary: Whether to emphasize the button as the main action.

    Returns:
        Button bound to the supplied command.
    """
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
