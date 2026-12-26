"""Local Sublime integration over MCP stdio."""

import json
import os
import shutil
import subprocess
import sys
import time
import uuid
from pathlib import Path
from typing import Literal

from mcp.server.fastmcp import FastMCP

from sublime_mcp import workspace

mcp = FastMCP("sublime")
folder = (
    Path(os.environ.get("LOCALAPPDATA") or Path.home() / ".cache")
    / "SublimeCodexBridge"
)


def bridge(op, **args):
    """Exchange a single expiring request with the Sublime Text plugin.

    Args:
        op: Operation requested from the editor bridge.
        **args: Operation-specific fields for the editor bridge.

    Returns:
        Decoded result returned by the Sublime Text plugin.

    Raises:
        ValueError: The plugin rejects the operation.
        TimeoutError: Sublime Text does not respond before the request expires.
    """
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    req = folder / (uuid.uuid4().hex + ".req")
    tmp = req.with_suffix(".writing")
    reply = Path(str(req) + ".out")
    tmp.write_text(
        json.dumps({"op": op, "expires": time.time() + 7, **args}), encoding="utf8"
    )
    tmp.replace(req)
    try:
        for _ in range(160):
            if reply.exists():
                data = json.loads(reply.read_text(encoding="utf8"))
                if "error" in data:
                    raise ValueError(data["error"])
                return data["result"]
            time.sleep(0.05)
        raise TimeoutError(
            "Check Sublime Text and the bridge plugin. Recheck state before retrying edits."
        )
    finally:
        req.unlink(missing_ok=True)
        reply.unlink(missing_ok=True)


@mcp.tool()
def editor_tabs():
    """List Sublime Text windows, projects, folders and open buffers.

    Returns:
        Window identifiers, workspace folders and open view metadata.
    """
    return bridge("list")


@mcp.tool()
def editor_open(path: str, line: int = 1):
    """Open an existing file at a one-based line in Sublime Text.

    Args:
        path: Path to the source file.
        line: One-based line number to open.

    Returns:
        Mapping containing the opened view ID.

    Raises:
        FileNotFoundError: The requested path does not exist.
    """
    return bridge("open", path=str(Path(path).resolve(strict=True)), line=max(1, line))


@mcp.tool()
def editor_read(view_id: int = 0, start: int = 0, limit: int = 30000):
    """Read unsaved text, selection offsets and diagnostic regions from a view.

    Args:
        view_id: View identifier, or zero for the active view.
        start: First character offset to include.
        limit: Maximum number of characters to read.

    Returns:
        Requested text range, revision, selection offsets and diagnostics.
    """
    return bridge(
        "read", view_id=view_id, start=max(start, 0), limit=max(1, min(limit, 100000))
    )


@mcp.tool()
def editor_replace(view_id: int, revision: int, start: int, end: int, text: str):
    """Replace a range in an unsaved buffer without saving the file.

    Use the revision returned by editor_read. Equal offsets insert text.

    Args:
        view_id: Numeric Sublime view identifier.
        revision: Buffer change count observed when reading the source.
        start: Inclusive character offset in the buffer.
        end: Exclusive character offset in the buffer.
        text: Text to insert in place of the selected range.

    Returns:
        Updated buffer revision and unsaved state.

    Raises:
        ValueError: The view ID is missing or the revision is no longer editable.
    """
    if view_id <= 0:
        raise ValueError("Explicit view id required")
    return bridge(
        "replace", view_id=view_id, revision=revision, start=start, end=end, text=text
    )


@mcp.tool()
def editor_command(
    view_id: int,
    command: Literal[
        "show_overlay",
        "select_all",
        "expand_selection",
        "reindent",
        "upper_case",
        "lower_case",
        "undo",
        "redo",
    ],
):
    """Run a supported action on a Sublime Text view.

    Use expand_selection to select lines or show_overlay to open Go To Line.

    Args:
        view_id: Numeric Sublime view identifier.
        command: Editor command to execute.

    Returns:
        Confirmation that the command was dispatched.
    """
    return bridge("command", view_id=view_id, command=command)


def git(repo, *args, codes=(0,)):
    """Run Git in a resolved directory and surface unexpected failures.

    Args:
        repo: Working directory of the Git checkout.
        *args: Command arguments in execution order.
        codes: Git exit codes to treat as successful.

    Returns:
        Trimmed standard output or diagnostic text if output is empty.

    Raises:
        ValueError: Git returns an exit code outside the accepted set.
    """
    p = subprocess.run(
        ["git", "--no-pager", "-C", str(Path(repo).resolve(strict=True)), *args],
        stdin=subprocess.DEVNULL,
        capture_output=True,
        check=False,
        encoding="utf8",
        errors="replace",
        timeout=90,
        env=dict(os.environ, GIT_TERMINAL_PROMPT="0"),
    )
    if p.returncode not in codes:
        raise ValueError(p.stderr or p.stdout or "Git operation failed")
    return p.stdout.rstrip() or p.stderr.rstrip()


def branch_name(repo, branch):
    """Validate a literal branch name before building a ref.

    Args:
        repo: Working directory of the Git checkout.
        branch: Branch name to check against the repository.

    Returns:
        Validated branch name.

    Raises:
        ValueError: The input is not a valid literal branch name.
    """
    if not branch or branch.startswith(("-", "@{")) or branch == "HEAD":
        raise ValueError("Expected a literal branch name")
    git(repo, "check-ref-format", "refs/heads/" + branch)
    return branch


@mcp.tool()
def merge_open(
    repo: str,
    action: Literal["open", "log", "blame", "search"] = "open",
    target: str = "",
    line: int = 1,
):
    """Open a repository or request a view in Sublime Merge.

    Search uses the current Merge window.

    Args:
        repo: Working directory of the Git checkout.
        action: Operation selected by the user.
        target: File for log or blame, or query for search.
        line: One-based line number to open.

    Returns:
        Confirmation that the request was sent to Sublime Merge.

    Raises:
        ValueError: The selected action lacks a valid target.
    """
    root = Path(git(repo, "rev-parse", "--show-toplevel"))
    args = [str(root)]
    if action in ("log", "blame"):
        file = (root / target).resolve(strict=True)
        file.relative_to(root)
        args = [action, str(file)] + ([str(max(1, line))] if action == "blame" else [])
    elif action == "search":
        if not target or target.startswith("-"):
            raise ValueError("Provide a search query")
        args = ["search", target]
    exe = shutil.which("smerge") or (
        r"C:\Program Files\Sublime Merge\smerge.exe"
        if os.name == "nt"
        else (
            "/Applications/Sublime Merge.app/Contents/SharedSupport/bin/smerge"
            if sys.platform == "darwin"
            else "/opt/sublime_merge/smerge"
        )
    )
    subprocess.run(
        [exe, *args],
        cwd=root,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        check=True,
        timeout=15,
    )
    return "Sent to Sublime Merge"


@mcp.tool()
def git_review(
    repo: str,
    action: Literal[
        "status", "branches", "log", "diff", "staged", "conflicts", "reflog", "fetch"
    ] = "status",
):
    """Inspect a trusted Git checkout or refresh its origin remote refs.

    Args:
        repo: Working directory of the Git checkout.
        action: Operation selected by the user.

    Returns:
        Bounded output for the requested Git operation.
    """
    options = {
        "status": ["status", "-sb"],
        "branches": ["branch", "-avv"],
        "log": ["log", "--oneline", "--decorate", "-40"],
        "diff": ["diff", "--no-ext-diff"],
        "staged": ["diff", "--cached", "--no-ext-diff"],
        "conflicts": ["ls-files", "-u"],
        "reflog": ["reflog", "-30", "--date=iso"],
        "fetch": ["fetch", "origin"],
    }
    result = git(repo, *options[action])
    return result[:60000] + ("\n[truncated]" if len(result) > 60000 else "")


@mcp.tool()
def safe_checkout(repo: str, branch: str, apply: bool = False):
    """Fetch origin and check whether a branch can be switched or advanced safely.

    With apply enabled, use tracking and fast-forward updates only. Refuse dirty,
    divergent or differently tracked branches.

    Args:
        repo: Working directory of the Git checkout.
        branch: Branch name to check against the repository.
        apply: Whether to perform the checkout after checking its safety.

    Returns:
        Branch safety report or the resulting status and recovery metadata.

    Raises:
        ValueError: The branch or working tree fails the safety checks.
    """
    branch_name(repo, branch)
    remote = "refs/remotes/origin/" + branch
    local = "refs/heads/" + branch
    git(repo, "fetch", "origin", "refs/heads/" + branch + ":" + remote)
    git(repo, "rev-parse", "--verify", remote)
    exists = (
        local in git(repo, "for-each-ref", "--format=%(refname)", local).splitlines()
    )
    root = Path(git(repo, "rev-parse", "--show-toplevel")).resolve()
    dirty = bool(git(root, "status", "--porcelain"))
    unsaved = workspace.blocked_tabs(root, bridge("list"))
    ahead = behind = 0
    upstream = ""
    if exists:
        ahead, behind = map(
            int,
            git(
                repo, "rev-list", "--left-right", "--count", local + "..." + remote
            ).split(),
        )
        upstream = git(repo, "for-each-ref", "--format=%(upstream)", local)
    report = {
        "unsaved": unsaved,
        "branch": branch,
        "exists": exists,
        "dirty": dirty,
        "ahead": ahead,
        "behind": behind,
        "upstream": upstream,
    }
    if not apply:
        return report
    if dirty or unsaved or (ahead and behind) or upstream not in ("", remote):
        raise ValueError(str(report))
    recovery = workspace.snapshot(git, root)
    if not exists:
        git(repo, "switch", "-c", branch, "--track", "origin/" + branch)
    else:
        git(repo, "switch", "--no-guess", branch)
        if behind:
            git(repo, "merge", "--ff-only", remote)
        if not upstream:
            git(repo, "branch", "--set-upstream-to=origin/" + branch, branch)
    return {"status": git(repo, "status", "-sb"), "recovery": recovery}


@mcp.tool()
def git_change(
    repo: str,
    action: Literal["stage", "commit", "push", "pull", "ours", "theirs"],
    value: str,
):
    """Modify a repository only on explicit request.

    Stage one path, commit staged changes, push or pull the current branch, or resolve a
    conflicted file by choosing one side and staging it.

    Args:
        repo: Working directory of the Git checkout.
        action: Operation selected by the user.
        value: Path, commit message or branch name required by the selected action.

    Returns:
        Operation result including status or recovery details where applicable.

    Raises:
        ValueError: The requested path, branch or repository state is unsuitable for the
            action.
    """
    if not value.strip():
        raise ValueError("Missing value")
    if action == "commit":
        root = Path(git(repo, "rev-parse", "--show-toplevel"))
        recovery = (
            workspace.snapshot(git, root)
            if git(root, "rev-parse", "--verify", "--quiet", "HEAD", codes=(0, 1))
            else None
        )
        return {"result": git(repo, "commit", "-m", value), "recovery": recovery}
    if action in ("push", "pull"):
        if branch_name(repo, value) != git(repo, "branch", "--show-current"):
            raise ValueError("Expected current branch")
        if action == "push":
            return git(repo, "push", "-u", "origin", "HEAD:refs/heads/" + value)
        return safe_checkout(repo, value, True)
    root = Path(git(repo, "rev-parse", "--show-toplevel"))
    candidate = root / value
    if candidate.is_symlink():
        raise ValueError("Expected a regular file")
    path = candidate.resolve().relative_to(root.resolve()).as_posix()
    if path == "." or (root / path).is_dir():
        raise ValueError("Specify one file")
    recovery = None
    if action != "stage":
        if workspace.blocked_tabs(root.resolve(), bridge("list")):
            raise ValueError("Unsaved buffers")
        git(root, "rev-parse", "--verify", "MERGE_HEAD")
        if not git(root, "--literal-pathspecs", "ls-files", "-u", "--", path):
            raise ValueError("File is not conflicted")
        recovery = workspace.snapshot(git, root, root / path)
        git(root, "--literal-pathspecs", "checkout", "--" + action, "--", path)
    git(root, "--literal-pathspecs", "add", "--", path)
    return {"status": git(root, "status", "-sb"), "recovery": recovery}


workspace.install(mcp, git, bridge, branch_name)
