"""Persistent compressed flight archive for SkyRadar24 History & FR24 Replay."""

from __future__ import annotations

import datetime as dt
import gzip
import json
import os
import re
import threading
import time
from typing import Any, Dict, List, Optional

from .config_store import get_app_data_dir


class FlightHistoryStore:
    """Stores completed flights as gzip JSON records alongside a fast index file."""

    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._dir = os.path.join(get_app_data_dir(), "history")
        os.makedirs(self._dir, exist_ok=True)
        self._index_path = os.path.join(self._dir, "flights_index.json")

    def _read_index(self) -> List[Dict[str, Any]]:
        if not os.path.exists(self._index_path):
            return []
        try:
            with open(self._index_path, "r", encoding="utf-8") as f:
                data = json.load(f)
            return data if isinstance(data, list) else []
        except Exception:
            return []

    def _write_index(self, items: List[Dict[str, Any]]) -> None:
        tmp = self._index_path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(items, f, indent=2, ensure_ascii=False)
        os.replace(tmp, self._index_path)

    @staticmethod
    def _safe_id(raw_id: str) -> str:
        return re.sub(r"[^A-Za-z0-9_\-]", "", raw_id or "")[:64]

    def list_flights(self) -> List[Dict[str, Any]]:
        with self._lock:
            items = self._read_index()
            items.sort(key=lambda x: x.get("ended_ts", 0), reverse=True)
            return items

    def save_flight(self, flight_data: Dict[str, Any]) -> Dict[str, Any]:
        with self._lock:
            now_utc = dt.datetime.now(dt.timezone.utc)
            cs = re.sub(r"[^A-Za-z0-9]", "", (flight_data.get("callsign") or "FLIGHT").upper())[:12]
            orig_i = (flight_data.get("origin") or {}).get("icao") or "ZZZZ"
            dest_i = (flight_data.get("destination") or {}).get("icao") or "ZZZZ"
            fid = self._safe_id(f"{now_utc.strftime('%Y%m%d_%H%M%S')}_{cs}_{orig_i}_{dest_i}")

            trail = flight_data.get("trail") or []
            max_alt = max([p.get("alt", 0) for p in trail], default=0)
            max_gs = max([p.get("gs", 0) for p in trail], default=0)

            meta = {
                "id": fid,
                "callsign": flight_data.get("callsign") or cs,
                "flight_number": flight_data.get("flight_number") or cs,
                "airline": flight_data.get("airline") or "",
                "aircraft_icao": flight_data.get("aircraft_icao") or "",
                "aircraft_name": flight_data.get("aircraft_name") or "",
                "reg": flight_data.get("reg") or "",
                "origin_icao": orig_i,
                "origin_iata": (flight_data.get("origin") or {}).get("iata") or "",
                "origin_city": (flight_data.get("origin") or {}).get("city") or orig_i,
                "dest_icao": dest_i,
                "dest_iata": (flight_data.get("destination") or {}).get("iata") or "",
                "dest_city": (flight_data.get("destination") or {}).get("city") or dest_i,
                "started_utc": flight_data.get("started_utc") or now_utc.strftime("%Y-%m-%d %H:%M UTC"),
                "ended_utc": flight_data.get("ended_utc") or now_utc.strftime("%Y-%m-%d %H:%M UTC"),
                "ended_ts": int(time.time()),
                "duration_sec": int(flight_data.get("duration_sec") or 0),
                "dist_nm": round(float(flight_data.get("dist_nm") or 0.0), 1),
                "max_alt_ft": int(max_alt),
                "max_gs_kt": int(max_gs),
                "points_count": len(trail),
            }

            full_record = {**flight_data, "meta": meta}
            fpath = os.path.join(self._dir, f"{fid}.json.gz")
            tmp_fp = fpath + ".tmp"
            with gzip.open(tmp_fp, "wb") as f:
                f.write(json.dumps(full_record, ensure_ascii=False, separators=(",", ":")).encode("utf-8"))
            os.replace(tmp_fp, fpath)

            items = [it for it in self._read_index() if it.get("id") != fid]
            items.insert(0, meta)
            self._write_index(items[:200])
            return meta

    def load_flight(self, flight_id: str) -> Optional[Dict[str, Any]]:
        fid = self._safe_id(flight_id)
        if not fid:
            return None
        fpath = os.path.join(self._dir, f"{fid}.json.gz")
        if not os.path.exists(fpath):
            return None
        try:
            with gzip.open(fpath, "rb") as f:
                return json.loads(f.read().decode("utf-8"))
        except Exception:
            return None

    def delete_flight(self, flight_id: str) -> bool:
        fid = self._safe_id(flight_id)
        if not fid:
            return False
        with self._lock:
            items = self._read_index()
            new_items = [it for it in items if it.get("id") != fid]
            self._write_index(new_items)
            fpath = os.path.join(self._dir, f"{fid}.json.gz")
            if os.path.exists(fpath):
                try:
                    os.remove(fpath)
                except OSError:
                    pass
            return len(new_items) != len(items)
