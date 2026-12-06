"""Lightweight ctypes SimConnect reader for MSFS 2020 & MSFS 2024 (+ Demo mode)."""

from __future__ import annotations

import ctypes
import ctypes.wintypes as w
import math
import os
import struct
import threading
import time
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Tuple

from .config_store import resource_path

# SimConnect constants (matching MSFS 2024 SDK SimConnect.h)
SIMCONNECT_UNUSED = 0xFFFFFFFF
SIMCONNECT_OBJECT_ID_USER = 0

SIMCONNECT_DATATYPE_INT32 = 1
SIMCONNECT_DATATYPE_FLOAT32 = 3
SIMCONNECT_DATATYPE_FLOAT64 = 4
SIMCONNECT_DATATYPE_STRING32 = 6
SIMCONNECT_DATATYPE_STRING64 = 7
SIMCONNECT_DATATYPE_STRING256 = 9

SIMCONNECT_PERIOD_NEVER = 0
SIMCONNECT_PERIOD_ONCE = 1
SIMCONNECT_PERIOD_SECOND = 4

SIMCONNECT_RECV_ID_EXCEPTION = 1
SIMCONNECT_RECV_ID_OPEN = 2
SIMCONNECT_RECV_ID_QUIT = 3
SIMCONNECT_RECV_ID_SIMOBJECT_DATA = 8
SIMCONNECT_RECV_ID_SIMOBJECT_DATA_BYTYPE = 9

SIMCONNECT_SIMOBJECT_TYPE_AIRCRAFT = 2


class SIMCONNECT_RECV(ctypes.Structure):
    _pack_ = 1
    _fields_ = [("dwSize", w.DWORD), ("dwVersion", w.DWORD), ("dwID", w.DWORD)]


class SIMCONNECT_RECV_EXCEPTION(ctypes.Structure):
    _pack_ = 1
    _fields_ = [
        ("dwSize", w.DWORD), ("dwVersion", w.DWORD), ("dwID", w.DWORD),
        ("dwException", w.DWORD), ("dwSendID", w.DWORD), ("dwIndex", w.DWORD),
    ]


class SIMCONNECT_RECV_OPEN(ctypes.Structure):
    _pack_ = 1
    _fields_ = [
        ("dwSize", w.DWORD), ("dwVersion", w.DWORD), ("dwID", w.DWORD),
        ("szApplicationName", ctypes.c_char * 256),
        ("dwApplicationVersionMajor", w.DWORD), ("dwApplicationVersionMinor", w.DWORD),
        ("dwApplicationBuildMajor", w.DWORD), ("dwApplicationBuildMinor", w.DWORD),
        ("dwSimConnectVersionMajor", w.DWORD), ("dwSimConnectVersionMinor", w.DWORD),
        ("dwSimConnectBuildMajor", w.DWORD), ("dwSimConnectBuildMinor", w.DWORD),
        ("dwReserved1", w.DWORD), ("dwReserved2", w.DWORD),
    ]


class SIMCONNECT_RECV_SIMOBJECT_DATA(ctypes.Structure):
    _pack_ = 1
    _fields_ = [
        ("dwSize", w.DWORD), ("dwVersion", w.DWORD), ("dwID", w.DWORD),
        ("dwRequestID", w.DWORD), ("dwObjectID", w.DWORD), ("dwDefineID", w.DWORD),
        ("dwFlags", w.DWORD), ("dwentrynumber", w.DWORD), ("dwoutof", w.DWORD),
        ("dwDefineCount", w.DWORD),
    ]


# Core telemetry SimVars (100% standard across MSFS 2020 & MSFS 2024)
CORE_SIMVARS: List[Tuple[str, Optional[str], int, str]] = [
    ("TITLE", None, SIMCONNECT_DATATYPE_STRING256, "title"),
    ("ATC ID", None, SIMCONNECT_DATATYPE_STRING32, "atc_id"),
    ("ATC AIRLINE", None, SIMCONNECT_DATATYPE_STRING64, "atc_airline"),
    ("ATC FLIGHT NUMBER", None, SIMCONNECT_DATATYPE_STRING32, "atc_flight"),
    ("ATC MODEL", None, SIMCONNECT_DATATYPE_STRING32, "atc_model"),
    ("ATC TYPE", None, SIMCONNECT_DATATYPE_STRING32, "atc_type"),
    ("ATC HEAVY", "Bool", SIMCONNECT_DATATYPE_INT32, "atc_heavy"),
    ("SIM ON GROUND", "Bool", SIMCONNECT_DATATYPE_FLOAT64, "on_ground"),
    ("PLANE LATITUDE", "Degrees", SIMCONNECT_DATATYPE_FLOAT64, "lat"),
    ("PLANE LONGITUDE", "Degrees", SIMCONNECT_DATATYPE_FLOAT64, "lon"),
    ("PLANE ALTITUDE", "Feet", SIMCONNECT_DATATYPE_FLOAT64, "alt_msl_ft"),
    ("INDICATED ALTITUDE", "Feet", SIMCONNECT_DATATYPE_FLOAT64, "alt_baro_ft"),
    ("PLANE ALT ABOVE GROUND", "Feet", SIMCONNECT_DATATYPE_FLOAT64, "alt_agl_ft"),
    ("PRESSURE ALTITUDE", "Feet", SIMCONNECT_DATATYPE_FLOAT64, "alt_press_ft"),
    ("VERTICAL SPEED", "Feet per minute", SIMCONNECT_DATATYPE_FLOAT64, "vs_fpm"),
    ("AIRSPEED INDICATED", "Knots", SIMCONNECT_DATATYPE_FLOAT64, "ias_kt"),
    ("AIRSPEED TRUE", "Knots", SIMCONNECT_DATATYPE_FLOAT64, "tas_kt"),
    ("AIRSPEED MACH", "Mach", SIMCONNECT_DATATYPE_FLOAT64, "mach"),
    ("GROUND VELOCITY", "Knots", SIMCONNECT_DATATYPE_FLOAT64, "gs_kt"),
    ("PLANE HEADING DEGREES TRUE", "Degrees", SIMCONNECT_DATATYPE_FLOAT64, "hdg_true"),
    ("PLANE HEADING DEGREES MAGNETIC", "Degrees", SIMCONNECT_DATATYPE_FLOAT64, "hdg_mag"),
    ("GPS GROUND TRUE TRACK", "Degrees", SIMCONNECT_DATATYPE_FLOAT64, "track_true"),
    ("GPS GROUND MAGNETIC TRACK", "Degrees", SIMCONNECT_DATATYPE_FLOAT64, "track_mag"),
    ("GEAR HANDLE POSITION", "Bool", SIMCONNECT_DATATYPE_FLOAT64, "gear_down"),
    ("FLAPS HANDLE INDEX", "Number", SIMCONNECT_DATATYPE_INT32, "flaps_idx"),
    ("TRANSPONDER CODE:1", "Bco16", SIMCONNECT_DATATYPE_INT32, "xpdr_bco16"),
    ("AMBIENT WIND VELOCITY", "Knots", SIMCONNECT_DATATYPE_FLOAT64, "wind_kt"),
    ("AMBIENT WIND DIRECTION", "Degrees", SIMCONNECT_DATATYPE_FLOAT64, "wind_dir"),
    ("AMBIENT TEMPERATURE", "Celsius", SIMCONNECT_DATATYPE_FLOAT64, "oat_c"),
    ("TOTAL AIR TEMPERATURE", "Celsius", SIMCONNECT_DATATYPE_FLOAT64, "tat_c"),
    ("BAROMETER PRESSURE", "Millibars", SIMCONNECT_DATATYPE_FLOAT64, "baro_hpa"),
    ("KOHLSMAN SETTING MB:1", "Millibars", SIMCONNECT_DATATYPE_FLOAT64, "qnh_set_hpa"),
    ("FUEL TOTAL QUANTITY WEIGHT", "Kilograms", SIMCONNECT_DATATYPE_FLOAT64, "fuel_kg"),
    ("TOTAL WEIGHT", "Kilograms", SIMCONNECT_DATATYPE_FLOAT64, "weight_kg"),
    ("COM ACTIVE FREQUENCY:1", "MHz", SIMCONNECT_DATATYPE_FLOAT64, "com1_mhz"),
    ("AUTOPILOT MASTER", "Bool", SIMCONNECT_DATATYPE_FLOAT64, "ap_master"),
    ("AUTOPILOT ALTITUDE LOCK VAR", "Feet", SIMCONNECT_DATATYPE_FLOAT64, "ap_alt_ft"),
    ("AUTOPILOT HEADING LOCK DIR", "Degrees", SIMCONNECT_DATATYPE_FLOAT64, "ap_hdg_deg"),
    ("AUTOPILOT AIRSPEED HOLD VAR", "Knots", SIMCONNECT_DATATYPE_FLOAT64, "ap_spd_kt"),
    ("ZULU TIME", "Seconds", SIMCONNECT_DATATYPE_FLOAT64, "zulu_sec"),
    ("LOCAL TIME", "Seconds", SIMCONNECT_DATATYPE_FLOAT64, "local_sec"),
    ("TIME ZONE OFFSET", "Seconds", SIMCONNECT_DATATYPE_FLOAT64, "tz_offset_sec"),
    ("ABSOLUTE TIME", "Seconds", SIMCONNECT_DATATYPE_FLOAT64, "abs_time_sec"),
    ("GENERAL ENG COMBUSTION:1", "Bool", SIMCONNECT_DATATYPE_FLOAT64, "eng1_on"),
    ("GENERAL ENG COMBUSTION:2", "Bool", SIMCONNECT_DATATYPE_FLOAT64, "eng2_on"),
    ("SIMULATION RATE", "Number", SIMCONNECT_DATATYPE_FLOAT64, "sim_rate"),
]

# Isolated GPS nav block (never risks failing CORE_SIMVARS if an addon/sim skips a GPS var)
GPS_SIMVARS: List[Tuple[str, Optional[str], int, str]] = [
    ("GPS IS ACTIVE FLIGHT PLAN", "Bool", SIMCONNECT_DATATYPE_FLOAT64, "gps_active"),
    ("GPS WP PREV ID", None, SIMCONNECT_DATATYPE_STRING32, "gps_prev_id"),
    ("GPS WP NEXT ID", None, SIMCONNECT_DATATYPE_STRING32, "gps_next_id"),
    ("GPS WP DISTANCE", "Nautical miles", SIMCONNECT_DATATYPE_FLOAT64, "gps_wp_dist_nm"),
    ("GPS WP ETE", "Seconds", SIMCONNECT_DATATYPE_FLOAT64, "gps_wp_ete_sec"),
    ("GPS FLIGHT PLAN WP INDEX", "Number", SIMCONNECT_DATATYPE_INT32, "gps_wp_idx"),
    ("GPS FLIGHT PLAN WP COUNT", "Number", SIMCONNECT_DATATYPE_INT32, "gps_wp_count"),
]

AI_SIMVARS: List[Tuple[str, Optional[str], int, str]] = [
    ("TITLE", None, SIMCONNECT_DATATYPE_STRING256, "title"),
    ("ATC ID", None, SIMCONNECT_DATATYPE_STRING32, "atc_id"),
    ("ATC AIRLINE", None, SIMCONNECT_DATATYPE_STRING64, "atc_airline"),
    ("ATC FLIGHT NUMBER", None, SIMCONNECT_DATATYPE_STRING32, "atc_flight"),
    ("ATC MODEL", None, SIMCONNECT_DATATYPE_STRING32, "atc_model"),
    ("PLANE LATITUDE", "Degrees", SIMCONNECT_DATATYPE_FLOAT64, "lat"),
    ("PLANE LONGITUDE", "Degrees", SIMCONNECT_DATATYPE_FLOAT64, "lon"),
    ("PLANE ALTITUDE", "Feet", SIMCONNECT_DATATYPE_FLOAT64, "alt_ft"),
    ("GROUND VELOCITY", "Knots", SIMCONNECT_DATATYPE_FLOAT64, "gs_kt"),
    ("PLANE HEADING DEGREES TRUE", "Degrees", SIMCONNECT_DATATYPE_FLOAT64, "hdg_true"),
    ("SIM ON GROUND", "Bool", SIMCONNECT_DATATYPE_FLOAT64, "on_ground"),
]


def _fmt_for(var_list: List[Tuple[str, Optional[str], int, str]]) -> Tuple[str, int]:
    dt_map = {
        SIMCONNECT_DATATYPE_STRING256: "256s",
        SIMCONNECT_DATATYPE_STRING64: "64s",
        SIMCONNECT_DATATYPE_STRING32: "32s",
        SIMCONNECT_DATATYPE_FLOAT64: "d",
        SIMCONNECT_DATATYPE_FLOAT32: "f",
        SIMCONNECT_DATATYPE_INT32: "i",
    }
    fmt = "<" + "".join(dt_map[dt] for _, _, dt, _ in var_list)
    return fmt, struct.calcsize(fmt)


CORE_FMT, CORE_SIZE = _fmt_for(CORE_SIMVARS)
GPS_FMT, GPS_SIZE = _fmt_for(GPS_SIMVARS)
AI_FMT, AI_SIZE = _fmt_for(AI_SIMVARS)


def _unpack(var_list: List[Tuple[str, Optional[str], int, str]], fmt: str, raw: bytes) -> Dict[str, Any]:
    vals = struct.unpack(fmt, raw)
    out: Dict[str, Any] = {}
    for (_, _, _, key), val in zip(var_list, vals):
        if isinstance(val, bytes):
            val = val.split(b"\x00", 1)[0].decode("utf-8", "ignore").strip()
        out[key] = val
    return out


def decode_bco16_xpdr(val: int) -> str:
    """Decode MSFS BCO16 transponder integer into 4-digit squawk code."""
    try:
        v = int(val) & 0xFFFF
        d0 = (v >> 12) & 0xF
        d1 = (v >> 8) & 0xF
        d2 = (v >> 4) & 0xF
        d3 = v & 0xF
        return f"{d0}{d1}{d2}{d3}"
    except Exception:
        return "2000"


@dataclass
class DemoState:
    active: bool = False
    scenario: str = "AFR19KZ"  # "AFR19KZ" (LFPG->LSZH) | "EK2" (EGLL->OMDB)
    started_at: float = 0.0
    sim_elapsed: float = 0.0


class SimConnectReader:
    """Thread-safe MSFS SimConnect telemetry reader with automatic watchdog and optional Demo mode."""

    DEF_CORE = 1
    DEF_GPS = 2
    DEF_AI = 3

    REQ_CORE = 1
    REQ_GPS = 2
    REQ_AI = 3

    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._dll_path = self._find_dll()
        self._dll = self._load_dll(self._dll_path) if self._dll_path else None
        self._handle = ctypes.c_void_p()
        self._connected = False
        self._sim_name = ""
        self._last_error = "" if self._dll else "SimConnect.dll introuvable"
        self._user_object_id = 0
        self._last_rx_ts = 0.0
        self._telemetry: Dict[str, Any] = {}
        self._gps: Dict[str, Any] = {}
        self._ai_raw: List[Dict[str, Any]] = []
        self._ai_snapshot: List[Dict[str, Any]] = []
        self._want_ai = False

        self._demo = DemoState()
        self._running = False
        self._thread: Optional[threading.Thread] = None

    @staticmethod
    def _find_dll() -> Optional[str]:
        candidates = [
            resource_path("data", "SimConnect.dll"),
            r"C:\MSFS 2024 SDK\SimConnect SDK\lib\SimConnect.dll",
            r"C:\Users\romai\AppData\Roaming\MSFS_AutoFPS\bin\SimConnect.dll",
        ]
        for p in candidates:
            if p and os.path.exists(p):
                return p
        return None

    @staticmethod
    def _load_dll(path: str) -> Optional[ctypes.WinDLL]:
        try:
            dll = ctypes.WinDLL(path)
            H, D, F, S = ctypes.c_void_p, w.DWORD, ctypes.c_float, ctypes.c_char_p
            HR = ctypes.c_long
            sigs = [
                ("SimConnect_Open", [ctypes.POINTER(H), S, H, D, H, D]),
                ("SimConnect_Close", [H]),
                ("SimConnect_GetNextDispatch", [H, ctypes.POINTER(ctypes.c_void_p), ctypes.POINTER(D)]),
                ("SimConnect_AddToDataDefinition", [H, D, S, S, ctypes.c_int, F, D]),
                ("SimConnect_RequestDataOnSimObject", [H, D, D, D, D, D, D, D, D]),
                ("SimConnect_RequestDataOnSimObjectType", [H, D, D, D, D]),
            ]
            for fn, args in sigs:
                f = getattr(dll, fn)
                f.argtypes = args
                f.restype = HR
            return dll
        except Exception:
            return None

    def start(self) -> None:
        if self._running:
            return
        self._running = True
        self._thread = threading.Thread(target=self._run_loop, name="SimConnectLoop", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._running = False
        if self._thread:
            self._thread.join(timeout=1.5)
        self._disconnect()

    def set_ai_enabled(self, enabled: bool) -> None:
        with self._lock:
            self._want_ai = bool(enabled)
            if not enabled:
                self._ai_snapshot = []

    def start_demo(self, scenario: str = "AFR19KZ") -> None:
        with self._lock:
            sc = str(scenario or "AFR19KZ").upper()
            if sc not in ("AFR19KZ", "EK2"):
                sc = "AFR19KZ"
            self._demo = DemoState(active=True, scenario=sc, started_at=time.time(), sim_elapsed=0.0)

    def stop_demo(self) -> None:
        with self._lock:
            self._demo.active = False

    def is_demo_active(self) -> bool:
        with self._lock:
            return bool(self._demo.active and not self._connected)

    def _connect(self) -> bool:
        if not self._dll:
            return False
        with self._lock:
            if self._connected and self._handle:
                return True
            h = ctypes.c_void_p()
            hr = self._dll.SimConnect_Open(ctypes.byref(h), b"SkyRadar24_Tracker", None, 0, None, 0)
            if hr != 0 or not h:
                self._connected = False
                self._last_error = f"En attente de MSFS ({hex(hr & 0xFFFFFFFF)})"
                return False

            self._handle = h
            self._connected = True
            self._last_error = ""
            self._last_rx_ts = time.time()

            for name, unit, dt, _ in CORE_SIMVARS:
                self._dll.SimConnect_AddToDataDefinition(
                    self._handle, self.DEF_CORE, name.encode("ascii"),
                    unit.encode("ascii") if unit else None, dt, 0.0, SIMCONNECT_UNUSED,
                )
            self._dll.SimConnect_RequestDataOnSimObject(
                self._handle, self.REQ_CORE, self.DEF_CORE,
                SIMCONNECT_OBJECT_ID_USER, SIMCONNECT_PERIOD_SECOND, 0, 0, 0, 0,
            )

            for name, unit, dt, _ in GPS_SIMVARS:
                self._dll.SimConnect_AddToDataDefinition(
                    self._handle, self.DEF_GPS, name.encode("ascii"),
                    unit.encode("ascii") if unit else None, dt, 0.0, SIMCONNECT_UNUSED,
                )
            self._dll.SimConnect_RequestDataOnSimObject(
                self._handle, self.REQ_GPS, self.DEF_GPS,
                SIMCONNECT_OBJECT_ID_USER, SIMCONNECT_PERIOD_SECOND, 0, 0, 0, 0,
            )

            for name, unit, dt, _ in AI_SIMVARS:
                self._dll.SimConnect_AddToDataDefinition(
                    self._handle, self.DEF_AI, name.encode("ascii"),
                    unit.encode("ascii") if unit else None, dt, 0.0, SIMCONNECT_UNUSED,
                )

            # Live sim automatically preempts demo mode
            self._demo.active = False
            return True

    def _disconnect(self) -> None:
        with self._lock:
            if self._handle and self._dll:
                try:
                    self._dll.SimConnect_Close(self._handle)
                except Exception:
                    pass
            self._handle = ctypes.c_void_p()
            self._connected = False
            self._sim_name = ""
            self._ai_snapshot = []
            self._ai_raw = []

    def _run_loop(self) -> None:
        last_connect_try = 0.0
        last_ai_poll = 0.0
        pData = ctypes.c_void_p()
        cbData = w.DWORD()

        while self._running:
            now = time.time()
            if not self._connected:
                if now - last_connect_try >= 3.0:
                    last_connect_try = now
                    self._connect()
                time.sleep(0.35)
                continue

            if now - last_ai_poll >= 3.5:
                last_ai_poll = now
                with self._lock:
                    if self._connected and self._handle and self._want_ai:
                        try:
                            self._dll.SimConnect_RequestDataOnSimObjectType(
                                self._handle, self.REQ_AI, self.DEF_AI, 120000, SIMCONNECT_SIMOBJECT_TYPE_AIRCRAFT
                            )
                        except Exception:
                            pass

            pumped = 0
            while pumped < 48:
                with self._lock:
                    if not self._connected or not self._handle:
                        break
                    hr = self._dll.SimConnect_GetNextDispatch(self._handle, ctypes.byref(pData), ctypes.byref(cbData))
                    if hr != 0:
                        break
                    self._handle_packet(pData.value, cbData.value)
                    pumped += 1

            time.sleep(0.15 if pumped == 0 else 0.03)

    def _handle_packet(self, ptr: int, size: int) -> None:
        if not ptr or size < ctypes.sizeof(SIMCONNECT_RECV):
            return
        hdr = SIMCONNECT_RECV.from_address(ptr)
        did = hdr.dwID

        if did == SIMCONNECT_RECV_ID_OPEN:
            op = SIMCONNECT_RECV_OPEN.from_address(ptr)
            self._sim_name = op.szApplicationName.split(b"\x00", 1)[0].decode("utf-8", "ignore").strip()
            self._last_rx_ts = time.time()
        elif did == SIMCONNECT_RECV_ID_QUIT:
            self._disconnect()
        elif did == SIMCONNECT_RECV_ID_EXCEPTION:
            ex = SIMCONNECT_RECV_EXCEPTION.from_address(ptr)
            self._last_error = f"SimConnect Ex {ex.dwException}"
        elif did == SIMCONNECT_RECV_ID_SIMOBJECT_DATA:
            sd = SIMCONNECT_RECV_SIMOBJECT_DATA.from_address(ptr)
            off = ctypes.sizeof(SIMCONNECT_RECV_SIMOBJECT_DATA)
            raw = ctypes.string_at(ptr + off, max(0, size - off))
            if sd.dwRequestID == self.REQ_CORE and len(raw) >= CORE_SIZE:
                self._user_object_id = sd.dwObjectID
                self._telemetry = _unpack(CORE_SIMVARS, CORE_FMT, raw[:CORE_SIZE])
                self._telemetry["xpdr"] = decode_bco16_xpdr(self._telemetry.get("xpdr_bco16", 0x2000))
                self._last_rx_ts = time.time()
            elif sd.dwRequestID == self.REQ_GPS and len(raw) >= GPS_SIZE:
                self._gps = _unpack(GPS_SIMVARS, GPS_FMT, raw[:GPS_SIZE])
        elif did == SIMCONNECT_RECV_ID_SIMOBJECT_DATA_BYTYPE:
            sd = SIMCONNECT_RECV_SIMOBJECT_DATA.from_address(ptr)
            off = ctypes.sizeof(SIMCONNECT_RECV_SIMOBJECT_DATA)
            raw = ctypes.string_at(ptr + off, max(0, size - off))
            if sd.dwRequestID == self.REQ_AI and len(raw) >= AI_SIZE:
                if sd.dwentrynumber <= 1:
                    self._ai_raw = []
                row = _unpack(AI_SIMVARS, AI_FMT, raw[:AI_SIZE])
                lat = float(row.get("lat") or 0.0)
                lon = float(row.get("lon") or 0.0)
                if sd.dwObjectID != self._user_object_id and (abs(lat) > 0.001 or abs(lon) > 0.001):
                    airline = row.get("atc_airline") or ""
                    flt = row.get("atc_flight") or ""
                    cs = (f"{airline[:3].upper()}{flt}" if airline and flt else (row.get("atc_id") or flt or "AI")).strip()
                    self._ai_raw.append({
                        "id": int(sd.dwObjectID),
                        "callsign": cs[:12],
                        "reg": row.get("atc_id") or "",
                        "title": row.get("title") or "",
                        "model": row.get("atc_model") or "",
                        "lat": round(lat, 5),
                        "lon": round(lon, 5),
                        "alt_ft": round(float(row.get("alt_ft") or 0.0)),
                        "gs_kt": round(float(row.get("gs_kt") or 0.0)),
                        "hdg": round(float(row.get("hdg_true") or 0.0), 1),
                        "on_ground": bool(float(row.get("on_ground") or 0.0) > 0.5),
                    })
                if sd.dwentrynumber >= sd.dwoutof:
                    self._ai_snapshot = list(self._ai_raw[:80])

    def _compute_demo_snapshot(self) -> Dict[str, Any]:
        """Generate realistic taxi -> rotation -> climb -> cruise -> descent -> approach demo telemetry."""
        elapsed = (time.time() - self._demo.started_at) * 6.0  # 6x smooth visual progression
        sc = self._demo.scenario

        if sc == "EK2":
            # EGLL (51.4775, -0.4614) -> OMDB (25.2528, 55.3644), Emirates A380-842
            waypoints = [
                (51.4712, -0.4638, 83, 12, 0, True),    # Taxi EGLL T3
                (51.4649, -0.4590, 83, 19, 0, True),    # Holding RWY 09R
                (51.4649, -0.4340, 120, 162, 1800, False),  # Takeoff roll & rotation
                (51.40, 0.25, 5800, 265, 2900, False),
                (51.05, 1.85, 16500, 355, 2600, False),
                (50.35, 4.45, 28500, 448, 1900, False),
                (48.80, 9.20, 37000, 492, 0, False),
                (44.20, 19.60, 39000, 504, 0, False),
                (38.10, 31.80, 39000, 512, 0, False),
                (31.20, 44.50, 39000, 505, -200, False),
                (26.60, 53.10, 14500, 340, -1800, False),
                (25.35, 55.10, 3100, 188, -800, False),
                (25.2528, 55.3644, 62, 16, 0, True),
            ]
            meta = {
                "title": "Airbus A380-842 Emirates A6-EOD",
                "atc_id": "A6-EOD",
                "atc_airline": "Emirates",
                "atc_flight": "2",
                "atc_model": "A388",
                "atc_type": "AIRBUS",
                "atc_heavy": 1,
                "xpdr": "4512",
                "fuel_kg": 76400.0,
                "weight_kg": 418900.0,
                "demo_origin": "EGLL",
                "demo_dest": "OMDB",
                "demo_callsign": "UAE2",
                "demo_flt": "EK2",
            }
            loop_dur = 210.0
        else:
            # AFR19KZ: LFPG (49.0097, 2.5479) -> LSZH (47.4647, 8.5492), Air France A220-300
            waypoints = [
                (49.0040, 2.5620, 390, 10, 0, True),     # Gate 2F taxi LFPG
                (49.0185, 2.5410, 390, 18, 0, True),     # RWY 08L line up
                (49.0205, 2.5820, 480, 154, 2100, False),# Rotation
                (48.88, 3.18, 5600, 258, 2800, False),   # Low climb yellow->green
                (48.55, 4.15, 16400, 362, 2400, False),  # Mid climb cyan
                (48.20, 5.45, 29000, 442, 600, False),   # Cruise blue (like screenshot 1!)
                (47.82, 7.12, 29000, 452, -400, False),  # Top of descent
                (47.55, 8.18, 8200, 275, -1650, False),  # Approach
                (47.48, 8.48, 2400, 165, -750, False),
                (47.4647, 8.5492, 1416, 15, 0, True),    # LSZH touchdown
            ]
            meta = {
                "title": "Airbus A220-300 Air France F-HOZI",
                "atc_id": "F-HOZI",
                "atc_airline": "Air France",
                "atc_flight": "1614",
                "atc_model": "BCS3",
                "atc_type": "AIRBUS",
                "atc_heavy": 0,
                "xpdr": "1000",
                "fuel_kg": 6840.0,
                "weight_kg": 54900.0,
                "demo_origin": "LFPG",
                "demo_dest": "LSZH",
                "demo_callsign": "AFR19KZ",
                "demo_flt": "AF1614",
            }
            loop_dur = 160.0

        t_mod = elapsed % loop_dur
        n_seg = len(waypoints) - 1
        pos = (t_mod / loop_dur) * n_seg
        idx = min(n_seg - 1, int(pos))
        frac = pos - idx
        p0, p1 = waypoints[idx], waypoints[idx + 1]
        lat = p0[0] + (p1[0] - p0[0]) * frac
        lon = p0[1] + (p1[1] - p0[1]) * frac
        alt = p0[2] + (p1[2] - p0[2]) * frac
        gs = p0[3] + (p1[3] - p0[3]) * frac
        vs = p0[4] + (p1[4] - p0[4]) * frac
        on_gnd = bool(p0[5] and p1[5]) if frac < 0.7 else bool(p1[5])

        # Bearing from p0 -> p1
        d_lon = math.radians(p1[1] - p0[1])
        la1, la2 = math.radians(p0[0]), math.radians(p1[0])
        y = math.sin(d_lon) * math.cos(la2)
        x = math.cos(la1) * math.sin(la2) - math.sin(la1) * math.cos(la2) * math.cos(d_lon)
        hdg = (math.degrees(math.atan2(y, x)) + 360.0) % 360.0

        mach = gs / 595.0 if alt > 15000 else 0.0
        ias = max(0.0, gs - (alt / 1000.0) * 5.6)
        now_utc = time.gmtime()
        zulu_s = now_utc.tm_hour * 3600 + now_utc.tm_min * 60 + now_utc.tm_sec

        telemetry = {
            **meta,
            "on_ground": 1.0 if on_gnd else 0.0,
            "lat": lat,
            "lon": lon,
            "alt_msl_ft": alt,
            "alt_baro_ft": alt,
            "alt_agl_ft": 0.0 if on_gnd else max(50.0, alt - 420.0),
            "alt_press_ft": alt,
            "vs_fpm": vs,
            "ias_kt": round(ias, 1),
            "tas_kt": round(gs * 0.96, 1),
            "mach": round(mach, 3),
            "gs_kt": round(gs, 1),
            "hdg_true": round(hdg, 1),
            "hdg_mag": round((hdg - 2.0) % 360.0, 1),
            "track_true": round(hdg, 1),
            "track_mag": round((hdg - 2.0) % 360.0, 1),
            "gear_down": 1.0 if (on_gnd or alt < 2800) else 0.0,
            "flaps_idx": 1 if (on_gnd or alt < 4000) else 0,
            "wind_kt": 34.0 if alt > 18000 else 6.0,
            "wind_dir": 285.0 if alt > 18000 else 40.0,
            "oat_c": round(12.0 - (alt / 1000.0) * 1.98, 1),
            "tat_c": round(14.0 - (alt / 1000.0) * 1.45, 1),
            "baro_hpa": 1036.0 if sc == "AFR19KZ" else 1018.0,
            "qnh_set_hpa": 1013.25 if alt > 6000 else 1036.0,
            "com1_mhz": 132.875,
            "ap_master": 0.0 if on_gnd else 1.0,
            "ap_alt_ft": 29000.0 if sc == "AFR19KZ" else 39000.0,
            "ap_hdg_deg": round(hdg),
            "ap_spd_kt": 280.0,
            "zulu_sec": zulu_s,
            "local_sec": (zulu_s + 3600) % 86400,
            "sim_rate": 1.0,
        }
        return {
            "connected": False,
            "demo": True,
            "demo_scenario": sc,
            "sim_name": f"Mode Démo ({sc})",
            "status_text": "DÉMO ACTIVE",
            "last_error": "",
            "telemetry": telemetry,
            "gps": {"gps_active": 1.0, "gps_prev_id": meta["demo_origin"], "gps_next_id": meta["demo_dest"], "gps_wp_dist_nm": 18.4, "gps_wp_ete_sec": 210},
            "ai_aircraft": [],
        }

    def snapshot(self) -> Dict[str, Any]:
        with self._lock:
            if self._demo.active:
                return self._compute_demo_snapshot()
            if self._connected and self._telemetry:
                return {
                    "connected": True,
                    "demo": False,
                    "demo_scenario": "",
                    "sim_name": self._sim_name or "MSFS 2024",
                    "status_text": "MSFS CONNECTÉ",
                    "last_error": self._last_error,
                    "telemetry": dict(self._telemetry),
                    "gps": dict(self._gps),
                    "ai_aircraft": list(self._ai_snapshot) if self._want_ai else [],
                }
            return {
                "connected": self._connected,
                "demo": False,
                "demo_scenario": "",
                "sim_name": self._sim_name,
                "status_text": "EN ATTENTE DE MSFS" if not self._connected else "MSFS PRÊT",
                "last_error": self._last_error,
                "telemetry": {},
                "gps": {},
                "ai_aircraft": [],
            }
