# sublime-mcp

AI development companion for the entire Sublime Ecosystem

Connect Sublime Text, Sublime Merge and Git to an MCP client over stdio.
Preview edits in a read-only diff tab, check unsaved buffers before changing
branches, and resolve individual merge conflicts with a recoverable backup.

**Early release.** Tested on Windows with Python 3.13, Git, Sublime Text 4
and Sublime Merge. macOS and Linux setup is experimental.

## Install

Clone this repository and open a terminal at its root. Open Sublime Text once
to create its user package directory. The examples register the server with
Codex CLI. Other MCP clients can run the absolute virtual environment Python
executable with the absolute path to server.py as its only argument.

### Windows PowerShell

```powershell
py -3.13 -m venv .venv
.\.venv\Scripts\python -m pip install -r requirements.txt
Copy-Item SublimeCodexBridge.py "$env:APPDATA/Sublime Text/Packages/User/"
codex mcp add sublime -- "$PWD\.venv\Scripts\python.exe" "$PWD\server.py"
```

### macOS and Linux

```sh
python3.13 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
case "$(uname)" in
  Darwin) user_dir="$HOME/Library/Application Support/Sublime Text/Packages/User" ;;
  Linux) user_dir="${XDG_CONFIG_HOME:-$HOME/.config}/sublime-text/Packages/User" ;;
esac
cp SublimeCodexBridge.py "$user_dir/"
codex mcp add sublime -- "$PWD/.venv/bin/python" "$PWD/server.py"
```

For portable installations, use Preferences > Browse Packages and copy the
plugin into User. Ensure git and smerge are on the MCP client's PATH.
Restart the client and keep Sublime Text running. Try "List my Sublime tabs."

## Example workflows

* "Compare my local feature/demo to origin. Explain anything that would block checkout."
* "Find the definition of this symbol and its matches in tracked files."
* "Preview a change to the selected code. Wait for me to review the diff before applying."
* "List merge conflicts, explain both sides of each hunk, and propose choices before writing."

| Tools | What they do |
| --- | --- |
| editor_tabs, editor_open | Inspect projects, open files at one-based line numbers |
| editor_read, editor_replace | Read selections and edit unsaved text by view ID, revision and zero-based offsets |
| editor_command | Run a limited set of editing actions |
| preview_edit | Show a unified diff for buffers up to 500,000 characters |
| symbols, references | Look up indexed definitions and find literal whole-word matches, including comments |
| project_info | Summarize tracked files, manifests and direct root dependencies from Python and npm metadata |
| merge_open | Open a repo, history or blame in Sublime Merge. Search uses the current Merge window |
| git_review | Inspect status, diffs, branches, conflicts and reflog, or fetch origin |
| safe_checkout | Fetch a named branch, preview divergence and optionally switch with upstream tracking |
| worktrees | List worktrees or add an existing local branch in a new directory |
| conflict_hunks | Review UTF-8 merge markers and choose ours, theirs or both per hunk |
| git_change | Stage one file, choose one side of a merge file, commit staged changes, push or fast-forward |

## Review and recovery

Use absolute repository paths. Checkout preview refreshes the remote ref.
Apply refuses dirty worktrees (including untracked files), unsaved buffers in
the repository, dirty untitled tabs, divergent history and mismatched upstreams.
The editor bridge must respond. Other Git clients can still change the checkout.

A preview does not enforce approval. Configure client confirmation for writes.
Read the buffer again after editing. Save manually before staging.
For per-hunk edits pass the review hash and a choice for every hunk in order.
Inspect and stage separately. Whole-file ours/theirs stages immediately.

Before checkout, merge-file replacement and commits with an existing HEAD,
the server records a local ref under refs/sublime-mcp/recovery/. These refs
preserve committed history only. Conflict edits also copy the original file
under the Git directory in sublime-mcp/. Inspect the returned backup and copy it
back manually if needed. Backups persist until you remove them. List refs with
`git for-each-ref refs/sublime-mcp/recovery/`.

## Trust and testing

Use trusted projects and MCP clients. Tools run with your account permissions,
including normal Git hooks. File paths are not sandboxed. The plugin uses local
request files in %LOCALAPPDATA%/SublimeCodexBridge or ~/.cache/SublimeCodexBridge
and trusts processes with write access there. Buffer text and Git output can
reach your client, so avoid sharing secrets. No HTTP listener is required.

Activate the virtual environment and run `python -m unittest -v`. Set
`SUBLIME_MCP_LIVE=1` with Sublime Text running to include the live MCP test.
Git tests use disposable repositories.

To uninstall, run `codex mcp remove sublime` and remove SublimeCodexBridge.py
from Packages/User.

## Windows assistant

After the Windows setup above, run Install-Assistant.cmd from Explorer.
Keep the checkout and virtual environment in place. The installer creates
StudioAssistant under each application's Packages directory and checks
Codex CLI sign-in. Restart both applications after installation.

Use Ctrl+Alt+Space or search for Codex in the command palette.
In Text, submit a prompt with Enter. The shortcut hides a visible answer
panel. Press again for a follow-up. Use /clear to reset the current
repository's chat. The first selection (up to 15,000 characters), path,
question and recent conversation are sent to Codex. Avoid sensitive text.
Saved files can be inspected in read-only mode. Chat uses a separate
ephemeral CLI request per turn with a scoped MCP review tool.

In Merge, open a trusted Git checkout first. The shortcut starts a floating
window. Ask uses the checkout as context. Status, Diff, Staged and Log
run locally. Safe pull requires confirmation and the running Text bridge.
It fetches origin and uses the existing safe_checkout checks and recovery
ref. It can set an upstream if none exists. Close the window to reset chat.

To uninstall, remove only the StudioAssistant package from each application
via Preferences > Browse Packages. The original bridge stays in User.

### Merge companion tools

Close and reopen the companion after updating. The badge refreshes on launch
and after actions. Green means clean and synchronized, amber means pending
changes or an unavailable comparison, and red means divergence or conflicts.
Fetch origin refreshes origin refs. Other remotes use cached refs.

- Checkout switches a local branch or fetches and fast-forwards an origin
  branch. Keep Sublime Text and the bridge running for checkout and stash
  changes. Unsaved buffers can block these operations.
- Compare shows file changes from the first branch tip to the second.
- Stashes saves tracked and untracked changes, excluding ignored files.
  Restore applies the index and working tree and keeps the stash, including
  after conflicts. Resolve conflicts before retrying.
- Recovery lists saved refs and recent reflog entries. Inspect a commit or
  create a new branch at it. Use Checkout to switch to the recovered branch.
- Pre-push checks the current upstream and outgoing net changes locally for
  whitespace, conflict markers and suspicious filenames. It does not push,
  run tests, or check all commits for sensitive content.
- Commit draft previews staged changes. Generate draft sends the preview
  to Codex. Large diffs are previewed in pages and summarized in multiple
  requests before drafting a single message. It does not create a commit.

The Merge companion refreshes the branch badge and latest live Git report
every 2.5 seconds while visible and idle. Use F5 or Refresh for an immediate
check. Earlier activity, chat and open previews remain snapshots. The
window stays attached to its original repository. Refresh never fetches,
runs AI, or repeats a write operation.
