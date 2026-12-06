"""Configuration persistence, resource paths, and disk cache helpers."""

from __future__ import annotations

import json
import os
import sys
import threading
import time
from typing import Any, Dict


APP_NAME = "SkyRadar24"
DEFAULT_CONFIG: Dict[str, Any] = {
    "simbrief_id": "1411381",
    "map_style": "fr24",
    "units": "aviation",        # "aviation" (kt, ft, NM) | "metric" (km/h, m, km)
    "auto_follow": True,
    "show_waypoints": True,
    "show_great_circle": True,
    "show_ai_traffic": False,
    "low_vram_mode": True,
    "panel_open": True,
    "close_to_tray": True,
    "autostart_msfs": True,
    "autostart_tray": False,
    "auto_exit_with_msfs": True,
    "lan_access": True,
    "closed_ofp_sig": "",
}


def get_bundle_root() -> str:
    """Return PyInstaller _MEIPASS root when frozen, or project root in source mode."""
    if getattr(sys, "frozen", False) and hasattr(sys, "_MEIPASS"):
        return str(sys._MEIPASS)
    return os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def resource_path(*parts: str) -> str:
    return os.path.join(get_bundle_root(), *parts)


def get_app_data_dir() -> str:
    base = os.environ.get("LOCALAPPDATA") or os.path.expanduser("~")
    path = os.path.join(base, APP_NAME)
    os.makedirs(path, exist_ok=True)
    return path


def get_tile_cache_dir() -> str:
    path = os.path.join(get_app_data_dir(), "tile_cache")
    os.makedirs(path, exist_ok=True)
    return path


def get_profile_dir() -> str:
    path = os.path.join(get_app_data_dir(), "web_profile")
    os.makedirs(path, exist_ok=True)
    return path


class ConfigStore:
    """Thread-safe JSON config store saved under %LOCALAPPDATA%\\SkyRadar24\\config.json."""

    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._path = os.path.join(get_app_data_dir(), "config.json")
        self._data: Dict[str, Any] = dict(DEFAULT_CONFIG)
        self.load()

    def load(self) -> Dict[str, Any]:
        with self._lock:
            if os.path.exists(self._path):
                try:
                    with open(self._path, "r", encoding="utf-8") as f:
                        loaded = json.load(f)
                    if isinstance(loaded, dict):
                        self._data.update({k: v for k, v in loaded.items() if k in DEFAULT_CONFIG})
                except Exception:
                    pass
            return dict(self._data)

    def save(self) -> None:
        with self._lock:
            try:
                tmp = self._path + ".tmp"
                with open(tmp, "w", encoding="utf-8") as f:
                    json.dump(self._data, f, indent=2, ensure_ascii=False)
                os.replace(tmp, self._path)
            except Exception:
                pass

    def get_all(self) -> Dict[str, Any]:
        with self._lock:
            return dict(self._data)

    def get(self, key: str, default: Any = None) -> Any:
        with self._lock:
            return self._data.get(key, default)

    def update(self, patch: Dict[str, Any]) -> Dict[str, Any]:
        with self._lock:
            for k, v in patch.items():
                if k in DEFAULT_CONFIG:
                    if k in ("simbrief_id", "closed_ofp_sig"):
                        self._data[k] = str(v or "").strip()
                    elif k in (
                        "auto_follow", "show_waypoints", "show_great_circle",
                        "show_ai_traffic", "low_vram_mode", "panel_open",
                        "close_to_tray", "autostart_msfs", "autostart_tray",
                        "auto_exit_with_msfs", "lan_access",
                    ):
                        self._data[k] = bool(v)
                    else:
                        self._data[k] = str(v)
            self.save()
            return dict(self._data)


def prune_tile_cache_async(max_bytes: int = 240 * 1024 * 1024) -> None:
    """Prune cached map tiles above max_bytes using oldest-access LRU order."""
    def _worker() -> None:
        try:
            root = get_tile_cache_dir()
            entries = []
            total = 0
            for dirpath, _, filenames in os.walk(root):
                for fn in filenames:
                    fp = os.path.join(dirpath, fn)
                    try:
                        st = os.stat(fp)
                        total += st.st_size
                        entries.append((st.st_mtime, st.st_size, fp))
                    except OSError:
                        pass
            if total <= max_bytes:
                return
            entries.sort(key=lambda x: x[0])
            target = int(max_bytes * 0.78)
            for _, sz, fp in entries:
                if total <= target:
                    break
                try:
                    os.remove(fp)
                    total -= sz
                except OSError:
                    pass
        except Exception:
            pass

    t = threading.Thread(target=_worker, daemon=True)
    t.start()
