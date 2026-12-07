"""Live flight state correlator, 1Hz background trail/timer recorder, session persistence, and ETA engine."""

from __future__ import annotations

import datetime as dt
import json
import os
import re
import threading
import time
from typing import Any, Dict, List, Optional, Tuple

from .airports_and_weather import (
    AirportWeatherService,
    estimate_tz_offset_hours,
    haversine_nm,
    initial_bearing_deg,
)
from .config_store import ConfigStore, get_app_data_dir
from .flight_history import FlightHistoryStore
from .simbrief_and_airline import SimBriefService, resolve_aircraft_display, resolve_airline_name
from .simconnect_reader import SimConnectReader


def _extract_reg_from_title(title: str) -> str:
    m = re.search(r"\b([A-Z]{1,2}-[A-Z0-9]{3,5}|N[1-9][0-9A-Z]{1,4})\b", (title or "").upper())
    return m.group(1) if m else ""


def _airline_prefix_from_name(airline: str) -> str:
    up = (airline or "").strip().upper()
    if any(skip in up for skip in ("FLYBYWIRE", "FLY BY WIRE", "INIBUILDS", "DEFAULT", "ATCCOM")):
        return ""
    hints = {
        "AIR FRANCE": "AFR", "EMIRATES": "UAE", "AIR CARAIBES": "FWI", "AIR CARAÏBES": "FWI",
        "CORSAIR": "CRL", "FRENCH BEE": "FBU", "LUFTHANSA": "DLH", "SWISS": "SWR",
        "BRITISH AIRWAYS": "BAW", "KLM": "KLM", "EASYJET": "EZY", "RYANAIR": "RYR",
        "TRANSAVIA": "TVF", "VUELING": "VLG", "QATAR": "QTR", "ETIHAD": "ETD",
        "DELTA": "DAL", "UNITED": "UAL", "AMERICAN": "AAL", "VOLOTEA": "VOE",
        "EGYPTAIR": "MSR",
    }
    for k, v in hints.items():
        if k in up:
            return v
    letters = "".join(c for c in up if c.isalpha())
    return letters[:3]


def _normalize_icao_type(raw_model: str, title: str, ofp_icao: str) -> str:
    ofp_c = (ofp_icao or "").strip().upper()
    m = (raw_model or "").strip().upper()
    if m.startswith("ATCCOM.") or " " in m or len(m) > 5 or not m.isalnum():
        m = ""
    if not m and ofp_c:
        return ofp_c
    if m == "A380":
        return "A388"
    if m == "A350":
        return "A359"
    if m == "A330":
        return ofp_c or "A333"
    if m:
        return m
    t = (title or "").upper()
    for pat, code in [
        ("A380", "A388"), ("A350-1000", "A35K"), ("A350", "A359"),
        ("A330-900", "A339"), ("A330-300", "A333"), ("A330-200", "A332"),
        ("A320NEO", "A20N"), ("A320", "A320"), ("A321", "A321"), ("A220", "BCS3"),
        ("777-300", "B77W"), ("787-9", "B789"), ("747-8", "B748"), ("737-800", "B738"),
    ]:
        if pat in t:
            return code
    return "JET"


def _format_hhmm(epoch_s: int, tz_hours: float = 0.0) -> str:
    if not epoch_s or epoch_s < 100000:
        return "--:--"
    d = dt.datetime.fromtimestamp(epoch_s, tz=dt.timezone.utc) + dt.timedelta(hours=tz_hours)
    return d.strftime("%H:%M")


def _format_hms(sec: float) -> str:
    sec = max(0, int(round(sec)))
    hh, rem = divmod(sec, 3600)
    mm, ss = divmod(rem, 60)
    return f"{hh:02d}:{mm:02d}:{ss:02d}"


def _route_remaining_nm(
    lat: float,
    lon: float,
    waypoints: List[Dict[str, Any]],
    dest_ap: Optional[Dict[str, Any]],
) -> Optional[float]:
    """Compute remaining distance along ahead SimBrief waypoints -> destination when on route."""
    if not dest_ap:
        return None
    gc_dest = haversine_nm(lat, lon, dest_ap["lat"], dest_ap["lon"])
    if not waypoints or len(waypoints) < 2:
        return gc_dest

    # Find nearest waypoint that moves us toward destination (prefer first closest within 140 NM)
    best_idx = -1
    best_d = 99999.0
    for i, wp in enumerate(waypoints):
        d = haversine_nm(lat, lon, wp["lat"], wp["lon"])
        if d < best_d:
            best_d = d
            best_idx = i

    if best_idx < 0 or best_d > 140.0:
        return gc_dest

    # If best waypoint is actually behind us relative to next waypoint, advance by 1
    if best_idx + 1 < len(waypoints):
        nxt = waypoints[best_idx + 1]
        d_next = haversine_nm(lat, lon, nxt["lat"], nxt["lon"])
        d_leg = haversine_nm(waypoints[best_idx]["lat"], waypoints[best_idx]["lon"], nxt["lat"], nxt["lon"])
        if d_next <= max(d_leg, best_d):
            best_idx += 1

    total = haversine_nm(lat, lon, waypoints[best_idx]["lat"], waypoints[best_idx]["lon"])
    for i in range(best_idx, len(waypoints) - 1):
        w0, w1 = waypoints[i], waypoints[i + 1]
        total += haversine_nm(w0["lat"], w0["lon"], w1["lat"], w1["lon"])

    last_wp = waypoints[-1]
    if haversine_nm(last_wp["lat"], last_wp["lon"], dest_ap["lat"], dest_ap["lon"]) > 1.5:
        total += haversine_nm(last_wp["lat"], last_wp["lon"], dest_ap["lat"], dest_ap["lon"])

    return max(gc_dest * 0.98, total)


class FlightStateTracker:
    """Background 1Hz telemetry fusion, trail recorder, session recovery, and precise ETA/timers."""

    def __init__(
        self,
        config: ConfigStore,
        sim: SimConnectReader,
        airports: AirportWeatherService,
        simbrief: SimBriefService,
    ) -> None:
        self._lock = threading.RLock()
        self.config = config
        self.sim = sim
        self.airports = airports
        self.simbrief = simbrief

        self.trail: List[Dict[str, Any]] = []
        self._chart_points: List[Dict[str, Any]] = []
        self._last_point_ts = 0.0
        self._last_chart_ts = 0.0
        self._last_scenario = ""

        # Precise clock & flight phase timing
        self._flight_start_epoch: Optional[int] = None
        self._takeoff_epoch: Optional[int] = None
        self._saw_ground = False
        self._was_airborne = False
        self._joined_midflight = False
        self._sim_abs_prev: Optional[float] = None
        self._sim_abs_change_ts: float = 0.0
        self._sim_elapsed_sec: float = 0.0
        self._sim_paused = False
        self._gs_ema: Optional[float] = None

        self._detected_origin_icao = ""
        self._override: Dict[str, str] = {"origin": "", "dest": "", "callsign": ""}
        self._adsbdb_pending: set[str] = set()
        self._simbrief_last_bg = 0.0
        self._simbrief_bg_running = False
        self._last_on_ground = True
        self._max_alt_ft = 0.0
        self._flown_nm = 0.0

        self._session_path = os.path.join(get_app_data_dir(), "active_flight.json")
        self._last_session_save = 0.0
        self._restored_attempted = False
        self._cached_state: Optional[Dict[str, Any]] = None
        self._cached_state_ts: float = 0.0
        self._wp_hash: str = ""
        self._closed_standby: bool = False
        self._closed_pos: Optional[Tuple[float, float]] = None
        self._closed_gs: float = 0.0
        self._closed_ofp_sig: str = ""
        self._closed_saw_disconnect: bool = False
        self._manual_preview_ofp: bool = False
        self._running = False
        self._bg_thread: Optional[threading.Thread] = None

    @staticmethod
    def _ofp_sig(ofp: Optional[Dict[str, Any]]) -> str:
        if not ofp:
            return ""
        o = (ofp.get("origin") or {}).get("icao") or ""
        d = (ofp.get("destination") or {}).get("icao") or ""
        cs = ofp.get("callsign") or ""
        gen_ts = ofp.get("time_generated") or (ofp.get("times") or {}).get("sched_out") or ""
        return f"{o}>{d}:{cs}:{gen_ts}:{len(ofp.get('waypoints') or [])}"

    def _resume_from_standby(self) -> None:
        self._closed_standby = False
        self._closed_pos = None
        self._closed_gs = 0.0
        self._closed_ofp_sig = ""
        self._closed_saw_disconnect = False
        self._cached_state_ts = 0.0

    def _check_standby_resume(self, snap: Dict[str, Any], ofp: Optional[Dict[str, Any]]) -> bool:
        """Return True while tracker should remain in clean closed/standby waiting for next flight."""
        if not self._closed_standby:
            return False
        closed_persisted = str(self.config.get("closed_ofp_sig") or "")
        active_closed_sig = self._closed_ofp_sig or closed_persisted
        if ofp and self._ofp_sig(ofp) != active_closed_sig:
            if closed_persisted:
                self.config.update({"closed_ofp_sig": ""})
            self._resume_from_standby()
            return False
        is_conn = bool(snap.get("connected"))
        if not is_conn:
            self._closed_saw_disconnect = True
            return True
        if self._closed_saw_disconnect:
            self._resume_from_standby()
            return False
        tel = snap.get("telemetry") or {}
        if not tel:
            return True
        lat = float(tel.get("lat") or 0.0)
        lon = float(tel.get("lon") or 0.0)
        gs = float(tel.get("gs_kt") or 0.0)
        on_gnd = bool(float(tel.get("on_ground") or 0.0) > 0.5)
        alt_agl = float(tel.get("alt_agl_ft") or 0.0)
        if self._closed_pos is None:
            self._resume_from_standby()
            return False
        dist = haversine_nm(self._closed_pos[0], self._closed_pos[1], lat, lon)
        if dist > 2.5:
            self._resume_from_standby()
            return False
        if self._closed_gs < 10.0 and (gs >= 22.0 or dist > 0.6 or (not on_gnd and alt_agl > 100.0)):
            self._resume_from_standby()
            return False
        return True

    def start_background_recorder(self) -> None:
        """Keep recording telemetry, timers & trail at 1Hz even when window is minimized/in tray."""
        if self._running:
            return
        self._running = True
        self._bg_thread = threading.Thread(target=self._recorder_loop, name="FlightRecorder1Hz", daemon=True)
        self._bg_thread.start()

    def stop_background_recorder(self) -> None:
        self._running = False
        if self._bg_thread:
            self._bg_thread.join(timeout=1.5)
        self._save_session(force=True)

    def _recorder_loop(self) -> None:
        while self._running:
            try:
                snap = self.sim.snapshot()
                ofp = self.simbrief.get_cached_ofp()
                tel = snap.get("telemetry") or {}
                with self._lock:
                    in_standby = self._check_standby_resume(snap, ofp)
                    if not in_standby and tel:
                        mode_key = "live" if snap.get("connected") else "idle"
                        self._maybe_restore_session(tel)
                        self._record_point(tel, mode_key)
                if not in_standby and tel:
                    self._save_session(force=False)
            except Exception:
                pass
            time.sleep(1.0)

    def _maybe_restore_session(self, tel: Dict[str, Any]) -> None:
        if self._restored_attempted or self.trail:
            return
        self._restored_attempted = True
        if not os.path.exists(self._session_path):
            return
        try:
            with open(self._session_path, "r", encoding="utf-8") as f:
                saved = json.load(f)
            if time.time() - float(saved.get("saved_at", 0)) > 4 * 3600:
                return
            lat = float(tel.get("lat") or 0)
            lon = float(tel.get("lon") or 0)
            s_lat = float(saved.get("last_lat") or 0)
            s_lon = float(saved.get("last_lon") or 0)
            if haversine_nm(lat, lon, s_lat, s_lon) > 85.0:
                return
            # Restore valid ongoing flight session cleanly!
            self.trail = saved.get("trail") or []
            self._chart_points = saved.get("chart") or []
            self._flight_start_epoch = saved.get("flight_start_epoch")
            self._takeoff_epoch = saved.get("takeoff_epoch")
            self._saw_ground = bool(saved.get("saw_ground", False))
            self._was_airborne = bool(saved.get("was_airborne", False))
            self._joined_midflight = bool(saved.get("joined_midflight", False))
            self._sim_elapsed_sec = float(saved.get("sim_elapsed_sec") or 0.0)
            self._flown_nm = float(saved.get("flown_nm") or 0.0)
            self._detected_origin_icao = saved.get("detected_origin_icao") or ""
            if self.trail:
                self._last_point_ts = time.time()
        except Exception:
            pass

    def _save_session(self, force: bool = False) -> None:
        now = time.time()
        if not force and (now - self._last_session_save) < 8.0:
            return
        with self._lock:
            if not self.trail:
                return
            last_pt = self.trail[-1]
            payload = {
                "saved_at": now,
                "last_lat": last_pt["lat"],
                "last_lon": last_pt["lon"],
                "flight_start_epoch": self._flight_start_epoch,
                "takeoff_epoch": self._takeoff_epoch,
                "saw_ground": self._saw_ground,
                "was_airborne": self._was_airborne,
                "joined_midflight": self._joined_midflight,
                "sim_elapsed_sec": self._sim_elapsed_sec,
                "flown_nm": self._flown_nm,
                "detected_origin_icao": self._detected_origin_icao,
                "trail": self.trail[-12000:],
                "chart": self._chart_points[-240:],
            }
            self._last_session_save = now
        try:
            tmp = self._session_path + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(payload, f, separators=(",", ":"))
            os.replace(tmp, self._session_path)
        except Exception:
            pass

    def set_override(self, origin: str = "", dest: str = "", callsign: str = "") -> None:
        with self._lock:
            self._override = {
                "origin": (origin or "").strip().upper(),
                "dest": (dest or "").strip().upper(),
                "callsign": (callsign or "").strip().upper(),
            }
            if origin or dest or callsign:
                self._manual_preview_ofp = True
                self._resume_from_standby()
            self._cached_state_ts = 0.0

    def clear_override(self) -> None:
        with self._lock:
            self._override = {"origin": "", "dest": "", "callsign": ""}
            self._manual_preview_ofp = False
            self._cached_state_ts = 0.0

    def clear_trail(self) -> None:
        with self._lock:
            self.trail.clear()
            self._chart_points.clear()
            self._cached_state_ts = 0.0
            self._last_point_ts = 0.0
            self._last_chart_ts = 0.0
            self._flight_start_epoch = None
            self._takeoff_epoch = None
            self._saw_ground = False
            self._was_airborne = False
            self._joined_midflight = False
            self._sim_abs_prev = None
            self._sim_elapsed_sec = 0.0
            self._gs_ema = None
            self._detected_origin_icao = ""
            self._max_alt_ft = 0.0
            self._flown_nm = 0.0
            try:
                if os.path.exists(self._session_path):
                    os.remove(self._session_path)
            except Exception:
                pass

    def trigger_simbrief_refresh(self, force: bool = False) -> Optional[Dict[str, Any]]:
        sid = self.config.get("simbrief_id", "")
        if not sid:
            return None
        res = self.simbrief.fetch_ofp(sid, force=force)
        with self._lock:
            if force and res:
                self._manual_preview_ofp = True
                self.config.update({"closed_ofp_sig": ""})
                self._resume_from_standby()
            self._cached_state_ts = 0.0
        return res

    def _schedule_adsbdb(self, callsign: str) -> None:
        cs = "".join(c for c in (callsign or "").upper() if c.isalnum())
        if len(cs) < 4:
            return
        with self._lock:
            if cs in self._adsbdb_pending:
                return
            self._adsbdb_pending.add(cs)

        def _worker() -> None:
            try:
                self.simbrief.lookup_callsign_route(cs)
            finally:
                with self._lock:
                    self._adsbdb_pending.discard(cs)

        threading.Thread(target=_worker, daemon=True).start()

    def _maybe_refresh_simbrief_bg(self) -> None:
        now = time.time()
        sid = self.config.get("simbrief_id", "")
        if not sid or self._simbrief_bg_running:
            return
        # Fast 20s poll while parked/standby so new OFPs appear fast; relax to 180s in flight
        interval = 20.0 if (self._closed_standby or self._last_on_ground or not self._was_airborne) else 180.0
        if (now - self._simbrief_last_bg) < interval:
            return
        self._simbrief_last_bg = now
        self._simbrief_bg_running = True

        def _worker() -> None:
            try:
                old_sig = self._ofp_sig(self.simbrief.get_cached_ofp())
                new_ofp = self.simbrief.fetch_ofp(sid, force=False)
                new_sig = self._ofp_sig(new_ofp)
                if new_sig and new_sig != old_sig:
                    with self._lock:
                        closed_persisted = str(self.config.get("closed_ofp_sig") or "")
                        if closed_persisted and new_sig != closed_persisted:
                            self.config.update({"closed_ofp_sig": ""})
                        if self._closed_standby and new_sig != (self._closed_ofp_sig or closed_persisted):
                            self._resume_from_standby()
                        self._cached_state_ts = 0.0
            finally:
                self._simbrief_bg_running = False

        threading.Thread(target=_worker, name="SimBriefBgPoll", daemon=True).start()

    def _sim_utc_now(self, tel: Dict[str, Any], wall_utc: dt.datetime) -> Tuple[dt.datetime, bool]:
        """Return active simulator UTC clock if custom sim time differs > 5m, else synchronized UTC."""
        z_sec = tel.get("zulu_sec")
        if z_sec is None:
            return wall_utc, False
        try:
            z_sec_f = float(z_sec) % 86400.0
            sim_dt = dt.datetime.combine(wall_utc.date(), dt.time(0, 0), tzinfo=dt.timezone.utc) + dt.timedelta(seconds=z_sec_f)
            diff = (sim_dt - wall_utc).total_seconds()
            if diff > 43200:
                sim_dt -= dt.timedelta(days=1)
            elif diff < -43200:
                sim_dt += dt.timedelta(days=1)
            is_custom = abs((sim_dt - wall_utc).total_seconds()) > 300.0
            return (sim_dt if is_custom else wall_utc), is_custom
        except Exception:
            return wall_utc, False

    def _detect_phase(self, tel: Dict[str, Any]) -> str:
        if not tel:
            return "STANDBY"
        on_gnd = float(tel.get("on_ground") or 0.0) > 0.5
        gs = float(tel.get("gs_kt") or 0.0)
        vs = float(tel.get("vs_fpm") or 0.0)
        alt_agl = float(tel.get("alt_agl_ft") or 0.0)
        if on_gnd:
            if gs < 2.0:
                return "AU SOL / PARKING" if not self._was_airborne else "ARRIVÉ AU PARKING"
            if gs >= 45.0:
                return "ROULAGE DÉCOLLAGE" if not self._was_airborne else "DÉCÉLÉRATION"
            return "ROULAGE DÉPART" if not self._was_airborne else "ROULAGE ARRIVÉE"
        if alt_agl < 1800 and vs > 300:
            return "DÉCOLLAGE / MONTÉE INIT."
        if alt_agl < 2500 and vs < -250:
            return "APPROCHE FINALE"
        if vs >= 300:
            return "MONTÉE"
        if vs <= -350:
            return "DESCENTE"
        return "CROISIÈRE"

    def _record_point(self, tel: Dict[str, Any], mode_key: str) -> None:
        lat = float(tel.get("lat") or 0.0)
        lon = float(tel.get("lon") or 0.0)
        if abs(lat) < 0.001 and abs(lon) < 0.001:
            return
        alt_ft = float(tel.get("alt_msl_ft") or 0.0)
        alt_agl = float(tel.get("alt_agl_ft") or 0.0)
        gs = float(tel.get("gs_kt") or 0.0)
        vs = float(tel.get("vs_fpm") or 0.0)
        hdg = float(tel.get("track_true") or tel.get("hdg_true") or 0.0)
        on_gnd = bool(float(tel.get("on_ground") or 0.0) > 0.5)
        self._last_on_ground = on_gnd
        eng_on = bool(float(tel.get("eng1_on") or 0.0) > 0.5 or float(tel.get("eng2_on") or 0.0) > 0.5)
        now = time.time()
        sim_utc, _ = self._sim_utc_now(tel, dt.datetime.now(dt.timezone.utc))
        sim_epoch = int(sim_utc.timestamp())

        if mode_key != self._last_scenario:
            if self._last_scenario:
                self.clear_trail()
            self._last_scenario = mode_key

        # Teleport reset
        if self.trail:
            prev = self.trail[-1]
            if haversine_nm(prev["lat"], prev["lon"], lat, lon) > 25.0:
                self.clear_trail()

        # Advance simulator elapsed timer cleanly using ABSOLUTE TIME (handles pause & SimRate!)
        abs_t = tel.get("abs_time_sec")
        dt_sim = 0.0
        if abs_t is not None:
            abs_f = float(abs_t)
            if self._sim_abs_prev is not None:
                delta = abs_f - self._sim_abs_prev
                if delta == 0:
                    if self._sim_abs_change_ts > 0 and (now - self._sim_abs_change_ts) >= 3.5:
                        self._sim_paused = True
                elif 0.0 < delta <= 30.0:
                    dt_sim = delta
                    self._sim_paused = False
                    self._sim_abs_change_ts = now
            else:
                self._sim_abs_change_ts = now
            self._sim_abs_prev = abs_f
        elif not self._sim_paused and self._last_point_ts > 0:
            dt_sim = min(5.0, max(0.0, now - self._last_point_ts))

        if on_gnd:
            self._saw_ground = True

        # Detect start of flight & exact takeoff
        if self._flight_start_epoch is None and (gs > 2.0 or eng_on or not on_gnd):
            self._flight_start_epoch = sim_epoch
            if not on_gnd and not self._saw_ground:
                self._joined_midflight = True

        if not on_gnd and alt_agl > 25.0:
            self._was_airborne = True
            self._max_alt_ft = max(self._max_alt_ft, alt_ft)
            if self._takeoff_epoch is None and self._saw_ground:
                self._takeoff_epoch = sim_epoch
                self._joined_midflight = False
                self._sim_elapsed_sec = 0.0  # start airborne clock cleanly at liftoff!

        if (self._was_airborne or self._flight_start_epoch is not None) and dt_sim > 0:
            self._sim_elapsed_sec += dt_sim

        if not on_gnd and gs > 125.0:
            self._gs_ema = gs if self._gs_ema is None else (0.88 * self._gs_ema + 0.12 * gs)

        # Adaptive breadcrumb spacing
        should_add = False
        if not self.trail:
            should_add = True
        else:
            prev = self.trail[-1]
            dt_prev = now - self._last_point_ts
            dist = haversine_nm(prev["lat"], prev["lon"], lat, lon)
            hdg_diff = abs(((hdg - prev["hdg"] + 180) % 360) - 180)
            alt_diff = abs(alt_ft - prev["alt"])
            if on_gnd and (dist >= 0.015 or dt_prev >= 1.5) and (gs >= 1.5 or not self.trail):
                should_add = True
            elif not on_gnd and (alt_diff >= 120 or hdg_diff >= 4.0 or dist >= 0.35 or dt_prev >= 4.0):
                should_add = True

        if should_add:
            if self.trail:
                d_step = haversine_nm(self.trail[-1]["lat"], self.trail[-1]["lon"], lat, lon)
                if d_step < 15.0:
                    self._flown_nm += d_step
            self.trail.append({
                "lat": round(lat, 5),
                "lon": round(lon, 5),
                "alt": round(alt_ft),
                "gs": round(gs),
                "vs": round(vs),
                "hdg": round(hdg, 1),
                "gnd": on_gnd,
                "ts": sim_epoch,
            })
            self._last_point_ts = now
            if len(self.trail) > 12000:
                # Preserve dense takeoff (first 350) & recent points (last 4000); thin middle cruise by 2x
                mid = self.trail[350:-4000:2]
                self.trail = self.trail[:350] + mid + self.trail[-4000:]

        if now - self._last_chart_ts >= 3.0 and (gs > 1.0 or not on_gnd or not self._chart_points):
            t_min = round(self._sim_elapsed_sec / 60.0, 2)
            self._chart_points.append({
                "t": t_min,
                "alt": max(0, round(alt_ft)),
                "gs": max(0, round(gs)),
                "vs": round(vs),
            })
            self._last_chart_ts = now
            if len(self._chart_points) > 240:
                self._chart_points = self._chart_points[::2]

    def build_state(self, force: bool = False) -> Dict[str, Any]:
        self._maybe_refresh_simbrief_bg()
        now = time.time()
        with self._lock:
            if not force and self._cached_state is not None and (now - self._cached_state_ts) < 0.85:
                return self._cached_state

        snap = self.sim.snapshot()
        ofp = self.simbrief.get_cached_ofp()
        cfg = self.config.get_all()
        wall_utc = dt.datetime.now(dt.timezone.utc)

        with self._lock:
            tel = snap.get("telemetry") or {}
            has_override = bool(self._override["origin"] or self._override["dest"] or self._override["callsign"])
            # Stay cleanly in MSFS standby (map only, no stale London->Dubai) when offline unless user explicitly previewed OFP
            show_standby = (
                self._check_standby_resume(snap, ofp)
                or (not tel and not has_override and not self._manual_preview_ofp and not self.trail)
            )
            if show_standby:
                standby_dict = {
                    "timestamp": now,
                    "utc_str": wall_utc.strftime("%H:%M UTC"),
                    "sim": {
                        "connected": bool(snap.get("connected")),
                        "standby": True,
                        "sim_name": snap.get("sim_name") or "",
                        "status_text": "MSFS CONNECTÉ" if snap.get("connected") else "MSFS DÉCONNECTÉ",
                        "last_error": "",
                        "sim_rate": 1.0,
                        "paused": False,
                        "was_airborne": False,
                        "flight_ready_to_close": False,
                        "landed": False,
                    },
                    "aircraft": {
                        "has_position": False, "lat": 0.0, "lon": 0.0,
                        "callsign": "", "flight_number": "", "airline": "",
                        "icao_type": "", "type_name": "", "reg": "",
                        "heavy": False, "xpdr": "2000", "phase": "EN ATTENTE",
                        "on_ground": True, "alt_baro_ft": 0, "alt_gps_ft": 0, "alt_agl_ft": 0,
                        "flight_level": "0 ft", "vs_fpm": 0, "gs_kt": 0, "gs_kmh": 0,
                        "ias_kt": 0, "tas_kt": 0, "mach": 0.0, "hdg_true": 0.0, "hdg_mag": 0.0, "track": 0.0,
                        "wind_dir": 0, "wind_kt": 0, "oat_c": None, "qnh_hpa": None, "fuel_kg": None, "weight_kg": None,
                        "ap_master": False, "ap_alt_ft": 0, "gps_next_id": "", "gps_wp_dist_nm": None,
                    },
                    "route": {
                        "origin": None, "destination": None, "alternate": None,
                        "origin_rwy": "", "dest_rwy": "",
                        "dist_total_nm": None, "dist_flown_nm": None, "dist_rem_nm": None,
                        "progress_pct": 0.0, "elapsed_str": "00:00:00", "rem_str": "--:--:--",
                        "times": {
                            "sched_out": "--:--", "actual_out": "--:--",
                            "sched_in": "--:--", "est_in": "--:--",
                            "orig_tz": "UTC", "dest_tz": "UTC", "actual_estimated": False,
                        },
                        "waypoints": [], "wp_sig": "standby",
                        "meta": {}, "override_active": False, "simbrief_ready": False,
                    },
                    "trail": [],
                    "chart": [],
                    "ai_aircraft": [],
                    "config": cfg,
                }
                self._cached_state = standby_dict
                self._cached_state_ts = now
                return standby_dict

            gps = snap.get("gps") or {}
            is_connected = bool(snap.get("connected"))

            if tel:
                self._maybe_restore_session(tel)
                self._record_point(tel, "live" if is_connected else "idle")

            sim_utc, is_custom_time = self._sim_utc_now(tel, wall_utc) if tel else (wall_utc, False)
            sim_epoch_now = int(sim_utc.timestamp())

            sim_airline = (tel.get("atc_airline") or "").strip()
            sim_flt = (tel.get("atc_flight") or "").strip()
            sim_id = (tel.get("atc_id") or "").strip().upper()
            sim_model = (tel.get("atc_model") or "").strip().upper()
            sim_title = (tel.get("title") or "").strip()

            ovr_cs = self._override["callsign"]
            raw_cs = ovr_cs
            if not raw_cs and (sim_airline or sim_flt):
                if sim_flt and any(c.isalpha() for c in sim_flt):
                    raw_cs = sim_flt.upper()
                else:
                    pref = _airline_prefix_from_name(sim_airline)
                    raw_cs = f"{pref}{sim_flt}" if (pref and sim_flt) else (sim_flt or sim_airline[:6])

            ofp_matches = False
            closed_sig = str(self.config.get("closed_ofp_sig") or "")
            if ofp and self._ofp_sig(ofp) != closed_sig:
                orig_ap_ofp = ofp.get("origin") or {}
                if not tel:
                    ofp_matches = bool(self._manual_preview_ofp)
                else:
                    lat = float(tel.get("lat") or 0.0)
                    lon = float(tel.get("lon") or 0.0)
                    ofp_cs = (ofp.get("callsign") or "").upper()
                    ofp_fn = (ofp.get("flight_number") or "").upper()
                    d_orig = haversine_nm(lat, lon, orig_ap_ofp.get("lat", 0), orig_ap_ofp.get("lon", 0)) if orig_ap_ofp.get("icao") else 9999.0
                    d_dest = haversine_nm(lat, lon, (ofp.get("destination") or {}).get("lat", 0), (ofp.get("destination") or {}).get("lon", 0))
                    trail0 = self.trail[0] if self.trail else None
                    d_trail0_orig = (
                        haversine_nm(trail0["lat"], trail0["lon"], orig_ap_ofp.get("lat", 0), orig_ap_ofp.get("lon", 0))
                        if (trail0 and orig_ap_ofp.get("icao"))
                        else 9999.0
                    )
                    if raw_cs and (raw_cs.upper() == ofp_cs or raw_cs.upper() == ofp_fn):
                        ofp_matches = True
                    elif d_orig <= 40.0 or d_trail0_orig <= 40.0:
                        # Aircraft is parked at or departed from SimBrief origin (overrides baked livery callsigns)
                        ofp_matches = True
                    elif d_orig < 150.0 or (self._was_airborne and d_dest < 150.0) or self._was_airborne:
                        # Enroute / joined midflight: keep callsign compatibility check to ignore stale yesterday OFPs
                        ofp_matches = not raw_cs or (raw_cs[:3] == ofp_cs[:3]) or (len(ofp_fn) >= 2 and raw_cs[:2] == ofp_fn[:2])
                    elif not raw_cs and not self._override["origin"] and not self._override["dest"]:
                        near = self.airports.find_nearest(lat, lon, max_nm=18.0)
                        if not near or near["icao"] == orig_ap_ofp.get("icao"):
                            ofp_matches = True

            if ofp_matches and ofp and not ovr_cs:
                callsign = ofp.get("callsign") or raw_cs or sim_id or "SIM001"
                flight_num = ofp.get("flight_number") or callsign
                airline_name = ofp.get("airline_name") or resolve_airline_name(sim_airline, callsign)
            else:
                callsign = (ovr_cs or raw_cs or sim_id or "SKYSIM").upper()
                flight_num = callsign
                airline_name = resolve_airline_name(sim_airline, callsign)

            ofp_reg = ((ofp.get("aircraft") or {}).get("reg") or "").strip().upper() if (ofp_matches and ofp) else ""
            title_reg = _extract_reg_from_title(sim_title)
            # SimBrief airframe or livery title registration overrides baked MSFS default tail numbers (e.g. D-AIML)
            reg = ofp_reg or title_reg or sim_id
            ofp_ac_icao = ((ofp.get("aircraft") or {}).get("icao") if ofp_matches and ofp else "") or ""
            acft_icao = _normalize_icao_type(sim_model, sim_title, ofp_ac_icao)
            acft_name = resolve_aircraft_display(acft_icao, sim_title)
            if (not acft_name or acft_name == "Aircraft") and ofp_matches and ofp:
                acft_name = (ofp.get("aircraft") or {}).get("name") or acft_icao or "Aircraft"

            adsb_route = None
            if callsign and callsign not in ("SKYSIM", "SIM001") and not (ofp_matches and ofp):
                with self.simbrief._lock:
                    cs_clean = "".join(c for c in callsign.upper() if c.isalnum())
                    if cs_clean in self.simbrief._callsign_cache:
                        adsb_route = self.simbrief._callsign_cache[cs_clean]
                    else:
                        self._schedule_adsbdb(cs_clean)
                if adsb_route and adsb_route.get("airline_name"):
                    airline_name = adsb_route["airline_name"]

            orig_icao = ""
            dest_icao = ""
            altn_icao = ""
            waypoints: List[Dict[str, Any]] = []
            plan_rwy_dep = ""
            plan_rwy_arr = ""
            times_block: Dict[str, Any] = {
                "sched_out": "--:--", "actual_out": "--:--",
                "sched_in": "--:--", "est_in": "--:--",
                "orig_tz": "UTC", "dest_tz": "UTC",
                "actual_estimated": False,
            }
            ofp_meta: Dict[str, Any] = {}

            on_gnd_now = bool(float(tel.get("on_ground") or 0.0) > 0.5) if tel else False
            if tel:
                self._last_on_ground = on_gnd_now
            alt_agl_now = float(tel.get("alt_agl_ft") or 0.0) if tel else 99999.0
            if adsb_route and tel and (on_gnd_now or alt_agl_now < 1500.0) and not self._was_airborne:
                adsb_orig_ap = self.airports.get_airport(adsb_route.get("origin_icao") or "")
                if adsb_orig_ap and haversine_nm(float(tel.get("lat") or 0.0), float(tel.get("lon") or 0.0), adsb_orig_ap["lat"], adsb_orig_ap["lon"]) > 35.0:
                    adsb_route = None

            if self._override["origin"] or self._override["dest"]:
                orig_icao = self._override["origin"]
                dest_icao = self._override["dest"]
                ofp_meta = {"source": "Manuel"}
            elif ofp_matches and ofp:
                orig_icao = (ofp.get("origin") or {}).get("icao") or ""
                dest_icao = (ofp.get("destination") or {}).get("icao") or ""
                altn_icao = (ofp.get("alternate") or {}).get("icao") or ""
                plan_rwy_dep = (ofp.get("origin") or {}).get("plan_rwy") or ""
                plan_rwy_arr = (ofp.get("destination") or {}).get("plan_rwy") or ""
                waypoints = ofp.get("waypoints") or []
                ofp_meta = {
                    "source": "SimBrief OFP",
                    "airac": ofp.get("airac") or "",
                    "cruise_ft": ofp.get("initial_alt_ft") or 0,
                    "cost_index": ofp.get("cost_index") or "",
                    "route_str": ofp.get("route_str") or "",
                }
            elif adsb_route:
                orig_icao = adsb_route.get("origin_icao") or ""
                dest_icao = adsb_route.get("dest_icao") or ""
                ofp_meta = {"source": "Callsign Auto"}

            if not orig_icao and tel and (on_gnd_now or alt_agl_now < 1500.0):
                if self._detected_origin_icao:
                    orig_icao = self._detected_origin_icao
                else:
                    near = self.airports.find_nearest(float(tel.get("lat") or 0), float(tel.get("lon") or 0), max_nm=25.0)
                    if near:
                        orig_icao = near["icao"]
                        self._detected_origin_icao = orig_icao

            if not dest_icao and gps.get("gps_active"):
                nxt = (gps.get("gps_next_id") or "").strip().upper()
                if len(nxt) == 4 and self.airports.get_airport(nxt):
                    dest_icao = nxt

            orig_ap = self.airports.get_airport(orig_icao) if orig_icao else None
            dest_ap = self.airports.get_airport(dest_icao) if dest_icao else None
            altn_ap = self.airports.get_airport(altn_icao) if altn_icao else None

            # Progress, Route-aware Distances & Precise Elapsed / ETE / ETA
            dist_total_nm: Optional[float] = None
            dist_flown_nm: Optional[float] = round(self._flown_nm, 1) if self._flown_nm > 0 else None
            dist_rem_nm: Optional[float] = None
            progress_pct: float = 0.0
            elapsed_str = "00:00:00"
            rem_str = "--:--:--"

            lat = float(tel.get("lat") or 0.0) if tel else (orig_ap["lat"] if orig_ap else 48.8566)
            lon = float(tel.get("lon") or 0.0) if tel else (orig_ap["lon"] if orig_ap else 2.3522)
            gs_kt = float(tel.get("gs_kt") or 0.0)

            if orig_ap and dest_ap:
                dist_gc_total = haversine_nm(orig_ap["lat"], orig_ap["lon"], dest_ap["lat"], dest_ap["lon"])
                dist_total_nm = round(dist_gc_total, 1)
                if tel:
                    rem_route = _route_remaining_nm(lat, lon, waypoints, dest_ap)
                    dist_rem_nm = round(rem_route if rem_route is not None else haversine_nm(lat, lon, dest_ap["lat"], dest_ap["lon"]), 1)
                    d_from_orig = round(haversine_nm(orig_ap["lat"], orig_ap["lon"], lat, lon), 1)
                    if dist_flown_nm is None or d_from_orig > dist_flown_nm:
                        dist_flown_nm = d_from_orig
                    if dist_gc_total > 1.0:
                        d_gc_rem = haversine_nm(lat, lon, dest_ap["lat"], dest_ap["lon"])
                        progress_pct = max(0.0, min(100.0, ((dist_gc_total - d_gc_rem) / dist_gc_total) * 100.0))

                o_tz = estimate_tz_offset_hours(orig_ap.get("tz", ""), orig_ap["lon"], sim_utc)
                d_tz = estimate_tz_offset_hours(dest_ap.get("tz", ""), dest_ap["lon"], sim_utc)
                times_block["orig_tz"] = f"UTC{'+' if o_tz >= 0 else ''}{int(o_tz)}" if o_tz == int(o_tz) else f"UTC{o_tz:+.1f}"
                times_block["dest_tz"] = f"UTC{'+' if d_tz >= 0 else ''}{int(d_tz)}" if d_tz == int(d_tz) else f"UTC{d_tz:+.1f}"

                ofp_ete_sec = 0
                if ofp_matches and ofp and ofp.get("times"):
                    tm = ofp["times"]
                    ofp_ete_sec = int(tm.get("est_ete_sec") or tm.get("sched_ete_sec") or 0)
                    times_block["sched_out"] = _format_hhmm(tm.get("sched_out", 0), o_tz)
                    times_block["sched_in"] = _format_hhmm(tm.get("sched_in", 0), d_tz)

                # Observed Takeoff vs Mid-Flight Estimate
                if self._takeoff_epoch:
                    times_block["actual_out"] = _format_hhmm(self._takeoff_epoch, o_tz)
                    elapsed_s = self._sim_elapsed_sec
                    elapsed_str = _format_hms(elapsed_s)
                elif self._joined_midflight and progress_pct > 2.0:
                    # Launched mid-flight without prior saved session: estimate cleanly from OFP or 440 kt cruise
                    est_total_s = float(ofp_ete_sec) if ofp_ete_sec > 600 else ((dist_total_nm / 440.0) * 3600.0)
                    est_elapsed_s = (progress_pct / 100.0) * est_total_s + self._sim_elapsed_sec
                    elapsed_str = "~" + _format_hms(est_elapsed_s)
                    times_block["actual_out"] = "~" + _format_hhmm(int(sim_epoch_now - est_elapsed_s), o_tz)
                    times_block["actual_estimated"] = True
                elif self._flight_start_epoch:
                    times_block["actual_out"] = _format_hhmm(self._flight_start_epoch, o_tz)
                    elapsed_str = _format_hms(self._sim_elapsed_sec)

                # Precise ETA & Remaining Countdown
                if dist_rem_nm is not None:
                    planned_gs = (dist_total_nm / (ofp_ete_sec / 3600.0)) if (ofp_ete_sec > 600 and dist_total_nm) else 440.0
                    cur_gs = self._gs_ema or gs_kt
                    if on_gnd_now or (alt_agl_now < 16000 and cur_gs < 310.0 and dist_rem_nm > 120.0):
                        eff_spd = 0.72 * planned_gs + 0.28 * max(180.0, cur_gs)
                    elif cur_gs >= 120.0:
                        eff_spd = 0.85 * cur_gs + 0.15 * planned_gs
                    else:
                        eff_spd = planned_gs

                    rem_sec = (dist_rem_nm / max(90.0, eff_spd)) * 3600.0
                    rem_str = _format_hms(rem_sec)
                    times_block["est_in"] = _format_hhmm(int(sim_epoch_now + rem_sec), d_tz)
            elif self._sim_elapsed_sec > 0:
                elapsed_str = _format_hms(self._sim_elapsed_sec)

            phase = self._detect_phase(tel) if tel else ("PLAN PRÊT" if ofp else "EN ATTENTE")

            alt_baro = round(float(tel.get("alt_baro_ft") or tel.get("alt_msl_ft") or 0.0)) if tel else 0
            alt_gps = round(float(tel.get("alt_msl_ft") or 0.0)) if tel else 0
            alt_agl = max(0, round(float(tel.get("alt_agl_ft") or 0.0))) if tel else 0
            vs_fpm = round(float(tel.get("vs_fpm") or 0.0)) if tel else 0
            ias_kt = round(float(tel.get("ias_kt") or 0.0)) if tel else 0
            tas_kt = round(float(tel.get("tas_kt") or 0.0)) if tel else 0
            gs_r = round(gs_kt) if tel else 0
            mach = round(float(tel.get("mach") or 0.0), 3) if tel else 0.0
            hdg_true = round(float(tel.get("hdg_true") or 0.0), 1) if tel else 0.0
            hdg_mag = round(float(tel.get("hdg_mag") or 0.0), 1) if tel else 0.0
            trk_true = round(float(tel.get("track_true") or hdg_true), 1) if tel else 0.0

            aircraft_obj = {
                "has_position": bool(tel),
                "lat": round(lat, 6),
                "lon": round(lon, 6),
                "callsign": callsign,
                "flight_number": flight_num,
                "airline": airline_name,
                "icao_type": acft_icao or "JET",
                "type_name": acft_name,
                "reg": reg,
                "heavy": bool(tel.get("atc_heavy")) if tel else False,
                "xpdr": tel.get("xpdr") or "2000",
                "phase": phase,
                "on_ground": on_gnd_now,
                "alt_baro_ft": alt_baro,
                "alt_gps_ft": alt_gps,
                "alt_agl_ft": alt_agl,
                "flight_level": f"FL{round(alt_baro / 100):03d}" if alt_baro >= 5000 else f"{alt_baro:,} ft",
                "vs_fpm": vs_fpm,
                "gs_kt": gs_r,
                "gs_kmh": round(gs_r * 1.852),
                "ias_kt": ias_kt,
                "tas_kt": tas_kt,
                "mach": mach,
                "hdg_true": hdg_true,
                "hdg_mag": hdg_mag,
                "track": trk_true,
                "wind_dir": round(float(tel.get("wind_dir") or 0.0)) if tel else 0,
                "wind_kt": round(float(tel.get("wind_kt") or 0.0)) if tel else 0,
                "oat_c": round(float(tel.get("oat_c") or 0.0), 1) if tel else None,
                "qnh_hpa": round(float(tel.get("qnh_set_hpa") or tel.get("baro_hpa") or 1013.2)) if tel else None,
                "fuel_kg": round(float(tel.get("fuel_kg") or 0.0)) if tel else None,
                "weight_kg": round(float(tel.get("weight_kg") or 0.0)) if tel else None,
                "ap_master": bool(float(tel.get("ap_master") or 0.0) > 0.5) if tel else False,
                "ap_alt_ft": round(float(tel.get("ap_alt_ft") or 0.0)) if tel else 0,
                "gps_next_id": (gps.get("gps_next_id") or "").strip(),
                "gps_wp_dist_nm": round(float(gps.get("gps_wp_dist_nm") or 0.0), 1) if gps.get("gps_active") else None,
            }

            wp_sig = f"{orig_icao}>{dest_icao}:{len(waypoints)}"
            state_dict = {
                "timestamp": now,
                "utc_str": sim_utc.strftime("%H:%M UTC") + (" (SIM)" if is_custom_time else ""),
                "sim": {
                    "connected": is_connected,
                    "sim_name": snap.get("sim_name") or "",
                    "status_text": "MSFS CONNECTÉ" if is_connected else "MSFS DÉCONNECTÉ",
                    "last_error": snap.get("last_error") or "",
                    "sim_rate": round(float(tel.get("sim_rate") or 1.0), 1) if tel else 1.0,
                    "paused": self._sim_paused,
                    "was_airborne": self._was_airborne,
                    "flight_ready_to_close": bool(len(self.trail) >= 2 and (self._was_airborne or self._flown_nm >= 0.5)),
                    "landed": bool(self._was_airborne and on_gnd_now),
                },
                "aircraft": aircraft_obj,
                "route": {
                    "origin": orig_ap,
                    "destination": dest_ap,
                    "alternate": altn_ap,
                    "origin_rwy": plan_rwy_dep,
                    "dest_rwy": plan_rwy_arr,
                    "dist_total_nm": dist_total_nm,
                    "dist_flown_nm": dist_flown_nm,
                    "dist_rem_nm": dist_rem_nm,
                    "progress_pct": round(progress_pct, 1),
                    "elapsed_str": elapsed_str,
                    "rem_str": rem_str,
                    "times": times_block,
                    "waypoints": waypoints,
                    "wp_sig": wp_sig,
                    "meta": ofp_meta,
                    "override_active": bool(self._override["origin"] or self._override["dest"] or self._override["callsign"]),
                    "simbrief_ready": bool(ofp),
                },
                "trail": list(self.trail),
                "chart": list(self._chart_points),
                "ai_aircraft": snap.get("ai_aircraft") or [],
                "config": cfg,
            }
            self._cached_state = state_dict
            self._cached_state_ts = now
            return state_dict

    def build_client_state(
        self,
        trail_from: int = -1,
        known_wp_sig: str = "",
        chart_from: int = -1,
    ) -> Dict[str, Any]:
        """Return full or tiny incremental delta payload to minimize LAN Wi-Fi traffic & CPU."""
        base = self.build_state()
        full_trail = base["trail"]
        full_chart = base["chart"]
        rt = base["route"]

        # Keep full response when requested without delta parameters
        if trail_from < 0 and not known_wp_sig and chart_from < 0:
            return dict(base)

        out = dict(base)
        if 0 <= trail_from <= len(full_trail):
            out["trail"] = full_trail[trail_from:]
            out["trail_mode"] = "delta"
            out["trail_from"] = trail_from
            out["trail_total"] = len(full_trail)
        else:
            out["trail_mode"] = "full"
            out["trail_total"] = len(full_trail)

        if 0 <= chart_from <= len(full_chart):
            out["chart"] = full_chart[chart_from:]
            out["chart_mode"] = "delta"
            out["chart_from"] = chart_from
            out["chart_total"] = len(full_chart)
        else:
            out["chart_mode"] = "full"
            out["chart_total"] = len(full_chart)

        if known_wp_sig and known_wp_sig == rt.get("wp_sig"):
            rt_copy = dict(rt)
            rt_copy["waypoints"] = None  # client keeps cached waypoints cleanly!
            out["route"] = rt_copy

        return out

    def build_replay_snapshot(self) -> Dict[str, Any]:
        """Build a self-contained replay record from the currently active flight."""
        st = self.build_state()
        ac = st.get("aircraft") or {}
        rt = st.get("route") or {}
        trail = st.get("trail") or []
        now_utc = dt.datetime.now(dt.timezone.utc)
        start_ts = trail[0]["ts"] if trail else int(now_utc.timestamp())
        end_ts = trail[-1]["ts"] if trail else int(now_utc.timestamp())
        dur_sec = max(int(self._sim_elapsed_sec), max(0, end_ts - start_ts))

        return {
            "id": "current",
            "callsign": ac.get("callsign") or "FLIGHT",
            "flight_number": ac.get("flight_number") or ac.get("callsign") or "FLIGHT",
            "airline": ac.get("airline") or "Flight Simulator",
            "aircraft_icao": ac.get("icao_type") or "JET",
            "aircraft_name": ac.get("type_name") or "Aircraft",
            "reg": ac.get("reg") or "",
            "origin": rt.get("origin"),
            "destination": rt.get("destination"),
            "origin_rwy": rt.get("origin_rwy") or "",
            "dest_rwy": rt.get("dest_rwy") or "",
            "times": rt.get("times") or {},
            "waypoints": rt.get("waypoints") or [],
            "route_str": (rt.get("meta") or {}).get("route_str") or "",
            "dist_nm": rt.get("dist_flown_nm") or rt.get("dist_total_nm") or 0.0,
            "duration_sec": dur_sec,
            "started_utc": dt.datetime.fromtimestamp(start_ts, tz=dt.timezone.utc).strftime("%Y-%m-%d %H:%M UTC"),
            "ended_utc": now_utc.strftime("%Y-%m-%d %H:%M UTC"),
            "trail": trail,
            "chart": st.get("chart") or [],
        }

    def close_flight(self, history: FlightHistoryStore, archive: bool = True) -> Optional[Dict[str, Any]]:
        """Finalize and optionally archive the active flight, entering clean MSFS standby until next flight."""
        snap_sim = self.sim.snapshot()
        ofp_now = self.simbrief.get_cached_ofp()
        with self._lock:
            snap_rec = self.build_replay_snapshot()
            saved_meta = None
            if archive and len(snap_rec.get("trail") or []) >= 2:
                saved_meta = history.save_flight(snap_rec)
            self.clear_trail()
            self.clear_override()

            tel_now = snap_sim.get("telemetry") or {}
            self._closed_standby = True
            self._closed_saw_disconnect = not bool(snap_sim.get("connected"))
            if tel_now and tel_now.get("lat") is not None:
                self._closed_pos = (float(tel_now["lat"]), float(tel_now["lon"]))
                self._closed_gs = float(tel_now.get("gs_kt") or 0.0)
            else:
                self._closed_pos = None
                self._closed_gs = 0.0
            closed_sig = self._ofp_sig(ofp_now)
            self._closed_ofp_sig = closed_sig
            self._manual_preview_ofp = False
            self.config.update({"closed_ofp_sig": closed_sig})
            self._cached_state_ts = 0.0
            return saved_meta
