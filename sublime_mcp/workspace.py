"""Workspace inspection, recovery and review helpers."""

import difflib
import hashlib
import json
import os
import re
import shutil
import tomllib
import uuid
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from typing import Literal


def blocked_tabs(root, tabs):
    """List unsaved buffers that could interfere with a working tree operation."""
    return [
        v["path"] or "untitled"
        for w in tabs
        for v in w["views"]
        if v["dirty"]
        and (not v["path"] or Path(v["path"]).resolve().is_relative_to(root))
    ]


def markers(text):
    """Locate conflict regions and reject malformed markers."""
    pattern = r"(?ms)^<{7,} [^\n]*\n(.*?)^={7,}\r?\n(.*?)^>{7,} [^\n]*(?:\n|\Z)"
    found = list(re.finditer(pattern, text))
    if not found or len(found) != len(re.findall(r"(?m)^<{7,} ", text)):
        raise ValueError("Expected well-formed Git conflict markers")
    return found


def resolve(text, choices):
    """Replace each validated conflict with its corresponding selection."""
    found = markers(text)
    if len(choices) != len(found):
        raise ValueError("Supply one choice per conflict in order")
    for m, choice in reversed(list(zip(found, choices))):
        ours = re.split(r"(?m)^\|{7,} ", m[1], maxsplit=1)[0]
        replacement = {"ours": ours, "theirs": m[2], "both": ours + m[2]}[choice]
        text = text[: m.start()] + replacement + text[m.end() :]
    return text


def snapshot(git, root, file=None):
    """Save the current commit and optionally back up a file before editing."""
    name = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ-") + uuid.uuid4().hex[:8]
    ref = "refs/sublime-mcp/recovery/" + name
    git(root, "update-ref", ref, "HEAD")
    if file:
        backup = (
            Path(git(root, "rev-parse", "--absolute-git-dir"))
            / "sublime-mcp"
            / name
            / file.relative_to(root)
        )
        backup.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(file, backup)
        return {"ref": ref, "backup": str(backup)}
    return {"ref": ref}


def install(mcp, git, bridge, branch_name):
    """Register workspace tools with the supplied Git and editor adapters."""

    @mcp.tool()
    def symbols(query: str, view_id: int = 0):
        """Find symbols in a live buffer and query the Sublime project definition index."""
        return bridge("symbols", view_id=view_id, query=query)

    @mcp.tool()
    def references(repo: str, symbol: str):
        """Find literal whole-word matches in tracked text, including comments. Not
        semantic references."""
        if not symbol.isidentifier():
            raise ValueError("Expected an identifier")
        return git(
            repo, "grep", "-n", "-I", "-F", "-w", "-e", symbol, "--", codes=(0, 1)
        )[:50000]

    @mcp.tool()
    def preview_edit(view_id: int, revision: int, start: int, end: int, text: str):
        """Open a read-only unified diff in Sublime. Apply separately using
        editor_replace with the same revision."""
        data = bridge("read", view_id=view_id, start=0, limit=500000)
        if (
            not view_id
            or data["revision"] != revision
            or not 0 <= start <= end <= data["size"] <= 500000
        ):
            raise ValueError("Check id, revision, range and 500k size limit")
        old = data["text"]
        new = old[:start] + text + old[end:]
        diff = "\n".join(
            difflib.unified_diff(
                old.split("\n"),
                new.split("\n"),
                fromfile="before",
                tofile="proposed",
                lineterm="",
            )
        )
        if not diff:
            return "No changes"
        return bridge("preview", view_id=view_id, diff=diff)

    @mcp.tool()
    def project_info(repo: str):
        """Summarize tracked languages, top-level structure and dependency manifests
        without running project code."""

        paths = [Path(p) for p in git(repo, "ls-files", "-z").split("\0") if p]
        manifests = {
            "package.json",
            "pyproject.toml",
            "requirements.txt",
            "Cargo.toml",
            "go.mod",
            "package.py",
            "CMakeLists.txt",
            "pom.xml",
            "Gemfile",
        }
        dependencies = {}
        root = Path(git(repo, "rev-parse", "--show-toplevel"))
        for name in ("package.json", "pyproject.toml", "requirements.txt"):
            manifest = root / name
            if (
                Path(name) not in paths
                or manifest.is_symlink()
                or not manifest.is_file()
                or manifest.stat().st_size > 500000
            ):
                continue
            try:
                content = manifest.read_text(encoding="utf8")
                if name == "package.json":
                    doc = json.loads(content)
                    dependencies[name] = sorted(
                        set(doc.get("dependencies", {}))
                        | set(doc.get("devDependencies", {}))
                    )[:200]
                else:
                    lines = (
                        tomllib.loads(content)
                        .get("project", {})
                        .get("dependencies", [])
                        if name.endswith("toml")
                        else content.splitlines()
                    )
                    dependencies[name] = sorted(
                        {
                            match[1]
                            for line in lines
                            if (
                                match := re.match(
                                    r"^\s*([\w.-]+)(?=\s|[<>=!~;\[]|$)", line
                                )
                            )
                        }
                    )[:200]
            except (ValueError, TypeError, AttributeError):
                dependencies[name] = "Unable to parse"
        return {
            "dependencies": dependencies,
            "files": len(paths),
            "extensions": Counter(p.suffix for p in paths).most_common(25),
            "top_level": sorted({p.parts[0] for p in paths})[:100],
            "manifests": [str(p) for p in paths if p.name in manifests][:100],
        }

    @mcp.tool()
    def worktrees(
        repo: str,
        action: Literal["list", "add"] = "list",
        branch: str = "",
        destination: str = "",
    ):
        """List worktrees or check out an existing local branch in a new absolute directory."""
        if action == "add":
            branch_name(repo, branch)
            dest = Path(destination)
            if not dest.is_absolute() or dest.exists() or dest.is_symlink():
                raise ValueError("Choose an unused absolute path")
            git(repo, "show-ref", "--verify", "refs/heads/" + branch)
            git(repo, "worktree", "add", "--", str(dest), branch)
        return git(repo, "worktree", "list", "--porcelain")

    @mcp.tool()
    def conflict_hunks(
        repo: str,
        path: str,
        choices: list[Literal["ours", "theirs", "both"]] | None = None,
        expected_sha256: str = "",
    ):
        """Inspect UTF-8 merge hunks. Pass choices and review hash to back up and
        rewrite the file. Stage separately."""
        root = Path(git(repo, "rev-parse", "--show-toplevel")).resolve()
        file = root / path
        if file.is_symlink() or file.resolve() != file or not file.is_file():
            raise ValueError("Expected a regular file")
        rel = file.relative_to(root).as_posix()
        git(root, "rev-parse", "--verify", "MERGE_HEAD")
        if not git(root, "--literal-pathspecs", "ls-files", "-u", "--", rel):
            raise ValueError("No merge conflict for this file")
        raw = file.read_bytes()
        text = raw.decode("utf8")
        digest = hashlib.sha256(raw).hexdigest()
        if choices is None:
            return {"sha256": digest, "hunks": [m[0] for m in markers(text)]}
        if digest != expected_sha256 or blocked_tabs(root, bridge("list")):
            raise ValueError("Changed file or unsaved buffers")
        new = resolve(text, choices)
        recovery = snapshot(git, root, file)
        tmp = file.with_name(".sublime-mcp-" + uuid.uuid4().hex)
        try:
            tmp.write_bytes(new.encode("utf8"))
            shutil.copymode(file, tmp)
            if file.read_bytes() != raw:
                raise ValueError("File changed during review")
            os.replace(tmp, file)
        finally:
            tmp.unlink(missing_ok=True)
        return recovery
