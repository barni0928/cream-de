import datetime
import os
import shutil
import subprocess
import signal
import sys
import gi

gi.require_version("Gtk", "3.0")
gi.require_version("Gdk", "3.0")
from gi.repository import Gtk, Gdk, GdkPixbuf, GLib, Pango

from core.apps import load_desktop_entries, launch_desktop, make_icon, get_sys_stats
from core.state import DEFAULT_LAYOUT, load_layout, save_layout
from core.wm import WindowController, get_primary_geom
from ui.bars import TabletStatusBar, TabletNavDock
from ui.overlays import AppDrawerOverlay, RecentsOverlay

def _sanitize_page_title(title, idx=0):
    if not isinstance(title, str) or not title.strip():
        return "Главный экран" if idx == 0 else f"Экран {idx + 1}"
    # Исправление двойного UTF-8->CP1251/Latin1 и битых символов
    if "Р" in title and any(ch in title for ch in ("ґ", "»", "Џ", "Ѓ", "Ђ", "С")):
        try:
            fixed = title.encode("cp1251").decode("utf-8")
            if fixed.strip():
                return fixed.strip()
        except Exception:
            return "Главный экран" if idx == 0 else f"Экран {idx + 1}"
    return title.strip()

def _resolve_grid_collisions(page, cols=6, rows=4):
    cols = max(4, int(cols))
    rows = max(3, int(rows))
    occupied = set()

    def can_place(c, r, w, h):
        if c < 0 or r < 0 or c + w > cols or r + h > rows:
            return False
        for rr in range(r, r + h):
            for cc in range(c, c + w):
                if (cc, rr) in occupied:
                    return False
        return True

    def mark_place(c, r, w, h):
        for rr in range(r, r + h):
            for cc in range(c, c + w):
                occupied.add((cc, rr))

    def find_free(w, h):
        for rr in range(rows - h + 1):
            for cc in range(cols - w + 1):
                if can_place(cc, rr, w, h):
                    return cc, rr
        return None

    # Сначала размещаем виджеты (они занимают несколько ячеек)
    valid_widgets = []
    for w in page.get("widgets", []):
        sw = max(1, min(cols, int(w.get("w", w.get("span_w", 2)))))
        sh = max(1, min(rows, int(w.get("h", w.get("span_h", 2)))))
        c = int(w.get("col", w.get("x", 0)))
        r = int(w.get("row", w.get("y", 0)))
        if not can_place(c, r, sw, sh):
            pos = find_free(sw, sh)
            if pos is None:
                continue
            c, r = pos
        w["col"] = w["x"] = c
        w["row"] = w["y"] = r
        w["w"] = w["span_w"] = sw
        w["h"] = w["span_h"] = sh
        mark_place(c, r, sw, sh)
        valid_widgets.append(w)
    page["widgets"] = valid_widgets

    # Затем размещаем иконки приложений и папок в оставшиеся свободные ячейки
    valid_items = []
    for it in page.get("items", []):
        c = int(it.get("col", it.get("x", 0)))
        r = int(it.get("row", it.get("y", 0)))
        if not can_place(c, r, 1, 1):
            pos = find_free(1, 1)
            if pos is None:
                continue
            c, r = pos
        it["col"] = it["x"] = c
        it["row"] = it["y"] = r
        mark_place(c, r, 1, 1)
        valid_items.append(it)
    page["items"] = valid_items
    return page


CREAM_SUITE_DIR = "/usr/lib/cream-suite"
if os.path.isdir(CREAM_SUITE_DIR) and CREAM_SUITE_DIR not in sys.path:
    sys.path.insert(0, CREAM_SUITE_DIR)

build_widget_box = None
for _mod_name in ("cream_widget_catalog", "cream_widget_Catalog"):
    try:
        _mod = __import__(_mod_name, fromlist=["build_widget_box"])
        build_widget_box = getattr(_mod, "build_widget_box", None)
        if build_widget_box is not None:
            break
    except Exception:
        pass

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
RU_WEEKDAYS_FULL = ("Понедельник", "Вторник", "Среда", "Четверг", "Пятница", "Суббота", "Воскресенье")


def _fmt_ru_hero_date(dt: datetime.datetime) -> str:
    return f"{RU_WEEKDAYS_FULL[dt.weekday()]}, {dt.day:02d}.{dt.month:02d}"


DND_TARGET = Gtk.TargetEntry.new("TABLET_ITEM", Gtk.TargetFlags.SAME_APP, 200)
_ACTIVE_SHELL = None


def log_msg(msg: str):
    ts = datetime.datetime.now().strftime("%H:%M:%S")
    print(f"[{ts}] {msg}", file=sys.stderr, flush=True)


def _tb_add_page(s):
    ps = s.layout.setdefault("pages", [])
    ps.append({"title": f"Экран {len(ps)+1}", "show_hero": False, "apps": [], "widgets": []})
    s.page_index = len(ps) - 1
    if hasattr(s, "rebuild_all"):
        s.rebuild_all()

def _tb_del_page(s):
    ps = s.layout.get("pages", [])
    cur = getattr(s, "page_index", 0)
    if len(ps) > 1 and 0 <= cur < len(ps):
        ps.pop(cur)
        s.page_index = max(0, min(cur, len(ps) - 1))
        if hasattr(s, "rebuild_all"):
            s.rebuild_all()

def _tb_ctx(s, ev):
    if ev.button != 3:
        return False
    m = Gtk.Menu()
    i1 = Gtk.MenuItem(label="➕ Добавить новый экран")
    i1.connect("activate", lambda *_: _tb_add_page(s))
    m.append(i1)
    if len(s.layout.get("pages", [])) > 1:
        i2 = Gtk.MenuItem(label="🗑 Удалить текущий экран")
        i2.connect("activate", lambda *_: _tb_del_page(s))
        m.append(i2)
    m.append(Gtk.SeparatorMenuItem())
    for lbl, cmd in [("🖼 Сменить обои", ["cream-photos"]), ("💻 Терминал", ["cream-terminal"]), ("📁 Файлы", ["cream-files"])]:
        it = Gtk.MenuItem(label=lbl)
        it.connect("activate", lambda _m, c=cmd: subprocess.Popen(c) if shutil.which(c[0]) else None)
        m.append(it)
    m.show_all()
    s._ctx = m
    m.popup(None, None, None, None, ev.button, ev.time)
    return True

def _tb_plus_add(shell):
    _tb_add_page(shell)

class TabletBevelShell(Gtk.Window):
    def __init__(self):
        global _ACTIVE_SHELL
        super().__init__(title="Tablet Home")
        _ACTIVE_SHELL = self
        self.layout = load_layout()
        self.layout.setdefault("dock_autohide", True)
        self.layout.setdefault("top_autohide", True)
        self.layout.setdefault("dock", [])
        self.entries = load_desktop_entries()
        self.page_index = 0
        self.edit_mode = False
        self.swipe_start_x = None
        self.swipe_start_y = None
        self._drop_mode = None

        self.set_role("tablet-home")
        self.set_decorated(False)
        self.set_skip_taskbar_hint(True)
        self.set_skip_pager_hint(True)
        self.set_type_hint(Gdk.WindowTypeHint.DESKTOP)
        self.set_keep_below(True)
        self.set_accept_focus(True)
        vis = self.get_screen().get_rgba_visual()
        if vis:
            self.set_visual(vis)
        self.get_style_context().add_class("desktop-root")
        self.add_events(Gdk.EventMask.KEY_PRESS_MASK)

        geom = get_primary_geom()
        self.set_default_size(geom.width, geom.height)
        self.move(geom.x, geom.y)
        self.resize(geom.width, geom.height)

        provider = Gtk.CssProvider()
        provider.load_from_path(os.path.join(BASE_DIR, "theme.css"))
        Gtk.StyleContext.add_provider_for_screen(
            Gdk.Screen.get_default(), provider, Gtk.STYLE_PROVIDER_PRIORITY_USER
        )

        self.wm = WindowController(self.on_windows_changed)

        overlay = Gtk.Overlay()
        self.add(overlay)

        self.bg_image = Gtk.Image()
        self.load_wallpaper(geom.width, geom.height)
        overlay.add(self.bg_image)

        root = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
        root.set_margin_top(46)
        root.set_margin_bottom(124)
        root.set_margin_start(44)
        root.set_margin_end(44)
        overlay.add_overlay(root)

        self.edit_bar = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        self.edit_bar.set_halign(Gtk.Align.CENTER)
        self.edit_bar.set_no_show_all(True)
        self.edit_bar.hide()
        root.pack_start(self.edit_bar, False, False, 0)
        for label, cb in [
            ("+ Папка", self.on_add_folder),
            ("Папка из выбранных", self.on_make_folder_from_page),
            ("+ Экран", self.on_add_page),
            ("Настройки", self.open_layout_settings_dialog),
            ("Сортировать", self.on_sort_page),
            ("Колонки", self.on_cycle_columns),
            ("Автоскрытие дока", self.on_toggle_dock_autohide),
            ("Автоскрытие верха", self.on_toggle_top_autohide),
            ("Обои", self.on_change_wallpaper),
            ("Сброс раскладки", self.on_reset_layout),
        ]:
            b = Gtk.Button(label=label)
            b.get_style_context().add_class("bevel-pill")
            b.connect("clicked", cb)
            self.edit_bar.pack_start(b, False, False, 0)

        swipe_box = Gtk.EventBox()
        swipe_box.set_visible_window(False)
        swipe_box.add_events(Gdk.EventMask.BUTTON_PRESS_MASK | Gdk.EventMask.BUTTON_RELEASE_MASK)
        swipe_box.connect("button-press-event", self._on_swipe_press)
        swipe_box.connect("button-release-event", self._on_swipe_release)
        root.pack_start(swipe_box, True, True, 0)

        self.stack = Gtk.Stack()
        self.stack.set_transition_type(Gtk.StackTransitionType.SLIDE_LEFT_RIGHT)
        self.stack.set_transition_duration(220)
        swipe_box.add(self.stack)

        self.dots_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        self.dots_box.set_halign(Gtk.Align.CENTER)
        self.dots_box.set_margin_bottom(6)
        root.pack_start(self.dots_box, False, False, 0)

        self.drawer = AppDrawerOverlay(self)
        self.recents = RecentsOverlay(self)
        self.status_bar = TabletStatusBar(self)
        self.nav_dock = TabletNavDock(self, DND_TARGET)

        from gi.repository import Gdk as _Gdk; self.add_events(_Gdk.EventMask.BUTTON_PRESS_MASK); self.connect("button-press-event",lambda _w,ev:_tb_ctx(self,ev)); _tb_force_btn_mask=1
        self.connect("delete-event", lambda *_: True)
        self.connect("key-press-event", self._on_shell_key)
        self.connect("realize", self._on_home_realize)
        self.connect("map-event", self._on_home_map)

        Gdk.Screen.get_default().connect("size-changed", self._on_screen_resized)
        Gdk.Screen.get_default().connect("monitors-changed", self._on_screen_resized)

        self.edit_mode = False
        self.rebuild_all()
        self.show_all()
        self.status_bar.show_all()
        self.status_bar.reposition(force=True)
        self.nav_dock.show_all()
        self.nav_dock.reposition(force=True)
        self.drawer.hide()
        self.recents.hide()
        self.status_bar.edit_btn.set_active(False)
        self.edit_bar.hide()
        GLib.timeout_add_seconds(5, self._tick_widgets)
        log_msg(f"TabletBevelShell инициализирован (multi-window, geom={geom.width}x{geom.height}+{geom.x}+{geom.y})")

    def _on_home_realize(self, *_args):
        self.wm.register_shell_window(self)
        gdk_w = self.get_window()
        if gdk_w:
            gdk_w.lower()

    def _on_home_map(self, *_args):
        geom = get_primary_geom()
        if geom.width > 0 and geom.height > 0:
            self.move(geom.x, geom.y)
            self.resize(geom.width, geom.height)
        gdk_w = self.get_window()
        if gdk_w:
            gdk_w.lower()
        return False

    def has_open_overlay(self) -> bool:
        d_vis = hasattr(self, "drawer") and self.drawer.get_visible()
        r_vis = hasattr(self, "recents") and self.recents.get_visible()
        return bool(d_vis or r_vis)

    def _on_overlay_state_changed(self):
        self._sync_bars_autohide()


    def _close_home_search_win(self):
        w = getattr(self, "_home_search_win", None)
        if w is not None:
            try:
                w.destroy()
            except Exception:
                pass
            self._home_search_win = None


    def open_drawer_from_topbar_search(self):
        self._close_home_search_win()
        self.recents.close_overlay()
        ent = getattr(getattr(self, "status_bar", None), "search_entry", None)
        q = ent.get_text() if ent is not None else ""
        if getattr(self, "drawer", None) is not None:
            self.drawer.open_drawer(focus_search=True, query=q)


    def on_topbar_search_query(self, query: str, force_open: bool = False):
        self._close_home_search_win()
        self.recents.close_overlay()
        q = (query or "").strip()
        if getattr(self, "drawer", None) is not None:
            if q or force_open or self.drawer.get_visible():
                self.drawer.open_drawer(focus_search=True, query=query)

    def reload_from_disk(self):
        log_msg("Live reload конфигурации по SIGUSR1")
        self.layout = load_layout()
        self.entries = load_desktop_entries()
        geom = get_primary_geom()
        self.load_wallpaper(geom.width, geom.height)
        if hasattr(self, "status_bar"):
            self.status_bar.rebuild_modules()
        self.rebuild_all()
        return False

    def _on_shell_key(self, _w, event):
        if event.keyval == Gdk.KEY_Escape and self.has_open_overlay():
            self.drawer.close_overlay()
            self.recents.close_overlay()
            return True
        state = event.state & (Gdk.ModifierType.SUPER_MASK | Gdk.ModifierType.MOD1_MASK | Gdk.ModifierType.CONTROL_MASK)
        if state == Gdk.ModifierType.SUPER_MASK and event.keyval in (Gdk.KEY_a, Gdk.KEY_A):
            self.toggle_drawer(focus_search=True)
            return True
        if state == Gdk.ModifierType.MOD1_MASK and event.keyval == Gdk.KEY_F1:
            self.toggle_drawer(focus_search=False)
            return True
        if state == Gdk.ModifierType.SUPER_MASK and event.keyval == Gdk.KEY_Tab:
            self.toggle_recents()
            return True
        if state == Gdk.ModifierType.MOD1_MASK and event.keyval == Gdk.KEY_Left:
            self.switch_page(-1)
            return True
        if state == Gdk.ModifierType.MOD1_MASK and event.keyval == Gdk.KEY_Right:
            self.switch_page(1)
            return True
        return False

    def _raise_bars(self):
        return False

    def is_on_home_screen(self) -> bool:
        if self.has_open_overlay():
            return False
        if not hasattr(self, "wm"):
            return True
        return not any(not w.is_minimized() for w in self.wm.get_normal_windows())

    def _sync_bars_autohide(self):
        if hasattr(self, "status_bar"):
            self.status_bar.sync_autohide_state()
        if hasattr(self, "nav_dock"):
            self.nav_dock.sync_autohide_state()

    def _on_screen_resized(self, *_args):
        geom = get_primary_geom()
        self.move(geom.x, geom.y)
        self.resize(geom.width, geom.height)
        self.load_wallpaper(geom.width, geom.height)
        if hasattr(self, "status_bar"):
            self.status_bar.reposition(force=True)
        if hasattr(self, "nav_dock"):
            self.nav_dock.reposition(force=True)
        if hasattr(self, "drawer") and self.drawer.get_visible():
            self.drawer.reposition()
        if hasattr(self, "recents") and self.recents.get_visible():
            self.recents.reposition()

    def load_wallpaper(self, w: int, h: int):
        wp = self.layout.get("wallpaper", "")
        if not (wp and os.path.isfile(wp)):
            wp_dir = os.path.expanduser("~/Pictures/Wallpapers")
            if os.path.isdir(wp_dir):
                cands = sorted(
                    os.path.join(wp_dir, fn)
                    for fn in os.listdir(wp_dir)
                    if fn.lower().endswith((".jpg", ".jpeg", ".png", ".webp"))
                )
                if cands:
                    wp = cands[0]
                    self.layout["wallpaper"] = wp
        if wp and os.path.isfile(wp) and w > 0 and h > 0:
            try:
                raw = GdkPixbuf.Pixbuf.new_from_file(wp)
                rw, rh = raw.get_width(), raw.get_height()
                if rw > 0 and rh > 0:
                    scale = max(w / rw, h / rh)
                    sw, sh = max(w, int(round(rw * scale))), max(h, int(round(rh * scale)))
                    scaled = raw.scale_simple(sw, sh, GdkPixbuf.InterpType.BILINEAR)
                    ox = max(0, (sw - w) // 2)
                    oy = max(0, (sh - h) // 2)
                    pb = scaled.new_subpixbuf(ox, oy, min(w, sw - ox), min(h, sh - oy))
                else:
                    pb = raw
                self.bg_image.set_from_pixbuf(pb)
            except Exception as exc:
                log_msg(f"Ошибка загрузки обоев {wp}: {exc}")

    def on_windows_changed(self):
        if not hasattr(self, "nav_dock"):
            return
        wins = self.wm.get_normal_windows()
        self.nav_dock.recents_btn.set_label(f"III ({len(wins)})" if wins else "III")
        self.nav_dock.rebuild()
        self._sync_bars_autohide()
        if hasattr(self, "recents") and self.recents.get_visible():
            self.recents.rebuild()

    def press_home(self):
        log_msg("press_home")
        self.drawer.close_overlay()
        self.recents.close_overlay()
        wins = self.wm.get_normal_windows()
        has_visible = any(not w.is_minimized() for w in wins)
        if has_visible:
            self.wm.go_home()
        elif self.page_index != 0:
            self.page_index = 0
            self.update_page_view()
        self._sync_bars_autohide()

    def press_back(self):
        log_msg("press_back")
        if self.drawer.get_visible():
            self.drawer.close_overlay()
            return
        if self.recents.get_visible():
            self.recents.close_overlay()
            return
        self.wm.send_back_to_active()
        self._sync_bars_autohide()

    def toggle_drawer(self, focus_search=False):
        log_msg(f"toggle_drawer(focus_search={focus_search})")
        self.recents.close_overlay()
        if self.drawer.get_visible():
            self.drawer.close_overlay()
        else:
            self.drawer.open_drawer(focus_search=focus_search)

    def toggle_recents(self):
        log_msg("toggle_recents")
        self.drawer.close_overlay()
        self.recents.toggle()

    def _on_swipe_press(self, _w, event):
        if event.button == 1:
            self.swipe_start_x = event.x_root
            self.swipe_start_y = event.y_root
        return False

    def _on_swipe_release(self, _w, event):
        if event.button == 1 and self.swipe_start_x is not None:
            dx = event.x_root - self.swipe_start_x
            dy = abs(event.y_root - self.swipe_start_y)
            self.swipe_start_x = None
            self.swipe_start_y = None
            if abs(dx) > 70 and dy < 140:
                self.switch_page(-1 if dx > 0 else 1)
        return False

    def switch_page(self, delta: int):
        pages = self.layout.get("pages", [])
        for _i, _p in enumerate(pages):
            _p["title"] = _sanitize_page_title(_p.get("title", ""), _i)
        if pages:
            self.page_index = (self.page_index + delta) % len(pages)
            self.update_page_view()

    def update_page_view(self):
        pages = self.layout.get("pages", [])
        for _i, _p in enumerate(pages):
            _p["title"] = _sanitize_page_title(_p.get("title", ""), _i)
        if not pages:
            return
        self.page_index = max(0, min(self.page_index, len(pages) - 1))
        self.stack.set_visible_child_name(f"page_{self.page_index}")
        self.edit_bar.set_visible(self.edit_mode)
        title = pages[self.page_index].get("title", "Экран")
        cols = max(1, int(self.layout.get("grid_columns", 8)))
        dock_ah = "авто" if self.layout.get("dock_autohide", True) else "закреплён"
        top_ah = "авто" if self.layout.get("top_autohide", True) else "закреплён"
        if hasattr(self, "status_bar"):
            self.status_bar.page_lbl.set_text(
                f"{title} • Кол: {cols} • Верх: {top_ah} • Док: {dock_ah}" if self.edit_mode else title
            )
        self._rebuild_dots()
        self._sync_bars_autohide()

    def _rebuild_dots(self):
        for ch in self.dots_box.get_children():
            self.dots_box.remove(ch)
        pages = self.layout.get("pages", [])
        n_pages = len(pages)

        prev_btn = Gtk.Button(label="◀")
        prev_btn.set_tooltip_text("Предыдущий экран")
        prev_btn.set_can_focus(False)
        prev_btn.get_style_context().add_class("status-chip")
        prev_btn.set_sensitive(n_pages > 1)
        prev_btn.connect(
            "clicked",
            lambda _b: (setattr(self, "page_index", (self.page_index - 1) % n_pages), self.update_page_view()) if n_pages > 1 else None,
        )
        self.dots_box.pack_start(prev_btn, False, False, 4)

        for i in range(n_pages):
            btn = Gtk.Button()
            btn.set_relief(Gtk.ReliefStyle.NONE)
            btn.set_can_focus(False)
            btn.set_tooltip_text(f"Экран {i + 1}")
            btn.get_style_context().add_class("flat-reset")
            dot = Gtk.Box()
            dot.set_size_request(22 if i == self.page_index else 8, 8)
            dot.get_style_context().add_class("page-dot-active" if i == self.page_index else "page-dot")
            btn.add(dot)
            btn.connect("clicked", lambda _b, idx=i: (setattr(self, "page_index", idx), self.update_page_view()))
            self.dots_box.pack_start(btn, False, False, 0)

        add_page_btn = Gtk.Button(label="+")
        add_page_btn.set_can_focus(False)
        add_page_btn.set_tooltip_text("Добавить новый экран")
        add_page_btn.get_style_context().add_class("flat-reset")
        add_page_btn.connect("clicked", lambda _b, s=self: _tb_plus_add(s))
        self.dots_box.pack_start(add_page_btn, False, False, 6); self.dots_box.show_all()
        next_btn = Gtk.Button(label="▶")
        next_btn.set_tooltip_text("Следующий экран")
        next_btn.set_can_focus(False)
        next_btn.get_style_context().add_class("status-chip")
        next_btn.set_sensitive(n_pages > 1)
        next_btn.connect(
            "clicked",
            lambda _b: (setattr(self, "page_index", (self.page_index + 1) % n_pages), self.update_page_view()) if n_pages > 1 else None,
        )
        self.dots_box.pack_start(next_btn, False, False, 4)
        self.dots_box.show_all()

    def _build_hero_area(self) -> Gtk.Box:
        hero = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=24)
        hero.set_margin_top(16)
        hero.set_margin_bottom(10)

        wcard = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        wcard.get_style_context().add_class("tablet-widget-card")
        wcard.set_size_request(196, 156)
        wcard.set_valign(Gtk.Align.START)

        now = datetime.datetime.now()
        self.hero_time = Gtk.Label(label=now.strftime("%H:%M"))
        self.hero_time.set_xalign(0)
        self.hero_time.get_style_context().add_class("title-xl")

        self.hero_date = Gtk.Label(label=_fmt_ru_hero_date(now))
        self.hero_date.set_xalign(0)
        self.hero_date.get_style_context().add_class("title-md")

        self.hero_sys = Gtk.Label(label=get_sys_stats())
        self.hero_sys.set_xalign(0)
        self.hero_sys.get_style_context().add_class("sub-mute")

        wcard.pack_start(self.hero_time, False, False, 0)
        wcard.pack_start(self.hero_date, False, False, 0)
        wcard.pack_start(Gtk.Box(), True, True, 0)
        wcard.pack_start(self.hero_sys, False, False, 0)
        hero.pack_start(wcard, False, False, 0)

        hero.pack_start(Gtk.Box(), True, True, 0)

        search_btn = Gtk.Button()
        search_btn.set_relief(Gtk.ReliefStyle.NONE)
        search_btn.get_style_context().add_class("flat-reset")
        search_btn.get_style_context().add_class("tablet-search-wrap")
        search_btn.set_valign(Gtk.Align.END)

        pill = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=12)
        pill.get_style_context().add_class("tablet-search-pill")
        pill.set_size_request(380, 44)
        pill.pack_start(make_icon("system-search-symbolic", 20), False, False, 0)
        s_lbl = Gtk.Label(label="Поиск приложений и программ...")
        s_lbl.get_style_context().add_class("sub-mute")
        pill.pack_start(s_lbl, False, False, 0)

        search_btn.add(pill)
        search_btn.connect("clicked", lambda _b: self.toggle_drawer(focus_search=True))
        hero.pack_start(search_btn, False, False, 0)

        return hero

    def _on_widget_search(self, query: str):
        self.drawer.open_drawer(focus_search=True)
        self.drawer.search_entry.set_text(query)

    def _update_widget_geom(self, p_idx: int, w_idx: int, col=None, row=None, cspan=None, rspan=None, rebuild=True):
        pages = self.layout.get("pages", [])
        for _i, _p in enumerate(pages):
            _p["title"] = _sanitize_page_title(_p.get("title", ""), _i)
        if not (0 <= p_idx < len(pages)):
            return
        wlist = pages[p_idx].get("widgets", [])
        if not (0 <= w_idx < len(wlist)):
            return
        wcfg = wlist[w_idx]
        cols = max(1, int(self.layout.get("grid_columns", 8)))
        if cspan is not None:
            wcfg["col_span"] = max(1, min(cols, int(cspan)))
        if rspan is not None:
            wcfg["row_span"] = max(1, min(4, int(rspan)))
        cur_cspan = max(1, int(wcfg.get("col_span", 2)))
        if col is not None:
            wcfg["col"] = max(0, min(max(0, cols - cur_cspan), int(col)))
        else:
            wcfg["col"] = max(0, min(max(0, cols - cur_cspan), int(wcfg.get("col", 0))))
        if row is not None:
            wcfg["row"] = max(0, min(12, int(row)))
        if rebuild:
            self.rebuild_all()
        else:
            save_layout(self.layout)

    def _remove_widget_at(self, p_idx: int, w_idx: int):
        pages = self.layout.get("pages", [])
        for _i, _p in enumerate(pages):
            _p["title"] = _sanitize_page_title(_p.get("title", ""), _i)
        if 0 <= p_idx < len(pages):
            wlist = pages[p_idx].get("widgets", [])
            if 0 <= w_idx < len(wlist):
                wlist.pop(w_idx)
                self.rebuild_all()

    def _open_widget_context_menu(self, anchor, p_idx: int, w_idx: int, wcfg: dict, event=None):
        menu = Gtk.Menu()
        title = wcfg.get("title", wcfg.get("id", "Виджет"))
        hdr = Gtk.MenuItem(label=f"{title} ({wcfg.get('col_span', 2)}×{wcfg.get('row_span', 1)})")
        hdr.set_sensitive(False)
        menu.append(hdr)
        menu.append(Gtk.SeparatorMenuItem())

        for label, cw, rh in [
            ("Размер: Компактный (2×1)", 2, 1),
            ("Размер: Средний (3×1)", 3, 1),
            ("Размер: Широкий (4×1)", 4, 1),
            ("Размер: Карточка (3×2)", 3, 2),
            ("Размер: Большой (4×2)", 4, 2),
            ("Размер: На всю ширину (6×1)", 6, 1),
        ]:
            it = Gtk.MenuItem(label=label)
            it.connect("activate", lambda _m, c=cw, r=rh: self._update_widget_geom(p_idx, w_idx, cspan=c, rspan=r))
            menu.append(it)

        menu.append(Gtk.SeparatorMenuItem())
        it_edit = Gtk.MenuItem(label="Выключить режим правки" if self.edit_mode else "Включить режим правки (тянуть за угол)")
        it_edit.connect("activate", lambda _m: self.status_bar.edit_btn.set_active(not self.edit_mode))
        menu.append(it_edit)

        if shutil.which("cream-widgets"):
            it_mgr = Gtk.MenuItem(label="Открыть Cream Widgets...")
            it_mgr.connect("activate", lambda _m: os.spawnlp(os.P_NOWAIT, "cream-widgets", "cream-widgets"))
            menu.append(it_mgr)

        it_del = Gtk.MenuItem(label="Убрать виджет с экрана")
        it_del.connect("activate", lambda _m: self._remove_widget_at(p_idx, w_idx))
        menu.append(it_del)

        menu.show_all()
        self._widget_ctx_menu = menu
        btn_num = event.button if event is not None else 3
        ev_time = event.time if (event is not None and getattr(event, "time", 0)) else Gtk.get_current_event_time()
        menu.popup(None, None, None, None, btn_num, ev_time)

    def _build_widgets_grid(self, p_idx: int, widgets_list: list):
        if not widgets_list or build_widget_box is None:
            return None
        cols = max(1, int(self.layout.get("grid_columns", 8)))
        wgrid = Gtk.Grid(column_spacing=14, row_spacing=14)
        wgrid.set_column_homogeneous(True)
        wgrid.set_margin_top(8)
        wgrid.set_margin_bottom(8)

        for w_idx, wcfg in enumerate(widgets_list):
            if not isinstance(wcfg, dict):
                continue
            col = max(0, int(wcfg.get("col", 0)))
            row = max(0, int(wcfg.get("row", 0)))
            cspan = max(1, min(cols, int(wcfg.get("col_span", 2))))
            rspan = max(1, min(4, int(wcfg.get("row_span", 1))))

            box = build_widget_box(wcfg, on_search_cb=self._on_widget_search)
            box.get_style_context().add_class("shell-widget-card")
            box.set_size_request(-1, rspan * 112 + (rspan - 1) * 14)

            ov = Gtk.Overlay()
            ov.add(box)

            def _on_card_press(w, ev, pi=p_idx, wi=w_idx, cfg=wcfg):
                try:
                    log_msg(f'WIDGET_DBG p={pi} i={wi} btn={getattr(ev, "button", None)} type={getattr(ev, "type", None)}')
                except Exception:
                    pass
                if ev.type == Gdk.EventType.BUTTON_PRESS and ev.button == 3:
                    self._open_widget_context_menu(w, pi, wi, cfg, ev)
                    return True
                return False

            box.add_events(Gdk.EventMask.BUTTON_PRESS_MASK)
            box.connect("button-press-event", _on_card_press)

            if self.edit_mode:
                tbar = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=3)
                tbar.get_style_context().add_class("widget-edit-toolbar")
                tbar.set_halign(Gtk.Align.END)
                tbar.set_valign(Gtk.Align.START)
                tbar.set_margin_top(6)
                tbar.set_margin_end(6)

                sz_lbl = Gtk.Label(label=f"{cspan}×{rspan}")
                sz_lbl.get_style_context().add_class("meta-label")
                tbar.pack_start(sz_lbl, False, False, 3)

                for lbl_t, tip_t, fn in [
                    ("←", "Влево", lambda _b, pi=p_idx, wi=w_idx, c=col: self._update_widget_geom(pi, wi, col=c - 1)),
                    ("→", "Вправо", lambda _b, pi=p_idx, wi=w_idx, c=col: self._update_widget_geom(pi, wi, col=c + 1)),
                    ("↑", "Вверх", lambda _b, pi=p_idx, wi=w_idx, r=row: self._update_widget_geom(pi, wi, row=r - 1)),
                    ("↓", "Вниз", lambda _b, pi=p_idx, wi=w_idx, r=row: self._update_widget_geom(pi, wi, row=r + 1)),
                    ("W-", "Уже", lambda _b, pi=p_idx, wi=w_idx, cw=cspan: self._update_widget_geom(pi, wi, cspan=cw - 1)),
                    ("W+", "Шире", lambda _b, pi=p_idx, wi=w_idx, cw=cspan: self._update_widget_geom(pi, wi, cspan=cw + 1)),
                    ("H-", "Ниже", lambda _b, pi=p_idx, wi=w_idx, rh=rspan: self._update_widget_geom(pi, wi, rspan=rh - 1)),
                    ("H+", "Выше", lambda _b, pi=p_idx, wi=w_idx, rh=rspan: self._update_widget_geom(pi, wi, rspan=rh + 1)),
                    ("×", "Убрать", lambda _b, pi=p_idx, wi=w_idx: self._remove_widget_at(pi, wi)),
                ]:
                    btn = Gtk.Button(label=lbl_t)
                    btn.set_tooltip_text(tip_t)
                    btn.get_style_context().add_class("status-chip")
                    btn.connect("clicked", fn)
                    tbar.pack_start(btn, False, False, 0)

                ov.add_overlay(tbar)

                grip_ev = Gtk.EventBox()
                grip_ev.set_halign(Gtk.Align.END)
                grip_ev.set_valign(Gtk.Align.END)
                grip_ev.add_events(
                    Gdk.EventMask.BUTTON_PRESS_MASK
                    | Gdk.EventMask.BUTTON_RELEASE_MASK
                    | Gdk.EventMask.POINTER_MOTION_MASK
                )
                grip_lbl = Gtk.Label(label="◢")
                grip_lbl.set_tooltip_text("Потяните мышью для изменения размера виджета")
                grip_lbl.get_style_context().add_class("widget-resize-grip")
                grip_ev.add(grip_lbl)

                drag_state = {"active": False, "x0": 0.0, "y0": 0.0, "cw0": cspan, "rh0": rspan, "cur_cw": cspan, "cur_rh": rspan}

                def _on_grip_realize(w):
                    gdk_w = w.get_window()
                    if gdk_w:
                        gdk_w.set_cursor(Gdk.Cursor.new_from_name(w.get_display(), "se-resize"))

                def _on_grip_press(_w, ev, st=drag_state, card=box):
                    if ev.button == 1:
                        st["active"] = True
                        st["x0"] = ev.x_root
                        st["y0"] = ev.y_root
                        card.get_style_context().add_class("widget-resizing-active")
                        return True
                    return False

                def _on_grip_motion(_w, ev, st=drag_state, lbl=sz_lbl, card=box, max_c=cols - col):
                    if not st["active"]:
                        return False
                    geom = get_primary_geom()
                    cell_w = max(80.0, ((geom.width if geom.width > 0 else 1280) - 88) / max(1, cols))
                    cell_h = 118.0
                    dc = round((ev.x_root - st["x0"]) / cell_w)
                    dr = round((ev.y_root - st["y0"]) / cell_h)
                    new_cw = max(1, min(max_c, st["cw0"] + dc))
                    new_rh = max(1, min(4, st["rh0"] + dr))
                    if (new_cw, new_rh) != (st["cur_cw"], st["cur_rh"]):
                        st["cur_cw"] = new_cw
                        st["cur_rh"] = new_rh
                        lbl.set_text(f"{new_cw}×{new_rh}")
                        card.set_size_request(int(new_cw * cell_w) - 14, new_rh * 112 + (new_rh - 1) * 14)
                    return True

                def _on_grip_release(_w, ev, st=drag_state, card=box, pi=p_idx, wi=w_idx):
                    if ev.button == 1 and st["active"]:
                        st["active"] = False
                        card.get_style_context().remove_class("widget-resizing-active")
                        self._update_widget_geom(pi, wi, cspan=st["cur_cw"], rspan=st["cur_rh"], rebuild=True)
                        return True
                    return False

                grip_ev.connect("realize", _on_grip_realize)
                grip_ev.connect("button-press-event", _on_grip_press)
                grip_ev.connect("motion-notify-event", _on_grip_motion)
                grip_ev.connect("button-release-event", _on_grip_release)
                ov.add_overlay(grip_ev)

            wgrid.attach(ov, col, row, cspan, rspan)
        return wgrid

    def _tick_widgets(self):
        now = datetime.datetime.now()
        if hasattr(self, "hero_time") and self.hero_time.get_parent():
            self.hero_time.set_text(now.strftime("%H:%M"))
            self.hero_date.set_text(_fmt_ru_hero_date(now))
            self.hero_sys.set_text(get_sys_stats())
        self._sync_bars_autohide()
        return True

    def _vertical_target_index(self, apps_list: list, a_idx: int, cols: int, direction: int):
        n = len(apps_list)
        if cols <= 0 or not (0 <= a_idx < n) or n < 2:
            return None
        cur_row, cur_col = divmod(a_idx, cols)
        dst_row = cur_row + direction
        if dst_row < 0:
            return 0 if a_idx > 0 else None
        row_start = dst_row * cols
        if row_start >= n:
            return (n - 1) if a_idx < (n - 1) else None
        row_end = min(n - 1, row_start + cols - 1)
        return min(row_end, row_start + cur_col)

    def _on_tile_btn_press(self, widget, event, p_idx: int, a_idx: int, item):
        if event.type == Gdk.EventType.BUTTON_PRESS and event.button == 3:
            self.open_tile_context_menu(widget, p_idx, a_idx, item)
            return True
        return False

    def open_tile_context_menu(self, anchor, p_idx: int, a_idx: int, item):
        pop = Gtk.Popover.new(anchor)
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        box.set_border_width(10)

        is_folder = isinstance(item, dict)
        title_txt = item.get("name", "Папка") if is_folder else self.entries.get(item, {}).get("name", item)
        hdr = Gtk.Label(label=title_txt)
        hdr.set_xalign(0)
        hdr.get_style_context().add_class("title-md")
        box.pack_start(hdr, False, False, 0)

        if is_folder:
            b_open = Gtk.Button(label="Открыть папку")
            b_open.get_style_context().add_class("bevel-pill")
            b_open.connect("clicked", lambda _b: (pop.popdown(), self.open_folder_popover(anchor, item)))
            box.pack_start(b_open, False, False, 0)

            b_ren = Gtk.Button(label="Переименовать")
            b_ren.get_style_context().add_class("bevel-pill")
            b_ren.connect("clicked", lambda _b: (pop.popdown(), GLib.idle_add(self._rename_folder, item)))
            box.pack_start(b_ren, False, False, 0)
        else:
            b_run = Gtk.Button(label="Открыть / Фокус")
            b_run.get_style_context().add_class("bevel-pill")
            b_run.connect("clicked", lambda _b, d=item: (pop.popdown(), self.launch_or_focus(d)))
            box.pack_start(b_run, False, False, 0)

            dock_list = self.layout.get("dock", [])
            if item not in dock_list:
                b_dock = Gtk.Button(label="Закрепить в док")
                b_dock.get_style_context().add_class("bevel-pill")
                b_dock.connect("clicked", lambda _b, d=item: (pop.popdown(), self.pin_to_dock(d)))
                box.pack_start(b_dock, False, False, 0)
            else:
                b_undock = Gtk.Button(label="Открепить из дока")
                b_undock.get_style_context().add_class("bevel-pill")
                b_undock.connect("clicked", lambda _b, d=item: (pop.popdown(), self.unpin_dock_by_id(d)))
                box.pack_start(b_undock, False, False, 0)

            pages = self.layout.get("pages", [])
            for _i, _p in enumerate(pages):
                _p["title"] = _sanitize_page_title(_p.get("title", ""), _i)
            for candidate in pages[p_idx].get("apps", []):
                if isinstance(candidate, dict):
                    fname = candidate.get("name", "Папка")
                    b_to_f = Gtk.Button(label=f"В папку «{fname}»")
                    b_to_f.get_style_context().add_class("bevel-pill")
                    b_to_f.connect(
                        "clicked",
                        lambda _b, pi=p_idx, ai=a_idx, f_obj=candidate: (
                            pop.popdown(),
                            self._move_page_item_to_folder(pi, ai, f_obj),
                        ),
                    )
                    box.pack_start(b_to_f, False, False, 0)

        pages = self.layout.get("pages", [])
        for _i, _p in enumerate(pages):
            _p["title"] = _sanitize_page_title(_p.get("title", ""), _i)
        if len(pages) > 1:
            next_p = (p_idx + 1) % len(pages)
            b_pg = Gtk.Button(label=f"На экран {next_p + 1}")
            b_pg.get_style_context().add_class("bevel-pill")
            b_pg.connect("clicked", lambda _b, pi=p_idx, ai=a_idx, np=next_p: (pop.popdown(), self.move_item_to_page(pi, ai, np)))
            box.pack_start(b_pg, False, False, 0)

        b_rm = Gtk.Button(label="Убрать с экрана")
        b_rm.get_style_context().add_class("bevel-pill")
        b_rm.connect("clicked", lambda _b, pi=p_idx, ai=a_idx: (pop.popdown(), self.remove_item(pi, ai)))
        box.pack_start(b_rm, False, False, 0)

        pop.add(box)
        pop.show_all()
        pop.popup()

    def open_dock_item_menu(self, anchor, dock_idx: int, desktop_id: str, event=None):
        menu = Gtk.Menu()
        name = self.entries.get(desktop_id, {}).get("name", desktop_id)

        title_item = Gtk.MenuItem(label=name)
        title_item.set_sensitive(False)
        menu.append(title_item)
        menu.append(Gtk.SeparatorMenuItem())

        run_item = Gtk.MenuItem(label="Открыть / Фокус")
        run_item.connect("activate", lambda _m, d=desktop_id: self.launch_or_focus(d))
        menu.append(run_item)

        home_item = Gtk.MenuItem(label="Добавить на экран")
        home_item.connect("activate", lambda _m, d=desktop_id: self.add_app_to_current_page(d))
        menu.append(home_item)

        if dock_idx > 0:
            left_item = Gtk.MenuItem(label="Сдвинуть левее в доке")
            left_item.connect("activate", lambda _m, i=dock_idx: self._move_dock_item(i, -1))
            menu.append(left_item)

        dock_len = len(self.layout.get("dock", []))
        if 0 <= dock_idx < dock_len - 1:
            right_item = Gtk.MenuItem(label="Сдвинуть правее в доке")
            right_item.connect("activate", lambda _m, i=dock_idx: self._move_dock_item(i, 1))
            menu.append(right_item)

        menu.append(Gtk.SeparatorMenuItem())
        unpin_item = Gtk.MenuItem(label="Открепить из дока")
        unpin_item.connect("activate", lambda _m, i=dock_idx: self.unpin_dock(i))
        menu.append(unpin_item)

        menu.show_all()
        self._dock_ctx_menu = menu
        if hasattr(menu, "popup_at_widget") and anchor is not None:
            menu.popup_at_widget(
                anchor,
                Gdk.Gravity.NORTH,
                Gdk.Gravity.SOUTH,
                event,
            )
        else:
            btn_num = event.button if event is not None else 3
            ev_time = event.time if (event is not None and getattr(event, "time", 0)) else Gtk.get_current_event_time()
            menu.popup(None, None, None, None, btn_num, ev_time)

    def _move_dock_item(self, idx: int, delta: int):
        dock = self.layout.setdefault("dock", [])
        dst = idx + delta
        if 0 <= idx < len(dock) and 0 <= dst < len(dock):
            dock[idx], dock[dst] = dock[dst], dock[idx]
            self.rebuild_all()

    def _move_page_item_to_folder(self, p_idx: int, a_idx: int, folder_data: dict):
        pages = self.layout.get("pages", [])
        for _i, _p in enumerate(pages):
            _p["title"] = _sanitize_page_title(_p.get("title", ""), _i)
        if not (0 <= p_idx < len(pages)):
            return
        apps = pages[p_idx].get("apps", [])
        if not (0 <= a_idx < len(apps)):
            return
        item = apps[a_idx]
        if not isinstance(item, str):
            return
        folder_items = folder_data.setdefault("items", [])
        if item not in folder_items:
            folder_items.append(item)
        apps.pop(a_idx)
        self.rebuild_all()

    def rebuild_pages(self):
        for ch in self.stack.get_children():
            self.stack.remove(ch)

        cols = max(1, int(self.layout.get("grid_columns", 8)))
        geom = get_primary_geom()
        avail_w = max(480, (geom.width if geom.width > 0 else 1280) - 88)
        col_spacing = 14 if cols <= 8 else 10
        tile_w = max(84, (avail_w - col_spacing * (cols - 1)) // cols)
        icon_sz = 44 if cols <= 6 else (40 if cols <= 8 else 32)

        pages = self.layout.get("pages", [])
        for _i, _p in enumerate(pages):
            _p["title"] = _sanitize_page_title(_p.get("title", ""), _i)
        for p_idx, page in enumerate(pages):
            vbox = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)

            if page.get("show_hero", p_idx == 0):
                vbox.pack_start(self._build_hero_area(), False, False, 0)

            wgrid = self._build_widgets_grid(p_idx, page.get("widgets", []))
            if wgrid is not None:
                vbox.pack_start(wgrid, False, False, 0)

            flow = Gtk.FlowBox()
            flow.set_valign(Gtk.Align.START)
            flow.set_vexpand(True)
            flow.set_halign(Gtk.Align.CENTER)
            flow.set_selection_mode(Gtk.SelectionMode.NONE)
            flow.set_max_children_per_line(cols)
            flow.set_min_children_per_line(cols)
            flow.set_row_spacing(16)
            flow.set_column_spacing(col_spacing)
            flow.set_homogeneous(True)

            apps_list = page.get("apps", [])
            for a_idx, item in enumerate(apps_list):
                is_folder = isinstance(item, dict)
                if is_folder:
                    title_txt = item.get("name", "Папка")
                    icon_name = "folder"
                    badge_cnt = len(item.get("items", []))
                else:
                    info = self.entries.get(item, {})
                    title_txt = info.get("name", item)
                    icon_name = info.get("icon")
                    badge_cnt = 0

                tile = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
                tile.set_size_request(tile_w, -1)
                tile.set_halign(Gtk.Align.CENTER)
                tile.set_valign(Gtk.Align.START)
                tile.set_hexpand(False)
                tile.set_vexpand(False)
                tile.get_style_context().add_class("app-tile")

                btn = Gtk.Button()
                btn.set_relief(Gtk.ReliefStyle.NONE)
                btn.get_style_context().add_class("flat-reset")
                btn.set_tooltip_text(f"{title_txt} (ПКМ — меню)")
                inner = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)

                squircle = Gtk.Box()
                squircle.set_halign(Gtk.Align.CENTER)
                squircle.get_style_context().add_class("icon-squircle")
                squircle.add(make_icon(icon_name, icon_sz, category=None if is_folder else info.get("category"), app_type=None if is_folder else info.get("type")))
                inner.pack_start(squircle, False, False, 0)

                lbl_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=4)
                lbl_row.set_halign(Gtk.Align.CENTER)
                lbl = Gtk.Label(label=title_txt)
                lbl.set_max_width_chars(12 if cols <= 8 else 9)
                lbl.set_ellipsize(Pango.EllipsizeMode.END)
                lbl.get_style_context().add_class("app-tile-label")
                lbl_row.pack_start(lbl, False, False, 0)

                if is_folder:
                    badge = Gtk.Label(label=str(badge_cnt))
                    badge.get_style_context().add_class("folder-badge")
                    lbl_row.pack_start(badge, False, False, 0)

                inner.pack_start(lbl_row, False, False, 0)
                btn.add(inner)

                if is_folder:
                    btn.connect("clicked", lambda b, f=item: self.open_folder_popover(b, f))
                else:
                    btn.connect("clicked", lambda _b, d=item: self.launch_or_focus(d))
                btn.connect("button-press-event", self._on_tile_btn_press, p_idx, a_idx, item)

                tile.pack_start(btn, False, False, 0)

                if self.edit_mode:
                    up_target = self._vertical_target_index(apps_list, a_idx, cols, -1)
                    down_target = self._vertical_target_index(apps_list, a_idx, cols, 1)

                    move_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=4)
                    move_row.set_halign(Gtk.Align.CENTER)

                    left_b = Gtk.Button(label="←")
                    left_b.set_tooltip_text("Сдвинуть левее")
                    left_b.get_style_context().add_class("status-chip")
                    left_b.set_sensitive(a_idx > 0)
                    left_b.connect("clicked", lambda _b, pi=p_idx, ai=a_idx: self.move_item(pi, ai, -1))

                    up_b = Gtk.Button(label="↑")
                    up_b.set_tooltip_text("Сдвинуть вверх")
                    up_b.get_style_context().add_class("status-chip")
                    up_b.set_sensitive(up_target is not None)
                    up_b.connect("clicked", lambda _b, pi=p_idx, ai=a_idx, dst=up_target: self.swap_items(pi, ai, dst))

                    down_b = Gtk.Button(label="↓")
                    down_b.set_tooltip_text("Сдвинуть вниз")
                    down_b.get_style_context().add_class("status-chip")
                    down_b.set_sensitive(down_target is not None)
                    down_b.connect("clicked", lambda _b, pi=p_idx, ai=a_idx, dst=down_target: self.swap_items(pi, ai, dst))

                    right_b = Gtk.Button(label="→")
                    right_b.set_tooltip_text("Сдвинуть правее")
                    right_b.get_style_context().add_class("status-chip")
                    right_b.set_sensitive(a_idx < len(apps_list) - 1)
                    right_b.connect("clicked", lambda _b, pi=p_idx, ai=a_idx: self.move_item(pi, ai, 1))

                    move_row.pack_start(left_b, False, False, 0)
                    move_row.pack_start(up_b, False, False, 0)
                    move_row.pack_start(down_b, False, False, 0)
                    move_row.pack_start(right_b, False, False, 0)

                    if len(pages) > 1:
                        next_p = (p_idx + 1) % len(pages)
                        pg_b = Gtk.Button(label=f"→Э{next_p + 1}")
                        pg_b.set_tooltip_text(f"Переместить на экран {next_p + 1}")
                        pg_b.get_style_context().add_class("status-chip")
                        pg_b.connect("clicked", lambda _b, pi=p_idx, ai=a_idx, np=next_p: self.move_item_to_page(pi, ai, np))
                        move_row.pack_start(pg_b, False, False, 0)

                    tile.pack_start(move_row, False, False, 0)

                    edit_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=4)
                    edit_row.set_halign(Gtk.Align.CENTER)
                    if not is_folder:
                        pin_b = Gtk.Button(label="Док")
                        pin_b.get_style_context().add_class("status-chip")
                        pin_b.connect("clicked", lambda _b, d=item: self.pin_to_dock(d))
                        edit_row.pack_start(pin_b, False, False, 0)
                    rm_b = Gtk.Button(label="×")
                    rm_b.get_style_context().add_class("status-chip")
                    rm_b.connect("clicked", lambda _b, pi=p_idx, ai=a_idx: self.remove_item(pi, ai))
                    edit_row.pack_start(rm_b, False, False, 0)
                    tile.pack_start(edit_row, False, False, 0)

                flow.add(tile)
                fb_child = tile.get_parent()
                if fb_child:
                    fb_child.set_hexpand(False)
                    fb_child.set_vexpand(False)
                    fb_child.set_halign(Gtk.Align.CENTER)
                    fb_child.set_valign(Gtk.Align.START)
                    fb_child.set_size_request(tile_w, -1)
                    fb_child.drag_source_set(Gdk.ModifierType.BUTTON1_MASK, [DND_TARGET], Gdk.DragAction.MOVE)
                    fb_child.connect("drag-data-get", self._on_drag_get, f"{p_idx}:{a_idx}")
                    fb_child.drag_dest_set(Gtk.DestDefaults.ALL, [DND_TARGET], Gdk.DragAction.MOVE)
                    fb_child.connect("drag-motion", self._on_drag_motion)
                    fb_child.connect("drag-leave", self._on_drag_leave)
                    fb_child.connect("drag-data-received", self._on_drag_drop, p_idx, a_idx)

            vbox.pack_start(flow, True, True, 0)
            self.stack.add_named(vbox, f"page_{p_idx}")

        self.stack.show_all()
        self.update_page_view()

    def rebuild_all(self):
        self.rebuild_pages()
        if hasattr(self, "nav_dock"):
            self.nav_dock.rebuild()
        self._sync_bars_autohide()
        save_layout(self.layout)

    def swap_items(self, p_idx: int, src_idx: int, dst_idx):
        if dst_idx is None:
            return
        pages = self.layout.get("pages", [])
        for _i, _p in enumerate(pages):
            _p["title"] = _sanitize_page_title(_p.get("title", ""), _i)
        if not (0 <= p_idx < len(pages)):
            return
        apps = pages[p_idx].get("apps", [])
        if 0 <= src_idx < len(apps) and 0 <= dst_idx < len(apps) and src_idx != dst_idx:
            apps[src_idx], apps[dst_idx] = apps[dst_idx], apps[src_idx]
            self.rebuild_all()

    def move_item(self, p_idx: int, a_idx: int, delta: int):
        pages = self.layout.get("pages", [])
        for _i, _p in enumerate(pages):
            _p["title"] = _sanitize_page_title(_p.get("title", ""), _i)
        if not (0 <= p_idx < len(pages)):
            return
        apps = pages[p_idx].get("apps", [])
        if not (0 <= a_idx < len(apps)) or len(apps) < 2:
            return
        target_idx = max(0, min(a_idx + delta, len(apps) - 1))
        if target_idx == a_idx:
            return
        item = apps.pop(a_idx)
        apps.insert(target_idx, item)
        self.rebuild_all()

    def move_item_to_page(self, src_p: int, a_idx: int, dst_p: int):
        pages = self.layout.get("pages", [])
        for _i, _p in enumerate(pages):
            _p["title"] = _sanitize_page_title(_p.get("title", ""), _i)
        if src_p == dst_p or not (0 <= src_p < len(pages)) or not (0 <= dst_p < len(pages)):
            return
        src_apps = pages[src_p].get("apps", [])
        if 0 <= a_idx < len(src_apps):
            item = src_apps.pop(a_idx)
            dst_apps = pages[dst_p].setdefault("apps", [])
            if item not in dst_apps:
                dst_apps.append(item)
            self.page_index = dst_p
            self.rebuild_all()

    def on_cycle_columns(self, _b):
        presets = [5, 6, 8, 10]
        cur = int(self.layout.get("grid_columns", 8))
        nxt = presets[(presets.index(cur) + 1) % len(presets)] if cur in presets else 8
        self.layout["grid_columns"] = nxt
        self.rebuild_all()

    def on_toggle_dock_autohide(self, _b):
        self.layout["dock_autohide"] = not bool(self.layout.get("dock_autohide", True))
        save_layout(self.layout)
        self.nav_dock.sync_autohide_state()
        self.update_page_view()

    def on_toggle_top_autohide(self, _b):
        self.layout["top_autohide"] = not bool(self.layout.get("top_autohide", True))
        save_layout(self.layout)
        self.status_bar.sync_autohide_state()
        self.update_page_view()

    def launch_or_focus(self, desktop_id: str):
        log_msg(f"launch_or_focus: {desktop_id}")
        self.drawer.close_overlay()
        self.recents.close_overlay()
        info = self.entries.get(desktop_id, {})
        matched = self.wm.find_matching_windows(desktop_id, info)
        if matched:
            active = self.wm.screen.get_active_window() if self.wm.screen else None
            chosen = matched[0]
            if active in matched and len(matched) > 1:
                idx = matched.index(active)
                chosen = matched[(idx + 1) % len(matched)]
            self.wm.activate_window(chosen)
        else:
            launch_desktop(self.entries, desktop_id)
        self._sync_bars_autohide()

    def on_toggle_edit(self, btn):
        self.edit_mode = btn.get_active()
        log_msg(f"EDIT mode={self.edit_mode}")
        if not self.edit_mode:
            save_layout(self.layout)
        self.rebuild_pages()
        self.nav_dock.rebuild()
        self._sync_bars_autohide()

    def add_app_to_current_page(self, desktop_id: str):
        pages = self.layout.get("pages", [])
        for _i, _p in enumerate(pages):
            _p["title"] = _sanitize_page_title(_p.get("title", ""), _i)
        if pages:
            apps = pages[self.page_index].setdefault("apps", [])
            if desktop_id not in apps:
                apps.append(desktop_id)
                self.rebuild_all()

    def pin_to_dock(self, desktop_id: str):
        dock = self.layout.setdefault("dock", [])
        if desktop_id not in dock:
            dock.append(desktop_id)
            self.rebuild_all()

    def unpin_dock(self, idx: int):
        dock = self.layout.setdefault("dock", [])
        if 0 <= idx < len(dock):
            dock.pop(idx)
            self.rebuild_all()

    def unpin_dock_by_id(self, desktop_id: str):
        dock = self.layout.setdefault("dock", [])
        if desktop_id in dock:
            dock.remove(desktop_id)
            self.rebuild_all()

    def remove_item(self, p_idx: int, a_idx: int):
        pages = self.layout.get("pages", [])
        for _i, _p in enumerate(pages):
            _p["title"] = _sanitize_page_title(_p.get("title", ""), _i)
        if 0 <= p_idx < len(pages) and 0 <= a_idx < len(pages[p_idx].get("apps", [])):
            pages[p_idx]["apps"].pop(a_idx)
            self.rebuild_all()

    def _on_drag_get(self, _w, _ctx, data, _info, _t, payload):
        data.set_text(payload, -1)

    def _on_drag_motion(self, widget, ctx, x, y, time):
        alloc = widget.get_allocation()
        in_center = (alloc.width * 0.25 <= x <= alloc.width * 0.75) and (alloc.height * 0.25 <= y <= alloc.height * 0.75)
        self._drop_mode = "merge" if in_center else "reorder"
        widget.get_style_context().add_class("drop-target-hover")
        Gdk.drag_status(ctx, Gdk.DragAction.MOVE, time)
        return True

    def _on_drag_leave(self, widget, _ctx, _time):
        self._drop_mode = None
        widget.get_style_context().remove_class("drop-target-hover")

    def _on_drag_drop(self, widget, _ctx, x, _y, data, _info, _t, dst_p, dst_i):
        widget.get_style_context().remove_class("drop-target-hover")
        raw = data.get_text() or ""
        if ":" not in raw:
            return
        try:
            src_p, src_i = map(int, raw.split(":", 1))
        except ValueError:
            return

        pages = self.layout.get("pages", [])
        for _i, _p in enumerate(pages):
            _p["title"] = _sanitize_page_title(_p.get("title", ""), _i)
        if not (0 <= src_p < len(pages)) or not (0 <= dst_p < len(pages)):
            return
        src_list = pages[src_p].setdefault("apps", [])
        dst_list = pages[dst_p].setdefault("apps", [])
        if not (0 <= src_i < len(src_list)):
            return
        if src_p == dst_p and src_i == dst_i:
            return

        mode = self._drop_mode or "reorder"
        self._drop_mode = None

        if mode == "merge" and isinstance(src_list[src_i], str) and 0 <= dst_i < len(dst_list) and isinstance(dst_list[dst_i], str):
            adj_dst = dst_i - 1 if (src_p == dst_p and src_i < dst_i) else dst_i
            dragged = src_list.pop(src_i)
            dst_i = max(0, min(adj_dst, len(dst_list) - 1))
            target = dst_list[dst_i]
            items = [target] if dragged == target else [target, dragged]
            dst_list[dst_i] = {"type": "folder", "name": "Папка", "items": items}
            self.rebuild_all()
            return

        if src_p == dst_p and src_i < dst_i:
            dst_i -= 1
        item = src_list.pop(src_i)

        if not dst_list:
            dst_list.append(item)
            self.rebuild_all()
            return

        clamped_target_idx = max(0, min(dst_i, len(dst_list) - 1))
        if isinstance(item, str) and isinstance(dst_list[clamped_target_idx], dict):
            folder_items = dst_list[clamped_target_idx].setdefault("items", [])
            if item not in folder_items:
                folder_items.append(item)
        else:
            alloc = widget.get_allocation()
            insert_idx = dst_i + (1 if x > alloc.width * 0.5 else 0)
            insert_idx = max(0, min(insert_idx, len(dst_list)))
            dst_list.insert(insert_idx, item)
        self.rebuild_all()

    def on_dock_drop(self, _w, _ctx, _x, _y, data, _info, _t):
        raw = data.get_text() or ""
        if ":" not in raw:
            return
        try:
            src_p, src_i = map(int, raw.split(":", 1))
        except ValueError:
            return
        pages = self.layout.get("pages", [])
        for _i, _p in enumerate(pages):
            _p["title"] = _sanitize_page_title(_p.get("title", ""), _i)
        if not (0 <= src_p < len(pages)):
            return
        apps = pages[src_p].get("apps", [])
        if not (0 <= src_i < len(apps)):
            return
        item = apps[src_i]
        if isinstance(item, str):
            self.pin_to_dock(item)

    def _on_folder_popover_drop(self, _w, _ctx, _x, _y, data, _info, _t, folder_data: dict, pop: Gtk.Popover):
        raw = data.get_text() or ""
        if ":" not in raw:
            return
        try:
            src_p, src_i = map(int, raw.split(":", 1))
        except ValueError:
            return
        pages = self.layout.get("pages", [])
        for _i, _p in enumerate(pages):
            _p["title"] = _sanitize_page_title(_p.get("title", ""), _i)
        if not (0 <= src_p < len(pages)):
            return
        apps = pages[src_p].get("apps", [])
        if not (0 <= src_i < len(apps)):
            return
        item = apps[src_i]
        if isinstance(item, str):
            folder_items = folder_data.setdefault("items", [])
            if item not in folder_items:
                folder_items.append(item)
            apps.pop(src_i)
            self.rebuild_all()
            pop.popdown()

    def _move_in_folder(self, folder_data: dict, idx: int, delta: int, pop: Gtk.Popover):
        items = folder_data.get("items", [])
        dst = idx + delta
        if 0 <= idx < len(items) and 0 <= dst < len(items):
            items[idx], items[dst] = items[dst], items[idx]
            self.rebuild_all()
            pop.popdown()

    def open_folder_popover(self, anchor, folder_data: dict):
        pop = Gtk.Popover.new(anchor)
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        box.set_border_width(14)
        box.drag_dest_set(Gtk.DestDefaults.ALL, [DND_TARGET], Gdk.DragAction.MOVE)
        box.connect("drag-data-received", self._on_folder_popover_drop, folder_data, pop)

        hdr = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        title = Gtk.Label(label=folder_data.get("name", "Папка"))
        title.get_style_context().add_class("title-md")
        hdr.pack_start(title, True, True, 0)

        add_b = Gtk.Button(label="+ Приложение")
        add_b.get_style_context().add_class("bevel-pill")
        add_b.connect("clicked", lambda _b: (pop.popdown(), GLib.idle_add(self._add_to_folder_dialog, folder_data)))
        hdr.pack_start(add_b, False, False, 0)

        ren = Gtk.Button(label="✎")
        ren.get_style_context().add_class("bevel-pill")
        ren.connect("clicked", lambda _b: (pop.popdown(), GLib.idle_add(self._rename_folder, folder_data)))
        hdr.pack_start(ren, False, False, 0)
        box.pack_start(hdr, False, False, 4)

        items_list = folder_data.get("items", [])
        for idx, did in enumerate(items_list):
            info = self.entries.get(did, {})
            row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
            btn = Gtk.Button()
            btn.set_relief(Gtk.ReliefStyle.NONE)
            btn.get_style_context().add_class("flat-reset")
            inner = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
            inner.pack_start(make_icon(info.get("icon"), 28, category=info.get("category"), app_type=info.get("type")), False, False, 0)
            inner.pack_start(Gtk.Label(label=info.get("name", did)), False, False, 0)
            btn.add(inner)
            btn.connect("clicked", lambda _b, d=did: (pop.popdown(), self.launch_or_focus(d)))
            row.pack_start(btn, True, True, 0)

            up_b = Gtk.Button(label="↑")
            up_b.get_style_context().add_class("status-chip")
            up_b.set_sensitive(idx > 0)
            up_b.connect("clicked", lambda _b, i=idx: self._move_in_folder(folder_data, i, -1, pop))
            row.pack_start(up_b, False, False, 0)

            dn_b = Gtk.Button(label="↓")
            dn_b.get_style_context().add_class("status-chip")
            dn_b.set_sensitive(idx < len(items_list) - 1)
            dn_b.connect("clicked", lambda _b, i=idx: self._move_in_folder(folder_data, i, 1, pop))
            row.pack_start(dn_b, False, False, 0)

            rm = Gtk.Button(label="×")
            rm.get_style_context().add_class("status-chip")
            rm.connect("clicked", lambda _b, i=idx: (pop.popdown(), self._remove_from_folder(folder_data, i)))
            row.pack_start(rm, False, False, 0)
            box.pack_start(row, False, False, 0)

        pop.add(box)
        pop.show_all()
        pop.popup()

    def _add_to_folder_dialog(self, folder_data: dict):
        self.entries = load_desktop_entries()
        dlg = Gtk.Dialog(title="Добавить в папку", transient_for=None, flags=Gtk.DialogFlags.MODAL)
        dlg.add_buttons(Gtk.STOCK_CANCEL, Gtk.ResponseType.CANCEL)
        dlg.set_default_size(400, 440)
        dlg.set_position(Gtk.WindowPosition.CENTER_ALWAYS)
        dlg.set_keep_above(True)

        content = dlg.get_content_area()
        content.set_border_width(10)
        content.set_spacing(8)

        search = Gtk.SearchEntry()
        search.set_placeholder_text("Поиск приложения...")
        try:
            search.set_size_request(260, 34)
            search.set_margin_start(4)
            search.set_margin_end(4)
            css = Gtk.CssProvider()
            css.load_from_data(b"entry.search { min-height: 32px; padding-left: 8px; padding-right: 8px; } entry.search image.left { margin-right: 6px; } entry.search image.right { margin-left: 6px; }")
            search.get_style_context().add_provider(css, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)
        except Exception:
            pass
        content.pack_start(search, False, False, 0)

        scroll = Gtk.ScrolledWindow()
        scroll.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        listbox = Gtk.ListBox()
        listbox.set_activate_on_single_click(True)
        scroll.add(listbox)
        content.pack_start(scroll, True, True, 0)

        current_items = folder_data.setdefault("items", [])

        def _add_desktop_id(did: str):
            if did and did not in current_items:
                current_items.append(did)
                self.rebuild_all()
            dlg.response(Gtk.ResponseType.OK)

        def _populate(query=""):
            for ch in listbox.get_children():
                listbox.remove(ch)
            q = query.strip().lower()
            for did in sorted(self.entries.keys(), key=lambda k: self.entries[k]["name"].lower()):
                info = self.entries[did]
                if q and q not in info["name"].lower() and q not in did.lower():
                    continue
                row_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
                row_box.set_border_width(6)
                row_box.pack_start(make_icon(info["icon"], 24, category=info.get("category"), app_type=info.get("type")), False, False, 0)
                row_box.pack_start(Gtk.Label(label=info["name"], xalign=0), True, True, 0)
                already = did in current_items
                add_btn = Gtk.Button(label="✓" if already else "+")
                add_btn.get_style_context().add_class("status-chip")
                add_btn.set_sensitive(not already)
                add_btn.connect("clicked", lambda _b, item_id=did: _add_desktop_id(item_id))
                row_box.pack_start(add_btn, False, False, 0)
                row_box._desktop_id = did
                listbox.add(row_box)
            listbox.show_all()

        def _on_row_activated(_lb, row):
            child = row.get_child()
            did = getattr(child, "_desktop_id", None)
            _add_desktop_id(did)

        search.connect("search-changed", lambda e: _populate(e.get_text()))
        listbox.connect("row-activated", _on_row_activated)
        _populate()
        dlg.show_all()
        dlg.present()
        dlg.run()
        dlg.destroy()
        return False

    def _remove_from_folder(self, folder_data: dict, idx: int):
        items = folder_data.get("items", [])
        if 0 <= idx < len(items):
            items.pop(idx)
        for page in self.layout.get("pages", []):
            apps = page.get("apps", [])
            for i in range(len(apps) - 1, -1, -1):
                if apps[i] is folder_data and len(folder_data.get("items", [])) < 2:
                    rem = folder_data.get("items", [])
                    apps.pop(i)
                    for r in reversed(rem):
                        if r not in apps:
                            apps.insert(i, r)
        self.rebuild_all()

    def _rename_folder(self, folder_data: dict):
        dlg = Gtk.Dialog(title="Имя папки", transient_for=None, flags=Gtk.DialogFlags.MODAL)
        dlg.add_buttons(Gtk.STOCK_CANCEL, Gtk.ResponseType.CANCEL, Gtk.STOCK_OK, Gtk.ResponseType.OK)
        dlg.set_position(Gtk.WindowPosition.CENTER_ALWAYS)
        dlg.set_keep_above(True)
        entry = Gtk.Entry()
        entry.set_text(folder_data.get("name", "Папка"))
        dlg.get_content_area().set_border_width(12)
        dlg.get_content_area().add(entry)
        dlg.show_all()
        dlg.present()
        if dlg.run() == Gtk.ResponseType.OK and entry.get_text().strip():
            folder_data["name"] = entry.get_text().strip()
            self.rebuild_all()
        dlg.destroy()
        return False

    def on_add_folder(self, _b):
        self.layout["pages"][self.page_index].setdefault("apps", []).append({"type": "folder", "name": "Папка", "items": []})
        self.rebuild_all()

    def on_make_folder_from_page(self, _b):
        pages = self.layout.get("pages", [])
        for _i, _p in enumerate(pages):
            _p["title"] = _sanitize_page_title(_p.get("title", ""), _i)
        if not pages or not (0 <= self.page_index < len(pages)):
            return
        apps = pages[self.page_index].get("apps", [])
        picked = [x for x in apps if isinstance(x, str)][:4]
        if len(picked) < 2:
            self.on_add_folder(_b)
            return
        first_idx = apps.index(picked[0])
        pages[self.page_index]["apps"] = [x for x in apps if x not in picked]
        insert_at = min(first_idx, len(pages[self.page_index]["apps"]))
        pages[self.page_index]["apps"].insert(insert_at, {"type": "folder", "name": "Подборка", "items": picked})
        self.rebuild_all()

    def on_add_page(self, _b):
        pages = self.layout["pages"]
        pages.append({"title": f"Экран {len(pages) + 1}", "show_hero": False, "apps": [], "widgets": []})
        self.page_index = len(pages) - 1
        self.rebuild_all()

    def on_sort_page(self, _b):
        pages = self.layout.get("pages", [])
        for _i, _p in enumerate(pages):
            _p["title"] = _sanitize_page_title(_p.get("title", ""), _i)
        if not pages or not (0 <= self.page_index < len(pages)):
            return
        self.entries = load_desktop_entries()
        apps = pages[self.page_index].get("apps", [])
        folders = sorted(
            [x for x in apps if isinstance(x, dict)],
            key=lambda f: (str(f.get("name", "")).lower(), str(f.get("name", ""))),
        )
        singles = sorted(
            [x for x in apps if isinstance(x, str)],
            key=lambda d: (
                str(self.entries.get(d, {}).get("name", d)).lower(),
                str(d).lower(),
            ),
        )
        pages[self.page_index]["apps"] = folders + singles
        self.rebuild_all()

    def on_change_wallpaper(self, _b):
        try:
            from cream_wallpaper_mgr import open_wallpaper_manager
            def _on_applied(new_path):
                self.layout["wallpaper"] = new_path
                geom = get_primary_geom()
                self.load_wallpaper(geom.width, geom.height)
                save_layout(self.layout)
            self._wp_win = open_wallpaper_manager(on_applied_cb=_on_applied)
            return
        except Exception as exc:
            log_msg(f"Fallback filechooser wallpaper: {exc}")
        try:
            from wp_picker import open_wallpaper_picker
            open_wallpaper_picker(self)
            return
        except Exception as exc:
            log_msg(f"wp_picker error: {exc}")
        if shutil.which("cream-photos"):
            subprocess.Popen(["cream-photos"])
            return
        dlg = Gtk.FileChooserDialog(title="Выбрать обои", parent=None, action=Gtk.FileChooserAction.OPEN)
        dlg.add_buttons(Gtk.STOCK_CANCEL, Gtk.ResponseType.CANCEL, Gtk.STOCK_OPEN, Gtk.ResponseType.OK)
        dlg.set_position(Gtk.WindowPosition.CENTER_ALWAYS)
        dlg.set_keep_above(True)
        dlg.show_all()
        dlg.present()
        if dlg.run() == Gtk.ResponseType.OK:
            self.layout["wallpaper"] = dlg.get_filename()
            geom = get_primary_geom()
            self.load_wallpaper(geom.width, geom.height)
            save_layout(self.layout)
        dlg.destroy()


    def open_layout_settings_dialog(self, _b=None):
        win = Gtk.Window(title="Настройки — Раскладка и оболочка")
        win.set_default_size(460, 340)
        win.set_position(Gtk.WindowPosition.CENTER)
        win.set_keep_above(True)

        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
        box.set_border_width(16)
        win.add(box)

        title = Gtk.Label(label="Настройки раскладки и панели", xalign=0)
        title.get_style_context().add_class("title-md")
        box.pack_start(title, False, False, 0)

        cols_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        cols_lbl = Gtk.Label(label="Колонок сетки на странице:", xalign=0)
        cols_row.pack_start(cols_lbl, True, True, 0)
        cur_cols = max(3, min(12, int(self.layout.get("grid_columns", 8))))
        spin = Gtk.SpinButton.new_with_range(3, 12, 1)
        spin.set_value(cur_cols)
        cols_row.pack_end(spin, False, False, 0)
        box.pack_start(cols_row, False, False, 0)

        def _apply_cols(_sp):
            self.layout["grid_columns"] = int(spin.get_value_as_int())
            save_layout(self.layout)
            self.rebuild_pages()

        spin.connect("value-changed", _apply_cols)

        for lbl_txt, cb in [
            ("Переключить автоскрытие нижнего дока", self.on_toggle_dock_autohide),
            ("Переключить автоскрытие верхней панели", self.on_toggle_top_autohide),
            ("Сменить раскладку клавиатуры (XKB)", lambda _b: self.status_bar.kb_btn.clicked() if getattr(self, "status_bar", None) else None),
            ("Сбросить раскладку по умолчанию", self.on_reset_layout),
        ]:
            b = Gtk.Button(label=lbl_txt)
            b.get_style_context().add_class("bevel-pill")
            b.connect("clicked", lambda _btn, fn=cb: fn(_btn) if fn.__code__.co_argcount >= 2 else fn())
            box.pack_start(b, False, False, 0)

        close_b = Gtk.Button(label="Закрыть")
        close_b.get_style_context().add_class("bevel-pill")
        close_b.connect("clicked", lambda _b: win.destroy())
        box.pack_end(close_b, False, False, 0)

        win.show_all()
        win.present()

    def on_reset_layout(self, _b):
        import copy
        self.layout = copy.deepcopy(DEFAULT_LAYOUT)
        self.page_index = 0
        geom = get_primary_geom()
        self.load_wallpaper(geom.width, geom.height)
        self.rebuild_all()


def _handle_sigusr1(*_args):
    if _ACTIVE_SHELL is not None:
        GLib.idle_add(_ACTIVE_SHELL.reload_from_disk)


if __name__ == "__main__":
    signal.signal(signal.SIGUSR1, _handle_sigusr1)
    app = TabletBevelShell()
    app.connect("destroy", Gtk.main_quit)
    Gtk.main()
