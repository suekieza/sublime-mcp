# Studio Assistant

AI development companion for the entire Sublime Ecosystem

Connect Sublime Text, Sublime Merge and Git to an MCP client over stdio.
Preview edits in a read-only diff tab, check unsaved buffers before changing
branches, and resolve individual merge conflicts with a recoverable backup.

**Early release.** Tested on Windows with Python 3.13, Git, Sublime Text 4
and Sublime Merge. macOS and Linux setup is experimental.

## Text Assistant

The optional [desktop companion](assistant_ui/README.md) opens in a separate
window on Windows, macOS and Linux (Ubuntu and Rocky Linux). Without the
desktop build, chat opens in Sublime Text split views.
Choose **Text Assistant: Open Chat** in the
Command Palette or press **Ctrl+Alt+Space** to open it or
attach the active selection. On Windows, **Float** releases the window and **Dock** moves
it back beside Sublime. Select **Edit** before using **Refactor**. Approve or
skip each change. You can send another request before applying. Follow-ups
use the approved version, while your editor still shows the original text.
Click **Apply all approved** to apply the combined diff. Changes stay unsaved.

![Text Assistant design concept with a conversation, provider and model,
selection context, diff approvals and multiline composer](docs/images/assistant-ui-concept.png)

*Design concept. The Windows companion uses a separate WebView2 window.
The native fallback uses split views, minihtml controls and selectable Markdown
and Diff buffers.*

The provider label identifies the configured endpoint. Check the provider
settings before sending code that needs to stay local.

## Assistant Manager

Open **Text Assistant: Manager** from the Sublime Text Command Palette, choose
**Settings → Open Assistant Manager** in the desktop companion, or click
**Manager** in the native Text or Merge assistant. The optional
[dashboard](assistant_ui/README.md) opens in a separate window.
Installations without the desktop build use the native manager.

In **Providers**, choose a provider and model, then select **Save provider**.
Close the window to return to your assistant. Testing a model leaves the
saved provider unchanged. **Diagnostics** checks CLI versions, Codex sign-in,
credential availability, Git, npm and Ollama. A present key still needs a successful API call
to establish that it works.

- **Check updates** queries the public npm registry for detected agent packages.
  Install, Update and Uninstall require npm and confirmation. They affect global
  npm packages. For standalone installations use the original installer to
  remove or upgrade the CLI.
- **Test Model** sends synthetic prompts through the selected route.
  This can incur API charges. **Test local model** checks the selected Ollama
  tag without changing the active profile. Checks cover chat, an exact JSON
  edit and a commit subject. The Ollama test also asks for a synthetic tool
  call without executing it. Compare up to three runs per model while the
  manager stays open. A passing sample does not guarantee every future result.
- **Download Model** asks for an Ollama tag and confirms the download. The
  status line reports progress. The dashboard refreshes the list on completion.
- **Logs** shows activity for this session. **Updates** shows the most recent
  npm check. **Clear** clears the current report without changing the installation.

### Privacy And Permissions

**Apply privacy** saves a shared preference for Text and Merge. **Cloud allowed**
retains the existing explicit destination by default. A failed request never
switches providers. **Ask before sharing** shows the outgoing prompt, source
and conversation context for each inference request. This can mean several
confirmations for a large edit or commit draft. **Local only** requires the
loopback Ollama service and rejects obvious cloud tags, remote model metadata
and unknown model details. Use a trusted local server. These checks cannot
enforce network isolation of another process.

The built-in secret check blocks common token and private key patterns in
outgoing context outside Local only mode. It can miss sensitive information
or flag examples. Review attachments before sending. Environment variables take
precedence for provider credentials. On Windows, **API Credentials → Set Key**
saves a key for a built-in provider in Windows Credential Manager. Use **Edit Key**
to replace or remove it. On macOS and Linux, **Details** shows which environment
variable to set before launching Sublime. Compatible endpoints use only their own environment
variable. Saved key values are never sent back to the dashboard.

| Mode | What the assistant can do |
| --- | --- |
| Read-only | Answer questions and explain attached text. |
| Plan | Draft a checklist. Modify or cancel it, or approve it to prepare an editable request. Sending that request still requires diff review. |
| Edit with approval | Propose literal replacements for the selected scope. |
| Agent | Collect explicitly named Git reports after confirmation, then ask the selected model about the results. |

In Agent mode, try `Review @git:diff and @git:staged alongside @README.md`.
The other reports are `@git:status`, `@git:branches`, `@git:log` and
`@git:conflicts`. The built-in agent calls the existing read-only Git review
functions. It does not run model-generated commands or stage files.

### File references and chat history

Use `@providers.py`, `@sublime_mcp/assistant.py#L120-180` or
`@"docs/file name.md"#L3`. Paths are relative to the Git root. A basename
must be unique unless it names a file at the repository root. Use tracked
source files. The current window's live text takes priority over disk.
Requests accept eight references and 60,000 characters total. References are
read-only context, including when repeated across a batch.

**History** offers **Resume** for prior chats and **Rewind last turn** for
the current one. Both create a new conversation in read-only mode. Resume
asks before reusing prior turns with the current destination. Rewind restores
the last prompt for editing and leaves applied file changes alone.

## Choosing an AI provider

Press **Ctrl+Alt+Space** in Sublime Text. Click **Provider** or **Model**
above the conversation. The options appear in the composer. Choose an
installed Ollama model, enter a model ID and press **Ctrl+Enter**, or choose
**CLI default** for Codex. **Cancel** restores your draft. The controls, conversation and composer
occupy three independently resizable groups. Scroll the conversation to read
long replies while the provider and attachment remain visible.

Changing the destination saves the default and starts a fresh conversation.
Other open sessions keep their previous destination. **History** shows the
current conversation and up to five earlier chats, newest first. New chats start without prior context unless you explicitly resume a conversation.

By default, history lasts until the session is evicted, the plugin reloads
or Sublime closes. In a file-backed workspace, click **Local history · Off**
in History to enable local storage. After confirmation, Assistant keeps up
to six recent conversations in a plain-text JSON file under
~/.sublime-assistant/history, keyed by the workspace path. Sent messages
and responses may contain code. Unsent drafts stay in memory. Click
**Local history · On** to disable storage and confirm deletion of the
workspace's saved copy. Untitled buffers keep separate in-memory sessions.

In Merge Assistant, open **Assistant Manager** using the gear, then save a
provider. In the native fallback, use the AI button and choose **Use provider**.

- **Codex** is the initial default. It uses the CLI and read-only review tools.
- **Ollama** lists models from the local server on port 11434. Start Ollama
  first and select an installed model such as `qwen3:4b`. Use a local model
  for offline work. Ollama cloud models can send requests off the machine.
- **Claude Code**, **Pi** and **OpenCode** require separate local CLIs.
  The adapters request text in a temporary directory with tools disabled.
  Claude Code uses bare print mode. Pi disables extensions, MCP and context
  files. OpenCode requires the v2 permission format and an explicit
  `provider/model` ID. It runs standalone with an isolated configuration
  and a deny-all policy. Configure credentials appropriate to each CLI.
  CLI flags and supported models vary by version. In the model picker,
  Codex, Claude Code and Pi offer optional low, medium and high effort.
- **Anthropic**, **Gemini** and **OpenRouter** use `ANTHROPIC_API_KEY`,
  `GEMINI_API_KEY` and `OPENROUTER_API_KEY` respectively. Use **Discover models**
  to request a catalog from the selected service. Choose a chat-capable model.
- **OpenAI** uses Chat Completions. Set `OPENAI_API_KEY` in the app's
  environment, restart it and enter your API model name.
- **Compatible** accepts an OpenAI-compatible Chat Completions base URL
  and model ID. For example, use `http://127.0.0.1:1234/v1` for a local
  server. Remote servers require HTTPS. Enable authentication only for a
  trusted endpoint and set `SUBLIME_ASSISTANT_API_KEY` in the environment.

API keys stay out of the saved settings in `~/.sublime-assistant/provider.json`.
Assistant sends the question, recent conversation and attached context to the
selected service. For the HTTP providers, use a selection or Explain, Review
or Refactor to supply code. These providers cannot call MCP tools. In the native Merge fallback,
tick **Git status** to include branch and modified filenames in chat.
Commit drafts send the previewed staged changes. Edit proposals require
valid JSON and still go through review and approval. A failed request never
switches providers automatically.

## Install

To skip Codex registration and login even if its CLI is present, use
`.\Install-Assistant.cmd install --no-codex` on Windows or
`sh Install-Assistant.sh install --no-codex` on macOS and Linux.

### Windows

Install Git for Windows, Sublime Text 4 and Sublime Merge. For Codex,
install the Codex CLI with codex.exe on PATH or in its per-user location. Open both
Sublime apps once, then close them. Clone the repo or extract the ZIP into
a permanent writable folder. Double-click **Install-Assistant.cmd**, select
**Install** and follow the Codex sign-in prompt if present. Restart both apps and
use Ctrl+Alt+Space. Each user signs in with their own account.

The launcher reuses an existing Python 3.11+ installation with pip, venv
and Tcl/Tk. Set `$env:PYTHON` to the full path of a Python executable in
PowerShell to select it explicitly for setup. If no compatible Python is
found automatically, Windows offers to install Python 3.13 through WinGet.
The installer creates a private .venv, installs pinned packages
with pip, configures both plugins and the bridge, and registers the sublime
MCP server. No global pip packages are needed.

Run the launcher again to choose an operation or use the command line.

| Command | Result |
| --- | --- |
| `.\Install-Assistant.cmd install` | Set up this checkout for the current Windows user. |
| `.\Install-Assistant.cmd update` | Apply files and pinned dependencies from this checkout after pulling updates. |
| `.\Install-Assistant.cmd repair` | Reinstall packages, restore missing files and check registration. Close the companion and stop active MCP sessions first. |
| `.\Install-Assistant.cmd diagnostics` | Check Git, Python, packages, sign-in, plugin files and MCP configuration without installing. |
| `.\Install-Assistant.cmd uninstall` | Remove unchanged installer-owned files and the registration it created. Keep existing files, local edits, the checkout, .venv and login. |

Ownership is recorded under %APPDATA%/StudioAssistant/install.json.
The installer preserves conflicting files and unrelated registrations.
Back up customizations before resolving a conflict. Standard Windows package
directories are required. Portable Sublime installations need manual setup.

For offline pip installation, place matching wheels in a **wheelhouse**
directory next to the launcher. When present, this directory is the only
pip source. On a connected Windows PC with the same Python version and
architecture, prepare it with the following command. The bundled Windows
x64 archive targets CPython 3.13. For a different Python version, use the
source ZIP and change the version in the download command to match.

```powershell
py -3.13 -m pip download --only-binary=:all: -r requirements.txt -d wheelhouse
```

Distribute the source and wheels together. Exclude .venv, build, .git,
personal settings and credentials. Python bootstrap and remote AI providers may require network access.

### macOS and Linux

Install Git, Sublime Text 4 and Sublime Merge. Codex CLI is optional. Use Python 3.11+
with venv, pip and Tk support. On Linux the GUI requires a graphical session.
Run these commands from the permanent source directory, as your normal user.

```sh
python3 -c 'import tkinter, venv'
sh Install-Assistant.sh install
```

Use `PYTHON=/path/to/python3 sh Install-Assistant.sh install` to choose
an interpreter. The same launcher supports update, repair, diagnostics
and uninstall. To register without interactive login, add `--no-login`.
For the Codex provider, sign in with `codex login`.

The installer writes both Sublime packages under ~/Library/Application Support
on macOS or the XDG configuration directory on Linux. Restart both apps and
search the command palette for Assistant. macOS uses Control+Option+Space.
If a system shortcut intercepts the keys, use the command palette.

For the floating Text Assistant and Manager dashboard, follow the
[macOS and Linux desktop setup](assistant_ui/README.md#macos-and-linux).
Desktop apps need access to Git and any selected provider credentials.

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

## Repository layout

| Location | Purpose |
| --- | --- |
| [`assistant_ui/`](assistant_ui/README.md) | React assistant and manager, desktop hosts, offline demo and UI tests |
| `plugins/sublime_text/` | Sublime Text bridge and chat plugin copied during setup |
| `sublime_mcp/` | MCP server, read-only review server, providers, workspace tools and Merge modules |
| `scripts/` | Installer, packaging, native UI capture and integration checks |
| `tests/` | Python tests for the backend, plugins, installer and desktop integration |
| `docs/images/` | Design reference used in this guide |
| `build/` | Generated UI pages, captures, archives and logs, excluded from Git |

Keep `assistant.py` and `server.py` at the root. Installed commands refer
to these launchers by absolute path. The implementation lives in the
Python package. The installer generates Merge commands and shortcuts.

Run `python scripts/build_release.py` for a source ZIP. The archives include
the UI sources and lockfile. Follow the [desktop setup](assistant_ui/README.md)
to build the optional desktop companion after extraction. To include offline
dependencies, prepare the Windows x64 wheels as described above and run
`python scripts/build_release.py --wheelhouse wheelhouse`.

## Trust and testing

Use trusted projects and MCP clients. Tools run with your account permissions,
including normal Git hooks. File paths are not sandboxed. The plugin uses local
request files in %LOCALAPPDATA%/SublimeCodexBridge or ~/.cache/SublimeCodexBridge
and trusts processes with write access there. Buffer text and Git output can
reach your client, so avoid sharing secrets. No HTTP listener is required.

Run `python -m scripts.check_install` with Python 3.11+, Git, Codex CLI and
a desktop display to test a fresh copy in a temporary profile. Use
`xvfb-run -a python3 -m scripts.check_install` on headless Linux.
This installs dependencies from the package index, registers MCP, runs the
tests, repairs a missing plugin and uninstalls. It skips account login and
live Sublime automation. The workflow uses disposable hosted runners.

Activate the virtual environment and run `python -m unittest -v`. Set
`SUBLIME_MCP_LIVE=1` with Sublime Text running to include the live MCP test.
Git tests use disposable repositories.

For manual installations only, remove the registration with
`codex mcp remove sublime` and remove SublimeCodexBridge.py from Packages/User.

## Desktop assistant

Keep the installed checkout and virtual environment in place.
Use Ctrl+Alt+Space or search for Assistant in the command palette.
With the native fallback in Text, the Assistant opens beside your code with a separate multiline
composer. The right-hand workspace starts at 40% of the editor width and can
be resized. The controls adapt to the active color scheme. Enter inserts a line. Send with Ctrl+Enter (also Cmd+Enter on
macOS) or click Send. Select code and press Ctrl+Alt+Space from the editor
to attach a fresh selection. From the chat the same shortcut closes all three
panes and restores the prior layout. Drafts and messages stay in memory
per window and repository. Untitled buffers have separate conversations.
**+ New chat** starts a numbered conversation and focuses the blank composer.
The file, provider, model and mode stay selected. Previous turns and unsent
drafts are available in **History** for the last five nonempty chats.
Stop or close the chat to cancel a request.
The default timeout is 300 seconds. Override `request_timeout_seconds` in
Packages/User/StudioAssistant.sublime-settings. The assistant retains up to
40 messages per conversation, sends recent complete turns up to 12,000
characters and drops failed turns from subsequent prompts.

Explain, Review and Refactor immediately send the current editor selection
or, without a selection, the full buffer including unsaved edits. Large
buffers are summarized in sections. Nonempty selections share a 15,000
character budget. Selections refresh on submit. If the selection disappears,
reattach the file before sending to avoid accidentally sharing the full buffer.
Ordinary prompts include the path and selected text. Avoid sensitive data.
Copy reply copies the latest response.
To refresh just the Text plugin on an existing installation, run the following
from the repository root. Use `.\Install-Assistant.cmd update-text` on Windows or
`sh Install-Assistant.sh update-text` on macOS and Linux.

### Reviewing proposed edits

Each approval stays in memory until you apply or discard the changes. After
reviewing all proposed changes in a request, type another instruction and
press **Ctrl+Enter** to build on the approved text. Each new diff shows what
the latest request would change. The combined diff compares all approved
changes with the original. Skipping a new change keeps earlier approvals.

Follow-ups keep the original edit scope until you attach something else.
In the desktop companion, switch tabs or select another passage in Sublime
and click the **paperclip** (or press **Ctrl+Alt+Space** in Sublime). You can
do this while earlier edits still need review. Click a filename marked
**Pending** to return to its diff. Finish all reviews, then click **Apply all
approved** once. You can undo the edits in each tab separately.
Finish the review before switching providers. **Discard all** drops the
entire set. Closing the assistant also clears unapplied approvals.

The panel starts in **Read-only**. Click **Edit with approval** to change
mode for the attached source. Attaching a source outside a review resets the mode.
In edit mode, type a request and click **Propose edits**, or use Refactor.
Explain and Review still answer without proposing edits.

Click **Scope** to cycle through **Auto**, **Selection**, **File**, **Folder**
and **Repository**. Explicit scopes take priority. In Auto, requests like
“add Google style docstrings to this whole repo” or “refactor this folder”
use the corresponding multi-file scope even with text selected.

#### Folder and repository review

Folder starts at the attached file's directory and includes subdirectories.
Repository starts at the Git root. Assistant lists tracked source files and asks
for confirmation before sending their content to the selected provider. Python
and docstring requests target .py, .pyi and .pyw files. Other requests use the
source extensions in SOURCE_EXTENSIONS. Untracked files, symbolic links and
common virtual environment folders are excluded.

Each file is a separate request with its own timeout and no previous chat
history. The plugin uses current-window drafts when available. Binary, non-UTF-8,
unavailable or oversized inputs (over 250,000 characters) are skipped or
reported as failures. **Stop** cancels generation without applying changes.

1. Read each file diff and choose **Approve file** or **Skip file**.
2. Review the combined diff and click **Apply all approved**.
3. Check the outcome report. Each approved file opens in Sublime. Stale
   buffers are rejected individually. Use Undo per file and save when ready.

#### Single-file review

In Auto, one selection limits proposed changes to that text. With no selection
the entire buffer is supplied, including unsaved changes. **File** ignores
selections. **Selection** requires exactly one nonempty region.

1. Inspect the proposed-edit summary and each syntax-highlighted diff.
   The review controls show the current change number and approved/skipped
   totals. Choose **Approve** or **Skip**. Neither changes the buffer.
2. Check the target file and combined diff, then click **Apply approved**
   (or **Apply all approved** for multiple approvals in the companion).
3. Use Undo in the source tab to reverse the batch. Save normally when ready.

**Discard all** cancels the preview. Any intervening edit, rename or closed
source invalidates it. The CLI still uses its read-only sandbox. The plugin
applies only approved literal replacements in one Sublime Text command.
It never invokes Save, Git staging or commit. Your editor's auto-save
preferences still apply.

### Merge Assistant

Open a trusted checkout in Sublime Merge. With the [desktop UI](assistant_ui/README.md)
built, **Ctrl+Alt+Space** opens **Branch**. To add the new menu entries to an
existing installation, run `Update-Merge-Assistant.cmd` on Windows or
`.venv/bin/python scripts/install_assistant.py update-merge` on macOS or Linux.

- Right-click a branch and choose **Assistant: Inspect Branch** to compare it
  with the current checkout without switching. Click either commit count to
  see up to 30 commits unique to that side. The panel shows conflicts, active
  Git operations and staged, unstaged and untracked files. It refreshes from
  local refs automatically or with F5. Fetch in Merge to update remote refs.
- Open **Merge conflicts** to see unresolved files in this checkout. Select
  a file to preview both sides of each conflict and the line where it starts.
  The preview reads saved files locally. **Open in Merge** returns to the
  repository for resolution and staging. The list refreshes as you work.
- Stage files or hunks in Merge. Open the arrow beside **Commit** and choose
  **Assistant: Draft Commit Message**, or open **Commit draft** in the panel.
  Check the diff and provider before choosing **Generate draft**. Large diffs
  are sent in pages. The assistant rechecks the staged changes before sending.
  Edit the message, choose **Copy message**, then focus Merge, press **Ctrl+9**
  (**Cmd+9** on macOS) and paste. The assistant never commits. Uncopied edits
  stay in the window until you close it.

### Native Merge fallback

Without the desktop UI, the shortcut starts a floating
window. Ask uses the checkout as context. Status, Diff, Staged and Log
run locally. Safe pull requires confirmation and the running Text bridge.
It fetches origin and uses the existing safe_checkout checks and recovery
ref. It can set an upstream if none exists. Close the window to reset chat.

#### Native companion tools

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
  to the selected provider. Large diffs are previewed in pages and summarized in multiple
  requests before drafting a single message. It does not create a commit.

The Merge companion refreshes the branch badge and latest live Git report
every 2.5 seconds while visible and idle. Use F5 or Refresh for an immediate
check. Earlier activity, chat and open previews remain snapshots. The
window stays attached to its original repository. Refresh never fetches,
runs AI, or repeats a write operation.

### Sublime Text UI smoke test

After updating the Text plugin and restarting Sublime Text:

1. Open a disposable file, select a few lines, then open Assistant. Check
   the layout, line-range context, provider/model label and theme contrast.
2. Select your configured provider. In Read-only mode, try Explain, Review,
   a multiline prompt and Copy reply; cancel a request with Stop.
3. Switch to Edit with approval, request a small refactor and check the
   proposed diff. Approve one change and skip another, confirm the combined
   preview before applying, then undo the edit in the source tab.
4. Verify Discard all and a stale source revision leave the buffer unchanged.
   Close Assistant and check that the original editor groups are restored.
5. Try a narrow window and both a dark and a light color scheme.

The automated UI tests exercise state, markup and action dispatch with mocked
Sublime APIs; they do not replace this live rendering check.

## Python quality checks

Use Python 3.11+ in a development virtual environment. From the repository root run

```sh
python -m pip install -r requirements.txt -r requirements-dev.txt
python -m black --check .
python -m pylint assistant.py server.py plugins/sublime_text/StudioAssistant.py plugins/sublime_text/SublimeCodexBridge.py scripts sublime_mcp tests
python -m unittest discover
```

The [assistant workflow](.github/workflows/assistants.yml) runs on pushes,
pull requests and manual dispatch. It runs Python tests, builds and tests the
React pages, then opens both desktop windows with offline data on Ubuntu 24.04,
Rocky Linux 9 (container), macOS and Windows. Linux uses offscreen Qt.
It does not require Sublime, provider accounts or API keys.

Run `python -m black .` to apply formatting. CI also tests clean installs on
Windows, Ubuntu and macOS with Python 3.11 through 3.14 on pull requests
and pushes to main. Formatting and lint checks run on Python 3.13. Pylint requires at least 9.5/10
and fails on errors or fatal diagnostics regardless of score.

## Live provider checks

The [provider workflow](.github/workflows/provider-vm.yml) runs synthetic prompts
against Ollama and its OpenAI-compatible route for each model. The required
integration step checks discovery, chat responses, the edit schema and draft
delivery. Offline tests also check the prompts, endpoints and response parsing.

The quality step scores the same replies without asking the model again.
Wrong arithmetic, an incorrect replacement or a draft missing the expected
color appears in the job summary as a **MISS** and produces a warning.
Transport errors and malformed responses still fail the job.

With Ollama running and the model installed, run both checks locally with
`python -m scripts.check_providers llama3.2:1b`. Exit code 0 means both passed.
Exit code 3 means the integration worked and at least one quality check missed.
To inspect the synthetic replies, add `--save-replies replies.json` and then
run `python -m scripts.check_providers llama3.2:1b --score-replies replies.json`.

## Protecting private data

Keep local credentials and logs out of commits. Share the release ZIPs
instead of copying the entire checkout. Use your GitHub no-reply email
for commits if you want to keep your email address private.

For a new clone using the default Git hooks directory, review
`.githooks/pre-push` and install it from Git Bash or a Unix shell.
If a pre-push hook already exists, integrate the checks with it first.

```sh
hook=$(git rev-parse --git-path hooks/pre-push)
test -e "$hook" || (cp .githooks/pre-push "$hook" && chmod +x "$hook")
```

The hook checks outgoing commits for sensitive filenames, common credential
patterns and private paths. It also runs Gitleaks when available on PATH.
Refresh the installed copy after reviewing changes to the hook.
GitHub Actions runs a separate full-history Gitleaks scan on pushes and
pull requests. CI runs after upload, so check sensitive changes locally first.

## Building the Text package

Build the [desktop pages](assistant_ui/README.md) first. Run
`python -m scripts.build_package` to create `build/StudioAssistant.sublime-package`.
This is a local preview until the public channel accepts a submission.
Place the archive in Sublime Text's Installed Packages folder in a clean
profile. Loose plugin files override the archive.

Choose **Text Assistant: Set Up** in the Command Palette to create a private
backend from the bundled sources or connect a trusted existing installation.
Merge menus and the MCP editor bridge are separate opt-in steps.
See the [package guide](package_control/README.md) and
[release checklist](docs/package-control.md).

## License

StudioAssistant is distributed under the [MIT License](LICENSE).
The desktop package includes third-party notices for its bundled UI dependencies.
See the [dependency review](docs/dependency-licenses.md) for the separate
Python, platform and offline distribution terms.
