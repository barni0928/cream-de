import gi
gi.require_version("Gtk", "3.0")
gi.require_version("Gdk", "3.0")
from gi.repository import Gtk, Gdk, GLib, Pango
from core.apps import make_icon
from core.wm import get_primary_geom


def _popup_overlay_menu(menu: Gtk.Menu, anchor, event=None):
    menu.show_all()
    if hasattr(menu, "popup_at_widget") and anchor is not None and anchor.get_realized():
        menu.popup_at_widget(anchor, Gdk.Gravity.SOUTH_WEST, Gdk.Gravity.NORTH_WEST, event)
        return
    btn = getattr(event, "button", 3) if event is not None else 3
    ev_t = getattr(event, "time", 0) if event is not None else 0
    if not ev_t:
        ev_t = Gtk.get_current_event_time()
    menu.popup(None, None, None, None, btn, ev_t)


class _BaseOverlayWindow(Gtk.Window):
    def __init__(self, shell_ref, title: str, role: str):
        super().__init__(title=title)
        self.shell = shell_ref
        self.set_role(role)
        self.set_decorated(False)
        self.set_skip_taskbar_hint(True)
        self.set_skip_pager_hint(True)
        self.set_type_hint(Gdk.WindowTypeHint.NORMAL)
        self.set_keep_above(True)
        self.set_accept_focus(True)
        self.set_no_show_all(True)
        vis = self.get_screen().get_rgba_visual()
        if vis:
            self.set_visual(vis)
        self.get_style_context().add_class("overlay-backdrop")
        self.connect("delete-event", lambda *_: (self.close_overlay(), True)[1])
        self.connect("realize", lambda *_: self.shell.wm.register_shell_window(self))
        self.connect("key-press-event", self._on_overlay_key)

    def _on_overlay_key(self, widget, event):
        if event.keyval == Gdk.KEY_Escape:
            self.close_overlay()
            return True
        if getattr(self, "search_entry", None) and self.search_entry.is_focus():
            return False
        return False

    def reposition(self):
        geom = get_primary_geom()
        if geom.width > 0 and geom.height > 0:
            self.set_default_size(geom.width, geom.height)
            self.resize(geom.width, geom.height)
            self.move(geom.x, geom.y)

    def present_overlay(self):
        self.reposition()
        self.set_no_show_all(False)
        self.show_all()
        self.set_no_show_all(True)
        self.reposition()
        self.set_keep_above(True)
        self.present_with_time(self.shell.wm.get_x_time())
        if hasattr(self.shell, "_on_overlay_state_changed"):
            self.shell._on_overlay_state_changed()

    def close_overlay(self):
        if self.get_visible():
            self.hide()
        if hasattr(self.shell, "_on_overlay_state_changed"):
            self.shell._on_overlay_state_changed()


class AppDrawerOverlay(_BaseOverlayWindow):
    def __init__(self, shell_ref):
        super().__init__(shell_ref, title="Tablet App Drawer", role="tablet-app-drawer")
        self.get_style_context().add_class("drawer-fullscreen-dark")
        self.selected_category = "Все"

        panel = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=16)
        panel.get_style_context().add_class("drawer-panel")
        panel.set_margin_top(48)
        panel.set_margin_bottom(114)
        panel.set_margin_start(56)
        panel.set_margin_end(56)
        self.add(panel)

        top_bar = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=12)
        title_lbl = Gtk.Label(label="Все приложения", xalign=0)
        title_lbl.get_style_context().add_class("drawer-title-light")
        top_bar.pack_start(title_lbl, False, False, 0)

        self.search_entry = Gtk.SearchEntry()
        self.search_entry.get_style_context().add_class("coffee-search-entry")
        self.search_entry.set_placeholder_text("Поиск программ по названию или команде...")
        self.search_entry.set_size_request(380, -1)
        self._search_timer_id = 0
        self.search_entry.connect("changed", self._on_drawer_search_changed)
        top_bar.pack_start(self.search_entry, True, True, 0)

        close_btn = Gtk.Button(label="✕")
        close_btn.set_can_focus(False)
        close_btn.get_style_context().add_class("dark-pill")
        close_btn.connect("clicked", lambda _b: self.close_overlay())
        top_bar.pack_end(close_btn, False, False, 0)
        panel.pack_start(top_bar, False, False, 0)

        cat_scroll = Gtk.ScrolledWindow()
        cat_scroll.set_policy(Gtk.PolicyType.AUTOMATIC, Gtk.PolicyType.NEVER)
        self.cat_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        cat_scroll.add(self.cat_box)
        panel.pack_start(cat_scroll, False, False, 0)

        grid_scroll = Gtk.ScrolledWindow()
        grid_scroll.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        panel.pack_start(grid_scroll, True, True, 0)

        self.extra_scroll = Gtk.ScrolledWindow()
        self.extra_scroll.set_policy(Gtk.PolicyType.AUTOMATIC, Gtk.PolicyType.AUTOMATIC)
        self.extra_scroll.set_size_request(-1, 170)
        self.extra_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        self.extra_box.set_border_width(6)
        self.extra_scroll.add(self.extra_box)
        panel.pack_start(self.extra_scroll, False, False, 4)

        self.flow = Gtk.FlowBox()
        self.flow.set_valign(Gtk.Align.START)
        self.flow.set_selection_mode(Gtk.SelectionMode.NONE)
        self.flow.set_max_children_per_line(9)
        self.flow.set_min_children_per_line(5)
        self.flow.set_row_spacing(22)
        self.flow.set_column_spacing(18)
        self.flow.set_homogeneous(False)
        grid_scroll.add(self.flow)

    def _on_drawer_search_changed(self, entry):
        txt = entry.get_text()
        if hasattr(self.shell, "status_bar"):
            self.shell.status_bar.set_search_text_quiet(txt)
        if getattr(self, "_search_timer_id", 0):
            GLib.source_remove(self._search_timer_id)
            self._search_timer_id = 0
        def _run():
            self._search_timer_id = 0
            was_focused = bool(self.search_entry and self.search_entry.has_focus())
            self.rebuild_grid()
            if was_focused and self.search_entry and not self.search_entry.has_focus():
                GLib.idle_add(self.search_entry.grab_focus)
            return False
        self._search_timer_id = GLib.timeout_add(60, _run)

    def open_drawer(self, focus_search: bool = False, query: str | None = None):
        try:
            from core.apps import load_desktop_entries
            _e = load_desktop_entries()
            if _e:
                self.entries = _e
                if getattr(self, "shell", None) is not None:
                    self.shell.entries = _e
        except Exception:
            pass
        if query is not None and hasattr(self, "search_entry"):
            if self.search_entry.get_text() != query:
                self.search_entry.set_text(query)
        self.rebuild_categories()
        self.rebuild_grid()
        self.present_overlay()
        if focus_search:
            GLib.idle_add(self.search_entry.grab_focus)

    def rebuild_categories(self):
        for ch in self.cat_box.get_children():
            self.cat_box.remove(ch)

        cats = ["Все"] + sorted({
            info.get("category", "Прочее")
            for info in self.shell.entries.values()
            if info.get("category")
        })
        if self.selected_category not in cats:
            self.selected_category = "Все"

        for cat in cats:
            btn = Gtk.Button(label=cat)
            btn.set_can_focus(False)
            ctx = btn.get_style_context()
            ctx.add_class("dark-pill")
            if cat == self.selected_category:
                ctx.add_class("active-pill")
            btn.connect("clicked", lambda _b, c=cat: self._select_category(c))
            self.cat_box.pack_start(btn, False, False, 0)
        self.cat_box.show_all()

    def _select_category(self, cat: str):
        self.selected_category = cat
        self.rebuild_categories()
        self.rebuild_grid()

    def rebuild_grid(self):
        for ch in self.flow.get_children():
            self.flow.remove(ch)

        q = self.search_entry.get_text().strip().lower()
        items = sorted(
            self.shell.entries.items(),
            key=lambda kv: (kv[1].get("name", kv[0]).lower(), kv[0].lower()),
        )

        for did, info in items:
            if self.selected_category != "Все" and info.get("category") != self.selected_category:
                continue
            name = info.get("name", did)
            if q and q not in name.lower() and q not in did.lower() and q not in info.get("exec", "").lower():
                continue

            btn = Gtk.Button()
            btn.set_can_focus(False)
            btn.set_relief(Gtk.ReliefStyle.NONE)
            btn.get_style_context().add_class("flat-reset")
            btn.set_tooltip_text(f"{name} (ПКМ — на экран или в док)")

            tile = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
            tile.set_size_request(128, 108)
            tile.set_border_width(8)
            tile.get_style_context().add_class("drawer-app-tile")

            icon_wrap = Gtk.Box()
            icon_wrap.set_halign(Gtk.Align.CENTER)
            icon_wrap.add(make_icon(info.get("icon"), 52, category=info.get("category"), app_type=info.get("type")))
            tile.pack_start(icon_wrap, False, False, 0)

            lbl = Gtk.Label(label=name)
            lbl.set_max_width_chars(14)
            lbl.set_ellipsize(Pango.EllipsizeMode.END)
            lbl.get_style_context().add_class("app-tile-label")
            tile.pack_start(lbl, False, False, 0)

            btn.add(tile)
            btn.connect("clicked", lambda _b, d=did: self.shell.launch_or_focus(d))
            btn.connect("button-press-event", self._on_app_btn_press, did)
            self.flow.add(btn)

        self.flow.show_all()
        if hasattr(self, "extra_box"):
            for ch in list(self.extra_box.get_children()):
                self.extra_box.remove(ch)
            raw_q = self.search_entry.get_text().strip() if hasattr(self, "search_entry") else ""
            if raw_q and hasattr(self.shell, "_collect_home_search_results"):
                found = self.shell._collect_home_search_results(raw_q)

                def _add_sec(sec_title, rows):
                    if not rows:
                        return
                    hl = Gtk.Label(label=sec_title, xalign=0)
                    hl.get_style_context().add_class("meta-label")
                    self.extra_box.pack_start(hl, False, False, 2)
                    for txt, cb in rows:
                        b = Gtk.Button(label=txt)
                        b.set_can_focus(False)
                        b.get_style_context().add_class("bevel-pill")
                        b.connect("clicked", lambda _b, fn=cb: (self.close_overlay(), fn()))
                        self.extra_box.pack_start(b, False, False, 0)

                _add_sec("Папки", [
                    (f"📁 {p_item}", lambda p_item=p_item: __import__("subprocess").Popen(["xdg-open", p_item], start_new_session=True))
                    for p_item in found.get("folders", [])
                ])
                _add_sec("Файлы", [
                    (f"📄 {f_item}", lambda f_item=f_item: __import__("subprocess").Popen(["xdg-open", f_item], start_new_session=True))
                    for f_item in found.get("files", [])
                ])

                has_apps = len(self.flow.get_children()) > 0
                has_extra = bool(found.get("folders") or found.get("files"))
                if not has_apps and not has_extra:
                    hint = Gtk.Label(label="Локальных совпадений нет — можно выполнить поиск в интернете.", xalign=0)
                    hint.get_style_context().add_class("meta-label")
                    self.extra_box.pack_start(hint, False, False, 2)

                web_btn = Gtk.Button(label=f"🌐 Искать «{raw_q}» в интернете")
                web_btn.set_can_focus(False)
                web_btn.get_style_context().add_class("bevel-pill")
                web_btn.connect("clicked", lambda _b, qq=raw_q: (
                    self.close_overlay(),
                    self.shell._open_google_search(qq) if hasattr(self.shell, "_open_google_search") else None,
                ))
                self.extra_box.pack_start(web_btn, False, False, 4)
            self.extra_box.show_all()

    def _on_app_btn_press(self, widget, event, desktop_id: str):
        if event.type == Gdk.EventType.BUTTON_PRESS and event.button == 3:
            menu = Gtk.Menu()
            it_run = Gtk.MenuItem(label="Запустить")
            it_run.connect("activate", lambda _m: self.shell.launch_or_focus(desktop_id))
            menu.append(it_run)

            it_page = Gtk.MenuItem(label="Добавить на текущий экран")
            it_page.connect("activate", lambda _m: self.shell.add_app_to_current_page(desktop_id))
            menu.append(it_page)

            it_dock = Gtk.MenuItem(label="Закрепить в док")
            it_dock.connect("activate", lambda _m: self.shell.pin_to_dock(desktop_id))
            menu.append(it_dock)

            self._ctx_menu = menu
            _popup_overlay_menu(menu, widget, event)
            return True
        return False


class RecentsOverlay(_BaseOverlayWindow):
    def __init__(self, shell_ref):
        super().__init__(shell_ref, title="Tablet Recents", role="tablet-recents")
        self.add_events(Gdk.EventMask.BUTTON_PRESS_MASK)
        self.connect("button-press-event", self._on_backdrop_click)

        panel = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=16)
        panel.get_style_context().add_class("recents-panel")
        panel.set_margin_top(54)
        panel.set_margin_bottom(114)
        panel.set_margin_start(84)
        panel.set_margin_end(84)
        self.add(panel)

        hdr = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
        lbl = Gtk.Label(label="Открытые приложения", xalign=0)
        lbl.get_style_context().add_class("drawer-title-light")
        hdr.pack_start(lbl, True, True, 0)

        min_all = Gtk.Button(label="Свернуть все (Домой)")
        min_all.set_can_focus(False)
        min_all.get_style_context().add_class("dark-pill")
        min_all.connect("clicked", lambda _b: self.shell.press_home())
        hdr.pack_end(min_all, False, False, 0)

        close_b = Gtk.Button(label="✕")
        close_b.set_can_focus(False)
        close_b.get_style_context().add_class("dark-pill")
        close_b.connect("clicked", lambda _b: self.close_overlay())
        hdr.pack_end(close_b, False, False, 0)
        panel.pack_start(hdr, False, False, 0)

        scroll = Gtk.ScrolledWindow()
        scroll.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        panel.pack_start(scroll, True, True, 0)

        self.cards_flow = Gtk.FlowBox()
        self.cards_flow.set_valign(Gtk.Align.START)
        self.cards_flow.set_selection_mode(Gtk.SelectionMode.NONE)
        self.cards_flow.set_max_children_per_line(3)
        self.cards_flow.set_min_children_per_line(1)
        self.cards_flow.set_row_spacing(14)
        self.cards_flow.set_column_spacing(14)
        self.cards_flow.set_homogeneous(True)
        scroll.add(self.cards_flow)

    def _on_backdrop_click(self, widget, event):
        if event.button == 1 and event.window == widget.get_window():
            self.close_overlay()
            return True
        return False

    def toggle(self):
        if self.get_visible():
            self.close_overlay()
        else:
            self.rebuild()
            self.present_overlay()

    def rebuild(self):
        for ch in self.cards_flow.get_children():
            self.cards_flow.remove(ch)

        wins = self.shell.wm.get_normal_windows()
        if not wins:
            empty = Gtk.Label(label="Нет открытых окон")
            empty.get_style_context().add_class("drawer-title-light")
            empty.set_margin_top(48)
            self.cards_flow.add(empty)
            self.cards_flow.show_all()
            return

        for win in wins:
            card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
            card.get_style_context().add_class("card")
            card.set_border_width(12)

            top = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
            app_name = (win.get_class_group_name() or "Окно").strip()
            win_title = (win.get_name() or app_name).strip()

            icon_img = make_icon(app_name.lower(), 28)
            top.pack_start(icon_img, False, False, 0)

            titles = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
            t1 = Gtk.Label(label=win_title, xalign=0)
            t1.set_ellipsize(Pango.EllipsizeMode.END)
            t1.get_style_context().add_class("title-bold")
            t2 = Gtk.Label(label=f"{app_name} • {'свёрнуто' if win.is_minimized() else 'активно'}", xalign=0)
            t2.get_style_context().add_class("meta-label")
            titles.pack_start(t1, False, False, 0)
            titles.pack_start(t2, False, False, 0)
            top.pack_start(titles, True, True, 0)

            close_w = Gtk.Button(label="×")
            close_w.set_can_focus(False)
            close_w.get_style_context().add_class("status-chip")
            close_w.set_tooltip_text("Закрыть окно")
            close_w.connect("clicked", lambda _b, w=win: w.close(self.shell.wm.get_x_time()))
            top.pack_end(close_w, False, False, 0)
            card.pack_start(top, False, False, 0)

            act_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
            for lbl_txt, cb in [
                ("Открыть", lambda _b, w=win: (self.close_overlay(), self.shell.wm.activate_window(w))),
                ("◧ Влево", lambda _b, w=win: (self.close_overlay(), self.shell.wm.snap_half(w, "left"))),
                ("◨ Вправо", lambda _b, w=win: (self.close_overlay(), self.shell.wm.snap_half(w, "right"))),
                ("Поверх", lambda _b, w=win: (self.shell.wm.toggle_above(w), self.rebuild())),
            ]:
                b = Gtk.Button(label=lbl_txt)
                b.set_can_focus(False)
                b.get_style_context().add_class("bevel-pill")
                b.connect("clicked", cb)
                act_row.pack_start(b, True, True, 0)
            card.pack_start(act_row, False, False, 0)

            self.cards_flow.add(card)

        self.cards_flow.show_all()
