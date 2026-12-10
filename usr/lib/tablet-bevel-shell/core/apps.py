import os
import shlex
import shutil
import subprocess
import gi
gi.require_version("Gtk", "3.0")
from gi.repository import Gtk, GdkPixbuf

CATEGORY_MAP = {
    "Network": "Интернет",
    "WebBrowser": "Интернет",
    "Email": "Интернет",
    "InstantMessaging": "Интернет",
    "Office": "Офис",
    "WordProcessor": "Офис",
    "Spreadsheet": "Офис",
    "Graphics": "Графика",
    "2DGraphics": "Графика",
    "3DGraphics": "Графика",
    "Photography": "Графика",
    "AudioVideo": "Мультимедиа",
    "Audio": "Мультимедиа",
    "Video": "Мультимедиа",
    "Player": "Мультимедиа",
    "Game": "Игры",
    "Emulator": "Игры",
    "Development": "Разработка",
    "IDE": "Разработка",
    "System": "Система",
    "Monitor": "Система",
    "Settings": "Настройки",
    "DesktopSettings": "Настройки",
    "Utility": "Утилиты",
    "Accessories": "Утилиты",
}

CATEGORY_ICON_MAP = {
    "Интернет": "category-network",
    "Офис": "category-office",
    "Графика": "category-graphics",
    "Мультимедиа": "category-multimedia",
    "Игры": "category-games",
    "Разработка": "category-development",
    "Система": "category-system",
    "Настройки": "category-settings",
    "Утилиты": "category-utility",
}

STRIP_TOKENS = {
    "%f", "%F", "%u", "%U", "%c", "%k", "%i",
    "%d", "%D", "%n", "%N", "%v", "%m"
}


def map_category(raw_cats: str) -> str:
    for token in raw_cats.split(";"):
        token = token.strip()
        if token in CATEGORY_MAP:
            return CATEGORY_MAP[token]
    return "Прочее"


def load_desktop_entries() -> dict:
    entries = {}
    search_dirs = [
        "/usr/share/applications",
        os.path.expanduser("~/.local/share/applications"),
        "/var/lib/flatpak/exports/share/applications",
        os.path.expanduser("~/.local/share/flatpak/exports/share/applications"),
    ]
    for folder in search_dirs:
        if not os.path.isdir(folder):
            continue
        for fname in os.listdir(folder):
            if not fname.endswith(".desktop"):
                continue
            path = os.path.join(folder, fname)
            name, name_ru, exec_cmd = "", "", ""
            icon = "application-x-generic"
            wm_class, cats = "", ""
            entry_type = "Application"
            hidden = False
            terminal = False
            in_main = False
            try:
                with open(path, "r", encoding="utf-8", errors="ignore") as f:
                    for raw in f:
                        line = raw.strip()
                        if line.startswith("["):
                            in_main = (line == "[Desktop Entry]")
                            continue
                        if not in_main:
                            continue
                        if line in ("NoDisplay=true", "Hidden=true"):
                            hidden = True
                        elif line == "Terminal=true":
                            terminal = True
                        elif line.startswith("Type="):
                            entry_type = line.split("=", 1)[1].strip()
                        elif line.startswith("Name[ru]="):
                            name_ru = line.split("=", 1)[1]
                        elif line.startswith("Name=") and not name:
                            name = line.split("=", 1)[1]
                        elif line.startswith("Exec=") and not exec_cmd:
                            exec_cmd = line.split("=", 1)[1]
                        elif line.startswith("Icon=") and icon == "application-x-generic":
                            icon = line.split("=", 1)[1].strip()
                        elif line.startswith("StartupWMClass="):
                            wm_class = line.split("=", 1)[1].lower()
                        elif line.startswith("Categories="):
                            cats = line.split("=", 1)[1]
            except Exception:
                continue

            if hidden or not exec_cmd:
                continue
            entries[fname] = {
                "name": name_ru or name or fname[:-8],
                "exec": exec_cmd,
                "icon": icon,
                "wm_class": wm_class or fname[:-8].lower(),
                "category": map_category(cats),
                "terminal": terminal,
                "type": entry_type,
            }
    return entries


def launch_desktop(entries: dict, desktop_id: str) -> None:
    info = entries.get(desktop_id)
    if not info and desktop_id:
        low = desktop_id.lower().removesuffix(".desktop")
        for k, v in entries.items():
            kl = str(k).lower().removesuffix(".desktop")
            if kl == low or low in kl:
                info = v
                break
    if not info or not info.get("exec"):
        return
    cmd = info["exec"].replace("%%", "%")
    try:
        tokens = shlex.split(cmd, posix=True)
    except ValueError:
        tokens = cmd.split()
    clean_parts = [p for p in tokens if p not in STRIP_TOKENS]
    if not clean_parts:
        return
    if info.get("terminal") and shutil.which("mate-terminal"):
        clean_parts = ["mate-terminal", "-e", shlex.join(clean_parts)]
    env = os.environ.copy()
    env.setdefault("DISPLAY", ":0")
    try:
        subprocess.Popen(
            clean_parts,
            env=env,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            start_new_session=True,
        )
    except Exception:
        try:
            subprocess.Popen(
                ["/bin/sh", "-c", " ".join(shlex.quote(x) for x in clean_parts)],
                env=env,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                start_new_session=True,
            )
        except Exception:
            pass

CREAM_ICON_DIRS = (
    "/usr/share/icons/Cream-Paper/scalable/apps",
    "/usr/share/icons/Cream-Paper/scalable/places",
)


def _load_cream_svg(key: str, size: int):
    if not key:
        return None
    for cdir in CREAM_ICON_DIRS:
        svg_p = os.path.join(cdir, f"{key}.svg")
        if os.path.isfile(svg_p):
            try:
                pb = GdkPixbuf.Pixbuf.new_from_file_at_scale(svg_p, size, size, True)
                return Gtk.Image.new_from_pixbuf(_tint_pixbuf_warm(pb) or pb)
            except Exception:
                pass
    return None


def make_icon(icon_name: str, size: int = 44, category: str = None, app_type: str = None) -> Gtk.Image:
    base = os.path.splitext(os.path.basename(icon_name))[0] if icon_name else ""
    # 1. Ищем персональную Haiku-иконку в Cream-Paper
    for key in (icon_name, base, base.lower() if base else ""):
        img = _load_cream_svg(key, size)
        if img is not None:
            return img

    # 2. Если это консольное приложение без своей иконки -> терминальная/системная Haiku-иконка
    if app_type == "Terminal" or (category and category in CATEGORY_ICON_MAP):
        cat_icon = "mate-terminal" if app_type == "Terminal" else CATEGORY_ICON_MAP.get(category)
        img = _load_cream_svg(cat_icon, size)
        if img is not None:
            return img

    # 3. Если указан прямой путь к файлу иконки
    if icon_name and os.path.isfile(icon_name):
        try:
            pb = GdkPixbuf.Pixbuf.new_from_file_at_scale(icon_name, size, size, True)
            return Gtk.Image.new_from_pixbuf(_tint_pixbuf_warm(pb) or pb)
        except Exception:
            pass

    # 4. Фолбэк на категорию или общую Haiku-иконку Cream-Paper (в едином тёплом стиле)
    fallback_key = CATEGORY_ICON_MAP.get(category, "application-x-generic")
    img = _load_cream_svg(fallback_key, size)
    if img is not None:
        return img

    theme = Gtk.IconTheme.get_default()
    for cand in (icon_name, base):
        if not cand:
            continue
        try:
            pb = theme.load_icon(cand, size, Gtk.IconLookupFlags.FORCE_SIZE)
            if pb:
                return Gtk.Image.new_from_pixbuf(_tint_pixbuf_warm(pb) or pb)
        except Exception:
            pass
    return Gtk.Image.new_from_icon_name("application-x-generic", Gtk.IconSize.DIALOG)



def _tint_pixbuf_warm(pb, r_mul=1.08, g_mul=1.02, b_mul=0.90):
    if pb is None:
        return None
    try:
        if not pb.get_has_alpha():
            pb = pb.add_alpha(False, 0, 0, 0)
        pb = pb.copy()
        w, h = pb.get_width(), pb.get_height()
        rowstride = pb.get_rowstride()
        n_ch = pb.get_n_channels()
        buf = bytearray(pb.get_pixels())
        for y in range(h):
            row_off = y * rowstride
            for x in range(w):
                idx = row_off + x * n_ch
                a = buf[idx + 3]
                if a == 0:
                    continue
                buf[idx] = max(0, min(255, int(buf[idx] * r_mul)))
                buf[idx + 1] = max(0, min(255, int(buf[idx + 1] * g_mul)))
                buf[idx + 2] = max(0, min(255, int(buf[idx + 2] * b_mul)))
        from gi.repository import GdkPixbuf, GLib
        return GdkPixbuf.Pixbuf.new_from_data(
            GLib.Bytes.new(bytes(buf)),
            pb.get_colorspace(),
            True,
            pb.get_bits_per_sample(),
            w,
            h,
            rowstride,
            None,
            None,
        )
    except Exception:
        return pb

def get_sys_stats() -> str:
    try:
        mem = {}
        with open("/proc/meminfo", "r", encoding="utf-8") as f:
            for line in f:
                parts = line.split()
                if len(parts) >= 2:
                    mem[parts[0].rstrip(":")] = int(parts[1])
        total = mem.get("MemTotal", 1)
        avail = mem.get("MemAvailable", 0)
        ram = f"{(total - avail) / 1048576.0:.1f}/{total / 1048576.0:.1f} ГБ"
    except Exception:
        ram = "—"
    try:
        cpu = f"{os.getloadavg()[0]:.2f}"
    except Exception:
        cpu = "—"
    return f"CPU {cpu} • RAM {ram}"
