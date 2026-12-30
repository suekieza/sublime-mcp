#!/usr/bin/env bash
set -euo pipefail
capture_dir="$PWD/build/ui-captures"
mkdir -p "$capture_dir"
scratch="$RUNNER_TEMP/sublime-ui"
export HOME="$scratch/profile"
export XDG_CONFIG_HOME="$HOME/.config"
export XDG_CACHE_HOME="$HOME/.cache"
export XDG_DATA_HOME="$HOME/.local/share"
export UI_CAPTURE_DIR="$capture_dir"
app="$scratch/sublime_text/sublime_text"
plugin="$XDG_CONFIG_HOME/sublime-text/Packages/StudioAssistant"
user="$XDG_CONFIG_HOME/sublime-text/Packages/User"
mkdir -p "$plugin" "$user" "$scratch/demo"
cp plugins/sublime_text/StudioAssistant.py "$plugin/StudioAssistant.py"
cp scripts/ui_preview_harness.py "$plugin/PreviewHarness.py"
cat > "$user/Preferences.sublime-settings" <<'JSON'
{
    "theme": "Default Dark.sublime-theme",
    "color_scheme": "Packages/Color Scheme - Default/Mariana.sublime-color-scheme",
    "font_size": 13,
    "hot_exit": false,
    "remember_open_files": false,
    "show_minimap": false
}
JSON
cat > "$scratch/demo/client.py" <<'PY'
from pathlib import Path


class MCPClient:
    def __init__(self, provider):
        self.provider = provider

    def chat(self, messages):
        return self.provider.chat(messages)


def apply_edit(file_path, new_content):
    """Write an approved change to the selected file."""
    try:
        with open(file_path, "w", encoding="utf-8") as handle:
            handle.write(new_content)
        return True
    except OSError as exc:
        print("Failed to write: {}".format(exc))
        return False
PY
export UI_CAPTURE_SOURCE="$scratch/demo/client.py"
openbox >"$capture_dir/window-manager.log" 2>&1 &
"$app" -n "$scratch/demo" "$UI_CAPTURE_SOURCE" >"$capture_dir/editor.log" 2>&1 &
app_pid=$!
trap 'kill "$app_pid" 2>/dev/null || true' EXIT
wait_marker() {
  for _ in $(seq 1 45); do
    test -f "$capture_dir/$1" && return 0
    test -f "$capture_dir/harness-error.log" && { cat "$capture_dir/harness-error.log"; cat "$capture_dir/editor.log"; return 1; }
    sleep 1
  done
  cat "$capture_dir/editor.log"
  return 1
}
wait_marker chat.ready
window="$(xdotool search --onlyvisible --name 'Ask Text Assistant.*Sublime Text' | tail -n 1)"
xdotool windowactivate --sync "$window"
wmctrl -i -r "$(printf '0x%x' "$window")" -b add,maximized_vert,maximized_horz
sleep 2
xdotool getwindowgeometry "$window" | tee "$capture_dir/window-geometry.log"
xdotool mousemove 10 970

import -window root "$capture_dir/chat.png"
"$app" --command 'preview_harness {"state":"review"}'
wait_marker review.ready
sleep 2
import -window root "$capture_dir/review.png"
"$app" --command 'preview_harness {"state":"final"}'
wait_marker final.ready
sleep 2
import -window root "$capture_dir/final.png"
test -s "$capture_dir/chat.png" && test -s "$capture_dir/review.png" && test -s "$capture_dir/final.png"
