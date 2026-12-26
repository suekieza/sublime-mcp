"""Local operations for the Merge companion. No automatic push, reset or stash drop."""

import os
import re
import subprocess
from pathlib import Path

from sublime_mcp import server, workspace


class Repo:
    """Git operations scoped to one resolved checkout."""

    def __init__(self, root):
        """Bind repository operations to the selected working directory.

        Args:
            root: Directory inside the repository to manage.
        """
        self.root = Path(root).resolve()

    def git(self, *args, codes=(0,)):
        """Return Git stdout and raise on unexpected exit codes.

        Args:
            *args: Command arguments in execution order.
            codes: Git exit codes to treat as successful.

        Returns:
            Standard output without trailing newlines.

        Raises:
            ValueError: Git returns an exit code outside the accepted set.
        """
        p = subprocess.run(
            [
                "git",
                "--no-pager",
                "-c",
                "core.fsmonitor=false",
                "-c",
                "color.ui=false",
                *args,
            ],
            cwd=self.root,
            capture_output=True,
            check=False,
            stdin=subprocess.DEVNULL,
            timeout=90,
            encoding="utf-8",
            errors="replace",
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            env=dict(os.environ, GIT_TERMINAL_PROMPT="0"),
        )
        if p.returncode not in codes:
            raise ValueError((p.stderr or p.stdout or "Git command failed").strip())
        return p.stdout.rstrip("\n")

    def health(self, details=False):
        """Derive sync and conflict indicators without refreshing remote refs.

        Args:
            details: Whether to include additional repository status information.

        Returns:
            Color and status text for the repository badge.
        """
        data = self.git(
            "--no-optional-locks",
            "status",
            "--porcelain=v2",
            "--branch",
            "--ahead-behind",
        ).splitlines()
        fields = dict(x[9:].split(" ", 1) for x in data if x.startswith("# branch."))
        name = fields.get("head", "HEAD")
        if details:
            staged = sum(x.startswith(("1 ", "2 ")) and x[2] != "." for x in data)
            unstaged = sum(
                x.startswith("? ") or (x.startswith(("1 ", "2 ")) and x[3] != ".")
                for x in data
            )
            name += f"  /  {staged} staged · {unstaged} unstaged"
        if any(x.startswith("u ") for x in data):
            return "red", name + "  /  Conflicts"
        if "ab" not in fields:
            return "amber", name + "  /  No upstream comparison"
        a, b = map(lambda x: abs(int(x)), fields["ab"].split())
        if a and b:
            return "red", f"{name}  /  Diverged  +{a} −{b}"
        dirty = any(not x.startswith("#") for x in data)
        status = f"{a} ahead" if a else f"{b} behind" if b else "In sync"
        return (
            "amber" if dirty or a or b else "green",
            name + "  /  " + status + ("  /  Local edits" if dirty else ""),
        )

    def guard(self, clean=True):
        """Check Sublime buffers and in-progress Git operations before mutating files.

        Args:
            clean: Whether to require a clean working tree.

        Raises:
            ValueError: Unsaved buffers, an active Git operation or local changes
                prevent the operation.
        """
        if workspace.blocked_tabs(self.root, server.bridge("list")):
            raise ValueError("Save unsaved Sublime Text buffers first.")
        for marker in (
            "MERGE_HEAD",
            "rebase-apply",
            "rebase-merge",
            "CHERRY_PICK_HEAD",
            "REVERT_HEAD",
            "sequencer",
            "BISECT_LOG",
        ):
            if (self.root / self.git("rev-parse", "--git-path", marker)).exists():
                raise ValueError("Finish the current Git operation first.")
        if self.git("ls-files", "-u") or (
            clean and self.git("status", "--porcelain", "-uall")
        ):
            raise ValueError("Resolve conflicts and commit or stash changes first.")

    def branches(self):
        """List qualified local and remote branch refs without symbolic HEAD entries.

        Returns:
            Local and remote branch references available for checkout.
        """
        return [
            ref
            for ref in self.git(
                "for-each-ref", "--format=%(refname)", "refs/heads", "refs/remotes"
            ).splitlines()
            if not ref.endswith("/HEAD")
        ]

    def checkout(self, ref):
        """Switch locally or fast-forward an origin branch after checking the worktree.

        Args:
            ref: Local or remote branch reference to check out.

        Returns:
            Status text for a local switch or the remote checkout report.

        Raises:
            ValueError: The reference is unavailable or the checkout would be unsafe.
        """
        if ref not in self.branches():
            raise ValueError("Branch no longer available.")
        self.guard()
        if ref.startswith("refs/remotes/"):
            remote, name = ref[13:].split("/", 1)
            if remote != "origin":
                raise ValueError("Select a local branch or an origin branch.")
            return server.safe_checkout(str(self.root), name, apply=True)
        name = ref[11:]
        server.branch_name(self.root, name)
        workspace.snapshot(server.git, self.root)
        self.git("switch", "--no-overwrite-ignore", "--no-guess", "--", name)
        return self.git("status", "-sb")

    def inspect(self, oid, stash):
        """Preview a commit or stash with external diff programs disabled.

        Args:
            oid: Object ID of the selected commit.
            stash: Whether the selected object is a stash.

        Returns:
            Bounded Git output for the selected object.
        """
        args = ("stash", "show", "-u", "-p") if stash else ("show", "--stat", "-p")
        return self.preview(self.git(*args, "--no-ext-diff", "--no-textconv", oid))

    @staticmethod
    def preview(text):
        """Bound the text displayed in the companion and flag truncation.

        Args:
            text: Raw Git output to shorten for display.

        Returns:
            Display text with a truncation notice if the size limit was reached.
        """
        return text[:60000] + (
            "\n[Truncated at 60,000 characters]" if len(text) > 60000 else ""
        )

    def compare(self, left, right):
        """Compare two branch tips without checking them out.

        Args:
            left: First revision in the comparison.
            right: Second revision in the comparison.

        Returns:
            Bounded diff between the requested revisions.
        """
        return (
            self.preview(
                self.git(
                    "diff",
                    "--no-ext-diff",
                    "--no-textconv",
                    "--stat",
                    "-p",
                    left,
                    right,
                    "--",
                )
            )
            or "Identical file contents."
        )

    def stashes(self):
        """List each stash with its object ID and display name.

        Returns:
            Stash entries containing object IDs and display names.
        """
        return self.git("stash", "list", "--format=%H %gd %gs").splitlines()

    def save(self, message):
        """Stash tracked and untracked changes after checking the editor.

        Args:
            message: Description to record with the new stash.

        Returns:
            Git output describing the saved stash.
        """
        self.guard(clean=False)
        return self.git("stash", "push", "-u", "-m", message or "Merge assistant")

    def apply(self, oid):
        """Revalidate the selected stash and restore its index without dropping it.

        Args:
            oid: Object ID of the selected commit.

        Returns:
            Git output after restoring the stash and its index.

        Raises:
            ValueError: The selected stash has changed or cannot be applied safely.
        """
        self.guard()
        if oid not in [s.split()[0] for s in self.stashes()]:
            raise ValueError("Stash changed. Reopen the list.")
        return self.git("stash", "apply", "--index", oid) + "\nStash retained."

    def recovery(self):
        """Combine saved recovery refs with recent reflog entries.

        Returns:
            Saved recovery references and recent reflog entries.
        """
        saved = self.git(
            "for-each-ref",
            "--sort=-refname",
            "--count=100",
            "--format=%(objectname) %(refname:short) %(subject)",
            "refs/sublime-mcp/recovery",
        )
        log = self.git("reflog", "--all", "-150", "--date=short", "--format=%H %gd %gs")
        return (saved + "\n" + log).strip().splitlines()

    def recover(self, oid, name):
        """Create a new branch at a recovery point without switching branches.

        Args:
            oid: Object ID of the selected commit.
            name: New local branch name for the recovered commit.

        Returns:
            Confirmation naming the new branch and its starting commit.
        """
        self.git("check-ref-format", "refs/heads/" + name)
        self.git("branch", "--no-track", "--", name, oid)
        return "Created " + name + " at " + oid[:10] + ". Working tree unchanged."

    def staged(self):
        """Read the staged diff for preview and commit message generation.

        Returns:
            Complete staged diff for the current checkout.

        Raises:
            ValueError: No changes are staged.
        """
        text = self.git("diff", "--cached", "--no-ext-diff", "--no-textconv")
        if not text:
            raise ValueError("Stage changes first.")
        return text

    def review(self):
        """Inspect outgoing commits and flag suspicious filenames and whitespace.

        Returns:
            Outgoing commit report with any detected warnings.
        """
        level, status = self.health()
        lines = [status, "Based on local refs. Fetch first for current results."]
        if status.endswith(("No upstream comparison", "/  Conflicts")):
            return "\n".join(
                lines + ["Review incomplete. Resolve the branch status first."]
            )
        if level == "red" or " behind" in status:
            lines.append("Upstream has changes. A normal push may be rejected.")
        span = "@{upstream}..HEAD"
        commits = self.git("log", "--oneline", span, "--")
        if not commits:
            return "\n".join(lines + ["No outgoing commits."])
        base = self.git("merge-base", "@{upstream}", "HEAD")
        opts = ["diff", "--no-ext-diff", "--no-textconv"]
        check = self.git(*opts, "--check", base, "HEAD", "--", codes=(0, 2))
        names = self.git(*opts, "--name-only", "--diff-filter=ACMR", base, "HEAD", "--")
        flagged = [
            n
            for n in names.splitlines()
            if re.search(
                r"(?i)(^|/)(\.env($|\.)|id_rsa|credentials|secrets)|\.(pem|key|pfx)$", n
            )
        ]
        lines += [
            "Outgoing commits",
            commits[:5000],
            "Potentially sensitive filenames",
            "\n".join(flagged) or "None flagged",
            "Whitespace and conflict markers",
            check[:4000] or "None flagged",
            "Net changes",
            self.git(*opts, "--stat", base, "HEAD", "--")[:8000],
            "Review covers net changes only. No tests or secret scan performed.",
        ]
        return "\n".join(lines)
