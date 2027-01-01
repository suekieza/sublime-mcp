# StudioAssistant

Review a selection, ask about code and preview proposed edits in Sublime Text 4.
The optional Sublime Merge companion inspects branches, previews conflicts
and drafts a commit message from staged changes. The companion leaves the
actual commit and conflict resolution to you.

[Text Assistant design preview](https://github.com/suekieza/sublime-mcp/blob/main/docs/images/assistant-ui-concept.png) ·
[Merge conflicts screenshot](https://github.com/suekieza/sublime-mcp/blob/main/docs/images/merge-conflicts.png)

## First run

1. Install Git and Python 3.11+ with Tk and venv. Start Sublime Text with
   Git and Python on PATH. Windows can use the Python launcher.
2. In the Command Palette, choose **Text Assistant: Set Up**. Choose the
   desktop UI or the native UI. Confirm to create a private Python environment
   under `~/.sublime-assistant/backends`. Setup runs the bundled installer
   and pip downloads dependencies from your configured package index.
   No checkout, Node.js or separate UI build is required.
3. Choose **Choose provider in Assistant Manager**, select your provider and
   model, and save it. Configure local models or sign in to your selected
   service separately. Review the privacy setting before sending any code.
4. Open **Text Assistant: Open Chat**. Use Ctrl+Enter in the composer to send.

Desktop mode uses WebView2 on Windows, WebKit on macOS and Qt on Linux.
If desktop dependencies are unavailable, choose native setup instead.
For an existing installation, choose **Connect an existing backend** and
select the trusted directory containing `assistant.py` and its prepared
`.venv`. Close any running chat before switching. Loose installations in
`Packages/StudioAssistant` override this package. Remove the loose copy
using its original installer before migrating.

## Optional integrations

Run **Text Assistant: Set Up** again after connecting.

- **Enable or update Sublime Merge** installs the command palette entries,
  Commit and branch menus, and Ctrl+Alt+Space in Merge. Reopen Merge
  and try that shortcut in a trusted checkout.
- **Enable or update the MCP editor bridge** installs a separate local
  bridge in Sublime Text's User package. Enable this only if you trust local
  processes to read and edit buffers. For an MCP client, use the backend's
  `.venv/Scripts/python.exe` on Windows or `.venv/bin/python` elsewhere
  with the absolute path to `server.py` as its argument. The wizard does
  not register external clients or sign in for you.

To bind a shortcut to chat in Sublime Text, add the following entry to your
user key bindings if that combination is free.

```json
{ "keys": ["ctrl+alt+space"], "command": "studio_assistant" }
```

## Updates and removal

Package Control updates the frontend. To use a newer bundled backend,
repeat setup, then re-enable any optional integrations. Previous private
environments are retained until you remove them. The active path is in
**Preferences: StudioAssistant Settings** under `root`.

Before removing the package, remove optional integrations you installed.
Run the backend's Python with `scripts/install_assistant.py uninstall`
from its root to remove installer-managed integrations. This also removes
other unchanged files and any Codex registration managed by the same
installer, so review your installation first. Remove StudioAssistant with
Package Control. Private environments, provider settings and credentials
are retained separately.

See the [source and usage guide](https://github.com/suekieza/sublime-mcp)
for platform details, provider setup and troubleshooting.

## License

[MIT](LICENSE). The package contains `THIRD-PARTY-NOTICES.txt` for the UI
and `DEPENDENCIES.md` for the Python and platform dependency review.
