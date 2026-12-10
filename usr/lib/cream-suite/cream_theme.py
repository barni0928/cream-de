import json
import os
import gi
gi.require_version("Gtk", "3.0")
gi.require_version("Gdk", "3.0")
from gi.repository import Gtk, Gdk, Pango

CREAM_CSS = """
window.cream-app-win, dialog.cream-app-win, window.cream-app-win * { font-family: "Inter", "Noto Sans", sans-serif; }
window.cream-app-win, dialog.cream-app-win { background-color: #f4ead8; color: #2d1b0c; }
.cream-header-card {
    background: linear-gradient(to bottom, #fffdf9, #efe0c9);
    border: 1px solid #bfa382; border-top-color: #ffffff; border-radius: 14px; padding: 10px 14px;
    box-shadow: inset 0 1px 0 rgba(255, 255, 255, 0.92), 0 3px 10px rgba(45, 27, 12, 0.12);
}
.cream-sidebar {
    background: linear-gradient(to bottom, #f9f1e3, #ebdcc4);
    border: 1px solid #c4a886; border-top-color: #ffffff; border-radius: 14px; padding: 8px;
    box-shadow: inset 0 1px 0 rgba(255, 255, 255, 0.88);
}
.cream-card {
    background: linear-gradient(to bottom, #fffdf9, #f5ead9);
    border: 1px solid #bfa382; border-top-color: #ffffff; border-radius: 14px; padding: 12px;
    box-shadow: inset 0 1px 0 rgba(255, 255, 255, 0.92), 0 3px 10px rgba(45, 27, 12, 0.10);
}
.cream-title { font-size: 16px; font-weight: bold; color: #2d1b0c; }
.cream-subtitle { font-size: 12px; color: #6b5844; }
.cream-big-digits { font-size: 42px; font-weight: bold; color: #2d1b0c; }
.cream-med-digits { font-size: 28px; font-weight: bold; color: #2d1b0c; }
button.cream-btn, togglebutton.cream-btn, combobox button {
    background: linear-gradient(to bottom, #fffaf0, #e5d0b1); color: #2d1b0c;
    border: 1px solid #b5946e; border-top-color: #ffffff; border-radius: 10px;
    padding: 5px 12px; font-weight: bold; font-size: 12px;
    box-shadow: inset 0 1px 0 rgba(255, 255, 255, 0.9), 0 1px 2px rgba(45, 27, 12, 0.12);
}
button.cream-btn:hover, togglebutton.cream-btn:hover, combobox button:hover {
    background: linear-gradient(to bottom, #ffffff, #edd8ba); border-color: #c9853b;
}
button.cream-btn:disabled { opacity: 0.55; }
button.cream-btn.accent, togglebutton.cream-btn:checked {
    background: linear-gradient(to bottom, #df9c4f, #bd762b); border-color: #8f5316; color: #ffffff;
}
button.cream-btn.danger {
    background: linear-gradient(to bottom, #df7058, #b54530); border-color: #802818; color: #ffffff;
}
button.cream-nav-item {
    background: transparent; background-image: none; border: 1px solid transparent;
    border-radius: 10px; padding: 6px 10px; color: #2d1b0c; box-shadow: none;
}
button.cream-nav-item:hover { background-color: rgba(201, 133, 59, 0.16); border-color: #c7ad8d; }
button.cream-nav-item.active {
    background: linear-gradient(to bottom, #df9c4f, #bd762b); border-color: #8f5316;
    color: #ffffff; font-weight: bold;
}
button.cream-nav-item.active label { color: #ffffff; }
entry.cream-entry, searchentry.cream-entry, spinbutton {
    background-color: #fffdf9; color: #2d1b0c; border: 1px solid #b5946e;
    border-radius: 10px; padding: 5px 10px;
}
textview.cream-textview text { background-color: #fffdf9; color: #2d1b0c; }
list { background-color: transparent; color: #2d1b0c; }
list row { border-radius: 8px; margin: 1px 2px; padding: 2px 4px; color: #2d1b0c; }
list row:hover { background-color: rgba(201, 133, 59, 0.14); }
list row:selected { background: linear-gradient(to bottom, #df9c4f, #bd762b); color: #ffffff; }
list row:selected label, list row:selected .cream-title, list row:selected .cream-subtitle { color: #ffffff; }
scale trough, progressbar trough { background-color: #e4d2b7; border: 1px solid #bfa382; border-radius: 6px; min-height: 8px; }
scale highlight, progressbar progress { background: linear-gradient(to right, #df9c4f, #bd762b); border-radius: 6px; }
scale slider { background: linear-gradient(to bottom, #fffdf9, #e5d0b1); border: 1px solid #8f5316; border-radius: 10px; min-width: 16px; min-height: 16px; }
checkbutton check { background-color: #fffdf9; border: 1px solid #b5946e; border-radius: 4px; }
checkbutton check:checked { background-color: #bd762b; border-color: #8f5316; color: #ffffff; }
"""

_APPLIED = False

def apply_cream_style(win: Gtk.Window):
    global _APPLIED
    win.get_style_context().add_class("cream-app-win")
    if not _APPLIED:
        provider = Gtk.CssProvider()
        provider.load_from_data(CREAM_CSS.encode("utf-8"))
        Gtk.StyleContext.add_provider_for_screen(
            Gdk.Screen.get_default(), provider, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION
        )
        _APPLIED = True

def align_btn_left(btn: Gtk.Button) -> Gtk.Button:
    child = btn.get_child()
    if isinstance(child, Gtk.Label):
        child.set_xalign(0.0)
        child.set_ellipsize(Pango.EllipsizeMode.END)
    return btn

def safe_read_json(path: str, default):
    if not os.path.isfile(path):
        return default
    try:
        with open(path, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return default

def atomic_write_json(path: str, data):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = f"{path}.tmp.{os.getpid()}"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, path)