# Clipboard History for Ubuntu

This works like the Windows clipboard (**Win+V**). Press **Super+V** to see what you copied recently, then click an item to paste it.

![Clipboard History in light and dark mode](screenshots/preview.png)

*Light and dark mode. The theme follows Ubuntu's Appearance setting.*

## Features

| Windows clipboard | Here |
|---|---|
| History of the last 25 copies | ✔ text and images, newest first (`max_items`) |
| Win+V opens it next to where you work | ✔ Super+V, opens at the mouse pointer |
| Click an item to paste | ✔ click or Enter: copies the item and presses Ctrl+V for you |
| Pin items | ✔ pinned items survive *Clear all* and restarts |
| Delete one item / Clear all | ✔ trash button or Del key, *Clear all* button |
| Turn clipboard history on/off | ✔ ☰ menu → *Clipboard history on* |
| Copying something again moves it to the top | ✔ no duplicates |
| — | ➕ type to search, password-manager secrets are not saved |

## Looks like Windows 11

- The panel is 360 × 460 px, the same size as the Win+V panel. It has 8 px rounded corners, a soft drop shadow and a 1 px border.
- Item cards have 4 px corners, and pin and delete sit in the top-right corner.
- Colours come from Windows 11's design tokens (Fluent Design): background, border, cards, hover, text, search box and the Windows blue accent (`#005FB8` light / `#60CDFF` dark).
- **Light/dark follows Ubuntu.** It switches the moment you change *Settings → Appearance*, without a restart. To force one, use ☰ → Theme, or `"theme"` in the config.

Keyboard: **↑/↓** move, **Enter** paste, **Del** delete, **Ctrl+P** pin/unpin, typing searches, **Esc** closes.

## Install

```bash
git clone https://github.com/RezaTabrizii/clipboard-for-linux.git
cd clipboard-for-linux
./install.sh
```

The installer:
- installs `python3-gi`, `gir1.2-gtk-3.0` and `xdotool` if any are missing (Ubuntu Desktop already has the first two)
- copies the app to `~/.local/bin/clipboard-history`
- starts it now and at every login, so you never have to start it yourself. It also appears in *Startup Applications*. If it ever crashes it restarts within 3 seconds, and if it isn't running, pressing Super+V starts it.
- binds **Super+V**. GNOME normally uses Super+V for the notification list, which moves to **Super+M**.

Uninstall: `./uninstall.sh`. Add `--purge` to also delete your saved history.

## Wayland vs Xorg (important)

Ubuntu 22.04 and later log in with **Wayland** by default.

- **History works on Wayland.** The app runs through XWayland, which is allowed to watch the clipboard.
- **Automatic paste is limited on Wayland.** Wayland does not let apps press keys in other windows. When you pick an item, it goes on the clipboard and you press **Ctrl+V** yourself. You can get automatic paste in two ways:
  - Log in with **"Ubuntu on Xorg"** (gear icon on the login screen). Then it works with `xdotool`.
  - Or set up [`ydotool`](https://github.com/ReimuNotMoe/ydotool) (version 1.x) with its `ydotoold` service running. The app uses it automatically when it finds it.
- Terminals paste with Ctrl+Shift+V. Automatic paste sends Ctrl+V, so in a terminal press Ctrl+Shift+V yourself.

## Settings

Most settings are in the ☰ menu. They are all stored in `~/.config/clipboard-history/config.json`:

```json
{
 "enabled": true,
 "max_items": 25,
 "auto_paste": true,
 "keep_history_on_restart": true,
 "window_position": "mouse",
 "theme": "auto",
 "max_text_length": 1000000
}
```

- `keep_history_on_restart: false` matches Windows exactly: only pinned items are kept after a restart.
- `window_position`: `"mouse"` or `"center"`. Use `"center"` if the popup appears in odd places on Wayland.

After you edit the file, restart the app: `clipboard-history --quit; clipboard-history &`

History is saved in `~/.local/share/clipboard-history/`.

## Commands

```
clipboard-history          start the background service
clipboard-history --show   show / hide the window
clipboard-history --quit   stop the service
clipboard-history-toggle   fast show / hide (used by Super+V)
```

## License

[MIT](LICENSE). Free to use, change and share.

## Not included

The Windows 11 emoji, GIF and symbol tabs, and cloud sync between devices. Ubuntu already has an emoji picker: press **Ctrl+.** in GTK apps.
