# Sublime MCP for Windows

Connect Sublime Text and Sublime Merge to an MCP client over stdio. Read an unsaved selection, inspect branch history and preview a checkout before switching branches.

## Tools

| Tool | Purpose |
| --- | --- |
| editor_tabs, editor_open | Find projects and tabs or jump to a line |
| editor_read, editor_replace | Read selections and edit a specific buffer revision |
| editor_command | Run an allowlisted editor action |
| merge_open | Open a repository, file history, blame or search in Sublime Merge |
| git_review | Inspect status, diffs, branches, conflicts and the reflog or fetch origin |
| safe_checkout | Preview tracking, ahead and behind counts, then optionally switch |
| git_change | Stage a file, resolve a merge file by side, commit, push or fast-forward |

## Quick start

Use a trusted checkout on Windows with Git, Python 3.13, Sublime Text 4 and Sublime Merge. Open Sublime Text once before installing the plugin. From the project directory in PowerShell run

```powershell
py -3.13 -m venv .venv
.\.venv\Scripts\python -m pip install -r requirements.txt
Copy-Item SublimeCodexBridge.py "$env:APPDATA/Sublime Text/Packages/User/"
codex mcp add sublime -- "$PWD\.venv\Scripts\python.exe" "$PWD\server.py"
```

Codex starts server.py via stdio using the project Python 3.13 virtual environment. No listening port. Restart Codex after registration. Run .venv\Scripts\python test_server.py for disposable Git tests. Set $env:SUBLIME_MCP_LIVE="1" with Sublime Text running for the live MCP test.

## Examples

- List Sublime Text tabs and read my current selection.
- Open my project in Sublime Merge and review the current diff.
- Preview safe_checkout for feature/demo in my project, then apply if clean and compatible.

Supply absolute repository paths. Search targets the active Merge window. Open the repository first. Editor offsets are zero based. Re-read after every edit. Diagnostic regions depend on the editor plugin keys. Edits stay unsaved. Git sees disk contents only, so save editor changes before switching. Preview fetches the named origin ref. Apply refuses untracked files too. Resolve ours/theirs only during a merge. Commit includes all staged files.

## Installation and trust

Use only with trusted projects. Tools run with your account permissions. The bridge polls a per-user directory under LOCALAPPDATA and trusts local processes with write access there. It can read unsaved buffers. Remove the bridge when no longer needed.

To uninstall, run codex mcp remove sublime and remove SublimeCodexBridge.py from Sublime Text Packages/User.


