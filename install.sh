#!/usr/bin/env bash
# Installs Clipboard History for the current user and binds it to Super+V.
set -euo pipefail

SRC="$(cd "$(dirname "$0")" && pwd)"
BIN="$HOME/.local/bin"
APPS="$HOME/.local/share/applications"
AUTOSTART="$HOME/.config/autostart"
KEY_PATH="/org/gnome/settings-daemon/plugins/media-keys/custom-keybindings/clipboard-history/"

echo "==> Checking dependencies"
missing=()
python3 -c 'import gi; gi.require_version("Gtk", "3.0"); from gi.repository import Gtk' \
    >/dev/null 2>&1 || missing+=(python3-gi gir1.2-gtk-3.0)
command -v xdotool >/dev/null || missing+=(xdotool)
if [ ${#missing[@]} -gt 0 ]; then
    echo "    installing: ${missing[*]}"
    sudo apt-get install -y "${missing[@]}"
fi

echo "==> Installing files"
install -Dm755 "$SRC/clipboard_history.py" "$BIN/clipboard-history"
install -Dm755 "$SRC/clipboard-history-toggle" "$BIN/clipboard-history-toggle"

# Login launcher: restarts the service if it ever crashes. Exit code 0 means
# "quit on purpose" (menu -> Quit, --quit, or already running), so stop then.
cat > "$BIN/clipboard-history-service" <<EOF
#!/bin/sh
while true; do
    "$BIN/clipboard-history" && exit 0
    sleep 3
done
EOF
chmod 755 "$BIN/clipboard-history-service"

mkdir -p "$APPS" "$AUTOSTART"
cat > "$APPS/clipboard-history.desktop" <<EOF
[Desktop Entry]
Type=Application
Name=Clipboard History
Comment=Windows-style clipboard history (Super+V)
Exec=$BIN/clipboard-history-toggle
Icon=edit-paste
Terminal=false
Categories=Utility;
EOF

cat > "$AUTOSTART/clipboard-history.desktop" <<EOF
[Desktop Entry]
Type=Application
Name=Clipboard History
Comment=Records clipboard history in the background (Super+V)
Exec=$BIN/clipboard-history-service
Icon=edit-paste
Terminal=false
X-GNOME-Autostart-enabled=true
X-GNOME-Autostart-Delay=2
EOF

if command -v gsettings >/dev/null && gsettings list-schemas | grep -qx org.gnome.settings-daemon.plugins.media-keys; then
    echo "==> Binding Super+V"
    # GNOME uses Super+V for the notification list; move that to Super+M only.
    if gsettings list-keys org.gnome.shell.keybindings 2>/dev/null | grep -qx toggle-message-tray; then
        gsettings set org.gnome.shell.keybindings toggle-message-tray "['<Super>m']"
    fi
    python3 - "$KEY_PATH" <<'PY'
import ast, subprocess, sys
schema = "org.gnome.settings-daemon.plugins.media-keys"
current = subprocess.check_output(["gsettings", "get", schema, "custom-keybindings"], text=True).strip()
if current.startswith("@as"):
    current = current[3:].strip()
paths = ast.literal_eval(current)
if sys.argv[1] not in paths:
    paths.append(sys.argv[1])
    subprocess.check_call(["gsettings", "set", schema, "custom-keybindings", str(paths)])
PY
    KB="org.gnome.settings-daemon.plugins.media-keys.custom-keybinding:$KEY_PATH"
    gsettings set "$KB" name "Clipboard History"
    gsettings set "$KB" command "$BIN/clipboard-history-toggle"
    gsettings set "$KB" binding "<Super>v"
else
    echo "!! Not GNOME: add a keyboard shortcut for '$BIN/clipboard-history-toggle' yourself."
fi

echo "==> Starting the service"
pkill -f "$BIN/clipboard-history" >/dev/null 2>&1 || true
sleep 1
setsid nohup "$BIN/clipboard-history-service" >/dev/null 2>&1 < /dev/null &

echo
echo "Done. Copy some things, then press Super+V."
if [ "${XDG_SESSION_TYPE:-}" = "wayland" ] && ! command -v ydotool >/dev/null; then
    echo "Note: you are on Wayland. Picking an item copies it; press Ctrl+V to paste."
    echo "      (Automatic paste needs ydotool, or log in with 'Ubuntu on Xorg'. See README.)"
fi
