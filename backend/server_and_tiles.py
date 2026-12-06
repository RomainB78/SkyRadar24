"""Threaded local HTTP server, cached FR24 map tile proxy, and API router."""

from __future__ import annotations

import json
import mimetypes
import os
import socket
import threading
import time
import urllib.parse
import urllib.request
from collections import OrderedDict
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from io import BytesIO
from typing import Any, Dict, Optional, Tuple

from PIL import Image, ImageEnhance

from .airports_and_weather import AirportWeatherService
from .config_store import ConfigStore, get_tile_cache_dir, resource_path
from .flight_history import FlightHistoryStore
from .flight_recorder import FlightStateTracker
from .msfs_autostart import is_autostart_enabled, set_autostart
from .simbrief_and_airline import SimBriefService
from .simconnect_reader import SimConnectReader

USER_AGENT = "SkyRadar24-MSFS-Tracker/1.0"


class LRUTileCache:
    """Bounded in-memory + disk tile cache with zero-cost FR24 color grading on first fetch."""

    def __init__(self, max_mem_items: int = 320) -> None:
        self._lock = threading.RLock()
        self._mem: OrderedDict[str, Tuple[bytes, str]] = OrderedDict()
        self._max_mem = max_mem_items
        self._disk_dir = get_tile_cache_dir()

    def _disk_path(self, style: str, z: int, x: int, y: int) -> str:
        sub = os.path.join(self._disk_dir, style, str(z))
        os.makedirs(sub, exist_ok=True)
        return os.path.join(sub, f"{x}_{y}.img")

    def _fetch_bytes(self, url: str) -> Optional[bytes]:
        try:
            req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
            with urllib.request.urlopen(req, timeout=8) as r:
                return r.read()
        except Exception:
            return None

    @staticmethod
    def _grade_fr24(raw_bytes: bytes, style: str) -> Tuple[bytes, str]:
        """Convert stock topo/street/osm into crisp Flightradar24 muted-sage radar palette once on cache."""
        im = Image.open(BytesIO(raw_bytes)).convert("RGB")
        if style == "fr24":
            im = ImageEnhance.Color(im).enhance(0.66)
            im = ImageEnhance.Brightness(im).enhance(0.84)
            im = ImageEnhance.Contrast(im).enhance(1.07)
            tint = Image.new("RGB", im.size, (124, 156, 136))
            im = Image.blend(im, tint, 0.24)
        elif style == "fr24_atlas":
            im = ImageEnhance.Color(im).enhance(0.58)
            im = ImageEnhance.Brightness(im).enhance(0.83)
            im = ImageEnhance.Contrast(im).enhance(1.08)
            tint = Image.new("RGB", im.size, (118, 148, 134))
            im = Image.blend(im, tint, 0.24)
        elif style == "osm":
            im = ImageEnhance.Color(im).enhance(0.82)
            im = ImageEnhance.Brightness(im).enhance(0.92)
            im = ImageEnhance.Contrast(im).enhance(1.04)

        out = BytesIO()
        im.save(out, format="JPEG", quality=86, optimize=True)
        return out.getvalue(), "image/jpeg"

    @staticmethod
    def _composite_overlay(base_bytes: bytes, overlay_bytes: Optional[bytes]) -> Tuple[bytes, str]:
        base = Image.open(BytesIO(base_bytes)).convert("RGBA")
        if overlay_bytes:
            try:
                ov = Image.open(BytesIO(overlay_bytes)).convert("RGBA")
                if ov.size == base.size:
                    base.alpha_composite(ov)
            except Exception:
                pass
        out = BytesIO()
        base.convert("RGB").save(out, format="JPEG", quality=86, optimize=True)
        return out.getvalue(), "image/jpeg"

    def get_tile(self, style: str, z: int, x: int, y: int) -> Optional[Tuple[bytes, str]]:
        style = style if style in ("fr24", "fr24_atlas", "osm", "dark", "sat") else "fr24"
        key = f"{style}/{z}/{x}/{y}"

        with self._lock:
            if key in self._mem:
                val = self._mem.pop(key)
                self._mem[key] = val
                return val

        dp = self._disk_path(style, z, x, y)
        if os.path.exists(dp):
            try:
                with open(dp, "rb") as f:
                    data = f.read()
                if data:
                    ctype = "image/png" if data[:8] == b"\x89PNG\r\n\x1a\n" else "image/jpeg"
                    with self._lock:
                        self._mem[key] = (data, ctype)
                        if len(self._mem) > self._max_mem:
                            self._mem.popitem(last=False)
                    return data, ctype
            except Exception:
                pass

        result: Optional[Tuple[bytes, str]] = None
        if style == "fr24":
            url = f"https://server.arcgisonline.com/ArcGIS/rest/services/World_Topo_Map/MapServer/tile/{z}/{y}/{x}"
            raw = self._fetch_bytes(url)
            if raw:
                result = self._grade_fr24(raw, "fr24")
        elif style == "fr24_atlas":
            if z <= 11:
                url = f"https://server.arcgisonline.com/ArcGIS/rest/services/NatGeo_World_Map/MapServer/tile/{z}/{y}/{x}"
            else:
                url = f"https://server.arcgisonline.com/ArcGIS/rest/services/World_Street_Map/MapServer/tile/{z}/{y}/{x}"
            raw = self._fetch_bytes(url)
            if raw:
                result = self._grade_fr24(raw, "fr24_atlas") if z >= 12 else (raw, "image/jpeg")
        elif style == "osm":
            url = f"https://tile.openstreetmap.org/{z}/{x}/{y}.png"
            raw = self._fetch_bytes(url)
            if raw:
                result = self._grade_fr24(raw, "osm")
        elif style == "dark":
            b_url = f"https://server.arcgisonline.com/ArcGIS/rest/services/Canvas/World_Dark_Gray_Base/MapServer/tile/{z}/{y}/{x}"
            o_url = f"https://server.arcgisonline.com/ArcGIS/rest/services/Canvas/World_Dark_Gray_Reference/MapServer/tile/{z}/{y}/{x}"
            raw = self._fetch_bytes(b_url)
            if raw:
                ov = self._fetch_bytes(o_url)
                result = self._composite_overlay(raw, ov)
        elif style == "sat":
            b_url = f"https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/{z}/{y}/{x}"
            o_url = f"https://server.arcgisonline.com/ArcGIS/rest/services/Reference/World_Boundaries_and_Places/MapServer/tile/{z}/{y}/{x}"
            raw = self._fetch_bytes(b_url)
            if raw:
                ov = self._fetch_bytes(o_url)
                result = self._composite_overlay(raw, ov)

        if result:
            data, ctype = result
            try:
                tmp = dp + ".tmp"
                with open(tmp, "wb") as f:
                    f.write(data)
                os.replace(tmp, dp)
            except Exception:
                pass
            with self._lock:
                self._mem[key] = (data, ctype)
                if len(self._mem) > self._max_mem:
                    self._mem.popitem(last=False)
            return data, ctype
        return None


class AppContext:
    """Shared container bound to HTTP server."""

    def __init__(
        self,
        config: ConfigStore,
        sim: SimConnectReader,
        airports: AirportWeatherService,
        simbrief: SimBriefService,
        tracker: FlightStateTracker,
    ) -> None:
        self.config = config
        self.sim = sim
        self.airports = airports
        self.simbrief = simbrief
        self.tracker = tracker
        self.history = FlightHistoryStore()
        self.tiles = LRUTileCache()
        self.last_heartbeat = time.time()
        self.client_seen = False
        self.shutdown_requested = False
        self.restore_requested = False
        self.lan_url = ""
        self._lock = threading.RLock()


def get_lan_ip() -> str:
    """Detect primary LAN Wi-Fi/Ethernet IPv4 via non-sending UDP route lookup."""
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.settimeout(0.2)
        s.connect(("8.8.8.8", 80))
        ip = s.getsockname()[0]
        s.close()
        if ip and not ip.startswith("127."):
            return ip
    except Exception:
        pass
    try:
        host_ip = socket.gethostbyname(socket.gethostname())
        if host_ip and not host_ip.startswith("127."):
            return host_ip
    except Exception:
        pass
    return "127.0.0.1"


class SkyRadarRequestHandler(BaseHTTPRequestHandler):
    """HTTP handler serving static frontend, cached tiles, and JSON endpoints."""

    ctx: AppContext  # injected on subclass dynamically

    def log_message(self, fmt: str, *args: Any) -> None:
        # Silence noisy stdout logging in packaged desktop app
        return

    def _is_local_client(self) -> bool:
        ip = (self.client_address[0] if self.client_address else "") or ""
        return ip in ("127.0.0.1", "::1", "::ffff:127.0.0.1", "localhost")

    def _send_json(self, obj: Any, status: int = 200) -> None:
        body = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def _read_json_body(self) -> Dict[str, Any]:
        try:
            length = int(self.headers.get("Content-Length") or "0")
            raw = self.rfile.read(length) if length > 0 else b"{}"
            val = json.loads(raw.decode("utf-8", "ignore"))
            return val if isinstance(val, dict) else {}
        except Exception:
            return {}

    def _serve_static(self, rel_path: str) -> None:
        clean = rel_path.lstrip("/").split("?")[0] or "index.html"
        if ".." in clean or clean.startswith("/"):
            self.send_error(403)
            return
        fp = os.path.normpath(resource_path("frontend", clean))
        base = os.path.normpath(resource_path("frontend"))
        if not fp.startswith(base) or not os.path.isfile(fp):
            self.send_error(404)
            return
        ctype, _ = mimetypes.guess_type(fp)
        with open(fp, "rb") as f:
            data = f.read()
        self.send_response(200)
        self.send_header("Content-Type", ctype or "application/octet-stream")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "public, max-age=3600" if clean.startswith("vendor/") else "no-cache")
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self) -> None:
        parsed = urllib.parse.urlparse(self.path)
        path = parsed.path
        qs = urllib.parse.parse_qs(parsed.query)

        if path == "/manifest.json":
            self._send_json({
                "name": "SkyRadar24 — Live Flight Tracker",
                "short_name": "SkyRadar24",
                "start_url": "/",
                "display": "standalone",
                "background_color": "#1f232b",
                "theme_color": "#1f232b",
                "icons": [{"src": "/favicon.png", "sizes": "256x256", "type": "image/png"}],
            })
            return

        if path == "/" or not path.startswith(("/api/", "/tiles/")):
            self._serve_static("index.html" if path == "/" else path)
            return

        if path.startswith("/tiles/"):
            parts = path.strip("/").split("/")
            if len(parts) == 5:
                _, style, z_s, x_s, y_s = parts
                y_s = y_s.split(".")[0]
                try:
                    z, x, y = int(z_s), int(x_s), int(y_s)
                    tile = self.ctx.tiles.get_tile(style, z, x, y)
                    if tile:
                        data, ctype = tile
                        self.send_response(200)
                        self.send_header("Content-Type", ctype)
                        self.send_header("Content-Length", str(len(data)))
                        self.send_header("Cache-Control", "public, max-age=86400")
                        self.end_headers()
                        self.wfile.write(data)
                        return
                except Exception:
                    pass
            self.send_error(404)
            return

        if path == "/api/state":
            is_local = self._is_local_client()
            if is_local:
                with self.ctx._lock:
                    self.ctx.last_heartbeat = time.time()
                    self.ctx.client_seen = True
                    self.ctx.shutdown_requested = False

            try:
                t_from = int(qs.get("trail_from", ["-1"])[0])
            except Exception:
                t_from = -1
            try:
                c_from = int(qs.get("chart_from", ["-1"])[0])
            except Exception:
                c_from = -1
            wp_sig = (qs.get("wp_sig", [""])[0]).strip()

            payload = self.ctx.tracker.build_client_state(
                trail_from=t_from,
                known_wp_sig=wp_sig,
                chart_from=c_from,
            )
            payload["is_remote"] = not is_local
            payload["lan_url"] = self.ctx.lan_url
            self._send_json(payload)
            return

        if path.startswith("/api/airport/"):
            icao = path.split("/api/airport/", 1)[1].strip("/").upper()
            force = (qs.get("refresh", ["0"])[0] == "1")
            ofp = self.ctx.simbrief.get_cached_ofp() or {}
            sb_metar, sb_taf = "", ""
            for key in ("origin", "destination"):
                blk = ofp.get(key) or {}
                if blk.get("icao") == icao:
                    sb_metar = blk.get("metar") or ""
                    sb_taf = blk.get("taf") or ""
            res = self.ctx.airports.get_airport_weather(icao, sb_metar, sb_taf, force_refresh=force)
            self._send_json(res)
            return

        if path == "/api/airports/search":
            q = (qs.get("q", [""])[0]).strip()
            self._send_json({"results": self.ctx.airports.search(q, limit=12)})
            return

        if path == "/api/aircraft-photo":
            tname = (qs.get("name", [""])[0]).strip()
            icao = (qs.get("icao", [""])[0]).strip()
            url = self.ctx.simbrief.get_aircraft_photo(tname, icao)
            self._send_json({"url": url})
            return

        if path == "/api/history":
            self._send_json({
                "flights": self.ctx.history.list_flights(),
                "current_points": len(self.ctx.tracker.trail),
            })
            return

        if path.startswith("/api/history/"):
            fid = path.split("/api/history/", 1)[1].strip("/")
            if fid == "current":
                self._send_json(self.ctx.tracker.build_replay_snapshot())
                return
            rec = self.ctx.history.load_flight(fid)
            if rec:
                self._send_json(rec)
            else:
                self._send_json({"error": "Vol introuvable"}, status=404)
            return

        if path == "/api/heartbeat":
            with self.ctx._lock:
                self.ctx.last_heartbeat = time.time()
                self.ctx.client_seen = True
                self.ctx.shutdown_requested = False
            self._send_json({"ok": True})
            return

        self.send_error(404)

    def do_POST(self) -> None:
        if not self._is_local_client():
            self._send_json({"error": "Action réservée au PC hôte (mode compagnon lecture seule)."}, status=403)
            return
        path = urllib.parse.urlparse(self.path).path
        body = self._read_json_body()

        if path == "/api/config":
            updated = self.ctx.config.update(body)
            if "show_ai_traffic" in body:
                self.ctx.sim.set_ai_enabled(bool(updated.get("show_ai_traffic", False)))
            if "simbrief_id" in body:
                self.ctx.tracker.trigger_simbrief_refresh(force=True)
            if "autostart_msfs" in body or "autostart_tray" in body:
                set_autostart(
                    bool(updated.get("autostart_msfs", True)),
                    bool(updated.get("autostart_tray", False)),
                )
            updated["autostart_msfs"] = is_autostart_enabled()
            self._send_json({"ok": True, "config": updated})
            return

        if path == "/api/simbrief/refresh":
            sid = str(body.get("simbrief_id") or self.ctx.config.get("simbrief_id", "")).strip()
            if sid and sid != self.ctx.config.get("simbrief_id", ""):
                self.ctx.config.update({"simbrief_id": sid})
            ofp = self.ctx.simbrief.fetch_ofp(sid, force=True)
            self._send_json({"ok": bool(ofp), "error": self.ctx.simbrief._last_error, "ofp_callsign": (ofp or {}).get("callsign", "")})
            return

        if path == "/api/override":
            if body.get("clear"):
                self.ctx.tracker.clear_override()
            else:
                self.ctx.tracker.set_override(
                    origin=str(body.get("origin") or ""),
                    dest=str(body.get("dest") or ""),
                    callsign=str(body.get("callsign") or ""),
                )
            self._send_json({"ok": True})
            return

        if path == "/api/demo":
            action = str(body.get("action") or "start")
            scenario = str(body.get("scenario") or "AFR19KZ")
            if action == "stop":
                self.ctx.sim.stop_demo()
            else:
                self.ctx.tracker.clear_trail()
                self.ctx.sim.start_demo(scenario)
            self._send_json({"ok": True, "demo": self.ctx.sim.is_demo_active()})
            return

        if path == "/api/trail/clear":
            self.ctx.tracker.clear_trail()
            self._send_json({"ok": True})
            return

        if path == "/api/flight/close":
            archive = bool(body.get("archive", True))
            saved = self.ctx.tracker.close_flight(self.ctx.history, archive=archive)
            self._send_json({"ok": True, "archived": saved})
            return

        if path == "/api/history/delete":
            fid = str(body.get("id") or "").strip()
            ok = self.ctx.history.delete_flight(fid)
            self._send_json({"ok": ok})
            return

        if path == "/api/window-closed":
            with self.ctx._lock:
                self.ctx.shutdown_requested = True
            self._send_json({"ok": True})
            return

        if path == "/api/show-window":
            with self.ctx._lock:
                self.ctx.restore_requested = True
            self._send_json({"ok": True})
            return

        self.send_error(404)


def start_local_server(
    ctx: AppContext,
    preferred_port: int = 17424,
    bind_all: bool = True,
) -> Tuple[ThreadingHTTPServer, int]:
    class BoundHandler(SkyRadarRequestHandler):
        pass
    BoundHandler.ctx = ctx

    host = "0.0.0.0" if bind_all else "127.0.0.1"
    server: Optional[ThreadingHTTPServer] = None
    for port in (preferred_port, 0):
        try:
            server = ThreadingHTTPServer((host, port), BoundHandler)
            break
        except OSError:
            continue
    if server is None and bind_all:
        # Safe localhost fallback if 0.0.0.0 ever blocked by strict policy
        for port in (preferred_port, 0):
            try:
                server = ThreadingHTTPServer(("127.0.0.1", port), BoundHandler)
                bind_all = False
                break
            except OSError:
                continue
    if server is None:
        raise RuntimeError("Impossible de démarrer le serveur local")

    actual_port = int(server.server_address[1])
    ctx.lan_url = f"http://{get_lan_ip()}:{actual_port}/" if bind_all else ""
    t = threading.Thread(target=server.serve_forever, name="SkyRadarHTTP", daemon=True)
    t.start()
    return server, actual_port
