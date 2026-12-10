import ctypes
import datetime
import os
import shutil
import socket
import subprocess
import gi

gi.require_version("Gtk", "3.0")
gi.require_version("Gdk", "3.0")
from gi.repository import Gtk, Gdk, GLib
from core.apps import make_icon, get_sys_stats
from core.wm import get_primary_geom

RU_DAYS_SHORT = ("Пн", "Вт", "Ср", "Чт", "Пт", "Сб", "Вс")
RU_MONTHS_SHORT = ("янв", "фев", "мар", "апр", "май", "июн", "июл", "авг", "сен", "окт", "ноя", "дек")

TOPBAR_MODULES_CATALOG = [
    {"id": "apps_menu_btn", "name": "Кнопка «Все приложения»", "desc": "Открывает меню всех программ"},
    {"id": "clock", "name": "Часы и дата", "desc": "Текущее время и день недели"},
    {"id": "page_title", "name": "Название экрана", "desc": "Заголовок текущего рабочего стола"},
    {"id": "page_switcher", "name": "Переключатель экранов (◀ ▶)", "desc": "Быстрое перелистывание рабочих столов"},
    {"id": "search", "name": "Поиск приложений", "desc": "Строка быстрого поиска программ"},
    {"id": "sys_stats", "name": "Датчики CPU / RAM", "desc": "Краткая сводка нагрузки системы"},
    {"id": "disk_chip", "name": "Индикатор диска (💾)", "desc": "Свободное место на диске /"},
    {"id": "net_chip", "name": "Сеть и IP (🌐)", "desc": "Текущий локальный IP-адрес"},
    {"id": "battery_chip", "name": "Индикатор батареи (🔋)", "desc": "Уровень заряда аккумулятора"},
    {"id": "uptime_chip", "name": "Время работы (⏱)", "desc": "Аптайм системы с момента запуска"},
    {"id": "kblayout", "name": "Переключатель раскладки", "desc": "Текущий язык (RU/EN) и переключение по клику"},
    {"id": "volume", "name": "Громкость (Vol- / Vol+)", "desc": "Кнопки регулировки звука"},
    {"id": "mute", "name": "Отключить звук (Mute)", "desc": "Быстрое отключение/включение звука"},
    {"id": "brightness", "name": "Яркость экрана (☀- / ☀+)", "desc": "Регулировка подсветки (для ноутбуков)"},
    {"id": "screenshot", "name": "Скриншот экрана (📷)", "desc": "Быстрый снимок экрана"},
    {"id": "wallpaper_btn", "name": "Менеджер обоев (🖼)", "desc": "Открыть галерею обоев и Wallhaven"},
    {"id": "quick_note_btn", "name": "Быстрые заметки (📝)", "desc": "Открыть Cream Notes в один клик"},
    {"id": "files_btn", "name": "Файловый менеджер (📁)", "desc": "Быстрый запуск Cream Files"},
    {"id": "terminal_btn", "name": "Терминал (>_)", "desc": "Быстрый запуск терминала"},
    {"id": "recents_chip", "name": "Открытые окна (III)", "desc": "Счётчик и обзор активных окон"},
    {"id": "edit_mode", "name": "Режим правки стола", "desc": "Кнопка «✎ Править» для иконок и экранов"},
    {"id": "power", "name": "Кнопки питания", "desc": "Выключение, перезагрузка и выход из сеанса"},
]

DEFAULT_TOPBAR_ITEMS = [
    "apps_menu_btn",
    "clock",
    "page_title",
    "page_switcher",
    "search",
    "sys_stats",
    "net_chip",
    "kblayout",
    "volume",
    "wallpaper_btn",
    "edit_mode",
    "power",
]


def _popup_menu_safe(menu: Gtk.Menu, anchor_widget, event=None):
    menu.show_all()
    if hasattr(menu, "popup_at_widget") and anchor_widget is not None and anchor_widget.get_realized():
        menu.popup_at_widget(anchor_widget, Gdk.Gravity.SOUTH_WEST, Gdk.Gravity.NORTH_WEST, event)
        return
    btn = getattr(event, "button", 3) if event is not None else 3
    ev_t = getattr(event, "time", 0) if event is not None else 0
    if not ev_t:
        ev_t = Gtk.get_current_event_time()
    menu.popup(None, None, None, None, btn, ev_t)


def _logout_command():
    sid = os.environ.get("XDG_SESSION_ID", "")
    if sid:
        return ["loginctl", "terminate-session", sid]
    return ["openbox", "--exit"]


def _get_pointer_xy():
    display = Gdk.Display.get_default()
    seat = display.get_default_seat() if display else None
    ptr = seat.get_pointer() if seat else None
    if ptr is None:
        return None
    pos = ptr.get_position()
    if len(pos) == 3:
        return int(pos[1]), int(pos[2])
    if len(pos) == 2:
        return int(pos[0]), int(pos[1])
    return None


def _is_home_screen(shell_ref) -> bool:
    if hasattr(shell_ref, "is_on_home_screen"):
        return shell_ref.is_on_home_screen()
    wm = getattr(shell_ref, "wm", None)
    if wm is not None and hasattr(wm, "has_active_app_windows"):
        return not wm.has_active_app_windows()
    return True


def _adjust_volume(delta_pct: int):
    if shutil.which("pactl"):
        sign = "+" if delta_pct >= 0 else "-"
        subprocess.Popen(["pactl", "set-sink-volume", "@DEFAULT_SINK@", f"{sign}{abs(delta_pct)}%"])
    elif shutil.which("wpctl"):
        step = f"{abs(delta_pct)}%+" if delta_pct >= 0 else f"{abs(delta_pct)}%-"
        subprocess.Popen(["wpctl", "set-volume", "@DEFAULT_AUDIO_SINK@", step])
    elif shutil.which("amixer"):
        step = f"{abs(delta_pct)}%+" if delta_pct >= 0 else f"{abs(delta_pct)}%-"
        subprocess.Popen(["amixer", "set", "Master", step, "unmute"])


def _toggle_mute():
    if shutil.which("pactl"):
        subprocess.Popen(["pactl", "set-sink-mute", "@DEFAULT_SINK@", "toggle"])
    elif shutil.which("wpctl"):
        subprocess.Popen(["wpctl", "set-mute", "@DEFAULT_AUDIO_SINK@", "toggle"])
    elif shutil.which("amixer"):
        subprocess.Popen(["amixer", "set", "Master", "toggle"])


def _adjust_brightness(delta_pct: int):
    if shutil.which("brightnessctl"):
        op = f"{abs(delta_pct)}%+" if delta_pct >= 0 else f"{abs(delta_pct)}%-"
        subprocess.Popen(["brightnessctl", "set", op])


def _take_screenshot():
    if shutil.which("cream-screenshot"):
        subprocess.Popen(["cream-screenshot"])
        return
    out_dir = os.path.expanduser("~/Pictures")
    os.makedirs(out_dir, exist_ok=True)
    ts = datetime.datetime.now().strftime("%Y-%m-%d_%H-%M-%S")
    fp = os.path.join(out_dir, f"Screenshot_{ts}.png")
    if shutil.which("scrot"):
        subprocess.Popen(["scrot", fp])
    elif shutil.which("xfce4-screenshooter"):
        subprocess.Popen(["xfce4-screenshooter", "-f", "-s", fp])
    elif shutil.which("import"):
        subprocess.Popen(["import", "-window", "root", fp])


def _xkb_layouts_list():
    try:
        out = subprocess.check_output(["setxkbmap", "-query"], text=True, stderr=subprocess.DEVNULL)
        for line in out.splitlines():
            s = line.strip()
            if s.startswith("layout:"):
                lays = [x.strip() for x in s.split(":", 1)[1].split(",") if x.strip()]
                if lays:
                    return lays
    except Exception:
        pass
    return ["us", "ru"]


class _XkbStateRec(ctypes.Structure):
    _fields_ = [
        ("group", ctypes.c_ubyte),
        ("locked_group", ctypes.c_ubyte),
        ("base_group", ctypes.c_ushort),
        ("latched_group", ctypes.c_ushort),
        ("mods", ctypes.c_ubyte),
        ("base_mods", ctypes.c_ubyte),
        ("latched_mods", ctypes.c_ubyte),
        ("locked_mods", ctypes.c_ubyte),
        ("compat_state", ctypes.c_ubyte),
        ("grab_mods", ctypes.c_ubyte),
        ("compat_grab_mods", ctypes.c_ubyte),
        ("lookup_mods", ctypes.c_ubyte),
        ("compat_lookup_mods", ctypes.c_ubyte),
        ("ptr_buttons", ctypes.c_ushort),
    ]


_X11_LIB = None
_X11_DPY = None


def _get_x11_dpy():
    global _X11_LIB, _X11_DPY
    if _X11_LIB is None:
        lib = ctypes.cdll.LoadLibrary("libX11.so.6")
        lib.XOpenDisplay.argtypes = [ctypes.c_char_p]
        lib.XOpenDisplay.restype = ctypes.c_void_p
        lib.XkbGetState.argtypes = [ctypes.c_void_p, ctypes.c_uint, ctypes.POINTER(_XkbStateRec)]
        lib.XkbGetState.restype = ctypes.c_int
        lib.XkbLockGroup.argtypes = [ctypes.c_void_p, ctypes.c_uint, ctypes.c_uint]
        lib.XkbLockGroup.restype = ctypes.c_int
        lib.XFlush.argtypes = [ctypes.c_void_p]
        _X11_LIB = lib
    if not _X11_DPY:
        _X11_DPY = _X11_LIB.XOpenDisplay(None)
    return _X11_LIB, _X11_DPY


def _xkb_get_active_group() -> int:
    try:
        lib, dpy = _get_x11_dpy()
        if not dpy:
            return 0
        st = _XkbStateRec()
        lib.XkbGetState(dpy, 0x0100, ctypes.byref(st))
        return int(st.locked_group)
    except Exception:
        return 0


def _xkb_set_active_group(group_idx: int):
    try:
        lib, dpy = _get_x11_dpy()
        if not dpy:
            return False
        lib.XkbLockGroup(dpy, 0x0100, int(group_idx))
        lib.XFlush(dpy)
        return True
    except Exception:
        return False


def _get_current_kblayout() -> str:
    lays = _xkb_layouts_list()
    grp = _xkb_get_active_group()
    if 0 <= grp < len(lays):
        return lays[grp].upper()
    return lays[0].upper() if lays else "US"


def _cycle_kblayout() -> str:
    lays = _xkb_layouts_list()
    if len(lays) < 2:
        subprocess.run(["setxkbmap", "us,ru", "-option", "grp:alt_shift_toggle"], check=False)
        lays = ["us", "ru"]
    cur = _xkb_get_active_group()
    nxt = (cur + 1) % len(lays)
    if _xkb_set_active_group(nxt):
        return lays[nxt].upper()
    return _get_current_kblayout()


class TabletStatusBar(Gtk.Window):
    HEIGHT = 34

    def __init__(self, shell_ref):
        super().__init__(title="Tablet Status Bar")
        self.shell = shell_ref
        self._armed_power = None
        self._armed_tid = None
        self.hidden_bar = False
        self._pointer_inside = False
        self._hide_tid = None
        self._syncing_search = False
        self._bar_menu = None

        self.set_role("tablet-status-bar")
        self.set_decorated(False)
        self.set_skip_taskbar_hint(True)
        self.set_skip_pager_hint(True)
        self.set_type_hint(Gdk.WindowTypeHint.DOCK)
        self.set_accept_focus(False)
        self.set_focus_on_map(False)
        self.set_keep_above(True)
        vis = self.get_screen().get_rgba_visual()
        if vis:
            self.set_visual(vis)
        self.get_style_context().add_class("transparent-win")

        self.revealer = Gtk.Revealer()
        self.revealer.set_transition_type(Gtk.RevealerTransitionType.SLIDE_DOWN)
        self.revealer.set_transition_duration(180)
        self.revealer.set_reveal_child(True)
        self.add(self.revealer)

        ev_box = Gtk.EventBox()
        ev_box.set_visible_window(False)
        ev_box.add_events(Gdk.EventMask.BUTTON_PRESS_MASK)
        ev_box.connect("button-press-event", self._on_bar_button_press)
        self.revealer.add(ev_box)

        self.bar = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        self.bar.set_hexpand(True)
        self.bar.set_size_request(-1, self.HEIGHT)
        self.bar.get_style_context().add_class("tablet-status-bar")
        ev_box.add(self.bar)

        self.time_lbl = Gtk.Label(label="--:--  •  --")
        self.time_lbl.set_xalign(0.0)
        self.time_lbl.get_style_context().add_class("status-text")

        self.page_lbl = Gtk.Label(label="Главный экран")
        self.page_lbl.set_xalign(0.0)
        self.page_lbl.get_style_context().add_class("status-text")

        self.search_entry = Gtk.SearchEntry()
        self.search_entry.set_placeholder_text("Поиск")
        self.search_entry.set_size_request(96, 24)
        self.search_entry.set_can_focus(True)
        self.search_entry.get_style_context().add_class("topbar-search-entry")
        self.search_entry.connect("button-press-event", self._on_topbar_search_click)
        self.search_entry.connect("search-changed", self._on_topbar_search_changed)
        self.search_entry.connect("activate", self._on_topbar_search_activate)
        self.search_entry.connect("key-press-event", self._on_topbar_search_key)

        self.stats_lbl = Gtk.Label(label="")
        self.stats_lbl.set_xalign(1.0)
        self.stats_lbl.get_style_context().add_class("status-text")

        self.disk_lbl = Gtk.Label(label="")
        self.disk_lbl.get_style_context().add_class("status-text")

        self.net_lbl = Gtk.Label(label="")
        self.net_lbl.get_style_context().add_class("status-text")

        self.bat_lbl = Gtk.Label(label="")
        self.bat_lbl.get_style_context().add_class("status-text")

        self.uptime_lbl = Gtk.Label(label="")
        self.uptime_lbl.get_style_context().add_class("status-text")

        self.kb_btn = Gtk.Button(label=_get_current_kblayout())
        self.kb_btn.set_can_focus(False)
        self.kb_btn.set_tooltip_text("Переключить раскладку клавиатуры")
        self.kb_btn.get_style_context().add_class("status-chip")
        self.kb_btn.connect("clicked", lambda _b: self.kb_btn.set_label(_cycle_kblayout()))

        self.edit_btn = Gtk.ToggleButton(label="✎ Править")
        self.edit_btn.set_can_focus(False)
        self.edit_btn.set_active(bool(getattr(self.shell, "edit_mode", False)))
        self.edit_btn.get_style_context().add_class("status-chip")
        self.edit_btn.get_style_context().add_class("edit-btn")
        self.edit_btn.connect("toggled", self.shell.on_toggle_edit)

        self.connect("delete-event", lambda *_: True)
        self.connect("realize", lambda *_: self.shell.wm.register_shell_window(self))
        self.connect("map-event", lambda *_: (self.reposition(force=True), False)[1])
        self.connect("key-press-event", self._on_bar_key_press)

        self.rebuild_modules()
        self.reposition(force=True)
        self.refresh_clock()
        GLib.timeout_add_seconds(3, self.refresh_clock)
        GLib.timeout_add(250, self._poll_kb_only)
        GLib.timeout_add(150, self._poll_edge)

    def _on_topbar_search_click(self, w, event):
        if event.button == 1:
            try:
                self.set_accept_focus(True)
                w.set_can_focus(True)
                w.grab_focus()
            except Exception:
                pass
            if hasattr(self.shell, "open_drawer_from_topbar_search"):
                self.shell.open_drawer_from_topbar_search()
        return False

    def _on_bar_key_press(self, _w, event):
        if event.keyval in (Gdk.KEY_Return, Gdk.KEY_KP_Enter):
            ent = getattr(self, "search_entry", None)
            if ent is not None and ent.get_text().strip():
                return self._trigger_where_to_search()
        return False

    def _on_topbar_search_changed(self, entry):
        if self._syncing_search:
            return
        q = entry.get_text().strip()
        if hasattr(self.shell, "drawer") and getattr(self.shell.drawer, "search_entry", None) is not None:
            if self.shell.drawer.search_entry.get_text() != entry.get_text():
                self.shell.drawer.search_entry.set_text(entry.get_text())

    def _trigger_where_to_search(self):
        ent = getattr(self, "search_entry", None)
        q = ent.get_text().strip() if ent is not None else ""
        if not q:
            return False
        if hasattr(self.shell, "on_topbar_search_query"):
            self.shell.on_topbar_search_query(q, force_open=True)
        return True

    def _on_topbar_search_activate(self, entry):
        self._trigger_where_to_search()

    def _on_topbar_search_key(self, entry, event):
        if event.keyval in (Gdk.KEY_Return, Gdk.KEY_KP_Enter):
            return self._trigger_where_to_search()
        if event.keyval == Gdk.KEY_Escape:
            entry.set_text("")

            if hasattr(self.shell, "drawer") and self.shell.drawer.get_visible():
                self.shell.drawer.close_overlay()
            return True
        return False

    def set_search_text_quiet(self, text: str):
        self._syncing_search = True
        try:
            if self.search_entry.get_text() != text:
                self.search_entry.set_text(text)
        finally:
            self._syncing_search = False

    def _on_bar_button_press(self, w, event):
        if event.type == Gdk.EventType.BUTTON_PRESS and event.button == 3:
            menu = Gtk.Menu()
            if shutil.which("cream-panel"):
                it_panel = Gtk.MenuItem(label="Настроить верхнюю панель (Cream Panel)...")
                it_panel.connect("activate", lambda _m: subprocess.Popen(["cream-panel"]))
                menu.append(it_panel)

            it_wp = Gtk.MenuItem(label="Менеджер обоев и Wallhaven...")
            it_wp.connect("activate", lambda _m: self.shell.on_change_wallpaper(None))
            menu.append(it_wp)

            it_edit = Gtk.MenuItem(label="Режим правки рабочего стола")
            it_edit.connect("activate", lambda _m: self.edit_btn.set_active(not self.edit_btn.get_active()))
            menu.append(it_edit)

            self._bar_menu = menu
            _popup_menu_safe(menu, w, event)
            return True
        return False

    def _get_active_items(self) -> list:
        items = self.shell.layout.get("topbar_items")
        if isinstance(items, list) and items:
            return items
        return list(DEFAULT_TOPBAR_ITEMS)

    def rebuild_modules(self):
        for ch in self.bar.get_children():
            self.bar.remove(ch)

        geom = get_primary_geom()
        compact = (geom.width > 0 and geom.width <= 1366)
        self.bar.set_spacing(2 if compact else 5)
        self.search_entry.set_size_request(76 if compact else 110, 24)

        items = self._get_active_items()
        left_ids = {"apps_menu_btn", "clock", "page_title", "page_switcher", "search"}
        left_items = [x for x in items if x in left_ids]
        right_items = [x for x in items if x not in left_ids]

        if compact:
            left_items = [x for x in left_items if x != "page_title"]

        for mod_id in left_items:
            w = self._build_module_widget(mod_id)
            if w is not None:
                self.bar.pack_start(w, False, False, 1 if compact else 2)

        for mod_id in reversed(right_items):
            w = self._build_module_widget(mod_id)
            if w is not None:
                self.bar.pack_end(w, False, False, 1 if compact else 2)

        self.bar.show_all()

    def _make_chip_btn(self, label: str, tip: str = None) -> Gtk.Button:
        b = Gtk.Button(label=label)
        b.set_can_focus(False)
        if tip:
            b.set_tooltip_text(tip)
        b.get_style_context().add_class("status-chip")
        return b

    def _build_module_widget(self, mod_id: str):
        if mod_id == "apps_menu_btn":
            b = self._make_chip_btn("❖ Программы", "Все приложения")
            b.connect("clicked", lambda _b: self.shell.toggle_drawer())
            return b
        if mod_id == "clock":
            return self.time_lbl
        if mod_id == "page_title":
            return self.page_lbl
        if mod_id == "page_switcher":
            box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=2)
            b1 = self._make_chip_btn("◀", "Предыдущий экран")
            b1.connect("clicked", lambda _b: self.shell.switch_page(-1))
            b2 = self._make_chip_btn("▶", "Следующий экран")
            b2.connect("clicked", lambda _b: self.shell.switch_page(1))
            box.pack_start(b1, False, False, 0)
            box.pack_start(b2, False, False, 0)
            return box
        if mod_id == "search":
            return self.search_entry
        if mod_id == "sys_stats":
            return self.stats_lbl
        if mod_id == "disk_chip":
            return self.disk_lbl
        if mod_id == "net_chip":
            return self.net_lbl
        if mod_id == "battery_chip":
            return self.bat_lbl
        if mod_id == "uptime_chip":
            return self.uptime_lbl
        if mod_id == "kblayout":
            self.kb_btn.set_label(_get_current_kblayout())
            return self.kb_btn
        if mod_id == "volume":
            box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=4)
            for lbl_txt, tip_txt, cb in [
                ("Vol-", "Тише", lambda _b: _adjust_volume(-5)),
                ("Vol+", "Громче", lambda _b: _adjust_volume(5)),
            ]:
                qbtn = self._make_chip_btn(lbl_txt, tip_txt)
                qbtn.connect("clicked", cb)
                box.pack_start(qbtn, False, False, 0)
            return box
        if mod_id == "mute":
            b = self._make_chip_btn("🔇", "Включить/выключить звук")
            b.connect("clicked", lambda _b: _toggle_mute())
            return b
        if mod_id == "brightness":
            box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=4)
            for lbl_txt, tip_txt, cb in [
                ("☀-", "Темнее", lambda _b: _adjust_brightness(-10)),
                ("☀+", "Ярче", lambda _b: _adjust_brightness(10)),
            ]:
                qbtn = self._make_chip_btn(lbl_txt, tip_txt)
                qbtn.connect("clicked", cb)
                box.pack_start(qbtn, False, False, 0)
            return box
        if mod_id == "screenshot":
            b = self._make_chip_btn("📷", "Сделать скриншот")
            b.connect("clicked", lambda _b: _take_screenshot())
            return b
        if mod_id == "wallpaper_btn":
            b = self._make_chip_btn("🖼 Обои", "Менеджер обоев и Wallhaven")
            b.connect("clicked", lambda _b: self.shell.on_change_wallpaper(None))
            return b
        if mod_id == "quick_note_btn":
            b = self._make_chip_btn("📝", "Открыть Cream Notes")
            b.connect("clicked", lambda _b: shutil.which("cream-notes") and subprocess.Popen(["cream-notes"]))
            return b
        if mod_id == "files_btn":
            b = self._make_chip_btn("📁", "Открыть Cream Files")
            b.connect("clicked", lambda _b: shutil.which("cream-files") and subprocess.Popen(["cream-files"]))
            return b
        if mod_id == "terminal_btn":
            b = self._make_chip_btn(">_", "Открыть терминал")
            def _launch_term(_b):
                bin_path = "/usr/local/bin/cream-terminal" if os.path.isfile("/usr/local/bin/cream-terminal") else shutil.which("mate-terminal")
                if bin_path:
                    subprocess.Popen([bin_path], start_new_session=True)
            b.connect("clicked", _launch_term)
            return b
        if mod_id == "recents_chip":
            b = self._make_chip_btn("III", "Открытые окна")
            b.connect("clicked", lambda _b: self.shell.toggle_recents())
            return b
        if mod_id == "edit_mode":
            self.edit_btn.set_active(bool(getattr(self.shell, "edit_mode", False)))
            return self.edit_btn
        if mod_id == "power":
            box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=4)
            for icon_txt, tip_txt, action in [
                ("⏻", "Выключить ПК", "poweroff"),
                ("↻", "Перезагрузить", "reboot"),
                ("⇥", "Выйти", "logout"),
            ]:
                btn = self._make_chip_btn(icon_txt, tip_txt)
                btn.connect("clicked", self._on_power, action, tip_txt)
                box.pack_start(btn, False, False, 0)
            return box
        return None

    def _poll_kb_only(self):
        cur = _get_current_kblayout()
        if self.kb_btn.get_label() != cur:
            self.kb_btn.set_label(cur)
        return True


    def _should_autohide(self) -> bool:
        if getattr(self.shell, "edit_mode", False):
            return False
        if self.search_entry.has_focus():
            return False
        if self._bar_menu is not None and self._bar_menu.get_visible():
            return False
        if getattr(self.shell, "has_open_overlay", lambda: False)():
            return False
        if not bool(self.shell.layout.get("top_autohide", True)):
            return False
        return not _is_home_screen(self.shell)

    def _cancel_hide(self):
        if self._hide_tid is not None:
            GLib.source_remove(self._hide_tid)
            self._hide_tid = None

    def _schedule_hide(self, delay_ms: int = 1000):
        self._cancel_hide()
        if self._should_autohide() and not self._armed_power:
            self._hide_tid = GLib.timeout_add(delay_ms, self._do_hide)

    def _show_bar(self):
        self.hidden_bar = False
        self.reposition(force=True)
        self.show_all()
        self.revealer.set_reveal_child(True)

    def _do_hide(self):
        self._hide_tid = None
        if self._should_autohide() and not self._pointer_inside and not self._armed_power:
            if not self.hidden_bar:
                self.hidden_bar = True
                self.hide()
        return False

    def _poll_edge(self):
        if not self._should_autohide():
            self._cancel_hide()
            if self.hidden_bar or not self.get_visible():
                self._show_bar()
            return True

        xy = _get_pointer_xy()
        if xy is None:
            return True
        px, py = xy
        geom = get_primary_geom()
        if geom.width <= 0 or geom.height <= 0:
            return True

        in_x = geom.x <= px <= (geom.x + geom.width)
        limit_y = (geom.y + self.HEIGHT + 12) if not self.hidden_bar else (geom.y + 4)
        inside = in_x and (py <= limit_y)

        if inside:
            if not self._pointer_inside:
                self._pointer_inside = True
                self._cancel_hide()
                if self.hidden_bar or not self.get_visible():
                    self._show_bar()
        else:
            if self._pointer_inside:
                self._pointer_inside = False
                self._schedule_hide(800)
            elif not self.hidden_bar and self._hide_tid is None:
                self._schedule_hide(1200)
        return True

    def sync_autohide_state(self):
        if not self._should_autohide():
            self._cancel_hide()
            self._show_bar()
        elif not self._pointer_inside and not self.hidden_bar and self._hide_tid is None:
            self._schedule_hide(1200)

    def reposition(self, force: bool = False):
        geom = get_primary_geom()
        if geom.width <= 0 or geom.height <= 0:
            return
        self.set_default_size(geom.width, self.HEIGHT)
        self.set_size_request(geom.width, self.HEIGHT)
        self.resize(geom.width, self.HEIGHT)
        self.move(geom.x, geom.y)

    def refresh_clock(self):
        now = datetime.datetime.now()
        wd = RU_DAYS_SHORT[now.weekday()]
        mon = RU_MONTHS_SHORT[now.month - 1]
        self.time_lbl.set_text(f"{now.strftime('%H:%M')} • {wd} {now.day:02d} {mon}")
        self.stats_lbl.set_text(get_sys_stats())
        try:
            st = shutil.disk_usage("/")
            self.disk_lbl.set_text(f"💾 {st.free / (1024**3):.0f} ГБ")
        except Exception:
            pass
        try:
            out = subprocess.check_output(["hostname", "-I"], text=True, stderr=subprocess.DEVNULL).strip()
            self.net_lbl.set_text(f"🌐 {out.split()[0] if out else 'Offline'}")
        except Exception:
            self.net_lbl.set_text("🌐 —")
        try:
            import time as _t
            up_m = int(_t.clock_gettime(_t.CLOCK_BOOTTIME)) // 60
            self.uptime_lbl.set_text(f"⏱ {up_m // 60}ч{up_m % 60:02d}м")
        except Exception:
            pass
        bat_txt = "🔋 AC"
        if os.path.isdir("/sys/class/power_supply"):
            for nm in os.listdir("/sys/class/power_supply"):
                cp = f"/sys/class/power_supply/{nm}/capacity"
                if os.path.isfile(cp):
                    bat_txt = f"🔋 {open(cp).read().strip()}%"
                    break
        self.bat_lbl.set_text(bat_txt)
        return True

    def _on_power(self, btn, action, tip):
        if self._armed_tid is not None:
            GLib.source_remove(self._armed_tid)
            self._armed_tid = None
        if self._armed_power == action:
            self._armed_power = None
            cmds = {
                "logout": _logout_command(),
                "reboot": ["systemctl", "reboot"],
                "poweroff": ["systemctl", "poweroff"],
            }
            subprocess.Popen(cmds[action])
            return
        self._armed_power = action
        self._cancel_hide()
        btn.set_tooltip_text(f"Нажмите ещё раз: {tip}")

        def _reset():
            self._armed_power = None
            self._armed_tid = None
            btn.set_tooltip_text(tip)
            if not self._pointer_inside:
                self._schedule_hide(900)
            return False

        self._armed_tid = GLib.timeout_add(3000, _reset)


class TabletNavDock(Gtk.Window):
    HEIGHT = 96

    def __init__(self, shell_ref, dnd_target):
        super().__init__(title="Tablet Nav Dock")
        self.shell = shell_ref
        self.dnd_target = dnd_target
        self.hidden_dock = False
        self._pointer_inside = False
        self._hide_tid = None

        self.set_role("tablet-nav-dock")
        self.set_decorated(False)
        self.set_skip_taskbar_hint(True)
        self.set_skip_pager_hint(True)
        self.set_type_hint(Gdk.WindowTypeHint.DOCK)
        self.set_accept_focus(False)
        self.set_focus_on_map(False)
        self.set_keep_above(True)
        vis = self.get_screen().get_rgba_visual()
        if vis:
            self.set_visual(vis)
        self.get_style_context().add_class("transparent-win")

        self.revealer = Gtk.Revealer()
        self.revealer.set_transition_type(Gtk.RevealerTransitionType.SLIDE_UP)
        self.revealer.set_transition_duration(180)
        self.revealer.set_reveal_child(True)
        self.add(self.revealer)

        self.dock_container = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        self.dock_container.get_style_context().add_class("tablet-bottom-container")
        self.dock_container.set_margin_start(6)
        self.dock_container.set_margin_end(6)
        self.dock_container.set_margin_top(6)
        self.dock_container.set_margin_bottom(6)
        self.revealer.add(self.dock_container)

        self.dock_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=12)
        self.dock_row.set_halign(Gtk.Align.CENTER)
        self.dock_row.drag_dest_set(Gtk.DestDefaults.ALL, [self.dnd_target], Gdk.DragAction.MOVE)
        self.dock_row.connect("drag-data-received", self.shell.on_dock_drop)
        self.dock_container.pack_start(self.dock_row, False, False, 0)

        nav_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=44)
        nav_row.set_halign(Gtk.Align.CENTER)

        self.recents_btn = Gtk.Button(label="III")
        self.recents_btn.set_can_focus(False)
        self.recents_btn.set_tooltip_text("Недавние приложения")
        self.recents_btn.get_style_context().add_class("android-nav-btn")
        self.recents_btn.connect("clicked", lambda _b: self.shell.toggle_recents())

        home_btn = Gtk.Button(label="○")
        home_btn.set_can_focus(False)
        home_btn.set_tooltip_text("Домой")
        home_btn.get_style_context().add_class("android-nav-btn")
        home_btn.connect("clicked", lambda _b: self.shell.press_home())

        back_btn = Gtk.Button(label="◁")
        back_btn.set_can_focus(False)
        back_btn.set_tooltip_text("Назад")
        back_btn.get_style_context().add_class("android-nav-btn")
        back_btn.connect("clicked", lambda _b: self.shell.press_back())

        nav_row.pack_start(self.recents_btn, False, False, 0)
        nav_row.pack_start(home_btn, False, False, 0)

        nav_row.pack_start(back_btn, False, False, 0)
        self.dock_container.pack_start(nav_row, False, False, 0)

        self.connect("delete-event", lambda *_: True)
        self.connect("realize", lambda *_: self.shell.wm.register_shell_window(self))
        self.connect("map-event", lambda *_: (self.reposition(force=True), False)[1])

        GLib.timeout_add(150, self._poll_edge)

    def _should_autohide(self) -> bool:
        if getattr(self.shell, "edit_mode", False):
            return False
        ctx_menu = getattr(self.shell, "_dock_ctx_menu", None)
        if ctx_menu is not None and ctx_menu.get_visible():
            return False
        if getattr(self.shell, "has_open_overlay", lambda: False)():
            return False
        if not bool(self.shell.layout.get("dock_autohide", True)):
            return False
        return not _is_home_screen(self.shell)

    def _cancel_hide(self):
        if self._hide_tid is not None:
            GLib.source_remove(self._hide_tid)
            self._hide_tid = None

    def _schedule_hide(self, delay_ms: int = 1000):
        self._cancel_hide()
        if self._should_autohide():
            self._hide_tid = GLib.timeout_add(delay_ms, self._do_hide)

    def _show_dock(self):
        self.hidden_dock = False
        self.reposition(force=True)
        self.show_all()
        self.revealer.set_reveal_child(True)

    def _do_hide(self):
        self._hide_tid = None
        if self._should_autohide() and not self._pointer_inside:
            if not self.hidden_dock:
                self.hidden_dock = True
                self.hide()
        return False

    def _poll_edge(self):
        if not self._should_autohide():
            self._cancel_hide()
            if self.hidden_dock or not self.get_visible():
                self._show_dock()
            return True

        xy = _get_pointer_xy()
        if xy is None:
            return True
        px, py = xy
        geom = get_primary_geom()
        if geom.width <= 0 or geom.height <= 0:
            return True

        in_x = geom.x <= px <= (geom.x + geom.width)
        alloc_h = max(self.HEIGHT, self.get_allocated_height())
        if not self.hidden_dock:
            inside = in_x and (py >= (geom.y + geom.height - alloc_h - 12))
        else:
            inside = in_x and (py >= (geom.y + geom.height - 4))

        if inside:
            if not self._pointer_inside:
                self._pointer_inside = True
                self._cancel_hide()
                if self.hidden_dock or not self.get_visible():
                    self._show_dock()
        else:
            if self._pointer_inside:
                self._pointer_inside = False
                self._schedule_hide(800)
            elif not self.hidden_dock and self._hide_tid is None:
                self._schedule_hide(1200)
        return True

    def sync_autohide_state(self):
        if not self._should_autohide():
            self._cancel_hide()
            self._show_dock()
        elif not self._pointer_inside and not self.hidden_dock and self._hide_tid is None:
            self._schedule_hide(1200)

    def reposition(self, force: bool = False):
        geom = get_primary_geom()
        if geom.width <= 0 or geom.height <= 0:
            return
        _min_sz, nat_sz = self.dock_container.get_preferred_size()
        w = max(280, min(geom.width - 32, nat_sz.width))
        h = max(self.HEIGHT, nat_sz.height)
        x = geom.x + max(0, (geom.width - w) // 2)
        y = geom.y + geom.height - h
        self.resize(w, h)
        self.move(x, y)

    def _on_dock_btn_press(self, widget, event, idx: int, desktop_id: str):
        if event.type == Gdk.EventType.BUTTON_PRESS and event.button == 3:
            if hasattr(self.shell, "open_dock_item_menu"):
                self.shell.open_dock_item_menu(widget, idx, desktop_id, event)
            return True
        return False

    def rebuild(self):
        for ch in self.dock_row.get_children():
            self.dock_row.remove(ch)

        all_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=3)
        all_btn = Gtk.Button()
        all_btn.set_can_focus(False)
        all_btn.set_relief(Gtk.ReliefStyle.NONE)
        all_btn.get_style_context().add_class("dock-icon-btn")
        all_btn.set_tooltip_text("Все приложения")
        all_btn.add(make_icon("view-app-grid-symbolic", 32))
        all_btn.connect("clicked", lambda _b: self.shell.toggle_drawer())
        sp = Gtk.Box()
        sp.set_size_request(6, 4)
        sp.get_style_context().add_class("dock-dot-inactive")
        all_box.pack_start(all_btn, False, False, 0)
        all_box.pack_start(sp, False, False, 0)
        self.dock_row.pack_start(all_box, False, False, 0)

        for idx, did in enumerate(self.shell.layout.get("dock", [])):
            info = self.shell.entries.get(did, {})
            matched = self.shell.wm.find_matching_windows(did, info)

            col = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=3)
            btn = Gtk.Button()
            btn.set_can_focus(False)
            btn.set_relief(Gtk.ReliefStyle.NONE)
            btn.get_style_context().add_class("dock-icon-btn")
            btn.set_tooltip_text(f"{info.get('name', did)} (ПКМ — меню)")
            btn.add(make_icon(info.get("icon"), 32, category=info.get("category"), app_type=info.get("type")))
            btn.connect("clicked", lambda _b, d=did: self.shell.launch_or_focus(d))
            btn.connect("button-press-event", self._on_dock_btn_press, idx, did)

            dot = Gtk.Box()
            dot.set_size_request(14 if matched else 6, 4)
            dot.set_halign(Gtk.Align.CENTER)
            if matched:
                dot.get_style_context().add_class("dock-dot-active")

            col.pack_start(btn, False, False, 0)
            col.pack_start(dot, False, False, 0)
            self.dock_row.pack_start(col, False, False, 0)

        self.dock_row.show_all()
        if not self.hidden_dock:
            self.reposition(force=True)
