# Text Assistant, Merge Assistant and Assistant Manager

Install the [Sublime integration](../README.md#install) first. The
optional desktop windows use the checkout's Python environment and Node.js 22
for the frontend build. Run the setup commands from the repository root.

| System | Desktop renderer | Text Assistant window |
| --- | --- | --- |
| Windows | Microsoft Edge WebView2 | Docked or floating |
| macOS | Cocoa and WebKit | Floating |
| Ubuntu and Rocky Linux | Qt WebEngine through PySide6 | Floating |

## Windows setup

Install the WebView2 runtime if it is missing.

```powershell
.venv/Scripts/python.exe -m pip install -r assistant_ui/requirements.txt
npm.cmd --prefix assistant_ui ci
npm.cmd --prefix assistant_ui run build
.venv/Scripts/python.exe scripts/install_assistant.py update-text
.venv/Scripts/python.exe scripts/install_assistant.py update-merge
```

## macOS and Linux

Use a graphical desktop. On Linux the Qt wheels also need system libraries
for the display server, OpenGL and audio. For an X11 desktop, install any
missing dependencies with the command for your distribution.

```sh
# Ubuntu 24.04
sudo apt install libxkbfile1 libxcb-cursor0 libxcb-icccm4 libxcb-keysyms1 libxcb-shape0 \
  libxkbcommon-x11-0 libgl1 libegl1 libopengl0 libnss3 libasound2t64

# Rocky Linux 9
sudo dnf install libxkbfile xcb-util-cursor xcb-util-wm xcb-util-keysyms \
  libxkbcommon-x11 libglvnd-glx libglvnd-egl libglvnd-opengl nss alsa-lib
```

On macOS or Linux, install the optional renderer and build the desktop pages.

```sh
.venv/bin/python -m pip install -r assistant_ui/requirements.txt
npm --prefix assistant_ui ci
npm --prefix assistant_ui run build
.venv/bin/python scripts/install_assistant.py update-text
.venv/bin/python scripts/install_assistant.py update-merge
```

## Launch and update

In Sublime Merge, **Ctrl+Alt+Space** opens the current branch in Merge Assistant.
Use the arrow next to Commit to draft a message or right-click a branch to inspect it.
The companion loads `build/assistant_ui/merge.html` from the same build as Manager.
On Windows, `Update-Merge-Assistant.cmd` installs just the Merge menus and shortcuts.

Press **Ctrl+Alt+Space** (**Control+Option+Space** on macOS) in Sublime. The plugin
starts `assistant_ui/host/companion.py` using the checkout's Python environment
and loads `build/assistant_ui/assistant.html`. Keep these files in place. No
Node process or listening web server runs during chat.

After frontend changes, run `npm --prefix assistant_ui run build` and
reopen the companion. Changes to the Python host take effect on reopening.
If the Sublime plugin also changed, finish any reviews and close the companion
before running the platform's `update-text` command again. On Windows,
`Update-Assistant-UI.cmd` combines both steps when npm and the UI dependencies
are available.

## Source layout

| Directory | Contents |
| --- | --- |
| `src/` | Live React entry point, typed editor messages, edit review and shared components |
| `manager/` | Assistant Manager dashboard, provider forms and diagnostics |
| `merge/` | Branch inspection and the staged commit message editor |
| `host/` | pywebview companion, Windows docking, shared window settings and demo launcher |
| `demo/` | Standalone React example, sample editor and scripted replies |
| `tests/` | Browser checks for the desktop pages and offline demo, plus desktop smoke tests |

## Assistant Manager

Open **Settings → Open Assistant Manager** or activate the virtual environment
and run `python assistant.py --manager` from the repository root.
Both Text and Merge use the same dashboard. The Python bridge in
`sublime_mcp/manager_dashboard.py` loads `build/assistant_ui/manager.html`
and returns the saved provider to the calling application when you close it.
The native Tk manager remains available without the desktop build.
On Linux and macOS use **API Credentials → Details** to find the environment
variable for each provider. Saving keys in Credential Manager requires Windows.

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

On Windows, docking can resize Sublime's outer window. Floating or closing restores the
original placement if you haven't moved or resized Sublime yourself. When
there is too little space to dock, the assistant floats. Set
`"dock_assistant": false` to start floating or `"desktop_ui": false` to use
native views in `Packages/User/StudioAssistant.sublime-settings`. Close the
companion before switching. Installations without the frontend build or
the optional renderer use the native views.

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
directory. Tests default to headless Microsoft Edge. For Linux or macOS, use
`npx --no-install playwright-core install chromium --no-shell` and
`BROWSER_CHANNEL=chromium npm test`. An installed Chrome also works with
`BROWSER_CHANNEL=chrome`.

To check the desktop renderers, activate the virtual environment and run
`python -m assistant_ui.tests.smoke` from the repository root after building.
Each window opens with offline data and closes after the rendered heading
reaches Python through the bridge.

The demo floats independently and cannot access Sublime.
