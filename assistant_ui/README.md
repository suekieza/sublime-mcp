# Sublime Text companion

## Windows setup

After installing the normal Sublime Text integration, use a Windows machine
with WebView2 and Node.js 22. Run these commands from the checkout root.

```powershell
.venv/Scripts/python.exe -m pip install pywebview==6.2.1
npm.cmd --prefix assistant_ui ci
npm.cmd --prefix assistant_ui run build
.venv/Scripts/python.exe scripts/install_assistant.py update-text
```

Press **Ctrl+Alt+Space** in Sublime to open the live assistant. The plugin
starts `assistant_ui/host/companion.py` using the checkout's Python environment
and loads `build/assistant_ui/assistant.html`. Keep these files in place. No
Node process or listening web server runs during chat.

After frontend changes, run `npm.cmd --prefix assistant_ui run build` and
reopen the companion. Changes to the Python host take effect on reopening.
If the Sublime plugin also changed, finish any reviews and close the companion
before running `Update-Assistant-UI.cmd` at the repository root. This rebuilds
the pages when npm and the UI dependencies are available, then updates the plugin.

## Source layout

| Directory | Contents |
| --- | --- |
| `src/` | Live React entry point, typed editor messages, edit review and shared components |
| `manager/` | Assistant Manager dashboard, provider forms and diagnostics |
| `host/` | WebView2 companion, Windows docking, shared window settings and demo launcher |
| `demo/` | Standalone React example, sample editor and scripted replies |
| `tests/` | Browser checks for the assistant, manager and offline demo |

## Assistant Manager

Open **Settings → Open Assistant Manager** or run
`.venv/Scripts/python.exe assistant.py --manager` from the repository root.
Both Text and Merge use the same dashboard. The Python bridge in
`sublime_mcp/manager_dashboard.py` loads `build/assistant_ui/manager.html`
and returns the saved provider to the calling application when you close it.
The native Tk manager remains available without the Windows build.

## Using the companion

Use the paperclip or the shortcut in Sublime to attach the active buffer.
Explain and Review use the selection or the entire buffer when nothing is
selected. Choose Edit to propose changes, then approve or skip each diff.
Send another instruction to build on the approved version. To work on
another file or selection while a review is open, select it in Sublime and
click the paperclip or press **Ctrl+Alt+Space** in Sublime. The chat stays
in Edit mode. Click a filename marked **Pending** to finish its review.
The combined diff updates as you approve more changes. Click
**Apply all approved** when ready, or **Discard all** to abandon the set.
Closing the companion clears unapplied changes. Sublime checks the
source revision and keeps the edits undoable. The provider menu changes the
saved default and starts a new chat. Use Settings to open Assistant Manager
or choose **Help** to open the [project README](https://github.com/suekieza/sublime-mcp/blob/main/README.md)
on GitHub in your default browser.

Docking can resize Sublime's outer window. Floating or closing restores the
original placement if you haven't moved or resized Sublime yourself. When
there is too little space to dock, the assistant floats. Set
`"dock_assistant": false` to start floating or `"desktop_ui": false` to use
native views in `Packages/User/StudioAssistant.sublime-settings`. Close the
companion before switching. Other platforms and installations without the
frontend build or pywebview use the native views.

## Offline preview

The standalone demo runs entirely in memory. It uses a sample Python
file and scripted replies. The provider and model menus only change the displayed
selection. The preview has no connection to Sublime, your files or an AI service.

### Try it

Open `build/assistant_ui/demo.html` in a browser, or double-click
`assistant_ui/Run-Demo.cmd` on Windows. The launcher uses WebView2 when
installed in the project's virtual environment and otherwise opens your browser.

- Widen the window to at least 1140 CSS pixels to see the sample beside the chat.
- Click **Approve**, then **Apply Approved** to update the sample in this chat.
  **Skip** leaves the sample unchanged.
- **New Chat** starts with a fresh copy of the sample. **History** restores each
  chat's draft and review state. Reloading or closing the window clears all chats.
- Press **Ctrl+Enter** to send. Open **Settings** to change the shortcut.
- Choose **More options → Open fresh example** to repeat the initial review.

## Build and test

From this directory, with Node.js 22 and npm available, run

```sh
npm ci
npm run build
npm test
```

The build produces three self-contained HTML files in the repository's `build/assistant_ui`
directory. Tests use installed Microsoft Edge in headless mode. Set
`BROWSER_CHANNEL=chrome` to use an installed Chrome instead.

The demo floats independently and cannot access Sublime.
