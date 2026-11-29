#!/usr/bin/env bash
# Removes Clipboard History. Pass --purge to also delete your saved history.
set -uo pipefail

BIN="$HOME/.local/bin"
KEY_PATH="/org/gnome/settings-daemon/plugins/media-keys/custom-keybindings/clipboard-history/"

pkill -f "$BIN/clipboard-history" 2>/dev/null || true

rm -f "$BIN/clipboard-history" "$BIN/clipboard-history-toggle" "$BIN/clipboard-history-service" \
      "$HOME/.local/share/applications/clipboard-history.desktop" \
      "$HOME/.config/autostart/clipboard-history.desktop"

if command -v gsettings >/dev/null && gsettings list-schemas | grep -qx org.gnome.settings-daemon.plugins.media-keys; then
    python3 - "$KEY_PATH" <<'PY'
import ast, subprocess, sys
schema = "org.gnome.settings-daemon.plugins.media-keys"
current = subprocess.check_output(["gsettings", "get", schema, "custom-keybindings"], text=True).strip()
if current.startswith("@as"):
    current = current[3:].strip()
paths = [p for p in ast.literal_eval(current) if p != sys.argv[1]]
subprocess.check_call(["gsettings", "set", schema, "custom-keybindings", str(paths) if paths else "@as []"])
PY
    gsettings reset-recursively "org.gnome.settings-daemon.plugins.media-keys.custom-keybinding:$KEY_PATH" 2>/dev/null || true
    gsettings reset org.gnome.shell.keybindings toggle-message-tray 2>/dev/null || true
fi

if [ "${1:-}" = "--purge" ]; then
    rm -rf "$HOME/.local/share/clipboard-history" "$HOME/.config/clipboard-history"
    echo "Removed, including saved history."
else
    echo "Removed. Your history is still in ~/.local/share/clipboard-history (use --purge to delete it)."
fi
