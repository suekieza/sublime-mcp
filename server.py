"""Local Sublime integration over MCP stdio."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import time
from typing import Literal
import uuid
from mcp.server.fastmcp import FastMCP

mcp = FastMCP("sublime")
folder = Path(os.environ["LOCALAPPDATA"]) / "SublimeCodexBridge"


def bridge(op, **args):
    folder.mkdir(exist_ok=True)
    req = folder / (uuid.uuid4().hex + ".req")
    tmp = req.with_suffix(".writing")
    reply = Path(str(req) + ".out")
    tmp.write_text(json.dumps(dict(op=op, expires=time.time()+7, **args)), encoding="utf8")
    tmp.replace(req)
    try:
        for _ in range(160):
            if reply.exists():
                data = json.loads(reply.read_text(encoding="utf8"))
                if "error" in data:
                    raise ValueError(data["error"])
                return data["result"]
            time.sleep(.05)
        raise TimeoutError("Check Sublime Text and the bridge plugin. Recheck state before retrying edits.")
    finally:
        req.unlink(missing_ok=True)
        reply.unlink(missing_ok=True)


@mcp.tool()
def editor_tabs():
    """List Sublime Text windows, projects, folders and open buffers."""
    return bridge("list")


@mcp.tool()
def editor_open(path: str, line: int = 1):
    """Open an existing file at a one-based line in Sublime Text."""
    return bridge("open", path=str(Path(path).resolve(strict=True)), line=max(1, line))


@mcp.tool()
def editor_read(view_id: int = 0, start: int = 0, limit: int = 30000):
    """Read unsaved text, selection offsets and available diagnostic regions. Zero selects active tab."""
    return bridge("read", view_id=view_id, start=max(start, 0), limit=max(1, min(limit, 100000)))


@mcp.tool()
def editor_replace(view_id: int, revision: int, start: int, end: int, text: str):
    """Edit an unsaved buffer using editor_read id and revision. Equal offsets insert. Does not save."""
    if view_id <= 0:
        raise ValueError("Explicit view id required")
    return bridge("replace", **locals())


@mcp.tool()
def editor_command(view_id: int, command: Literal["show_overlay","select_all","expand_selection","reindent","upper_case","lower_case","undo","redo"]):
    """Run a selected editor action. expand_selection selects lines. show_overlay opens Go To Line."""
    return bridge("command", **locals())


def git(repo, *args, codes=(0,)):
    p = subprocess.run(["git", "--no-pager", "-C", str(Path(repo).resolve(strict=True)), *args],
                       stdin=subprocess.DEVNULL, capture_output=True, encoding="utf8", errors="replace", timeout=90,
                       env=dict(os.environ, GIT_TERMINAL_PROMPT="0"))
    if p.returncode not in codes:
        raise ValueError(p.stderr or p.stdout or "Git operation failed")
    return p.stdout.rstrip() or p.stderr.rstrip()


def branch_name(repo, branch):
    if not branch or branch.startswith(("-", "@{")) or branch == "HEAD":
        raise ValueError("Expected a literal branch name")
    git(repo, "check-ref-format", "refs/heads/" + branch)
    return branch


@mcp.tool()
def merge_open(repo: str, action: Literal["open","log","blame","search"]="open", target: str="", line: int=1):
    """Open repository in Sublime Merge. For log/blame supply a file. Search uses current Merge window, e.g. commit hash."""
    root = Path(git(repo, "rev-parse", "--show-toplevel"))
    args = [str(root)]
    if action in ("log", "blame"):
        file = (root / target).resolve(strict=True)
        file.relative_to(root)
        args = [action, str(file)] + ([str(max(1,line))] if action == "blame" else [])
    elif action == "search":
        if not target or target.startswith("-"):
            raise ValueError("Provide a search query")
        args = ["search", target]
    exe = shutil.which("smerge.exe") or r"C:\Program Files\Sublime Merge\smerge.exe"
    subprocess.run([exe, *args], cwd=root, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, check=True, timeout=15)
    return "Sent to Sublime Merge"


@mcp.tool()
def git_review(repo: str, action: Literal["status","branches","log","diff","staged","conflicts","reflog","fetch"]="status"):
    """Inspect a trusted Git checkout or refresh its origin remote refs."""
    options = dict(status=["status","-sb"], branches=["branch","-avv"],
                   log=["log","--oneline","--decorate","-40"], diff=["diff","--no-ext-diff"],
                   staged=["diff","--cached","--no-ext-diff"], conflicts=["ls-files","-u"],
                   reflog=["reflog","-30","--date=iso"], fetch=["fetch","origin"])
    result = git(repo, *options[action])
    return result[:60000] + ("\n[truncated]" if len(result)>60000 else "")


@mcp.tool()
def safe_checkout(repo: str, branch: str, apply: bool=False):
    """Fetch origin and compare. With apply, track a remote branch and fast-forward only. Refuse dirty, divergent or differently tracked branches."""
    branch_name(repo, branch)
    remote = "refs/remotes/origin/" + branch
    local = "refs/heads/" + branch
    git(repo, "fetch", "origin", "refs/heads/" + branch + ":" + remote)
    git(repo, "rev-parse", "--verify", remote)
    exists = bool(git(repo,"for-each-ref","--format=%(refname)",local).splitlines().count(local))
    dirty = bool(git(repo, "status", "--porcelain"))
    ahead = behind = 0
    upstream = ""
    if exists:
        ahead, behind = map(int, git(repo,"rev-list","--left-right","--count",local+"..."+remote).split())
        upstream = git(repo,"for-each-ref","--format=%(upstream)",local).splitlines()[0] if git(repo,"for-each-ref","--format=%(upstream)",local) else ""
    report = dict(branch=branch, exists=exists, dirty=dirty, ahead=ahead, behind=behind, upstream=upstream)
    if not apply:
        return report
    if dirty or (ahead and behind) or upstream not in ("", remote):
        raise ValueError(str(report))
    if not exists:
        git(repo,"switch","-c",branch,"--track","origin/"+branch)
    else:
        git(repo,"switch","--no-guess",branch)
        if behind:
            git(repo,"merge","--ff-only",remote)
        if not upstream:
            git(repo,"branch","--set-upstream-to=origin/"+branch,branch)
    return git(repo,"status","-sb")


@mcp.tool()
def git_change(repo: str, action: Literal["stage","commit","push","pull","ours","theirs"], value: str):
    """Only on explicit request. Stage one path, commit staged changes with message, push/pull named current branch, or resolve one merge file by side and stage it."""
    if not value.strip():
        raise ValueError("Missing value")
    if action == "commit":
        return git(repo,"commit","-m",value)
    if action in ("push","pull"):
        if branch_name(repo,value) != git(repo,"branch","--show-current"):
            raise ValueError("Expected current branch")
        if action == "push":
            return git(repo,"push","-u","origin","HEAD:refs/heads/"+value)
        return safe_checkout(repo,value,True)
    root = Path(git(repo,"rev-parse","--show-toplevel"))
    path = (root / value).resolve().relative_to(root).as_posix()
    if path == "." or (root / path).is_dir():
        raise ValueError("Specify one file")
    if action != "stage":
        git(root,"rev-parse","--verify","MERGE_HEAD")
        if not git(root,"--literal-pathspecs","ls-files","-u","--",path):
            raise ValueError("File is not conflicted")
        git(root,"--literal-pathspecs","checkout","--"+action,"--",path)
    git(root,"--literal-pathspecs","add","--",path)
    return git(root,"status","-sb")


if __name__ == "__main__":
    mcp.run(transport="stdio")

