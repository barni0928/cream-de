import datetime
import json
import math
import os
import re
import shutil
import socket
import subprocess
import threading
import time
import urllib.request
import gi

gi.require_version("Gtk", "3.0")
gi.require_version("Gdk", "3.0")
from gi.repository import Gtk, Gdk, GLib, Pango

WIDGET_CATALOG = [
    {"id": "clock_digital", "name": "Цифровые часы и дата", "desc": "Крупное время, секунды и дата", "default_w": 2, "default_h": 1},
    {"id": "sys_monitor", "name": "Монитор CPU и RAM", "desc": "Живая загрузка процессора и оперативной памяти", "default_w": 2, "default_h": 1},
    {"id": "disk_space", "name": "Дисковое пространство", "desc": "Занято и свободно на корневом разделе /", "default_w": 2, "default_h": 1},
    {"id": "network_info", "name": "Сеть и IP-адрес", "desc": "Активный интерфейс, локальный IP и пинг", "default_w": 2, "default_h": 1},
    {"id": "battery_power", "name": "Батарея и питание", "desc": "Живой уровень заряда и статус адаптера", "default_w": 2, "default_h": 1},
    {"id": "weather_card", "name": "Погода (Open-Meteo / wttr)", "desc": "Актуальная температура и прогноз", "default_w": 3, "default_h": 1},
    {"id": "quick_notes", "name": "Быстрая заметка", "desc": "Синхронизированный блокнот с Cream Notes", "default_w": 3, "default_h": 2},
    {"id": "todo_list", "name": "Список задач (To-Do)", "desc": "Интерактивный чек-лист дел", "default_w": 3, "default_h": 2},
    {"id": "quick_search", "name": "Поиск приложений", "desc": "Поисковая строка для быстрого запуска", "default_w": 3, "default_h": 1},
    {"id": "media_player", "name": "Медиаплеер (MPRIS)", "desc": "Текущий трек, исполнитель и управление", "default_w": 3, "default_h": 1},
    {"id": "volume_slider", "name": "Регулятор громкости", "desc": "Живой уровень звука PulseAudio/PipeWire и Mute", "default_w": 2, "default_h": 1},
    {"id": "calendar_mini", "name": "Мини-календарь", "desc": "Текущий месяц и подсветка сегодняшнего дня", "default_w": 3, "default_h": 2},
    {"id": "uptime_kernel", "name": "Аптайм и ядро Linux", "desc": "Живое время работы без перезагрузки и ОС", "default_w": 2, "default_h": 1},
    {"id": "pomodoro_timer", "name": "Таймер Помодоро", "desc": "25-минутный таймер фокусировки с уведомлением", "default_w": 2, "default_h": 1},
    {"id": "calculator_mini", "name": "Интерактивный калькулятор", "desc": "Кнопочная панель и ввод формул", "default_w": 3, "default_h": 2},
    {"id": "cream_apps_hub", "name": "Центр Cream Suite", "desc": "Запуск утилит, магазина и игрового лаунчера", "default_w": 3, "default_h": 1},
    {"id": "clipboard_preview", "name": "Буфер обмена", "desc": "Автоматический предпросмотр и очистка буфера", "default_w": 2, "default_h": 1},
    {"id": "world_clock", "name": "Мировое время", "desc": "Живые часы: Рига, Москва, Лондон, Токио", "default_w": 3, "default_h": 1},
    {"id": "quotes_daily", "name": "Цитата дня", "desc": "Инженерные и философские мысли со сменой", "default_w": 3, "default_h": 1},
    {"id": "power_actions", "name": "Панель питания и сна", "desc": "Скриншот, блокировка, управление сессией", "default_w": 2, "default_h": 1},
]

CFG_DIR = os.path.expanduser("~/.config/tablet-bevel-shell")
STATE_FILE = os.path.join(CFG_DIR, "widgets_state.json")
QUICK_NOTE_FILE = os.path.join(CFG_DIR, "quick-note.txt")

QUOTES_LIST = [
    "«Простота — высшая степень утончённости.» — Леонардо да Винчи",
    "«Совершенство достигнуто не тогда, когда нечего добавить, а когда нечего убрать.» — Сент-Экзюпери",
    "«Хороший интерфейс — как хорошая шутка: если её нужно объяснять, она не удалась.»",
    "«Делай одну вещь, но делай её безупречно.» — Философия Unix",
    "«Сначала заставить работать, потом сделать правильно, затем сделать быстро.» — Кент Бек",
    "«Любая достаточно развитая технология неотличима от магии.» — Артур Кларк",
    "«Детали — это не просто детали. Они и создают дизайн.» — Чарльз Имз",
    "«Код пишется один раз, а читается десятки раз.»",
    "«Лучший способ предсказать будущее — изобрести его.» — Алан Кей",
    "«Порядок в инструментах рождает ясность в мыслях.»",
]


def _load_wstate() -> dict:
    try:
        with open(STATE_FILE, "r", encoding="utf-8") as f:
            data = json.load(f)
            return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def _save_wstate(data: dict):
    try:
        os.makedirs(os.path.dirname(STATE_FILE), exist_ok=True)
        tmp = f"{STATE_FILE}.tmp.{os.getpid()}"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)
        os.replace(tmp, STATE_FILE)
    except Exception:
        pass


def _header(title: str) -> Gtk.Label:
    lbl = Gtk.Label(label=title, xalign=0)
    lbl.get_style_context().add_class("title-bold")
    return lbl


def _launch_cmd_bg(cmd_list):
    try:
        subprocess.Popen(cmd_list, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
    except Exception:
        pass


def _attach_action_btn(box: Gtk.Box, label_txt: str, cmd_list: list):
    btn = Gtk.Button(label=label_txt)
    btn.set_can_focus(False)
    btn.get_style_context().add_class("bevel-pill")
    btn.connect("clicked", lambda _b, c=cmd_list: _launch_cmd_bg(c))
    box.pack_end(btn, False, False, 0)


def build_widget_box(wcfg: dict, on_search_cb=None) -> Gtk.Box:
    wid = wcfg.get("id", "clock_digital")
    box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)

    if wid == "clock_digital":
        t_lbl = Gtk.Label(xalign=0)
        t_lbl.get_style_context().add_class("title-xl")
        d_lbl = Gtk.Label(xalign=0)
        d_lbl.get_style_context().add_class("sub-mute")
        box.pack_start(t_lbl, False, False, 0)
        box.pack_start(d_lbl, False, False, 0)

        def _upd():
            if not t_lbl.get_parent():
                return False
            now = datetime.datetime.now()
            t_lbl.set_text(now.strftime("%H:%M:%S"))
            d_lbl.set_text(now.strftime("%d.%m.%Y • Неделя %W"))
            return True

        _upd()
        GLib.timeout_add_seconds(1, _upd)

    elif wid == "sys_monitor":
        box.pack_start(_header("Система"), False, False, 0)
        cpu_bar = Gtk.ProgressBar()
        cpu_bar.set_show_text(True)
        ram_bar = Gtk.ProgressBar()
        ram_bar.set_show_text(True)
        box.pack_start(cpu_bar, False, False, 0)
        box.pack_start(ram_bar, False, False, 0)

        def _upd_sys():
            if not cpu_bar.get_parent():
                return False
            try:
                load = os.getloadavg()[0]
                cores = os.cpu_count() or 1
                frac = min(1.0, load / cores)
                cpu_bar.set_fraction(frac)
                cpu_bar.set_text(f"CPU: {load:.2f} ({int(frac * 100)}%)")
            except Exception:
                pass
            try:
                mem = {}
                with open("/proc/meminfo", "r", encoding="utf-8") as f:
                    for ln in f:
                        p = ln.split()
                        if len(p) >= 2:
                            mem[p[0].rstrip(":")] = int(p[1])
                tot = max(1, mem.get("MemTotal", 1))
                used = tot - mem.get("MemAvailable", 0)
                ram_bar.set_fraction(min(1.0, used / tot))
                ram_bar.set_text(f"RAM: {used / 1048576:.1f} / {tot / 1048576:.1f} ГБ")
            except Exception:
                pass
            return True

        _upd_sys()
        GLib.timeout_add_seconds(2, _upd_sys)
        _attach_action_btn(box, "Открыть терминал", ["cream-terminal"])

    elif wid == "disk_space":
        box.pack_start(_header("Накопитель /"), False, False, 0)
        bar = Gtk.ProgressBar()
        bar.set_show_text(True)
        sub = Gtk.Label(xalign=0)
        sub.get_style_context().add_class("meta-label")
        box.pack_start(bar, False, False, 2)
        box.pack_start(sub, False, False, 0)

        def _upd_disk():
            if not bar.get_parent():
                return False
            try:
                st = shutil.disk_usage("/")
                frac = st.used / max(1, st.total)
                bar.set_fraction(frac)
                bar.set_text(f"Занято {int(frac * 100)}%")
                sub.set_text(f"Свободно {st.free / (1024**3):.1f} ГБ из {st.total / (1024**3):.1f} ГБ")
            except Exception:
                bar.set_text("Нет данных")
            return True

        _upd_disk()
        GLib.timeout_add_seconds(15, _upd_disk)
        _attach_action_btn(box, "Открыть файлы", ["cream-files" if shutil.which("cream-files") else "xdg-open", os.path.expanduser("~")])

    elif wid == "network_info":
        box.pack_start(_header("Сеть"), False, False, 0)
        ip_lbl = Gtk.Label(xalign=0)
        ip_lbl.get_style_context().add_class("title-md")
        host_lbl = Gtk.Label(xalign=0)
        host_lbl.get_style_context().add_class("meta-label")
        box.pack_start(ip_lbl, False, False, 0)
        box.pack_start(host_lbl, False, False, 0)

        def _upd_net():
            if not ip_lbl.get_parent():
                return False
            try:
                out = subprocess.check_output(["hostname", "-I"], text=True, stderr=subprocess.DEVNULL).strip()
                ip = out.split()[0] if out else ""
                iface = ""
                if shutil.which("ip"):
                    rt = subprocess.check_output(["ip", "route", "get", "1.1.1.1"], text=True, stderr=subprocess.DEVNULL)
                    m = re.search(r"\bdev\s+(\S+)", rt)
                    if m:
                        iface = m.group(1)
                if ip:
                    ip_lbl.set_text(f"IP: {ip}")
                    host_lbl.set_text(f"Интерфейс: {iface or 'активен'} • {socket.gethostname()}")
                else:
                    ip_lbl.set_text("Офлайн")
                    host_lbl.set_text(f"Узел: {socket.gethostname()}")
            except Exception:
                ip_lbl.set_text("Офлайн")
                host_lbl.set_text(f"Узел: {socket.gethostname()}")
            return True

        _upd_net()
        GLib.timeout_add_seconds(8, _upd_net)
        _attach_action_btn(box, "Настройки сети", ["cream-settings"] if shutil.which("cream-settings") else ["cream-terminal"])

    elif wid == "battery_power":
        box.pack_start(_header("Питание"), False, False, 0)
        pbar = Gtk.ProgressBar()
        pbar.set_show_text(True)
        box.pack_start(pbar, False, False, 2)

        def _upd_bat():
            if not pbar.get_parent():
                return False
            bat_dir = "/sys/class/power_supply"
            found = False
            if os.path.isdir(bat_dir):
                for name in sorted(os.listdir(bat_dir)):
                    cap_p = os.path.join(bat_dir, name, "capacity")
                    st_p = os.path.join(bat_dir, name, "status")
                    if os.path.isfile(cap_p):
                        try:
                            with open(cap_p, "r", encoding="utf-8", errors="ignore") as f_cap:
                                cap = int(f_cap.read().strip())
                            st = ""
                            if os.path.isfile(st_p):
                                with open(st_p, "r", encoding="utf-8", errors="ignore") as f_st:
                                    st = f_st.read().strip()
                            pbar.set_fraction(max(0.0, min(1.0, cap / 100.0)))
                            pbar.set_text(f"{name}: {cap}% ({st})")
                            found = True
                            break
                        except Exception:
                            pass
            if not found:
                pbar.set_fraction(1.0)
                pbar.set_text("Сеть AC (100%)")
            return True

        _upd_bat()
        GLib.timeout_add_seconds(10, _upd_bat)
        _attach_action_btn(box, "Параметры", ["cream-settings"] if shutil.which("cream-settings") else ["cream-terminal"])

    elif wid == "weather_card":
        hdr_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        hdr_row.pack_start(_header("Погода"), True, True, 0)
        ref_b = Gtk.Button(label="↻")
        ref_b.set_can_focus(False)
        ref_b.get_style_context().add_class("status-chip")
        hdr_row.pack_end(ref_b, False, False, 0)
        box.pack_start(hdr_row, False, False, 0)

        w_lbl = Gtk.Label(label="Загрузка прогноза...", xalign=0)
        w_lbl.set_ellipsize(Pango.EllipsizeMode.END)
        w_lbl.get_style_context().add_class("title-md")
        box.pack_start(w_lbl, False, False, 0)

        def _fetch_weather():
            try:
                req = urllib.request.Request("https://wttr.in/?format=%l:+%c+%t+(%w)", headers={"User-Agent": "curl/8.0"})
                with urllib.request.urlopen(req, timeout=4) as resp:
                    txt = resp.read().decode("utf-8", errors="ignore").strip()
                if txt and "<" not in txt and "Unknown" not in txt:
                    GLib.idle_add(w_lbl.set_text, txt)
                    return
            except Exception:
                pass
            try:
                with urllib.request.urlopen("http://ip-api.com/json/?fields=city,lat,lon", timeout=4) as r_geo:
                    geo = json.loads(r_geo.read().decode("utf-8"))
                lat, lon, city = geo.get("lat", 56.95), geo.get("lon", 24.11), geo.get("city", "Местная погода")
                om_url = f"https://api.open-meteo.com/v1/forecast?latitude={lat}&longitude={lon}&current=temperature_2m,wind_speed_10m"
                with urllib.request.urlopen(om_url, timeout=5) as r_om:
                    om = json.loads(r_om.read().decode("utf-8")).get("current", {})
                temp = om.get("temperature_2m")
                wind = om.get("wind_speed_10m")
                if temp is not None:
                    GLib.idle_add(w_lbl.set_text, f"{city}: {temp:+.1f}°C (ветер {wind} км/ч)")
                    return
            except Exception:
                pass
            GLib.idle_add(w_lbl.set_text, "Нет подключения к сети")

        def _trigger_w(_b=None):
            if not w_lbl.get_parent():
                return False
            threading.Thread(target=_fetch_weather, daemon=True).start()
            return True

        ref_b.connect("clicked", _trigger_w)
        _trigger_w()
        GLib.timeout_add_seconds(1800, _trigger_w)
        _attach_action_btn(box, "Открыть Cream Weather", ["cream-weather"] if shutil.which("cream-weather") else ["xdg-open", "https://wttr.in"])

    elif wid == "quick_notes":
        box.pack_start(_header("Заметка"), False, False, 0)
        tv = Gtk.TextView()
        tv.set_wrap_mode(Gtk.WrapMode.WORD_CHAR)
        init_txt = ""
        if os.path.isfile(QUICK_NOTE_FILE):
            try:
                with open(QUICK_NOTE_FILE, "r", encoding="utf-8") as f_n:
                    init_txt = f_n.read()
            except Exception:
                pass
        else:
            init_txt = _load_wstate().get("quick_note", "")
        tv.get_buffer().set_text(init_txt)
        sc = Gtk.ScrolledWindow()
        sc.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        sc.add(tv)
        box.pack_start(sc, True, True, 0)
        _attach_action_btn(box, "Открыть в Cream Notes", ["cream-notes"])

        def _on_note_changed(buf):
            txt = buf.get_text(buf.get_start_iter(), buf.get_end_iter(), True)
            try:
                os.makedirs(CFG_DIR, exist_ok=True)
                with open(QUICK_NOTE_FILE, "w", encoding="utf-8") as f_out:
                    f_out.write(txt)
            except Exception:
                pass
            cur = _load_wstate()
            cur["quick_note"] = txt
            _save_wstate(cur)

        tv.get_buffer().connect("changed", _on_note_changed)

    elif wid == "todo_list":
        box.pack_start(_header("Задачи"), False, False, 0)
        list_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
        state_key = f"todos_{wcfg.get('col', 0)}_{wcfg.get('row', 0)}"

        def _get_tasks():
            st = _load_wstate()
            raw = st.get(state_key) if state_key in st else st.get("todos")
            if not isinstance(raw, list):
                raw = [
                    {"text": "Проверить почту", "done": False},
                    {"text": "Собрать пакет Cream Suite", "done": False},
                ]
            norm = []
            for item in raw:
                if isinstance(item, dict):
                    norm.append({"text": str(item.get("text", "")), "done": bool(item.get("done", False))})
                else:
                    norm.append({"text": str(item), "done": False})
            st[state_key] = norm
            return st

        def _render_todos():
            for ch in list_box.get_children():
                list_box.remove(ch)
            st = _get_tasks()
            tasks = st[state_key]
            for idx, item in enumerate(tasks[:5]):
                row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=4)
                cb = Gtk.CheckButton(label=item["text"])
                cb.set_active(item["done"])

                def _tog(btn, i=idx):
                    cur = _get_tasks()
                    if 0 <= i < len(cur[state_key]):
                        cur[state_key][i]["done"] = btn.get_active()
                        _save_wstate(cur)

                cb.connect("toggled", _tog)
                row.pack_start(cb, True, True, 0)
                del_b = Gtk.Button(label="×")
                del_b.get_style_context().add_class("status-chip")

                def _del(_b, i=idx):
                    cur = _get_tasks()
                    if 0 <= i < len(cur[state_key]):
                        cur[state_key].pop(i)
                        _save_wstate(cur)
                    _render_todos()

                del_b.connect("clicked", _del)
                row.pack_end(del_b, False, False, 0)
                list_box.pack_start(row, False, False, 0)
            list_box.show_all()

        _render_todos()
        box.pack_start(list_box, True, True, 0)
        add_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=4)
        ent = Gtk.Entry()
        ent.set_placeholder_text("Новая задача...")
        btn = Gtk.Button(label="+")
        btn.get_style_context().add_class("status-chip")

        def _add(_w):
            val = ent.get_text().strip()
            if val:
                cur = _get_tasks()
                cur[state_key].append({"text": val, "done": False})
                _save_wstate(cur)
                ent.set_text("")
                _render_todos()

        btn.connect("clicked", _add)
        ent.connect("activate", _add)
        add_row.pack_start(ent, True, True, 0)
        add_row.pack_end(btn, False, False, 0)
        box.pack_end(add_row, False, False, 0)

    elif wid == "quick_search":
        box.pack_start(_header("Быстрый запуск"), False, False, 0)
        row_s = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=4)
        se = Gtk.Entry()
        se.set_can_focus(True)
        se.set_placeholder_text("Имя программы и Enter...")
        go_b = Gtk.Button(label="▶")
        go_b.get_style_context().add_class("status-chip")

        def _find_desktop_cmd(query_low):
            for ddir in ("/usr/share/applications", os.path.expanduser("~/.local/share/applications")):
                if not os.path.isdir(ddir):
                    continue
                for fn in os.listdir(ddir):
                    if not fn.endswith(".desktop"):
                        continue
                    fp = os.path.join(ddir, fn)
                    try:
                        raw = open(fp, encoding="utf-8", errors="ignore").read()
                        if query_low in fn.lower() or query_low in raw.lower():
                            for ln in raw.splitlines():
                                if ln.startswith("Exec="):
                                    cmd = re.sub(r"\s+%[fFuUdDnNickvm]", "", ln.split("=", 1)[1]).strip()
                                    if cmd:
                                        return cmd.split()
                    except Exception:
                        pass
            return None

        def _on_search(_w=None):
            q = se.get_text().strip()
            if not q:
                return
            if callable(on_search_cb):
                on_search_cb(q)
            elif shutil.which(q.split()[0]):
                _launch_cmd_bg(q.split())
            else:
                dcmd = _find_desktop_cmd(q.lower())
                if dcmd:
                    _launch_cmd_bg(dcmd)
            se.set_text("")

        se.connect("button-press-event", lambda w, _e: (w.get_toplevel().set_accept_focus(True), w.grab_focus(), False)[-1])
        se.connect("activate", _on_search)
        go_b.connect("clicked", _on_search)
        row_s.pack_start(se, True, True, 0)
        row_s.pack_end(go_b, False, False, 0)
        box.pack_start(row_s, False, False, 2)

    elif wid == "media_player":
        box.pack_start(_header("Медиаплеер"), False, False, 0)
        track_lbl = Gtk.Label(label="Нет активного плеера", xalign=0)
        track_lbl.set_ellipsize(Pango.EllipsizeMode.END)
        track_lbl.get_style_context().add_class("meta-label")
        box.pack_start(track_lbl, False, False, 0)

        row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        for lbl, cmd in [("⏮", "previous"), ("⏯", "play-pause"), ("⏭", "next")]:
            b = Gtk.Button(label=lbl)
            b.get_style_context().add_class("bevel-pill")
            b.connect("clicked", lambda _b, c=cmd: shutil.which("playerctl") and _launch_cmd_bg(["playerctl", c]))
            row.pack_start(b, True, True, 0)
        box.pack_start(row, False, False, 2)

        def _upd_media():
            if not track_lbl.get_parent():
                return False
            if not shutil.which("playerctl"):
                track_lbl.set_text("Установите playerctl")
                return False
            try:
                st = subprocess.check_output(["playerctl", "status"], text=True, stderr=subprocess.DEVNULL).strip()
                meta = subprocess.check_output(
                    ["playerctl", "metadata", "--format", "{{artist}} — {{title}}"],
                    text=True, stderr=subprocess.DEVNULL
                ).strip(" —\n")
                ico = "▶" if st == "Playing" else "⏸"
                track_lbl.set_text(f"{ico} {meta}" if meta else f"{ico} {st}")
            except Exception:
                track_lbl.set_text("Нет активного воспроизведения")
            return True

        _upd_media()
        GLib.timeout_add_seconds(3, _upd_media)

    elif wid == "volume_slider":
        hdr_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        hdr_row.pack_start(_header("Громкость"), True, True, 0)
        val_lbl = Gtk.Label(label="70%", xalign=1)
        val_lbl.get_style_context().add_class("meta-label")
        hdr_row.pack_end(val_lbl, False, False, 0)
        box.pack_start(hdr_row, False, False, 0)

        row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        sc = Gtk.Scale.new_with_range(Gtk.Orientation.HORIZONTAL, 0, 120, 5)
        sc.set_draw_value(False)
        syncing = [False]

        def _on_sc_changed(s):
            if syncing[0]:
                return
            v = int(s.get_value())
            val_lbl.set_text(f"{v}%")
            if shutil.which("pactl"):
                _launch_cmd_bg(["pactl", "set-sink-volume", "@DEFAULT_SINK@", f"{v}%"])

        sc.connect("value-changed", _on_sc_changed)
        mute_b = Gtk.Button(label="🔇")
        mute_b.get_style_context().add_class("status-chip")
        mute_b.connect("clicked", lambda _b: shutil.which("pactl") and _launch_cmd_bg(["pactl", "set-sink-mute", "@DEFAULT_SINK@", "toggle"]))
        row.pack_start(sc, True, True, 0)
        row.pack_end(mute_b, False, False, 0)
        box.pack_start(row, False, False, 0)

        def _sync_vol():
            if not sc.get_parent():
                return False
            if shutil.which("pactl"):
                try:
                    out = subprocess.check_output(["pactl", "get-sink-volume", "@DEFAULT_SINK@"], text=True, stderr=subprocess.DEVNULL)
                    m = re.search(r"(\d+)%", out)
                    if m:
                        v = int(m.group(1))
                        syncing[0] = True
                        sc.set_value(min(120, v))
                        val_lbl.set_text(f"{v}%")
                        syncing[0] = False
                    mout = subprocess.check_output(["pactl", "get-sink-mute", "@DEFAULT_SINK@"], text=True, stderr=subprocess.DEVNULL)
                    mute_b.set_label("🔇" if "yes" in mout.lower() else "🔊")
                except Exception:
                    syncing[0] = False
            return True

        _sync_vol()
        GLib.timeout_add_seconds(3, _sync_vol)

    elif wid == "calendar_mini":
        cal = Gtk.Calendar()
        box.pack_start(cal, True, True, 0)

    elif wid == "uptime_kernel":
        box.pack_start(_header("Аптайм ОС"), False, False, 0)
        lbl = Gtk.Label(xalign=0)
        lbl.get_style_context().add_class("meta-label")
        box.pack_start(lbl, False, False, 0)

        def _upd_up():
            if not lbl.get_parent():
                return False
            up_s = int(time.clock_gettime(time.CLOCK_BOOTTIME))
            d, rem = divmod(up_s, 86400)
            h, rem = divmod(rem, 3600)
            m = rem // 60
            up_str = f"{d} д {h} ч {m} мин" if d > 0 else f"{h} ч {m} мин"
            lbl.set_text(f"Работает: {up_str}\nЯдро: {os.uname().release}")
            return True

        _upd_up()
        GLib.timeout_add_seconds(30, _upd_up)

    elif wid == "pomodoro_timer":
        box.pack_start(_header("Помодоро (25 мин)"), False, False, 0)
        st = {"sec": 1500, "run": False}
        tlbl = Gtk.Label(label="25:00", xalign=0)
        tlbl.get_style_context().add_class("title-md")
        row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        b_start = Gtk.Button(label="Старт/Пауза")
        b_start.get_style_context().add_class("status-chip")
        b_rst = Gtk.Button(label="Сброс")
        b_rst.get_style_context().add_class("status-chip")
        b_start.connect("clicked", lambda _b: st.update({"run": not st["run"]}))
        b_rst.connect("clicked", lambda _b: (st.update({"sec": 1500, "run": False}), tlbl.set_text("25:00")))
        row.pack_start(b_start, False, False, 0)
        row.pack_start(b_rst, False, False, 0)
        box.pack_start(tlbl, False, False, 0)
        box.pack_start(row, False, False, 0)

        def _tick_pomo():
            if not tlbl.get_parent():
                return False
            if st["run"] and st["sec"] > 0:
                st["sec"] -= 1
                mm, ss = divmod(st["sec"], 60)
                tlbl.set_text(f"{mm:02d}:{ss:02d}")
                if st["sec"] == 0:
                    st["run"] = False
                    if shutil.which("notify-send"):
                        _launch_cmd_bg(["notify-send", "Помодоро", "Время фокусировки завершено! Сделайте перерыв."])
            return True

        GLib.timeout_add_seconds(1, _tick_pomo)

    elif wid == "calculator_mini":
        ent = Gtk.Entry()
        ent.set_placeholder_text("0")
        ent.set_alignment(1.0)
        box.pack_start(ent, False, False, 0)

        def _eval_expr(_w=None):
            expr = ent.get_text().strip().replace(",", ".").replace("^", "**")
            allowed = set("0123456789+-*/().% ")
            if expr and all(c in allowed for c in expr):
                try:
                    val = eval(expr, {"__builtins__": {}}, {"sqrt": math.sqrt})
                    if isinstance(val, float) and val.is_integer():
                        val = int(val)
                    else:
                        val = round(val, 8) if isinstance(val, float) else val
                    ent.set_text(str(val))
                    ent.set_position(-1)
                except Exception:
                    ent.set_text("Ошибка")

        ent.connect("activate", _eval_expr)

        grid = Gtk.Grid(column_spacing=4, row_spacing=4)
        grid.set_column_homogeneous(True)
        grid.set_row_homogeneous(True)
        keys = [
            ("7", 0, 0), ("8", 1, 0), ("9", 2, 0), ("/", 3, 0),
            ("4", 0, 1), ("5", 1, 1), ("6", 2, 1), ("*", 3, 1),
            ("1", 0, 2), ("2", 1, 2), ("3", 2, 2), ("-", 3, 2),
            ("C", 0, 3), ("0", 1, 3), ("=", 2, 3), ("+", 3, 3),
        ]
        for label, c, r in keys:
            b = Gtk.Button(label=label)
            b.set_can_focus(False)
            b.get_style_context().add_class("status-chip")
            if label == "C":
                b.connect("clicked", lambda _b: ent.set_text(""))
            elif label == "=":
                b.connect("clicked", _eval_expr)
            else:
                b.connect("clicked", lambda _b, ch=label: (ent.set_text(ent.get_text() + ch), ent.set_position(-1)))
            grid.attach(b, c, r, 1, 1)
        box.pack_start(grid, True, True, 0)

    elif wid == "cream_apps_hub":
        box.pack_start(_header("Экосистема Cream & Debian"), False, False, 0)
        grid = Gtk.Grid(column_spacing=6, row_spacing=6)
        grid.set_column_homogeneous(True)
        apps = [
            ("📁 Файлы", "cream-files"),
            ("💻 Терминал", "cream-terminal"),
            ("🛍 Магазин", "debian-store"),
            ("🎮 Игры", "game-vault"),
            ("⚙ Настройки", "cream-settings"),
            ("🛠 DevStudio", "cream-devtools"),
        ]
        for idx, (lbl, cmd) in enumerate(apps):
            b = Gtk.Button(label=lbl)
            b.set_can_focus(False)
            b.get_style_context().add_class("bevel-pill")
            b.connect("clicked", lambda _b, c=cmd: shutil.which(c) and _launch_cmd_bg([c]))
            grid.attach(b, idx % 3, idx // 3, 1, 1)
        box.pack_start(grid, True, True, 0)

    elif wid == "clipboard_preview":
        box.pack_start(_header("Буфер обмена"), False, False, 0)
        lbl = Gtk.Label(label="Буфер пуст", xalign=0)
        lbl.set_ellipsize(Pango.EllipsizeMode.END)
        lbl.get_style_context().add_class("meta-label")
        box.pack_start(lbl, False, False, 0)

        cb = Gtk.Clipboard.get(Gdk.SELECTION_CLIPBOARD)

        def _sync_cb(*_args):
            if not lbl.get_parent():
                return
            cb.request_text(lambda _c, txt: lbl.set_text((txt or "").strip().replace("\n", " ")[:64] or "Пусто (или изображение)"))

        sig_id = cb.connect("owner-change", _sync_cb)
        box.connect("destroy", lambda _w: cb.disconnect(sig_id))
        _sync_cb()

        row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        b_ref = Gtk.Button(label="Обновить")
        b_ref.get_style_context().add_class("status-chip")
        b_ref.connect("clicked", _sync_cb)
        b_clr = Gtk.Button(label="Очистить")
        b_clr.get_style_context().add_class("status-chip")
        b_clr.connect("clicked", lambda _b: (cb.set_text("", -1), lbl.set_text("Буфер очищен")))
        row.pack_start(b_ref, True, True, 0)
        row.pack_start(b_clr, True, True, 0)
        box.pack_end(row, False, False, 0)

    elif wid == "world_clock":
        box.pack_start(_header("Мировое время"), False, False, 0)
        lbl = Gtk.Label(xalign=0)
        lbl.get_style_context().add_class("title-md")
        box.pack_start(lbl, False, False, 0)

        def _upd_wc():
            if not lbl.get_parent():
                return False
            utc = datetime.datetime.now(datetime.timezone.utc)
            riga = (utc + datetime.timedelta(hours=2)).strftime("%H:%M")
            msk = (utc + datetime.timedelta(hours=3)).strftime("%H:%M")
            lon = utc.strftime("%H:%M")
            tyo = (utc + datetime.timedelta(hours=9)).strftime("%H:%M")
            lbl.set_text(f"RIX {riga}  •  MSK {msk}  •  LON {lon}  •  TYO {tyo}")
            return True

        _upd_wc()
        GLib.timeout_add_seconds(15, _upd_wc)

    elif wid == "quotes_daily":
        hdr_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        hdr_row.pack_start(_header("Мысль дня"), True, True, 0)
        nxt_b = Gtk.Button(label="↻")
        nxt_b.set_can_focus(False)
        nxt_b.get_style_context().add_class("status-chip")
        hdr_row.pack_end(nxt_b, False, False, 0)
        box.pack_start(hdr_row, False, False, 0)

        st = _load_wstate()
        idx_box = [int(st.get("quote_idx", datetime.date.today().toordinal())) % len(QUOTES_LIST)]
        lbl = Gtk.Label(label=QUOTES_LIST[idx_box[0]], xalign=0)
        lbl.set_line_wrap(True)
        lbl.get_style_context().add_class("meta-label")
        box.pack_start(lbl, False, False, 0)

        def _next_quote(_b):
            idx_box[0] = (idx_box[0] + 1) % len(QUOTES_LIST)
            lbl.set_text(QUOTES_LIST[idx_box[0]])
            cur = _load_wstate()
            cur["quote_idx"] = idx_box[0]
            _save_wstate(cur)

        nxt_b.connect("clicked", _next_quote)

    elif wid == "power_actions":
        box.pack_start(_header("Быстрые действия"), False, False, 0)
        row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        b_shot = Gtk.Button(label="📷 Снимок")
        b_shot.get_style_context().add_class("bevel-pill")
        b_shot.connect("clicked", lambda _b: shutil.which("cream-screenshot") and _launch_cmd_bg(["cream-screenshot"]))
        b_sess = Gtk.Button(label="⏻ Сессия")
        b_sess.get_style_context().add_class("bevel-pill")
        b_sess.connect("clicked", lambda _b: shutil.which("cream-session-manager") and _launch_cmd_bg(["cream-session-manager"]))
        row.pack_start(b_shot, True, True, 0)
        row.pack_start(b_sess, True, True, 0)
        box.pack_start(row, False, False, 0)

    else:
        box.pack_start(_header(wcfg.get("title", wid)), False, False, 0)

    return box


WIDGET_TYPES = [
    {
        "id": w["id"],
        "title": w.get("title", w.get("name", w["id"])),
        "desc": w.get("desc", ""),
        "col_span": w.get("col_span", w.get("default_w", 2)),
        "row_span": w.get("row_span", w.get("default_h", 1)),
    }
    for w in WIDGET_CATALOG
]