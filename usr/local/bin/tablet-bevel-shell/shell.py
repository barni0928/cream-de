#!/usr/bin/env python3
import os
import sys
import json
import time
import math
import urllib.parse
import subprocess
from pathlib import Path

import gi
gi.require_version("Gtk", "3.0")
gi.require_version("Gdk", "3.0")
gi.require_version("Wnck", "3.0")
from gi.repository import Gtk, Gdk, GLib, Pango, Wnck

CONFIG_DIR = Path.home() / ".config" / "tablet-bevel-shell"
LAYOUT_FILE = CONFIG_DIR / "layout.json"

GRID_COLS = 5
GRID_ROWS = 4

class TabletBevelShell:
def init(self):
self.screen = Wnck.Screen.get_default()
self.screen.force_update()
self.layout = self._load_layout()
self._resolve_grid_collisions()

def _load_layout(self):
    if LAYOUT_FILE.exists():
        try:
            with open(LAYOUT_FILE, "r", encoding="utf-8") as f:
                return json.load(f)
        except Exception as e:
            print(f"[shell] Ошибка чтения layout.json: {e}", file=sys.stderr)
    return {"pages": [{"widgets": [], "apps": []}]}

def _save_layout(self):
    CONFIG_DIR.mkdir(parents=True, exist_ok=True)
    with open(LAYOUT_FILE, "w", encoding="utf-8") as f:
        json.dump(self.layout, f, ensure_ascii=False, indent=2)

def _resolve_grid_collisions(self):
    """Проверяет пересечения виджетов и иконок на сетке и сдвигает конфликтующие элементы."""
    changed = False
    for page in self.layout.get("pages", []):
        occupied = set()
        widgets = page.get("widgets", [])
        apps = page.get("apps", [])

        for widget in widgets:
            col = int(widget.get("col", 0))
            row = int(widget.get("row", 0))
            col_span = max(1, int(widget.get("col_span", 1)))
            row_span = max(1, int(widget.get("row_span", 1)))

            if self._has_overlap(occupied, col, row, col_span, row_span):
                new_pos = self._find_free_slot(occupied, col_span, row_span)
                if new_pos:
                    widget["col"], widget["row"] = new_pos
                    col, row = new_pos
                    changed = True

            self._mark_occupied(occupied, col, row, col_span, row_span)

        for app in apps:
            col = int(app.get("col", 0))
            row = int(app.get("row", 0))

            if self._has_overlap(occupied, col, row, 1, 1):
                new_pos = self._find_free_slot(occupied, 1, 1)
                if new_pos:
                    app["col"], app["row"] = new_pos
                    col, row = new_pos
                    changed = True

            self._mark_occupied(occupied, col, row, 1, 1)

    if changed:
        self._save_layout()

def _has_overlap(self, occupied, col, row, col_span, row_span):
    if col + col_span > GRID_COLS or row + row_span > GRID_ROWS:
        return True
    for c in range(col, col + col_span):
        for r in range(row, row + row_span):
            if (c, r) in occupied:
                return True
    return False

def _mark_occupied(self, occupied, col, row, col_span, row_span):
    for c in range(col, col + col_span):
        for r in range(row, row + row_span):
            occupied.add((c, r))

def _find_free_slot(self, occupied, col_span, row_span):
    for r in range(GRID_ROWS - row_span + 1):
        for c in range(GRID_COLS - col_span + 1):
            if not self._has_overlap(occupied, c, r, col_span, row_span):
                return (c, r)
    return None

def _collect_home_search_results(self, query, limit=12):
    """Ищет файлы и папки в домашней директории пользователя по подстроке."""
    q = (query or "").strip().lower()
    if len(q) < 2:
        return []

    results = []
    home_dir = Path.home()
    skip_dirs = {".cache", ".local", ".config", ".git", "__pycache__", "node_modules"}

    for root, dirs, files in os.walk(home_dir):
        dirs[:] = [d for d in dirs if not d.startswith(".") and d not in skip_dirs]
        for name in dirs + files:
            if name.startswith("."):
                continue
            if q in name.lower():
                full_path = os.path.join(root, name)
                results.append({
                    "name": name,
                    "path": full_path,
                    "is_dir": os.path.isdir(full_path),
                })
                if len(results) >= limit:
                    return results
    return results

def _open_google_search(self, query):
    """Открывает поисковый запрос в системном браузере по умолчанию."""
    q = (query or "").strip()
    if not q:
        return
    url = f"[https://www.google.com/search?q=](https://www.google.com/search?q=){urllib.parse.quote_plus(q)}"
    try:
        subprocess.Popen(["xdg-open", url], start_new_session=True)
    except Exception as e:
        print(f"[shell] Не удалось открыть поиск в браузере: {e}", file=sys.stderr)