"""Shared Assistant Manager for Sublime Text and Merge."""

import json
import os
import queue
import re
import shutil
import subprocess
import tempfile
import threading

import httpx

from sublime_mcp import agents, credentials, privacy, providers


def catalog(profile):
    """List model identifiers for the explicitly selected direct service.

    Args:
        profile: Validated agent or direct provider configuration.

    Returns:
        Available model identifiers in display order.
    """
    name = profile["name"]
    if name == "Ollama":
        return providers.ollama_models()
    if name in agents.TOOLS:
        raise ValueError("Use a CLI model ID or the configured CLI default.")
    if privacy.mode() == "Local only":
        raise ValueError("Cloud catalogs are disabled in Local only mode.")
    if name == "Compatible":
        profile = providers.validate(dict(profile, model="discovery"))
        base = profile["url"]
    else:
        base = providers.ENDPOINTS[name][0]
    result = httpx.get(
        base + "/models",
        headers=providers.headers(profile),
        timeout=10,
        trust_env=False,
        follow_redirects=False,
    )
    result.raise_for_status()
    return sorted(
        row["id"] for row in result.json()["data"] if isinstance(row["id"], str)
    )


def credential_status():
    """Report key sources without sending key material to the dashboard."""
    result = {}
    for name, (_, env) in providers.ENDPOINTS.items():
        try:
            if os.environ.get(env, "").strip():
                source = "Environment"
            elif credentials.read(name):
                source = "Windows"
            else:
                source = "Missing"
        except (RuntimeError, UnicodeError):
            source = "Unavailable"
        result[name] = {"variable": env, "source": source}
    return result


def inspect_system(updates=False):
    """Collect local diagnostics and optional, explicitly requested npm checks."""
    if updates and privacy.mode() == "Local only":
        raise ValueError("Update checks are disabled in Local only mode.")
    versions = {"Assistant Direct": "Built in"}
    checks = []
    for name, (_, package) in agents.TOOLS.items():
        try:
            installed = agents.version(name)
            versions[name] = installed
            path = agents.executable(name)
            if name == "Codex" and path:
                login = subprocess.run(
                    [path, "login", "status"],
                    capture_output=True,
                    timeout=8,
                    creationflags=agents.HIDDEN,
                )
                versions["  CLI login"] = (
                    "Active" if login.returncode == 0 else "Unverified"
                )
        except (OSError, ValueError, RuntimeError, subprocess.SubprocessError):
            versions.setdefault(name, "Version check unavailable")
            continue
        if updates and path:
            try:
                response = httpx.get(
                    f"https://registry.npmjs.org/{package}/latest",
                    timeout=6,
                    trust_env=False,
                )
                response.raise_for_status()
                latest = response.json()["version"]
                checks.append(f"{name}    {installed}    npm latest {latest}")
            except (httpx.HTTPError, KeyError, ValueError, TypeError):
                checks.append(f"{name}    Update check unavailable")
    if updates and not checks:
        checks.append("No installed agents to check.")
    dependencies = {
        name: shutil.which(name.lower()) or "Not found" for name in ("npm", "Git")
    }
    keys = credential_status()
    models = {}
    try:
        result = httpx.get(providers.OLLAMA + "/api/tags", trust_env=False, timeout=3)
        result.raise_for_status()
        models = {
            row["name"]: f"{row.get('size', 0)/1e9:.2f} GB"
            for row in result.json()["models"]
        }
        model_status = "Ollama connected · No models installed"
    except (httpx.HTTPError, KeyError, ValueError, TypeError):
        model_status = "Ollama unavailable on port 11434"

    def section(title, rows):
        width = max(map(len, rows)) + 4
        return "\n".join(
            [title] + [f"{key:<{width}}{value}" for key, value in rows.items()]
        )

    text = "\n\n".join(
        [
            section("AGENTS", versions),
            section("DEPENDENCIES", dependencies),
            section(
                "API CREDENTIALS",
                {
                    name: item["variable"] + " " + item["source"].lower()
                    for name, item in keys.items()
                },
            ),
            (
                section("LOCAL MODELS", models)
                if models
                else "LOCAL MODELS\n" + model_status
            ),
        ]
    )
    return {
        "text": text,
        "models": models,
        "credentials": keys,
        "versions": versions,
        "updates": "\n".join(checks),
    }


def diagnostics(updates=False, models=None):
    """Format the same report for the native Tk manager."""
    report = inspect_system(updates)
    if models is not None:
        models.extend(report["models"])
    return report["text"] + ("\n\nUPDATES\n" + report["updates"] if updates else "")


def pull(model, report):
    """Download the chosen Ollama model and publish streaming progress.

    Args:
        model: Exact model name and optional tag to download.
        report: Callback for progress updates on the manager window.

    Returns:
        Completion message returned after Ollama reports success.
    """
    if not re.fullmatch(r"[\w][\w.:/-]{0,180}", model):
        raise ValueError("Enter an Ollama model name.")
    if privacy.mode() == "Local only":
        raise ValueError("Model downloads are disabled in Local only mode.")
    with httpx.stream(
        "POST",
        providers.OLLAMA + "/api/pull",
        json={"model": model},
        timeout=180,
        trust_env=False,
    ) as response:
        response.raise_for_status()
        for line in response.iter_lines():
            if not line:
                continue
            data = json.loads(line)
            if "error" in data:
                raise ValueError("Ollama could not download the requested model.")
            if data.get("status") == "success":
                return "Download complete. Refresh local models."
            percent = int(100 * data.get("completed", 0) / (data.get("total") or 1))
            report(f"{data.get('status', 'Downloading')}  {percent}%")
    raise RuntimeError("Download ended before Ollama reported success.")


def tool_probe(profile):
    """Ask Ollama for a synthetic tool call without invoking any tool.

    Args:
        profile: Validated local Ollama model.

    Returns:
        Whether the response requested the named synthetic function.
    """
    body = {
        "model": profile["model"],
        "stream": False,
        "think": False,
        "messages": [
            {"role": "user", "content": "Call sample_status once. No arguments."}
        ],
        "tools": [
            {
                "type": "function",
                "function": {
                    "name": "sample_status",
                    "description": "Read a synthetic status.",
                    "parameters": {"type": "object", "properties": {}},
                },
            }
        ],
    }
    privacy.check(profile, body)
    response = httpx.post(
        providers.OLLAMA + "/api/chat",
        json=body,
        trust_env=False,
        follow_redirects=False,
        timeout=90,
    )
    response.raise_for_status()
    calls = response.json()["message"].get("tool_calls", [])
    return len(calls) == 1 and calls[0]["function"]["name"] == "sample_status"


def capabilities(profile, report):
    """Exercise chat, literal JSON replacements and commit drafts with synthetic data.

    Args:
        profile: Validated agent or direct provider configuration.
        report: Callback for progress updates on the manager window.

    Returns:
        One result per capability tested with synthetic inputs.
    """
    from sublime_mcp.assistant import ask, ask_editor

    profile = providers.validate(profile)
    results = []
    tasks = ["Basic chat", "Structured edit", "Commit draft"]
    if profile["name"] == "Ollama":
        tasks.append("Tool calling")
    with tempfile.TemporaryDirectory() as folder, providers.use(profile):
        for task in tasks:
            report("Testing " + task)
            try:
                if task == "Tool calling":
                    ok = tool_probe(profile)
                elif task == "Structured edit":
                    answer = ask_editor(
                        folder,
                        "Replace 1 with 2.",
                        "",
                        "sample.py",
                        "value = 1\n",
                        propose=True,
                    )
                    edits = json.loads(answer)["edits"]
                    ok = (
                        len(edits) == 1
                        and "value = 1\n".count(edits[0]["old"]) == 1
                        and "value = 1\n".replace(edits[0]["old"], edits[0]["new"])
                        == "value = 2\n"
                    )
                elif task == "Basic chat":
                    ok = (
                        ask(
                            folder, "Reply with only READY", "", editor_only=True
                        ).strip()
                        == "READY"
                    )
                else:
                    answer = ask(
                        folder,
                        "Write a short commit subject mentioning timeout.",
                        "",
                        "-timeout = 1\n+timeout = 5",
                        editor_only=True,
                    )
                    ok = "timeout" in answer.lower() and len(answer) < 150
                results.append(task + (" · Passed" if ok else " · Unexpected answer"))
            except (
                ValueError,
                RuntimeError,
                OSError,
                KeyError,
                TypeError,
                subprocess.SubprocessError,
                httpx.HTTPError,
            ) as exc:
                results.append(task + " · " + str(exc)[:150])
                if "cancelled" in str(exc).lower():
                    break
    return "\n".join(results)


def show(parent, profile):
    """Open the shared manager and keep long operations off the Tk thread.

    Args:
        parent: Parent Tk window.
        profile: Validated agent or direct provider configuration.

    Returns:
        Profile selected in the manager or the unchanged initial profile.
    """
    import tkinter as tk
    from tkinter import messagebox, simpledialog, ttk
    from tkinter.scrolledtext import ScrolledText
    from sublime_mcp.provider_ui import choose

    win = tk.Toplevel(parent)
    win.title("Assistant Manager")
    win.geometry("740x620")
    win.attributes("-topmost", True)
    frame = ttk.Frame(win, padding=14)
    frame.pack(fill="both", expand=True)
    selected = dict(profile)
    output = ScrolledText(frame, height=17, width=74, wrap="word")
    status = tk.StringVar(win, "Ready")
    route = tk.StringVar(win)
    agent = tk.StringVar(win, "Codex")
    policy = tk.StringVar(win, privacy.mode())
    model = tk.StringVar(
        win, selected.get("model", "") if selected.get("name") == "Ollama" else ""
    )
    updates = queue.Queue()
    busy = False
    detected_models = []
    reports = {}

    def inspect_installation(updates=False):
        """Collect display text and model identifiers separately.

        Args:
            updates: Whether to check for newer npm packages.

        Returns:
            Diagnostics report for display.
        """
        detected_models.clear()
        return diagnostics(updates, detected_models)

    def line():
        """Create a horizontal group of related controls."""
        bar = ttk.Frame(frame)
        bar.pack(fill="x", pady=5)
        return bar

    def button(bar, label, fn):
        """Add an action to a control group.

        Args:
            bar: Container for the new button.
            label: Button caption.
            fn: Operation to start when invoked.
        """
        ttk.Button(bar, text=label, command=fn).pack(side="left", padx=3)

    def display(text):
        """Replace the read-only details pane.

        Args:
            text: Text to show in the manager.
        """
        output.configure(state="normal")
        output.delete("1.0", "end")
        output.insert("1.0", text)
        output.configure(state="disabled")

    def run(fn):
        """Serialize operations and report results on the Tk event loop.

        Args:
            fn: Operation to start when invoked.
        """
        nonlocal busy
        if busy:
            return
        busy = True
        status.set("Working…")

        def worker():
            """Return plain results without touching any widgets."""
            try:
                updates.put((True, fn()))
            except Exception as exc:
                updates.put((True, "Operation failed · " + str(exc)[:400]))

        threading.Thread(target=worker, daemon=True).start()

    def progress(text):
        """Queue a progress message from the worker.

        Args:
            text: Text to show in the manager.
        """
        updates.put((False, text))

    def tick():
        """Drain pending updates and display the latest progress."""
        nonlocal busy
        while not updates.empty():
            done, text = updates.get()
            if done:
                busy = False
                display(text)
                local.configure(values=detected_models)
                if model.get() not in detected_models:
                    model.set(detected_models[0] if detected_models else "")
                status.set("Ready")
            else:
                status.set(text)
        win.after(120, tick)

    def refresh_label():
        """Show the explicit agent and model selection."""
        engine = (
            selected["name"] if selected["name"] in agents.TOOLS else "Assistant Direct"
        )
        route.set(
            " · ".join(
                dict.fromkeys(
                    [engine, selected["name"], selected.get("model", "Default")]
                )
            )
        )

    def test_model(target):
        """Keep prior test results visible for comparison during this manager session.

        Args:
            target: Provider and model selected for the test run.
        """
        label = " · ".join(
            filter(
                None,
                (
                    target["name"],
                    target.get("model"),
                    target.get("effort"),
                    target.get("url"),
                ),
            )
        )
        runs = reports.setdefault(label, [])
        runs.append(capabilities(target, progress))
        del runs[:-3]
        return (
            label
            + "\n\n"
            + "\n\n".join(
                "Run {}\n{}".format(i, text) for i, text in enumerate(runs, 1)
            )
        )

    def configure():
        """Use the shared picker and return the selected profile on close."""
        if not busy:
            chosen = choose(win, selected)
            if chosen:
                selected.clear()
                selected.update(chosen)
                refresh_label()

    def maintain(operation):
        """Confirm the exact npm target and action before running it.

        Args:
            operation: Confirmed npm action for the selected CLI.
        """
        name = agent.get()
        if busy or privacy.mode() == "Local only":
            status.set("Finish other work or allow network access first.")
            return
        if messagebox.askokcancel(
            "Confirm npm operation",
            f"{operation.title()} {name} globally with npm?\n{agents.TOOLS[name][1]}\n"
            "This affects other applications. Packages can run installation scripts.",
            parent=win,
        ):
            run(lambda: agents.maintain(name, operation))

    def download():
        """Ask for an exact model tag and explicit download approval."""
        model = simpledialog.askstring("Ollama", "Model name and tag", parent=win)
        if model and messagebox.askokcancel(
            "Download model",
            "Download " + model + "? Models may require several GB.",
            parent=win,
        ):
            run(lambda: pull(model, progress))

    def close():
        """Keep the manager open during installation or inference."""
        if busy:
            status.set("Wait for the active operation to finish.")
        else:
            win.destroy()

    def set_policy():
        """Save the chosen privacy setting for both applications."""
        privacy.save(policy.get())
        status.set("Privacy updated for Text and Merge")

    ttk.Label(frame, text="Assistant Manager", font=("TkDefaultFont", 15, "bold")).pack(
        anchor="w"
    )
    ttk.Label(frame, textvariable=route).pack(anchor="w", pady=5)
    bar = line()
    button(bar, "Configure", configure)
    button(
        bar,
        "Test selected model",
        lambda: run(lambda: test_model(selected)),
    )
    button(bar, "Download Ollama model", download)
    bar = line()
    ttk.Label(bar, text="Privacy   ").pack(side="left")
    ttk.Combobox(bar, values=privacy.MODES, textvariable=policy, state="readonly").pack(
        side="left"
    )
    button(bar, "Apply privacy", set_policy)
    bar = line()
    ttk.Combobox(
        bar, textvariable=agent, values=tuple(agents.TOOLS), width=15, state="readonly"
    ).pack(side="left")
    for op in ("install", "update", "uninstall"):
        button(bar, op.title(), lambda action=op: maintain(action))
    bar = line()
    ttk.Label(bar, text="Local model   ").pack(side="left")
    local = ttk.Combobox(bar, textvariable=model, width=32, state="readonly")
    local.pack(side="left")
    button(bar, "Test local model", lambda: run_local(model.get()))

    def run_local(tag):
        """Test a local model without replacing the active provider.

        Args:
            tag: Installed Ollama model name.
        """
        if tag:
            run(lambda: test_model({"name": "Ollama", "model": tag}))

    output.pack(fill="both", expand=True, pady=6)
    bar = line()
    button(bar, "Refresh diagnostics", lambda: run(inspect_installation))
    button(
        bar,
        "Check updates",
        lambda: run(lambda: inspect_installation(privacy.mode() != "Local only")),
    )
    button(bar, "Done", close)
    ttk.Label(frame, textvariable=status).pack(anchor="w")
    win.protocol("WM_DELETE_WINDOW", close)
    refresh_label()
    tick()
    run(inspect_installation)
    parent.wait_window(win)
    return selected
