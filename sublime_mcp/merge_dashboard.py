"""Read-only Merge inspector and staged message editor for the desktop UI."""

import json
import os
import re
import subprocess
import sys
import threading
from pathlib import Path

from assistant_ui.host.window import (
    BUILD_DIR,
    enable_spelling_menu,
    page_html,
    renderer,
)
from sublime_mcp import assistant, manager_dashboard, providers, server, workspace
from sublime_mcp.merge_tools import Repo

PAGE = BUILD_DIR / "merge.html"


def available():
    """Require the shared webview runtime and the companion Manager build."""
    return PAGE.is_file() and manager_dashboard.available()


def parse_status(raw):
    """Keep paths literal, including spaces, newlines and rename sources."""
    fields = {}
    groups = {name: [] for name in ("Conflicts", "Staged", "Unstaged", "Untracked")}
    index = []
    entries = iter(raw.split("\0"))
    for entry in entries:
        if entry.startswith("# branch."):
            key, value = entry[9:].split(" ", 1)
            fields[key] = value
        elif entry.startswith("? "):
            groups["Untracked"].append(["?", entry[2:]])
        elif entry.startswith("u "):
            groups["Conflicts"].append([entry.split()[1], entry.split(" ", 10)[10]])
        elif entry.startswith(("1 ", "2 ")):
            rename = entry.startswith("2 ")
            parts = entry.split(" ", 9 if rename else 8)
            path = parts[-1]
            if rename:
                path = next(entries) + " → " + path
            staged, unstaged = parts[1]
            if staged != ".":
                groups["Staged"].append([staged, path])
                index.append((staged, path, parts[4], parts[7]))
            if unstaged != "." or parts[2][2:] != "..":
                groups["Unstaged"].append([unstaged if unstaged != "." else "M", path])
    return fields, groups, index


def operation(project):
    """Look in the worktree-specific Git directory, including linked worktrees."""
    folder = Path(project.git("rev-parse", "--absolute-git-dir"))
    for marker, label in (
        ("rebase-merge", "Rebase"),
        ("rebase-apply", "Rebase or patch application"),
        ("MERGE_HEAD", "Merge"),
        ("CHERRY_PICK_HEAD", "Cherry-pick"),
        ("REVERT_HEAD", "Revert"),
        ("BISECT_LOG", "Bisect"),
        ("sequencer", "Sequencer"),
    ):
        if (folder / marker).exists():
            return label
    return ""


def comparison(project, fields, ref):
    """Resolve a menu selection against exact branch names before passing it to Git."""
    head = fields.get("head")
    upstream = fields.get("upstream", "")
    selected = ""
    if ref:
        branches = project.branches()
        matches = [r for r in branches if r == ref] or [
            r for r in branches if r in ("refs/heads/" + ref, "refs/remotes/" + ref)
        ]
        if len(matches) != 1:
            return {
                "target": ref,
                "reason": "Branch missing or ambiguous. Select it again in Merge.",
            }
        if matches[0] != "refs/heads/" + head:
            selected = matches[0]
    target = (
        selected.removeprefix("refs/heads/").removeprefix("refs/remotes/") or upstream
    )
    result = {"target": target, "selected": bool(selected)}
    if fields.get("oid") == "(initial)":
        return dict(result, reason="No commits yet. Stage your first changes in Merge.")
    if selected:
        counts = project.git(
            "rev-list", "--left-right", "--count", "HEAD..." + selected, "--"
        )
    elif "ab" in fields:
        counts = fields["ab"]
    else:
        if head == "(detached)":
            reason = "Detached HEAD. Create a branch in Merge to keep new commits."
        elif upstream:
            reason = (
                "Tracking branch unavailable. Fetch in Merge and check the upstream."
            )
        else:
            reason = (
                "No upstream. Choose a tracking branch in Merge "
                "to see incoming and outgoing commits."
            )
        return dict(result, reason=reason)
    ahead, behind = (abs(int(n)) for n in counts.split())
    return dict(result, ahead=ahead, behind=behind, ref=selected or "@{upstream}")


def conflict_preview(root, path, code):
    """Read only the selected unmerged file. Keep non-text resolutions in Merge."""
    if code not in ("UU", "AA"):
        return {
            "note": "Review the deletion or rename in Merge and choose which path to keep."
        }
    file = root / path
    if (
        not file.is_relative_to(root)
        or file.is_symlink()
        or file.resolve() != file
        or not file.is_file()
    ):
        return {"note": "Review this path directly in Merge."}
    with file.open("rb") as stream:
        raw = stream.read(1_000_001)
    if len(raw) > 1_000_000:
        return {"note": "This file exceeds the 1 MB preview limit. Review it in Merge."}
    try:
        text = raw.decode("utf-8-sig")
        if "\0" in text:
            raise UnicodeError
    except UnicodeError:
        return {"note": "Binary or non-UTF-8 file. Compare the versions in Merge."}
    try:
        matches = workspace.markers(text)
    except ValueError:
        return {
            "note": "No complete conflict markers. Review in Merge and stage if resolved."
        }
    hunks = []
    for match in matches[:20]:
        ours = re.split(r"(?m)^\|{7,} ", match[1], maxsplit=1)[0]
        hunks.append(
            {
                "line": text.count("\n", 0, match.start()) + 1,
                "ours": ours[:4000],
                "theirs": match[2][:4000],
                "truncated": max(len(ours), len(match[2])) > 4000,
            }
        )
    return {"hunks": hunks, "count": len(matches)}


class MergeBridge:
    """Expose bounded, repository-scoped operations to the bundled page."""

    def __init__(self, repo, view=None, ref=None):
        self._project = Repo(repo)
        self._view = view
        self._ref = ref if view == "inspect" else None
        self._profile = providers.load()
        self._lock = threading.Lock()
        self._progress = ""
        self._index = None
        self._revision = 0
        self._preview = ""
        self._pages = []
        self._reviewed = None

    def progress(self):
        """Return generation progress without waiting for the operation lock."""
        return self._progress

    def _report(self, message):
        self._progress = message

    def _snapshot(self, conflicts=False):
        project = self._project
        fields, groups, index = parse_status(
            project.git(
                "--no-optional-locks",
                "status",
                "--porcelain=v2",
                "--branch",
                "--ahead-behind",
                "-z",
            )
        )
        key = (fields.get("head"), fields.get("oid"), index, groups["Conflicts"])
        if self._index != key:
            self._index = key
            self._revision += 1
        return {
            "repo": str(project.root),
            "branch": fields.get("head", "HEAD"),
            "oid": fields.get("oid", "")[:10],
            "sync": comparison(project, fields, self._ref),
            "operation": operation(project),
            "groups": {
                k: {
                    "count": len(v),
                    "files": v if conflicts and k == "Conflicts" else v[:100],
                }
                for k, v in groups.items()
            },
            "revision": self._revision,
            "provider": " · ".join(
                filter(None, (self._profile.get(k) for k in ("name", "model", "url")))
            ),
            "draft": self._view == "draft",
            "inspect": self._ref,
        }

    def perform(self, action, data=None):
        """Allow only the named UI actions. Git reads never fetch or change refs."""
        with self._lock:
            try:
                return self._perform(action, data or {})
            except (
                ValueError,
                RuntimeError,
                OSError,
                subprocess.SubprocessError,
            ) as exc:
                return {"error": str(exc)[:600]}
            except Exception:
                return {
                    "error": "Request failed. Check the repository and Assistant Manager."
                }
            finally:
                self._progress = ""

    def _perform(self, action, data):
        if action == "manager":
            output = subprocess.check_output(
                [
                    sys.executable,
                    str(assistant.ROOT / "assistant.py"),
                    "--manager",
                    "--json",
                ],
                input=json.dumps(self._profile).encode("utf8"),
                creationflags=assistant.HIDDEN,
            )
            self._profile = providers.validate(json.loads(output)["profile"])
            self._reviewed = None
        if action == "current":
            self._ref = None
        if action == "open_merge":
            server.merge_open(str(self._project.root))
            return {}
        if action == "conflicts":
            state = self._snapshot(conflicts=True)
            files = state["groups"]["Conflicts"]["files"]
            if files:
                # Only ever read an exact path from the current Git status.
                code, path = next(
                    (f for f in files if f[1] == data.get("path")), files[0]
                )
                state["conflict"] = dict(
                    conflict_preview(self._project.root, path, code),
                    path=path,
                    code=code,
                )
            return state
        if action in ("status", "current", "manager"):
            return self._snapshot()
        if action in ("incoming", "outgoing"):
            state = self._snapshot()
            ref = state["sync"].get("ref")
            if not ref:
                raise ValueError(state["sync"]["reason"])
            span = "HEAD.." + ref if action == "incoming" else ref + "..HEAD"
            state["commits"] = self._project.git(
                "log", "--format=%h %s", "-30", span, "--"
            ).splitlines()
            return state
        if action == "preview":
            state = self._snapshot()
            if state["groups"]["Conflicts"]["count"]:
                raise ValueError("Resolve conflicts in Merge before drafting.")
            self._preview = self._project.staged()
            self._pages = list(assistant.diff_pages(self._preview))
            self._reviewed = state["revision"]
            return dict(state, **self._page(0))
        if action == "page" and self._reviewed is not None:
            return self._page(data["page"])
        if action == "generate":
            if (
                self._reviewed is None
                or data.get("revision") != self._reviewed
                or self._snapshot()["revision"] != self._reviewed
                or self._project.staged() != self._preview
            ):
                raise ValueError(
                    "Staged changes or settings changed. Review the diff again."
                )
            with providers.use(self._profile):
                text = assistant.commit_draft(
                    str(self._project.root), self._preview, self._pages, self._report
                )
            if not text.strip():
                raise ValueError("The provider returned an empty draft.")
            return {"text": text.strip()}
        raise ValueError("Unknown Merge action.")

    def _page(self, number):
        if not 0 <= number < len(self._pages):
            raise ValueError("Page unavailable.")
        start, end = self._pages[number]
        return {
            "diff": self._preview[start:end],
            "page": number,
            "pages": len(self._pages),
        }


def open_window(repo, ready=None, view=None, ref=None):
    """Use the same renderer, editing menu and icon as the other assistants."""
    try:
        import webview
    except ImportError:
        # Only the optional desktop installation includes the renderer.
        return False

    gui = renderer()
    bridge = MergeBridge(repo, view, ref)
    window = webview.create_window(
        "Merge Assistant · " + Path(repo).name,
        html=page_html(PAGE),
        js_api=bridge,
        width=540,
        height=min(740, webview.screens[0].height - 88),
        min_size=(360, 460),
        background_color="#191b1e",
    )

    def loaded():
        if ready is not None and ready.parent.exists():
            ready.touch()

    failed = threading.Event()

    def check_renderer():
        """Release Merge if WebView2 opens a blank window without loading a page."""
        if not window.events.loaded.wait(9) and not window.events.closed.is_set():
            failed.set()
            window.destroy()

    window.events.loaded += loaded
    icon = None
    if os.name == "nt":
        window.events.before_show += enable_spelling_menu
        icon = str(assistant.ROOT / "assistant_ui" / "manager" / "feather.ico")
    webview.start(check_renderer, gui=gui, icon=icon)
    return not failed.is_set()
