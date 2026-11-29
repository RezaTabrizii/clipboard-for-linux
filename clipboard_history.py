#!/usr/bin/env python3
"""
Clipboard History - a Windows-style (Win+V) clipboard manager for Ubuntu.

Features
  * Remembers the last N things you copied (text and images), newest first
  * Super+V opens the history popup next to the mouse pointer
  * Click / Enter puts the item back on the clipboard and pastes it
  * Pin items so they survive "Clear all" and restarts
  * Delete single items, "Clear all", type to search
  * Turn history on/off, skips items marked as passwords by password managers

Usage
  clipboard-history           start the background service (done at login)
  clipboard-history --show    show / hide the history window
  clipboard-history --quit    stop the background service
"""

import hashlib
import json
import os
import shutil
import subprocess
import sys
import time
import uuid

# Run through XWayland. On GNOME Wayland only X11 clients may watch the
# clipboard while they are in the background; Mutter keeps the X11 and
# Wayland clipboards in sync, so this sees copies from every app.
os.environ["GDK_BACKEND"] = "x11"

import gi  # noqa: E402

gi.require_version("Gtk", "3.0")
gi.require_version("Gdk", "3.0")
gi.require_version("GdkPixbuf", "2.0")
from gi.repository import Gdk, GdkPixbuf, Gio, GLib, Gtk, Pango  # noqa: E402

try:
    gi.require_version("GdkX11", "3.0")
    from gi.repository import GdkX11  # noqa: E402
except (ValueError, ImportError):
    GdkX11 = None

APP_ID = "io.github.ClipboardHistory"
# Same panel size as the Windows 11 Win+V flyout (logical pixels).
WINDOW_WIDTH = 360
WINDOW_HEIGHT = 460
SHADOW_MARGIN = 16  # transparent space around the panel for its drop shadow


def _xdg_dir(var, fallback):
    base = os.environ.get(var) or os.path.expanduser(fallback)
    return os.path.join(base, "clipboard-history")


DATA_DIR = _xdg_dir("XDG_DATA_HOME", "~/.local/share")
CONFIG_DIR = _xdg_dir("XDG_CONFIG_HOME", "~/.config")
IMAGE_DIR = os.path.join(DATA_DIR, "images")
HISTORY_FILE = os.path.join(DATA_DIR, "history.json")
CONFIG_FILE = os.path.join(CONFIG_DIR, "config.json")

DEFAULT_CONFIG = {
    "enabled": True,                  # record new copies
    "max_items": 25,                  # unpinned items kept (Windows keeps 25)
    "auto_paste": True,               # paste into the previous window after picking
    "keep_history_on_restart": True,  # False = only pinned items survive (Windows behaviour)
    "window_position": "mouse",       # "mouse" or "center"
    "theme": "auto",                  # "auto" (follow Ubuntu), "light" or "dark"
    "max_text_length": 1000000,       # ignore bigger text copies
}

# Password managers (KeePassXC, etc.) mark secrets with this target.
SECRET_TARGETS = {"x-kde-passwordManagerHint"}

# Windows 11 (Fluent Design) colour tokens used by the Win+V panel.
PALETTES = {
    "light": {
        "bg": "#F9F9F9",                        # acrylic flyout background
        "border": "rgba(0, 0, 0, 0.0578)",      # SurfaceStrokeColorFlyout
        "shadow": "rgba(0, 0, 0, 0.14)",
        "text": "rgba(0, 0, 0, 0.894)",         # TextFillColorPrimary
        "text2": "rgba(0, 0, 0, 0.62)",         # TextFillColorSecondary
        "card": "#FFFFFF",                      # clipboard item card
        "card_hover": "#F6F6F6",
        "card_press": "#F0F0F0",
        "card_border": "rgba(0, 0, 0, 0.0578)", # CardStrokeColorDefault
        "subtle_hover": "rgba(0, 0, 0, 0.0373)",  # SubtleFillColorSecondary
        "subtle_press": "rgba(0, 0, 0, 0.0241)",
        "control": "rgba(255, 255, 255, 0.7)",    # ControlFillColorDefault
        "control_focus": "#FFFFFF",
        "control_border": "rgba(0, 0, 0, 0.0578)",
        "control_bottom": "rgba(0, 0, 0, 0.4458)",  # ControlStrongStroke
        "accent": "#005FB8",                    # Windows default blue (light)
        "on_accent": "#FFFFFF",
        "focus": "rgba(0, 0, 0, 0.894)",        # keyboard focus ring
    },
    "dark": {
        "bg": "#2C2C2C",
        "border": "rgba(0, 0, 0, 0.2)",
        "shadow": "rgba(0, 0, 0, 0.26)",
        "text": "#FFFFFF",
        "text2": "rgba(255, 255, 255, 0.786)",
        "card": "rgba(255, 255, 255, 0.0512)",
        "card_hover": "rgba(255, 255, 255, 0.0837)",
        "card_press": "rgba(255, 255, 255, 0.0326)",
        "card_border": "rgba(0, 0, 0, 0.1)",
        "subtle_hover": "rgba(255, 255, 255, 0.0605)",
        "subtle_press": "rgba(255, 255, 255, 0.0419)",
        "control": "rgba(255, 255, 255, 0.0605)",
        "control_focus": "rgba(30, 30, 30, 0.7)",
        "control_border": "rgba(255, 255, 255, 0.0698)",
        "control_bottom": "rgba(255, 255, 255, 0.5442)",
        "accent": "#60CDFF",                    # Windows default blue (dark)
        "on_accent": "#000000",
        "focus": "#FFFFFF",
    },
}

CSS_BASE = """
window.clip-window { background-color: transparent; }
.clip-frame { border-radius: 8px; }
.clip-title { font-weight: 600; }
.clip-list, .clip-list:selected { background-color: transparent; }
.clip-list { padding: 4px 0; }
.clip-list row {
    margin: 0 12px 4px 12px; padding: 0; border-radius: 4px;
    background-image: none; box-shadow: none;
    outline-style: solid; outline-width: 2px; outline-offset: 1px; -gtk-outline-radius: 6px;
    transition: background-color 80ms ease-out;
}
.clip-tool, .clip-button {
    background-image: none; background-color: transparent; border: none; box-shadow: none;
    border-radius: 4px; text-shadow: none; -gtk-icon-shadow: none;
}
.clip-tool { padding: 4px; min-width: 24px; min-height: 24px; }
.clip-button { padding: 4px 10px; min-height: 24px; }
entry.clip-search {
    margin: 0 12px 8px 12px; min-height: 30px; border-radius: 4px;
    background-image: none; box-shadow: none; padding: 0 8px;
}
.clip-empty { padding: 48px 24px; }
popover.clip-popover { border-radius: 8px; padding: 4px; }
popover.clip-popover button {
    background-image: none; background-color: transparent; border: none; box-shadow: none;
    border-radius: 4px; text-shadow: none;
}
"""

CSS_THEME = """
.$t.clip-solid { background-color: $bg; }
.$t.clip-frame {
    background-color: $bg; color: $text;
    border: 1px solid $border;
    box-shadow: 0 8px 16px $shadow;
}
.$t.clip-frame.clip-flat { box-shadow: none; }
.$t .clip-title, .$t .clip-list row label { color: $text; }
.$t .clip-empty { color: $text2; }
.$t .clip-list row { background-color: $card; border: 1px solid $card_border; outline-color: transparent; }
.$t .clip-list row:hover { background-color: $card_hover; }
.$t .clip-list row:active { background-color: $card_press; }
.$t .clip-list row:selected { background-color: $card; color: $text; }
.$t .clip-list row:selected:hover { background-color: $card_hover; }
.$t .clip-list row:focus { outline-color: $focus; }
.$t .clip-tool, .$t .clip-button { color: $text2; }
.$t .clip-button { color: $text; }
.$t .clip-tool:hover, .$t .clip-button:hover { background-color: $subtle_hover; color: $text; }
.$t .clip-tool:active, .$t .clip-button:active { background-color: $subtle_press; }
.$t .clip-tool.clip-pinned { color: $accent; }
.$t entry.clip-search {
    background-color: $control; color: $text; caret-color: $text;
    border: 1px solid $control_border; border-bottom-color: $control_bottom;
}
.$t entry.clip-search:focus {
    background-color: $control_focus;
    border-bottom: 2px solid $accent; padding-bottom: 0;
}
.$t entry.clip-search image { color: $text2; }
.$t entry.clip-search selection { background-color: $accent; color: $on_accent; }
popover.$t.clip-popover {
    background-color: $bg; color: $text;
    border: 1px solid $border; box-shadow: 0 8px 16px $shadow;
}
popover.$t.clip-popover label { color: $text; }
popover.$t.clip-popover button:hover { background-color: $subtle_hover; }
popover.$t.clip-popover separator { background-color: $card_border; }
"""


def build_css():
    from string import Template
    css = CSS_BASE
    for name, palette in PALETTES.items():
        css += Template(CSS_THEME).substitute(palette, t="clip-" + name)
    return css.encode("utf-8")


def system_prefers_dark(interface_settings):
    """Read Ubuntu's light/dark setting (Settings > Appearance)."""
    if interface_settings is not None:
        keys = interface_settings.props.settings_schema.list_keys()
        if "color-scheme" in keys:
            scheme = interface_settings.get_string("color-scheme")
            if scheme == "prefer-dark":
                return True
            if scheme == "prefer-light":
                return False
        if "gtk-theme" in keys and "dark" in interface_settings.get_string("gtk-theme").lower():
            return True
        return False
    name = Gtk.Settings.get_default().props.gtk_theme_name or ""
    return "dark" in name.lower()


# --------------------------------------------------------------------------
# Storage
# --------------------------------------------------------------------------

def _read_json(path, default):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return default


def _write_json(path, data):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=1)
    os.replace(tmp, path)


class Config(dict):
    def __init__(self):
        super().__init__(DEFAULT_CONFIG)
        stored = _read_json(CONFIG_FILE, {})
        if isinstance(stored, dict):
            self.update({k: v for k, v in stored.items() if k in DEFAULT_CONFIG})
        if not os.path.exists(CONFIG_FILE):
            self.save()  # write defaults so the user can edit them

    def save(self):
        _write_json(CONFIG_FILE, dict(self))


class History:
    """Ordered list of clipboard items, newest first, saved to disk."""

    def __init__(self, config):
        self.config = config
        os.makedirs(IMAGE_DIR, exist_ok=True)
        items = _read_json(HISTORY_FILE, [])
        if not isinstance(items, list):
            items = []
        items = [i for i in items
                 if isinstance(i, dict) and i.get("type") in ("text", "image") and "id" in i]
        if not config["keep_history_on_restart"]:
            items = [i for i in items if i.get("pinned")]
        self.items = [i for i in items
                      if i["type"] != "image" or os.path.exists(self.image_path(i))]
        self._remove_orphan_images()
        self.save()

    # -- helpers -----------------------------------------------------------
    @staticmethod
    def image_path(item):
        return os.path.join(IMAGE_DIR, item["image"])

    def _remove_orphan_images(self):
        used = {i["image"] for i in self.items if i["type"] == "image"}
        for name in os.listdir(IMAGE_DIR):
            if name not in used:
                try:
                    os.remove(os.path.join(IMAGE_DIR, name))
                except OSError:
                    pass

    def save(self):
        _write_json(HISTORY_FILE, self.items)

    def find(self, item_id):
        return next((i for i in self.items if i["id"] == item_id), None)

    def _promote_hash(self, digest):
        """If the same content is already stored, move it to the top."""
        for index, item in enumerate(self.items):
            if item.get("hash") == digest:
                self.items.insert(0, self.items.pop(index))
                item["time"] = time.time()
                self.save()
                return True
        return False

    def _insert(self, item):
        item.update(id=uuid.uuid4().hex, pinned=False, time=time.time())
        self.items.insert(0, item)
        self._trim()
        self.save()

    def _trim(self):
        limit = max(1, int(self.config["max_items"]))
        unpinned = [i for i in self.items if not i.get("pinned")]
        for item in unpinned[limit:]:
            self._drop(item)

    def _drop(self, item):
        self.items.remove(item)
        if item["type"] == "image" and not any(
                i is not item and i.get("image") == item["image"] for i in self.items):
            try:
                os.remove(self.image_path(item))
            except OSError:
                pass

    # -- public API --------------------------------------------------------
    def add_text(self, text):
        digest = hashlib.sha1(b"t" + text.encode("utf-8", "surrogatepass")).hexdigest()
        if not self._promote_hash(digest):
            self._insert({"type": "text", "text": text, "hash": digest})

    def add_image(self, pixbuf):
        width, height = pixbuf.get_width(), pixbuf.get_height()
        pixels = pixbuf.read_pixel_bytes().get_data()
        digest = hashlib.sha1(b"i%dx%d" % (width, height) + pixels).hexdigest()
        if self._promote_hash(digest):
            return
        name = digest + ".png"
        pixbuf.savev(os.path.join(IMAGE_DIR, name), "png", [], [])
        self._insert({"type": "image", "image": name, "hash": digest,
                      "width": width, "height": height})

    def promote(self, item_id):
        item = self.find(item_id)
        if item:
            self.items.remove(item)
            self.items.insert(0, item)
            item["time"] = time.time()
            self.save()

    def toggle_pin(self, item_id):
        item = self.find(item_id)
        if item:
            item["pinned"] = not item.get("pinned")
            self._trim()
            self.save()

    def delete(self, item_id):
        item = self.find(item_id)
        if item:
            self._drop(item)
            self.save()

    def clear(self):
        """Remove everything except pinned items (like Windows' Clear all)."""
        for item in [i for i in self.items if not i.get("pinned")]:
            self._drop(item)
        self.save()


# --------------------------------------------------------------------------
# Pasting into the previously focused window
# --------------------------------------------------------------------------

def simulate_paste():
    """Send Ctrl+V to whatever window has focus after our popup closes."""
    wayland = os.environ.get("XDG_SESSION_TYPE") == "wayland"
    if wayland:
        # On Wayland only a uinput tool can type into native Wayland apps.
        if not shutil.which("ydotool"):
            return False  # item is on the clipboard; user presses Ctrl+V
        cmd = ["ydotool", "key", "29:1", "47:1", "47:0", "29:0"]  # LeftCtrl + V
    elif shutil.which("xdotool"):
        cmd = ["xdotool", "key", "--clearmodifiers", "ctrl+v"]
    else:
        return False
    try:
        subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    except OSError:
        pass
    return False  # one-shot GLib timeout


# --------------------------------------------------------------------------
# UI
# --------------------------------------------------------------------------

def tool_button(icon_names, fallback_label, tooltip, callback):
    button = Gtk.Button()
    button.set_relief(Gtk.ReliefStyle.NONE)
    button.set_can_focus(False)
    button.set_valign(Gtk.Align.START)
    button.set_tooltip_text(tooltip)
    button.get_style_context().add_class("clip-tool")
    theme = Gtk.IconTheme.get_default()
    icon = next((n for n in icon_names if theme.has_icon(n)), None)
    if icon:
        button.set_image(Gtk.Image.new_from_icon_name(icon, Gtk.IconSize.MENU))
    else:
        button.set_label(fallback_label)
    button.connect("clicked", lambda _b: callback())
    return button


class HistoryWindow(Gtk.Window):
    def __init__(self, app):
        super().__init__(application=app, title="Clipboard")
        self.app = app
        self.set_decorated(False)
        self.set_skip_taskbar_hint(True)
        self.set_skip_pager_hint(True)
        self.set_keep_above(True)
        self.set_type_hint(Gdk.WindowTypeHint.DIALOG)
        self.set_resizable(False)
        self.get_style_context().add_class("clip-window")

        # Rounded corners and a shadow need a transparent (RGBA) window and a
        # compositor. Ubuntu always has one; without it, fall back to a plain box.
        screen = self.get_screen()
        visual = screen.get_rgba_visual()
        self.margin = SHADOW_MARGIN if (visual is not None and screen.is_composited()) else 0
        if self.margin:
            self.set_visual(visual)
        else:
            self.get_style_context().add_class("clip-solid")
        self.set_size_request(WINDOW_WIDTH + 2 * self.margin, WINDOW_HEIGHT + 2 * self.margin)

        # The visible Windows-style panel.
        self.frame = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, margin=self.margin)
        self.frame.get_style_context().add_class("clip-frame")
        if not self.margin:
            self.frame.get_style_context().add_class("clip-flat")
        self.add(self.frame)
        outer = self.frame

        # Header: title, Clear all, settings menu
        header = Gtk.Box(spacing=2, margin_start=16, margin_end=8, margin_top=10, margin_bottom=8)
        self.title_label = Gtk.Label(xalign=0)
        self.title_label.get_style_context().add_class("clip-title")
        header.pack_start(self.title_label, True, True, 0)

        menu_button = Gtk.MenuButton()
        menu_button.set_relief(Gtk.ReliefStyle.NONE)
        menu_button.set_can_focus(False)
        menu_button.set_tooltip_text("Settings")
        menu_button.get_style_context().add_class("clip-tool")
        menu_button.set_image(Gtk.Image.new_from_icon_name("open-menu-symbolic", Gtk.IconSize.MENU))
        self.popover = self._build_menu()
        menu_button.set_popover(self.popover)
        header.pack_end(menu_button, False, False, 0)

        clear_button = Gtk.Button(label="Clear all")
        clear_button.set_relief(Gtk.ReliefStyle.NONE)
        clear_button.set_can_focus(False)
        clear_button.get_style_context().add_class("clip-button")
        clear_button.set_tooltip_text("Remove everything except pinned items")
        clear_button.connect("clicked", lambda _b: self.app.clear_all())
        header.pack_end(clear_button, False, False, 0)
        outer.pack_start(header, False, False, 0)

        # Search
        self.search = Gtk.SearchEntry(placeholder_text="Type to search")
        self.search.get_style_context().add_class("clip-search")
        self.search.connect("search-changed", self._on_search_changed)
        self.search.connect("activate", self._on_search_activate)
        outer.pack_start(self.search, False, False, 0)

        # Item list
        self.list = Gtk.ListBox()
        self.list.get_style_context().add_class("clip-list")
        self.list.set_selection_mode(Gtk.SelectionMode.BROWSE)
        self.list.set_activate_on_single_click(True)
        self.list.set_filter_func(self._filter)
        self.list.connect("row-activated", lambda _l, row: self.app.paste(row.item["id"]))
        self.placeholder = Gtk.Label(justify=Gtk.Justification.CENTER)
        self.placeholder.set_line_wrap(True)
        self.placeholder.get_style_context().add_class("clip-empty")
        self.placeholder.show()
        self.list.set_placeholder(self.placeholder)

        scroller = Gtk.ScrolledWindow()
        scroller.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        scroller.add(self.list)
        scroller.set_margin_bottom(8)
        outer.pack_start(scroller, True, True, 0)

        self._hide_timer = 0
        self.add_events(Gdk.EventMask.BUTTON_PRESS_MASK)
        self.connect("button-press-event", self._on_button_press)
        self.connect("key-press-event", self._on_key)
        self.connect("focus-out-event", self._on_focus_out)
        self.connect("focus-in-event", lambda *_a: self._cancel_hide_timer() or False)
        self.connect("delete-event", lambda *_a: self.close_popup() or True)
        self._update_status()

    # -- settings popover ---------------------------------------------------
    def apply_theme(self, dark):
        """Switch between the Windows light and dark palettes."""
        add, remove = ("clip-dark", "clip-light") if dark else ("clip-light", "clip-dark")
        for widget in (self, self.frame, self.popover):
            context = widget.get_style_context()
            context.remove_class(remove)
            context.add_class(add)

    def _on_button_press(self, _widget, event):
        # A click on the transparent shadow area around the panel counts as
        # clicking outside, so it closes the popup.
        if event.window != self.get_window() or not self.margin:
            return False
        alloc = self.frame.get_allocation()
        inside = (alloc.x <= event.x < alloc.x + alloc.width
                  and alloc.y <= event.y < alloc.y + alloc.height)
        if not inside:
            self.close_popup()
            return True
        return False

    def _build_menu(self):
        popover = Gtk.Popover()
        popover.get_style_context().add_class("clip-popover")
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2, margin=10)
        config = self.app.config

        def add_check(label, key, tooltip):
            check = Gtk.CheckButton(label=label)
            check.set_active(bool(config[key]))
            check.set_tooltip_text(tooltip)
            check.connect("toggled", lambda c: self.app.set_option(key, c.get_active()))
            box.pack_start(check, False, False, 0)

        add_check("Clipboard history on", "enabled", "Record new copies")
        add_check("Paste automatically", "auto_paste",
                  "After picking an item, press Ctrl+V for you")
        add_check("Keep history after restart", "keep_history_on_restart",
                  "Off: only pinned items survive a restart, like Windows")
        box.pack_start(Gtk.Separator(margin_top=6, margin_bottom=6), False, False, 0)
        box.pack_start(Gtk.Label(label="Theme", xalign=0, margin_bottom=2), False, False, 0)
        group = None
        for value, label in (("auto", "Follow system"), ("light", "Light"), ("dark", "Dark")):
            radio = Gtk.RadioButton.new_with_label_from_widget(group, label)
            group = group or radio
            radio.set_active(config["theme"] == value)
            radio.connect("toggled", lambda r, v=value:
                          r.get_active() and self.app.set_option("theme", v))
            box.pack_start(radio, False, False, 0)
        box.pack_start(Gtk.Separator(margin_top=6, margin_bottom=6), False, False, 0)
        quit_button = Gtk.Button(label="Quit Clipboard History")
        quit_button.set_relief(Gtk.ReliefStyle.NONE)
        quit_button.connect("clicked", lambda _b: self.app.quit())
        box.pack_start(quit_button, False, False, 0)
        box.show_all()
        popover.add(box)
        return popover

    # -- rows ---------------------------------------------------------------
    def _make_row(self, item):
        row = Gtk.ListBoxRow()
        row.item = item
        box = Gtk.Box(spacing=4, margin_start=12, margin_end=6, margin_top=6, margin_bottom=10)

        if item["type"] == "text":
            preview = item["text"].strip()[:500]
            content = Gtk.Label(label=preview, xalign=0, yalign=0, margin_top=6)
            content.set_line_wrap(True)
            content.set_line_wrap_mode(Pango.WrapMode.WORD_CHAR)
            content.set_lines(4)
            content.set_ellipsize(Pango.EllipsizeMode.END)
            content.set_max_width_chars(30)
        else:
            try:
                pixbuf = GdkPixbuf.Pixbuf.new_from_file_at_scale(
                    History.image_path(item), WINDOW_WIDTH - 130, 120, True)
                content = Gtk.Image.new_from_pixbuf(pixbuf)
                content.set_halign(Gtk.Align.START)
                content.set_margin_top(6)
                content.set_tooltip_text("Image %s × %s" % (item.get("width", "?"),
                                                             item.get("height", "?")))
            except GLib.Error:
                content = Gtk.Label(label="[image]", xalign=0)
        box.pack_start(content, True, True, 0)

        tools = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=2, valign=Gtk.Align.START)
        item_id = item["id"]
        pinned = item.get("pinned")
        pin = tool_button(["view-pin-symbolic", "pin-symbolic", "starred-symbolic"],
                          "Pin", "Unpin" if pinned else "Pin",
                          lambda: self.app.toggle_pin(item_id))
        if pinned:
            pin.get_style_context().add_class("clip-pinned")
        delete = tool_button(["user-trash-symbolic", "edit-delete-symbolic"], "✕", "Delete",
                             lambda: self.app.delete_item(item_id))
        tools.pack_start(pin, False, False, 0)
        tools.pack_start(delete, False, False, 0)
        box.pack_end(tools, False, False, 0)

        row.add(box)
        return row

    def refresh(self):
        selected = self.list.get_selected_row()
        index = selected.get_index() if selected else 0
        search_focused = self.search.has_focus()
        for child in self.list.get_children():
            child.destroy()
        for item in self.app.history.items:
            self.list.add(self._make_row(item))
        self.list.show_all()
        self._update_status()
        self.select_index(index, focus=self.is_active() and not search_focused)

    def _visible_rows(self):
        return [r for r in self.list.get_children() if r.get_child_visible()]

    def select_index(self, index, focus):
        rows = self._visible_rows()
        if not rows:
            return
        row = rows[max(0, min(index, len(rows) - 1))]
        self.list.select_row(row)
        if focus:
            row.grab_focus()

    def _filter(self, row):
        query = self.search.get_text().strip().lower()
        if not query:
            return True
        item = row.item
        return item["type"] == "text" and query in item["text"].lower()

    def _update_status(self):
        enabled = self.app.config["enabled"]
        self.title_label.set_text("Clipboard history" if enabled else "Clipboard history (paused)")
        if self.search.get_text().strip():
            text = "No matches."
        elif not enabled:
            text = "Clipboard history is turned off.\nTurn it on from the ☰ menu."
        else:
            text = "Nothing here yet.\nCopy something and it will show up here."
        self.placeholder.set_text(text)

    # -- events -------------------------------------------------------------
    def _on_search_changed(self, _entry):
        self.list.invalidate_filter()
        self._update_status()
        self.select_index(0, focus=False)

    def _on_search_activate(self, _entry):
        row = self.list.get_selected_row()
        if row is None or not row.get_child_visible():
            rows = self._visible_rows()
            row = rows[0] if rows else None
        if row:
            self.app.paste(row.item["id"])

    def _on_key(self, _widget, event):
        key = event.keyval
        ctrl = bool(event.state & Gdk.ModifierType.CONTROL_MASK)

        if key == Gdk.KEY_Escape:
            if self.search.get_text():
                self.search.set_text("")
            else:
                self.close_popup()
            return True

        if self.search.has_focus():
            if key == Gdk.KEY_Down:
                self.select_index(0, focus=True)
                return True
            return False

        row = self.list.get_selected_row()
        if key == Gdk.KEY_Delete and row:
            self.app.delete_item(row.item["id"])
            return True
        if ctrl and key in (Gdk.KEY_p, Gdk.KEY_P) and row:
            self.app.toggle_pin(row.item["id"])
            return True
        rows = self._visible_rows()
        if key == Gdk.KEY_Up and rows and row is rows[0]:
            self.search.grab_focus_without_selecting()
            return True
        # Typing anywhere starts a search.
        if not ctrl and self.search.handle_event(event):
            self.search.grab_focus_without_selecting()
            return True
        return False

    def _cancel_hide_timer(self):
        if self._hide_timer:
            GLib.source_remove(self._hide_timer)
            self._hide_timer = 0

    def _on_focus_out(self, *_args):
        # Clicking another window closes the popup, like on Windows. The
        # short delay ignores focus that only flickers away and comes back.
        self._cancel_hide_timer()
        self._hide_timer = GLib.timeout_add(150, self._hide_if_inactive)
        return False

    def _hide_if_inactive(self):
        self._hide_timer = 0
        if self.get_visible() and not self.is_active():
            self.close_popup()
        return False

    def close_popup(self):
        self._cancel_hide_timer()
        self.hide()

    # -- show ---------------------------------------------------------------
    def _place(self):
        display = Gdk.Display.get_default()
        _screen, x, y = display.get_default_seat().get_pointer().get_position()
        monitor = display.get_monitor_at_point(x, y) or display.get_primary_monitor()
        area = monitor.get_workarea() if monitor else None
        if area is None:
            return
        # x, y = where the visible panel's top-left corner should go.
        if self.app.config["window_position"] == "center":
            x = area.x + (area.width - WINDOW_WIDTH) // 2
            y = area.y + (area.height - WINDOW_HEIGHT) // 2
        else:
            x -= WINDOW_WIDTH // 2
            y -= 24
        x = max(area.x + 8, min(x, area.x + area.width - WINDOW_WIDTH - 8))
        y = max(area.y + 8, min(y, area.y + area.height - WINDOW_HEIGHT - 8))
        self.move(x - self.margin, y - self.margin)  # the shadow may overhang the edge

    def _timestamp(self):
        timestamp = Gtk.get_current_event_time()
        gdk_window = self.get_window()
        if not timestamp and GdkX11 and isinstance(gdk_window, GdkX11.X11Window):
            timestamp = GdkX11.x11_get_server_time(gdk_window)
        return timestamp

    def popup(self):
        self._cancel_hide_timer()  # a pending hide must not close the new popup
        self.search.set_text("")
        self.refresh()
        self._place()
        self.show_all()
        self.realize()
        self.present_with_time(self._timestamp())
        self.set_focus_visible(True)  # focus ring on the first item, like Windows
        self.select_index(0, focus=True)
        # Window managers sometimes refuse focus to a window opened from a
        # hotkey; without focus Esc and click-away would not close it.
        GLib.timeout_add(120, self._ensure_focus, 0)

    def _ensure_focus(self, attempt):
        if not self.get_visible() or self.is_active():
            return False
        gdk_window = self.get_window()
        if gdk_window is not None:
            gdk_window.focus(self._timestamp())
        if attempt < 3:
            GLib.timeout_add(120, self._ensure_focus, attempt + 1)
        return False


# --------------------------------------------------------------------------
# Application (single instance, runs in the background)
# --------------------------------------------------------------------------

class ClipboardApp(Gtk.Application):
    def __init__(self):
        super().__init__(application_id=APP_ID,
                         flags=Gio.ApplicationFlags.HANDLES_COMMAND_LINE)
        self.add_main_option("show", ord("s"), GLib.OptionFlags.NONE,
                             GLib.OptionArg.NONE, "Show or hide the history window", None)
        self.add_main_option("quit", ord("q"), GLib.OptionFlags.NONE,
                             GLib.OptionArg.NONE, "Stop the background service", None)
        self.window = None
        self._skip_next_change = False
        self._last_toggle = 0.0

    def do_startup(self):
        Gtk.Application.do_startup(self)
        provider = Gtk.CssProvider()
        provider.load_from_data(build_css())
        Gtk.StyleContext.add_provider_for_screen(
            Gdk.Screen.get_default(), provider, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)

        self.config = Config()
        self.history = History(self.config)
        self.window = HistoryWindow(self)

        # Follow Ubuntu's light/dark setting live (Settings > Appearance).
        self.interface_settings = None
        source = Gio.SettingsSchemaSource.get_default()
        if source is not None and source.lookup("org.gnome.desktop.interface", True):
            self.interface_settings = Gio.Settings.new("org.gnome.desktop.interface")
            self.interface_settings.connect("changed", self._on_interface_changed)
        Gtk.Settings.get_default().connect("notify::gtk-theme-name",
                                           lambda *_a: self.apply_theme())
        self.apply_theme()

        toggle = Gio.SimpleAction.new("toggle", None)
        toggle.connect("activate", lambda *_a: self.toggle())
        self.add_action(toggle)

        self.clipboard = Gtk.Clipboard.get(Gdk.SELECTION_CLIPBOARD)
        self.clipboard.connect("owner-change", self._on_owner_change)
        self.hold()  # keep running with no window open

    def do_command_line(self, command_line):
        options = command_line.get_options_dict().end().unpack()
        if options.get("quit"):
            self.quit()
        elif options.get("show"):
            self.toggle()
        return 0

    def do_activate(self):
        self.toggle()

    # -- clipboard watching ---------------------------------------------------
    def _on_owner_change(self, clipboard, _event):
        if self._skip_next_change:  # we set the clipboard ourselves
            self._skip_next_change = False
            return
        if self.config["enabled"]:
            clipboard.request_targets(self._on_targets)

    def _on_targets(self, clipboard, atoms, *_args):
        if not atoms:
            return
        if {a.name() for a in atoms} & SECRET_TARGETS:
            return
        if Gtk.targets_include_text(atoms):
            clipboard.request_text(self._on_text)
        elif Gtk.targets_include_image(atoms, False):
            clipboard.request_image(self._on_image)

    def _on_text(self, _clipboard, text, *_args):
        if text and text.strip() and len(text) <= int(self.config["max_text_length"]):
            self.history.add_text(text)
            self._changed()

    def _on_image(self, _clipboard, pixbuf, *_args):
        if pixbuf is not None:
            try:
                self.history.add_image(pixbuf)
            except GLib.Error:
                return
            self._changed()

    def _changed(self):
        if self.window and self.window.get_visible():
            self.window.refresh()

    # -- actions --------------------------------------------------------------
    def toggle(self):
        # Holding Super+V can repeat the shortcut; ignore presses that come
        # too fast, or the popup would flicker open and closed.
        now = time.monotonic()
        if now - self._last_toggle < 0.3:
            return
        self._last_toggle = now
        if self.window.get_visible():
            self.window.close_popup()
        else:
            self.window.popup()

    def paste(self, item_id):
        item = self.history.find(item_id)
        if item is None:
            return
        self._skip_next_change = True
        GLib.timeout_add(800, self._reset_skip)
        if item["type"] == "text":
            self.clipboard.set_text(item["text"], -1)
        else:
            try:
                pixbuf = GdkPixbuf.Pixbuf.new_from_file(History.image_path(item))
            except GLib.Error:
                self._skip_next_change = False
                return
            self.clipboard.set_image(pixbuf)
        self.history.promote(item_id)
        self.window.close_popup()
        if self.config["auto_paste"]:
            GLib.timeout_add(150, simulate_paste)

    def _reset_skip(self):
        self._skip_next_change = False
        return False

    def toggle_pin(self, item_id):
        self.history.toggle_pin(item_id)
        self.window.refresh()

    def delete_item(self, item_id):
        self.history.delete(item_id)
        self.window.refresh()

    def clear_all(self):
        self.history.clear()
        self.window.refresh()

    def set_option(self, key, value):
        self.config[key] = value
        self.config.save()
        if key == "theme":
            self.apply_theme()
        self.window.refresh()

    # -- light / dark ---------------------------------------------------------
    def _on_interface_changed(self, _settings, key):
        if key in ("color-scheme", "gtk-theme"):
            self.apply_theme()

    def is_dark(self):
        choice = self.config["theme"]
        if choice in ("light", "dark"):
            return choice == "dark"
        return system_prefers_dark(self.interface_settings)

    def apply_theme(self):
        dark = self.is_dark()
        # Built-in widgets (check boxes, scrollbars, cursor) use the theme's
        # matching variant; our own Windows colours are switched by class.
        settings = Gtk.Settings.get_default()
        if settings.props.gtk_application_prefer_dark_theme != dark:
            settings.props.gtk_application_prefer_dark_theme = dark
        self.window.apply_theme(dark)


def wait_for_display(timeout=60):
    """At login we may start before the X display is ready; wait for it
    instead of crashing (which would leave no clipboard history)."""
    deadline = time.monotonic() + timeout
    while True:
        result = Gtk.init_check(sys.argv) if hasattr(Gtk, "init_check") else (True,)
        ok = result[0] if isinstance(result, tuple) else result
        if ok:
            return True
        if time.monotonic() > deadline:
            print("clipboard-history: cannot open the display", file=sys.stderr)
            return False
        time.sleep(1)


def main():
    if not wait_for_display():
        return 1
    return ClipboardApp().run(sys.argv)


if __name__ == "__main__":
    raise SystemExit(main())
