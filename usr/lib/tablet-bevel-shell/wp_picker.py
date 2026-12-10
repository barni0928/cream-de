import json, os, threading, urllib.parse, urllib.request
import gi
gi.require_version("Gtk", "3.0")
from gi.repository import Gtk, GdkPixbuf, GLib

CACHE_DIR = os.path.expanduser("~/.cache/tablet-bevel-shell/wp-thumbs")
SAVE_DIR = os.path.expanduser("~/.local/share/wallpapers/wallhaven")

def open_wallpaper_picker(shell_win):
    os.makedirs(CACHE_DIR, exist_ok=True)
    os.makedirs(SAVE_DIR, exist_ok=True)
    dlg = Gtk.Dialog(title="Менеджер обоев", transient_for=shell_win, flags=0)
    dlg.set_default_size(980, 680)
    dlg.set_position(Gtk.WindowPosition.CENTER_ALWAYS)
    dlg.set_keep_above(True)
    root = dlg.get_content_area()
    root.set_spacing(10)
    for side in ("top", "bottom", "left", "right"):
        getattr(root, f"set_margin_{side}")(12)
    def _apply_wallpaper(fp):
        if not fp or not os.path.exists(fp):
            return
        shell_win.layout["wallpaper"] = fp
        if hasattr(shell_win, "load_wallpaper"):
            alloc = shell_win.get_allocation()
            w = alloc.width if alloc.width > 100 else 1920
            h = alloc.height if alloc.height > 100 else 1080
            shell_win.load_wallpaper(w, h)
        status_lbl.set_text(f"Обои применены: {os.path.basename(fp)}")
    top_bar = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
    stack = Gtk.Stack()
    stack.set_transition_type(Gtk.StackTransitionType.CROSSFADE)
    stack.set_transition_duration(150)
    switcher = Gtk.StackSwitcher()
    switcher.set_stack(stack)
    top_bar.pack_start(switcher, False, False, 0)
    status_lbl = Gtk.Label(label="", xalign=0)
    status_lbl.set_ellipsize(3)
    top_bar.pack_start(status_lbl, True, True, 8)
    open_file_btn = Gtk.Button(label="📂 Выбрать файл...")
    def _on_pick_file(_b):
        fc = Gtk.FileChooserDialog(title="Выбрать файл обоев", parent=dlg, action=Gtk.FileChooserAction.OPEN)
        fc.add_buttons(Gtk.STOCK_CANCEL, Gtk.ResponseType.CANCEL, Gtk.STOCK_OPEN, Gtk.ResponseType.OK)
        if fc.run() == Gtk.ResponseType.OK and fc.get_filename():
            _apply_wallpaper(fc.get_filename())
            _reload_local()
        fc.destroy()
    open_file_btn.connect("clicked", _on_pick_file)
    top_bar.pack_end(open_file_btn, False, False, 0)
    root.pack_start(top_bar, False, False, 0)
    root.pack_start(stack, True, True, 0)
    def _make_card(pixbuf, subtitle, on_click):
        btn = Gtk.Button()
        vbox = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        for s in ("top", "bottom", "left", "right"):
            getattr(vbox, f"set_margin_{s}")(4)
        lbl = Gtk.Label(label=subtitle)
        lbl.set_max_width_chars(24)
        lbl.set_ellipsize(3)
        vbox.pack_start(Gtk.Image.new_from_pixbuf(pixbuf), False, False, 0)
        vbox.pack_start(lbl, False, False, 0)
        btn.add(vbox)
        btn.connect("clicked", lambda _b: on_click())
        return btn
    local_page = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
    local_scroll = Gtk.ScrolledWindow()
    local_scroll.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
    local_flow = Gtk.FlowBox()
    local_flow.set_valign(Gtk.Align.START)
    local_flow.set_max_children_per_line(4)
    local_flow.set_min_children_per_line(2)
    local_flow.set_selection_mode(Gtk.SelectionMode.NONE)
    local_flow.set_column_spacing(10)
    local_flow.set_row_spacing(10)
    local_scroll.add(local_flow)
    local_page.pack_start(local_scroll, True, True, 0)
    def _reload_local():
        for ch in local_flow.get_children():
            local_flow.remove(ch)
        dirs = [SAVE_DIR, "/usr/share/backgrounds/tablet-bevel", "/usr/share/wallpapers", "/usr/share/desktop-base"] + [os.path.expanduser(d) for d in ("~/Изображения", "~/Pictures", "~/Загрузки", "~/Downloads")]
        found = []
        for d in dirs:
            if os.path.isdir(d):
                for r_d, _, fns in os.walk(d, followlinks=True):
                    for fn in fns:
                        if fn.lower().endswith((".png", ".jpg", ".jpeg", ".webp")):
                            found.append(os.path.join(r_d, fn))
        for fp in sorted(set(found))[:60]:
            try:
                pb = GdkPixbuf.Pixbuf.new_from_file_at_scale(fp, 215, 130, True)
                local_flow.add(_make_card(pb, os.path.basename(fp), lambda p=fp: _apply_wallpaper(p)))
            except Exception:
                continue
        local_flow.show_all()
    _reload_local()
    stack.add_titled(local_page, "local", "🖼 Локальные обои")
    wh_page = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
    wh_controls = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
    wh_entry = Gtk.Entry()
    wh_entry.set_placeholder_text("Необязательный фильтр (пусто = весь каталог)...")
    wh_entry.set_hexpand(True)
    sort_combo = Gtk.ComboBoxText()
    for sid, sname in [("toplist", "Топ"), ("favorites", "Избранное"), ("views", "Популярные"), ("date_added", "Новые"), ("random", "Случайные")]:
        sort_combo.append(sid, sname)
    sort_combo.set_active_id("toplist")
    res_combo = Gtk.ComboBoxText()
    for rid, rname in [("", "Любое разрешение"), ("1920x1080", "1920×1080"), ("2560x1440", "2560×1440"), ("3840x2160", "4K 3840×2160")]:
        res_combo.append(rid, rname)
    res_combo.set_active_id("")
    search_btn = Gtk.Button(label="Обновить каталог")
    wh_controls.pack_start(wh_entry, True, True, 0)
    wh_controls.pack_start(sort_combo, False, False, 0)
    wh_controls.pack_start(res_combo, False, False, 0)
    wh_controls.pack_start(search_btn, False, False, 0)
    wh_page.pack_start(wh_controls, False, False, 0)
    wh_scroll = Gtk.ScrolledWindow()
    wh_scroll.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
    wh_flow = Gtk.FlowBox()
    wh_flow.set_valign(Gtk.Align.START)
    wh_flow.set_max_children_per_line(4)
    wh_flow.set_min_children_per_line(2)
    wh_flow.set_selection_mode(Gtk.SelectionMode.NONE)
    wh_flow.set_column_spacing(10)
    wh_flow.set_row_spacing(10)
    wh_scroll.add(wh_flow)
    wh_page.pack_start(wh_scroll, True, True, 0)
    pager_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
    prev_btn = Gtk.Button(label="◀ Назад")
    page_lbl = Gtk.Label(label="Стр. 1")
    next_btn = Gtk.Button(label="Вперёд ▶")
    pager_box.pack_start(prev_btn, False, False, 0)
    pager_box.pack_start(page_lbl, False, False, 6)
    pager_box.pack_start(next_btn, False, False, 0)
    wh_page.pack_start(pager_box, False, False, 0)
    state = {"page": 1, "req_id": 0}
    def _download_and_set(img_url, wid):
        status_lbl.set_text(f"Скачиваю {wid}...")
        def _w():
            ext = os.path.splitext(urllib.parse.urlparse(img_url).path)[1] or ".jpg"
            dest = os.path.join(SAVE_DIR, f"wallhaven_{wid}{ext}")
            try:
                if not os.path.exists(dest):
                    req = urllib.request.Request(img_url, headers={"User-Agent": "TabletBevelShell/1.0"})
                    open(dest, "wb").write(urllib.request.urlopen(req, timeout=25).read())
                GLib.idle_add(lambda: (_apply_wallpaper(dest), _reload_local()))
            except Exception as exc:
                GLib.idle_add(status_lbl.set_text, f"Ошибка загрузки: {exc}")
        threading.Thread(target=_w, daemon=True).start()
    def _load_wallhaven(page_num=1):
        state["page"] = max(1, page_num)
        state["req_id"] += 1
        cur_req = state["req_id"]
        page_lbl.set_text(f"Стр. {state['page']}")
        prev_btn.set_sensitive(state["page"] > 1)
        status_lbl.set_text("Загружаю каталог Wallhaven...")
        for ch in wh_flow.get_children():
            wh_flow.remove(ch)
        q = wh_entry.get_text().strip()
        sorting = sort_combo.get_active_id() or "toplist"
        atleast = res_combo.get_active_id() or ""
        def _w():
            params = {"sorting": sorting, "purity": "100", "page": str(state["page"])}
            if q:
                params["q"] = q
            if atleast:
                params["atleast"] = atleast
            url = "https://wallhaven.cc/api/v1/search?" + urllib.parse.urlencode(params)
            try:
                req = urllib.request.Request(url, headers={"User-Agent": "TabletBevelShell/1.0"})
                hits = (json.loads(urllib.request.urlopen(req, timeout=15).read().decode("utf-8", errors="ignore")).get("data") or [])[:16]
                for h in hits:
                    if cur_req != state["req_id"]:
                        return
                    wid, full_u = h.get("id"), h.get("path")
                    res_txt = h.get("resolution") or wid
                    th_u = (h.get("thumbs") or {}).get("large") or (h.get("thumbs") or {}).get("original") or (h.get("thumbs") or {}).get("small")
                    if not (wid and full_u and th_u):
                        continue
                    try:
                        cpath = os.path.join(CACHE_DIR, f"{wid}.jpg")
                        if not os.path.exists(cpath):
                            treq = urllib.request.Request(th_u, headers={"User-Agent": "TabletBevelShell/1.0"})
                            open(cpath, "wb").write(urllib.request.urlopen(treq, timeout=10).read())
                        pb = GdkPixbuf.Pixbuf.new_from_file_at_scale(cpath, 215, 130, True)
                        def _add_card(p=pb, r=res_txt, fu=full_u, i=wid):
                            if cur_req != state["req_id"]:
                                return
                            wh_flow.add(_make_card(p, f"{r} • {i}", lambda u=fu, w=i: _download_and_set(u, w)))
                            wh_flow.show_all()
                        GLib.idle_add(_add_card)
                    except Exception:
                        continue
                GLib.idle_add(lambda: status_lbl.set_text("Каталог загружен — кликни карточку для применения") if cur_req == state["req_id"] else None)
            except Exception as exc:
                GLib.idle_add(status_lbl.set_text, f"Ошибка Wallhaven: {exc}")
        threading.Thread(target=_w, daemon=True).start()
    search_btn.connect("clicked", lambda _b: _load_wallhaven(1))
    wh_entry.connect("activate", lambda _e: _load_wallhaven(1))
    sort_combo.connect("changed", lambda _c: _load_wallhaven(1))
    res_combo.connect("changed", lambda _c: _load_wallhaven(1))
    prev_btn.connect("clicked", lambda _b: _load_wallhaven(state["page"] - 1))
    next_btn.connect("clicked", lambda _b: _load_wallhaven(state["page"] + 1))
    stack.add_titled(wh_page, "wallhaven", "🌐 Wallhaven")
    _load_wallhaven(1)
    dlg.add_button("Закрыть", Gtk.ResponseType.CLOSE)
    dlg.show_all()
    dlg.run()
    dlg.destroy()