import json
import os

CONFIG_DIR = os.path.expanduser("~/.config/tablet-bevel-shell")
LAYOUT_PATH = os.path.join(CONFIG_DIR, "layout.json")

DEFAULT_LAYOUT = {
    "wallpaper": "/usr/share/backgrounds/tablet-bevel/default.jpg",
    "grid_columns": 8,
    "dock_autohide": True,
    "top_autohide": True,
    "pages": [
        {
            "title": "Главный экран",
            "show_hero": True,
            "apps": [
                {
                    "type": "folder",
                    "name": "Интернет",
                    "items": ["firefox-esr.desktop", "nm-connection-editor.desktop"],
                },
                {
                    "type": "folder",
                    "name": "Офис",
                    "items": [
                        "libreoffice-startcenter.desktop",
                        "libreoffice-writer.desktop",
                        "libreoffice-calc.desktop",
                        "pluma.desktop",
                    ],
                },
                {
                    "type": "folder",
                    "name": "Система",
                    "items": [
                        "mate-terminal.desktop",
                        "synaptic.desktop",
                        "obconf.desktop",
                    ],
                },
                "gimp.desktop",
                "mate-terminal.desktop",
                "pluma.desktop",
            ],
        },
        {
            "title": "Экран 2",
            "show_hero": False,
            "apps": [],
        },
    ],
    "dock": [
        "firefox-esr.desktop",
        "gimp.desktop",
        "pluma.desktop",
        "mate-terminal.desktop",
    ],
}


def load_layout() -> dict:
    os.makedirs(CONFIG_DIR, exist_ok=True)
    if not os.path.exists(LAYOUT_PATH):
        save_layout(DEFAULT_LAYOUT)
    try:
        with open(LAYOUT_PATH, "r", encoding="utf-8") as f:
            data = json.load(f)
    except Exception:
        data = {}
    if not isinstance(data, dict):
        data = {}
    data.setdefault("wallpaper", DEFAULT_LAYOUT["wallpaper"])
    data.setdefault("grid_columns", 8)
    data.setdefault("dock_autohide", True)
    data.setdefault("top_autohide", True)
    if not isinstance(data.get("pages"), list) or not data["pages"]:
        data["pages"] = json.loads(json.dumps(DEFAULT_LAYOUT["pages"], ensure_ascii=False))
    if not isinstance(data.get("dock"), list):
        data["dock"] = list(DEFAULT_LAYOUT["dock"])
    return data


def save_layout(layout: dict) -> None:
    os.makedirs(CONFIG_DIR, exist_ok=True)
    tmp_path = LAYOUT_PATH + ".tmp"
    with open(tmp_path, "w", encoding="utf-8") as f:
        json.dump(layout, f, indent=2, ensure_ascii=False)
    os.replace(tmp_path, LAYOUT_PATH)
