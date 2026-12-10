import shutil
import subprocess
import time
import gi

gi.require_version("Gtk", "3.0")
gi.require_version("Gdk", "3.0")
gi.require_version("GdkX11", "3.0")
gi.require_version("Wnck", "3.0")
from gi.repository import Gtk, Gdk, GdkX11, GLib, Wnck


SHELL_WINDOW_TITLES = {
    "Tablet Home",
    "Tablet Status Bar",
    "Tablet Nav Dock",
    "Tablet App Drawer",
    "Tablet Recents",
}


def get_primary_geom():
    display = Gdk.Display.get_default()
    if display is None:
        return Gdk.Rectangle()
    mon = display.get_primary_monitor()
    if mon is None and display.get_n_monitors() > 0:
        mon = display.get_monitor(0)
    if mon is not None:
        return mon.get_geometry()
    return Gdk.Rectangle()


class WindowController:
    TOP_MARGIN = 37
    BOTTOM_MARGIN = 112

    def __init__(self, on_change_cb):
        self.on_change = on_change_cb
        self.skip_xids = set()
        self.focus_history = []
        self._last_active_xid = None
        self._anchor_gdk_win = None
        self._change_idle_id = 0
        self.screen = Wnck.Screen.get_default()
        if self.screen is not None:
            self.screen.force_update()
            self._sync_initial_history()
            self.screen.connect("window-opened", self._on_win_opened)
            self.screen.connect("window-closed", self._on_win_closed)
            self.screen.connect("active-window-changed", self._on_active_changed)

    def _schedule_change(self):
        if self._change_idle_id:
            return
        def _fire():
            self._change_idle_id = 0
            if callable(self.on_change):
                self.on_change()
            return False
        self._change_idle_id = GLib.idle_add(_fire)

    def _is_trackable(self, w) -> bool:
        if w is None:
            return False
        try:
            xid = w.get_xid()
        except Exception:
            return False
        if xid in self.skip_xids:
            return False
        try:
            wtype = w.get_window_type()
            if wtype not in (Wnck.WindowType.NORMAL, Wnck.WindowType.DIALOG):
                return False
            if w.is_skip_tasklist():
                return False
            title = (w.get_name() or "").strip()
            return bool(title) and title not in SHELL_WINDOW_TITLES
        except Exception:
            return False

    def _sync_initial_history(self):
        if self.screen is None:
            return
        active = self.screen.get_active_window()
        if self._is_trackable(active):
            xid = active.get_xid()
            self.focus_history.append(xid)
            self._last_active_xid = xid

    def _on_win_opened(self, _screen, opened_win):
        if opened_win is not None:
            try:
                opened_win.connect("state-changed", lambda *_: self._schedule_change())
            except Exception:
                pass
        self._schedule_change()

    def _on_win_closed(self, _screen, closed_win):
        if closed_win is not None:
            try:
                xid = closed_win.get_xid()
            except Exception:
                xid = None
            if xid is not None:
                self.focus_history = [i for i in self.focus_history if i != xid]
                if self._last_active_xid == xid:
                    self._last_active_xid = self.focus_history[-1] if self.focus_history else None
        self._schedule_change()

    def _on_active_changed(self, _screen, _prev_win):
        if self.screen is None:
            return
        try:
            active = self.screen.get_active_window()
            if self._is_trackable(active):
                xid = active.get_xid()
                if xid != self._last_active_xid:
                    if xid in self.focus_history:
                        self.focus_history.remove(xid)
                    self.focus_history.append(xid)
                    self.focus_history = self.focus_history[-20:]
                    self._last_active_xid = xid
        except Exception:
            pass
        self._schedule_change()

    def register_shell_window(self, gtk_win):
        gdk_win = gtk_win.get_window()
        if gdk_win:
            try:
                self.skip_xids.add(gdk_win.get_xid())
                if self._anchor_gdk_win is None:
                    self._anchor_gdk_win = gdk_win
            except Exception:
                pass

    def get_x_time(self) -> int:
        ev_t = Gtk.get_current_event_time()
        if ev_t and ev_t > 0:
            return int(ev_t)
        if self._anchor_gdk_win is not None:
            try:
                srv_t = int(GdkX11.x11_get_server_time(self._anchor_gdk_win))
                if srv_t > 0:
                    return srv_t
            except Exception:
                pass
        return int(time.monotonic() * 1000) & 0x7FFFFFFF

    def get_normal_windows(self) -> list:
        if self.screen is None:
            return []
        res = []
        seen = set()
        for w in self.screen.get_windows():
            try:
                xid = w.get_xid()
                if xid in self.skip_xids or xid in seen:
                    continue
                if w.get_window_type() not in (Wnck.WindowType.NORMAL, Wnck.WindowType.DIALOG):
                    continue
                if w.is_skip_tasklist():
                    continue
                cls_grp = (w.get_class_group_name() or "").lower()
                cls_inst = (w.get_class_instance_name() or "").lower()
                if cls_grp in ("mate-panel", "marco", "caja", "xfce4-panel", "lxpanel", "plank") or cls_inst in ("mate-panel", "marco", "caja"):
                    continue
                title = (w.get_name() or "").strip()
                if not title or title in SHELL_WINDOW_TITLES:
                    continue
                seen.add(xid)
                res.append(w)
            except Exception:
                continue
        return res

    def has_active_app_windows(self) -> bool:
        for w in self.get_normal_windows():
            try:
                if not w.is_minimized():
                    return True
            except Exception:
                continue
        return False

    def find_matching_windows(self, desktop_id: str, app_info: dict) -> list:
        wm_cls = app_info.get("wm_class", "")
        short_id = desktop_id[:-8].lower() if len(desktop_id) > 8 else desktop_id.lower()
        matched = []
        for w in self.get_normal_windows():
            try:
                cg = (w.get_class_group_name() or "").lower()
                ci = (w.get_class_instance_name() or "").lower()
                if (wm_cls and (wm_cls in cg or wm_cls in ci)) or (short_id in cg or short_id in ci):
                    matched.append(w)
            except Exception:
                continue
        return matched

    def activate_window(self, win):
        if win is None:
            return False
        try:
            ts = self.get_x_time()
            if self.screen is not None and self.screen.get_workspace_count() > 0:
                ws0 = self.screen.get_workspace(0)
                if ws0 is not None and win.get_workspace() != ws0:
                    try:
                        win.move_to_workspace(ws0)
                    except Exception:
                        pass
            if win.is_minimized():
                win.unminimize(ts)
            if win.is_shaded():
                win.unshade(ts)
            win.activate(ts)
        except Exception:
            pass
        return False

    def toggle_minimize(self, win):
        if win is None:
            return
        if win.is_minimized():
            self.activate_window(win)
        else:
            win.minimize()

    def toggle_maximize(self, win):
        if win is None:
            return
        if win.is_minimized():
            win.unminimize(self.get_x_time())
        if win.is_maximized():
            win.unmaximize()
        else:
            win.maximize()
        self.activate_window(win)

    def toggle_above(self, win):
        if win is None:
            return
        try:
            if win.is_above():
                win.unmake_above()
            else:
                win.make_above()
            self.activate_window(win)
        except Exception:
            pass

    def go_home(self):
        for w in self.get_normal_windows():
            try:
                if not w.is_minimized():
                    w.minimize()
            except Exception:
                pass

    def snap_half(self, win, side: str):
        geom = get_primary_geom()
        if geom.width <= 0 or geom.height <= 0:
            return
        usable_h = max(200, geom.height - self.TOP_MARGIN - self.BOTTOM_MARGIN)
        half_w = geom.width // 2
        x = geom.x if side == "left" else geom.x + half_w
        y = geom.y + self.TOP_MARGIN
        if win.is_maximized():
            win.unmaximize()
        self.activate_window(win)
        flags = (
            Wnck.WindowMoveResizeMask.X
            | Wnck.WindowMoveResizeMask.Y
            | Wnck.WindowMoveResizeMask.WIDTH
            | Wnck.WindowMoveResizeMask.HEIGHT
        )
        win.set_geometry(Wnck.WindowGravity.NORTHWEST, flags, x, y, half_w, usable_h)

    def go_previous_app(self) -> bool:
        if self.screen is None:
            return False
        normal_by_xid = {w.get_xid(): w for w in self.get_normal_windows() if not w.is_minimized()}
        active = self.screen.get_active_window()
        active_xid = active.get_xid() if active else None
        self.focus_history = [x for x in self.focus_history if x in normal_by_xid]
        for xid in reversed(self.focus_history):
            if xid != active_xid and xid in normal_by_xid:
                self.activate_window(normal_by_xid[xid])
                return True
        for xid, win in normal_by_xid.items():
            if xid != active_xid:
                self.activate_window(win)
                return True
        return False

    def send_back_to_active(self):
        if self.go_previous_app():
            return
        if self.screen is None:
            return
        active = self.screen.get_active_window()
        if not active or active.get_xid() in self.skip_xids:
            return
        if active.get_window_type() == Wnck.WindowType.DIALOG:
            active.close(self.get_x_time())
            return
        if shutil.which("xdotool"):
            try:
                subprocess.Popen(["xdotool", "key", "Escape"])
            except Exception:
                pass
