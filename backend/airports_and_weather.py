"""Offline global ICAO airport database + live METAR/TAF parser (AviationWeather & NOAA TGFTP)."""

from __future__ import annotations

import datetime as dt
import gzip
import json
import math
import os
import re
import threading
import time
import urllib.parse
import urllib.request
from typing import Any, Dict, List, Optional, Tuple

from .config_store import resource_path

USER_AGENT = "SkyRadar24-MSFS-Tracker/1.0"


def haversine_nm(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    r_nm = 3440.065
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp = math.radians(lat2 - lat1)
    dl = math.radians(lon2 - lon1)
    a = math.sin(dp / 2.0) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2.0) ** 2
    return 2.0 * r_nm * math.asin(min(1.0, math.sqrt(max(0.0, a))))


def initial_bearing_deg(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dl = math.radians(lon2 - lon1)
    y = math.sin(dl) * math.cos(p2)
    x = math.cos(p1) * math.sin(p2) - math.sin(p1) * math.cos(p2) * math.cos(dl)
    return (math.degrees(math.atan2(y, x)) + 360.0) % 360.0


def _last_sunday(year: int, month: int) -> dt.date:
    d = dt.date(year, month + 1, 1) - dt.timedelta(days=1) if month < 12 else dt.date(year, 12, 31)
    return d - dt.timedelta(days=(d.weekday() + 1) % 7)


def _nth_sunday(year: int, month: int, n: int) -> dt.date:
    first = dt.date(year, month, 1)
    shift = (6 - first.weekday()) % 7
    return first + dt.timedelta(days=shift + 7 * (n - 1))


def estimate_tz_offset_hours(tz_name: str, lon: float, now_utc: Optional[dt.datetime] = None) -> float:
    """Compute local UTC offset cleanly without external tzdata dependency."""
    u = now_utc or dt.datetime.now(dt.timezone.utc)
    y = u.year
    tz = (tz_name or "").strip()

    # Exact regional rules for common flight zones
    eu_std = {
        "Europe/London": 0.0, "Europe/Dublin": 0.0, "Europe/Lisbon": 0.0, "Atlantic/Canary": 0.0,
        "Europe/Paris": 1.0, "Europe/Zurich": 1.0, "Europe/Berlin": 1.0, "Europe/Madrid": 1.0,
        "Europe/Rome": 1.0, "Europe/Amsterdam": 1.0, "Europe/Brussels": 1.0, "Europe/Vienna": 1.0,
        "Europe/Prague": 1.0, "Europe/Warsaw": 1.0, "Europe/Stockholm": 1.0, "Europe/Oslo": 1.0,
        "Europe/Copenhagen": 1.0, "Europe/Budapest": 1.0, "Europe/Zagreb": 1.0, "Europe/Belgrade": 1.0,
        "Europe/Athens": 2.0, "Europe/Bucharest": 2.0, "Europe/Sofia": 2.0, "Europe/Helsinki": 2.0,
        "Europe/Riga": 2.0, "Europe/Tallinn": 2.0, "Europe/Vilnius": 2.0, "Europe/Kiev": 2.0,
    }
    if tz in eu_std:
        dst_start = dt.datetime.combine(_last_sunday(y, 3), dt.time(1, 0), tzinfo=dt.timezone.utc)
        dst_end = dt.datetime.combine(_last_sunday(y, 10), dt.time(1, 0), tzinfo=dt.timezone.utc)
        return eu_std[tz] + (1.0 if dst_start <= u < dst_end else 0.0)

    us_std = {
        "America/New_York": -5.0, "America/Toronto": -5.0, "America/Detroit": -5.0,
        "America/Chicago": -6.0, "America/Winnipeg": -6.0,
        "America/Denver": -7.0, "America/Edmonton": -7.0,
        "America/Los_Angeles": -8.0, "America/Vancouver": -8.0,
        "America/Anchorage": -9.0,
    }
    if tz in us_std:
        dst_start = dt.datetime.combine(_nth_sunday(y, 3, 2), dt.time(7, 0), tzinfo=dt.timezone.utc)
        dst_end = dt.datetime.combine(_nth_sunday(y, 11, 1), dt.time(6, 0), tzinfo=dt.timezone.utc)
        return us_std[tz] + (1.0 if dst_start <= u < dst_end else 0.0)

    fixed_map = {
        "Atlantic/Reykjavik": 0.0, "Africa/Casablanca": 1.0, "Africa/Algiers": 1.0, "Africa/Tunis": 1.0,
        "Africa/Cairo": 2.0, "Africa/Johannesburg": 2.0,
        "Europe/Istanbul": 3.0, "Europe/Moscow": 3.0, "Asia/Riyadh": 3.0, "Asia/Doha": 3.0, "Asia/Kuwait": 3.0,
        "Asia/Dubai": 4.0, "Asia/Muscat": 4.0, "Indian/Mauritius": 4.0, "Indian/Reunion": 4.0,
        "Asia/Karachi": 5.0, "Asia/Kolkata": 5.5, "Asia/Colombo": 5.5, "Asia/Dhaka": 6.0,
        "Asia/Bangkok": 7.0, "Asia/Jakarta": 7.0, "Asia/Ho_Chi_Minh": 7.0,
        "Asia/Singapore": 8.0, "Asia/Hong_Kong": 8.0, "Asia/Shanghai": 8.0, "Asia/Taipei": 8.0, "Asia/Manila": 8.0,
        "Asia/Tokyo": 9.0, "Asia/Seoul": 9.0,
        "America/Martinique": -4.0, "America/Guadeloupe": -4.0, "America/Santo_Domingo": -4.0,
        "America/Puerto_Rico": -4.0, "America/Port_of_Spain": -4.0,
        "America/Cayenne": -3.0, "America/Sao_Paulo": -3.0, "America/Argentina/Buenos_Aires": -3.0,
        "America/Bogota": -5.0, "America/Lima": -5.0, "America/Cancun": -5.0, "America/Mexico_City": -6.0,
        "America/Phoenix": -7.0, "Pacific/Honolulu": -10.0,
    }
    if tz in fixed_map:
        return fixed_map[tz]

    if tz.startswith("Europe/"):
        return 1.0
    if tz.startswith("Asia/"):
        return round(lon / 15.0)
    return float(round(lon / 15.0))


def format_offset_str(hours: float) -> str:
    sign = "+" if hours >= 0 else "-"
    ah = abs(hours)
    hh = int(ah)
    mm = int(round((ah - hh) * 60))
    return f"UTC {sign}{hh:02d}:{mm:02d}"


def relative_humidity_pct(temp_c: Optional[float], dewp_c: Optional[float]) -> Optional[int]:
    if temp_c is None or dewp_c is None:
        return None
    try:
        a, b = 17.625, 243.04
        es = math.exp((a * temp_c) / (b + temp_c))
        e = math.exp((a * dewp_c) / (b + dewp_c))
        return max(1, min(100, int(round((e / es) * 100.0))))
    except Exception:
        return None


def parse_metar_raw(raw: str, awc_json: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """Parse METAR (using AWC JSON fields + raw METAR string fallback) into rich FR24-ready cards."""
    text = re.sub(r"\s+", " ", (raw or "").strip())
    awk = awc_json or {}

    temp_c = awk.get("temp")
    dewp_c = awk.get("dewp")
    wdir = awk.get("wdir")
    wspd = awk.get("wspd")
    wgst = awk.get("wgst")
    altim_hpa = awk.get("altim")
    visib = awk.get("visib")
    flt_cat = awk.get("fltCat") or awk.get("fltcat")
    wx_str = awk.get("wxString") or ""
    clouds = awk.get("clouds") or []
    obs_ts = awk.get("obsTime")

    # Fallback regex parsing directly from raw METAR text (essential when TGFTP or SimBrief is used)
    if text:
        m_wind = re.search(r"\b(VRB|\d{3})(\d{2,3})(?:G(\d{2,3}))?(KT|MPS)\b", text)
        if m_wind:
            if wdir is None:
                wdir = "VRB" if m_wind.group(1) == "VRB" else int(m_wind.group(1))
            if wspd is None:
                val = int(m_wind.group(2))
                wspd = round(val * 1.94384) if m_wind.group(4) == "MPS" else val
            if wgst is None and m_wind.group(3):
                val_g = int(m_wind.group(3))
                wgst = round(val_g * 1.94384) if m_wind.group(4) == "MPS" else val_g

        if altim_hpa is None:
            m_qnh = re.search(r"\bQ(\d{4})\b", text)
            m_inhg = re.search(r"\bA(\d{4})\b", text)
            if m_qnh:
                altim_hpa = int(m_qnh.group(1))
            elif m_inhg:
                altim_hpa = round((int(m_inhg.group(1)) / 100.0) * 33.8639)

        if temp_c is None or dewp_c is None:
            m_td = re.search(r"\b(M?\d{2})/(M?\d{2})\b", text)
            if m_td:
                def _tparse(s: str) -> int:
                    return -int(s[1:]) if s.startswith("M") else int(s)
                if temp_c is None:
                    temp_c = _tparse(m_td.group(1))
                if dewp_c is None:
                    dewp_c = _tparse(m_td.group(2))

        if visib is None:
            if "CAVOK" in text:
                visib = "10+ km (CAVOK)"
            elif re.search(r"\b9999\b", text):
                visib = "10+ km"
            else:
                m_vis_m = re.search(r"\s(\d{4})(?:\s|$)", text)
                m_vis_sm = re.search(r"\b(\d+(?:/\d+)?|\d+\s\d/\d)SM\b", text)
                if m_vis_m and not re.match(r"^(?:19|20)\d{2}$", m_vis_m.group(1)):
                    v_m = int(m_vis_m.group(1))
                    visib = f"{v_m} m" if v_m < 5000 else f"{round(v_m / 1000, 1)} km"
                elif m_vis_sm:
                    visib = f"{m_vis_sm.group(1)} SM"

        if not clouds:
            for cov, base_s in re.findall(r"\b(FEW|SCT|BKN|OVC|VV)(\d{3}|///)(?:CB|TCU)?\b", text):
                clouds.append({"cover": cov, "base": int(base_s) * 100 if base_s.isdigit() else None})

    # Determine lowest ceiling (BKN/OVC/VV)
    ceiling_ft: Optional[int] = None
    max_cover = "CLR"
    cover_rank = {"CLR": 0, "SKC": 0, "NSC": 0, "NCD": 0, "CAVOK": 0, "FEW": 1, "SCT": 2, "BKN": 3, "OVC": 4, "VV": 5}
    for c in clouds:
        cov = str(c.get("cover") or "").upper()
        base = c.get("base")
        if cover_rank.get(cov, 0) > cover_rank.get(max_cover, 0):
            max_cover = cov
        if cov in ("BKN", "OVC", "VV") and isinstance(base, (int, float)):
            ceiling_ft = int(base) if ceiling_ft is None else min(ceiling_ft, int(base))

    # Conditions summary + icon key
    up = text.upper()
    wx_up = (wx_str or "").upper() + " " + up
    cond_icon = "clear"
    cond_label = "Ciel clair"
    if any(k in wx_up for k in (" TS", "+TS", "VCTS", "TSRA")):
        cond_icon, cond_label = "storm", "Orage"
    elif any(k in wx_up for k in (" SN", "SG", "BLS", "RASN")):
        cond_icon, cond_label = "snow", "Neige"
    elif any(k in wx_up for k in (" RA", "DZ", "SHRA", "+RA", "-RA")):
        cond_icon, cond_label = "rain", "Pluie"
    elif " FG" in wx_up or wx_str == "FG":
        cond_icon, cond_label = "fog", "Brouillard"
    elif " BR" in wx_up or " HZ" in wx_up:
        cond_icon, cond_label = "fog", "Brume / Mist"
    elif "CAVOK" in up:
        cond_icon, cond_label = "clear", "CAVOK"
    elif max_cover in ("OVC", "VV"):
        cond_icon, cond_label = "overcast", "Couvert"
    elif max_cover == "BKN":
        cond_icon, cond_label = "overcast", "Très nuageux"
    elif max_cover in ("FEW", "SCT"):
        cond_icon, cond_label = "partly", "Peu nuageux"

    # Compute Flight Category if API didn't provide it
    if not flt_cat:
        vis_m_est = 10000
        if "CAVOK" in up or "9999" in up:
            vis_m_est = 10000
        elif isinstance(visib, str):
            m_num = re.search(r"(\d+(?:\.\d+)?)\s*m\b", visib)
            m_km = re.search(r"(\d+(?:\.\d+)?)\s*km\b", visib)
            if m_num:
                vis_m_est = int(float(m_num.group(1)))
            elif m_km:
                vis_m_est = int(float(m_km.group(1)) * 1000)
        elif isinstance(visib, (int, float)):
            vis_m_est = int(visib * 1609)

        if (ceiling_ft is not None and ceiling_ft < 500) or vis_m_est < 1600:
            flt_cat = "LIFR"
        elif (ceiling_ft is not None and ceiling_ft < 1000) or vis_m_est < 5000:
            flt_cat = "IFR"
        elif (ceiling_ft is not None and ceiling_ft <= 3000) or vis_m_est <= 8000:
            flt_cat = "MVFR"
        else:
            flt_cat = "VFR"

    # Normalize visibility display nicely
    if isinstance(visib, (int, float)) or str(visib) == "6+":
        vis_disp = "10+ km" if str(visib) == "6+" or float(visib) >= 6 else f"{round(float(visib) * 1.609, 1)} km"
    else:
        vis_disp = str(visib or "N/D")

    hum = relative_humidity_pct(temp_c, dewp_c)
    wind_deg_num = int(wdir) if isinstance(wdir, (int, float)) else None
    if wdir == 0 and (wspd or 0) == 0:
        wind_text = "Calme (0 kt)"
    elif wdir == "VRB" or wind_deg_num is None:
        wind_text = f"VRB {wspd or 0} kt" + (f" (G{wgst})" if wgst else "")
    else:
        wind_text = f"{wind_deg_num:03d}° {wspd or 0} kt" + (f" (G{wgst})" if wgst else "")

    age_min: Optional[int] = None
    if obs_ts:
        try:
            age_min = max(0, int((time.time() - float(obs_ts)) // 60))
        except Exception:
            pass
    elif text:
        m_obs = re.search(r"\b(\d{2})(\d{2})(\d{2})Z\b", text)
        if m_obs:
            try:
                now = dt.datetime.now(dt.timezone.utc)
                hh, mm = int(m_obs.group(2)), int(m_obs.group(3))
                obs_dt = now.replace(hour=hh, minute=mm, second=0, microsecond=0)
                if obs_dt > now + dt.timedelta(hours=2):
                    obs_dt -= dt.timedelta(days=1)
                age_min = max(0, int((now - obs_dt).total_seconds() // 60))
            except Exception:
                pass

    cloud_parts = []
    for c in clouds[:4]:
        cov = str(c.get("cover") or "").upper()
        base = c.get("base")
        if cov in ("CLR", "SKC", "NSC", "CAVOK"):
            cloud_parts.append("Pas de nuage significatif")
        elif cov:
            cloud_parts.append(f"{cov} {int(base)} ft" if isinstance(base, (int, float)) else cov)

    decoded_parts = [
        f"Catégorie {flt_cat}",
        f"Vent {wind_text}",
        f"Visibilité {vis_disp}",
    ]
    if cloud_parts:
        decoded_parts.append("Nuages : " + ", ".join(cloud_parts))
    if temp_c is not None and dewp_c is not None:
        decoded_parts.append(f"T° {int(round(temp_c))}°C / Td {int(round(dewp_c))}°C")
    if altim_hpa is not None:
        decoded_parts.append(f"QNH {int(round(altim_hpa))} hPa")

    return {
        "raw": text,
        "flight_category": str(flt_cat).upper(),
        "conditions": cond_label,
        "condition_icon": cond_icon,
        "temp_c": int(round(temp_c)) if temp_c is not None else None,
        "dewp_c": int(round(dewp_c)) if dewp_c is not None else None,
        "humidity_pct": hum,
        "wind_dir": wind_deg_num,
        "wind_dir_str": "VRB" if wind_deg_num is None else f"{wind_deg_num:03d}°",
        "wind_spd_kt": int(round(wspd)) if wspd is not None else 0,
        "wind_gst_kt": int(round(wgst)) if wgst is not None else None,
        "wind_text": wind_text,
        "pressure_hpa": int(round(altim_hpa)) if altim_hpa is not None else None,
        "visibility": vis_disp,
        "ceiling_ft": ceiling_ft,
        "age_min": age_min,
        "decoded_fr": " • ".join(decoded_parts),
    }


def format_taf_lines(raw_taf: str) -> List[Dict[str, str]]:
    """Split a raw TAF cleanly into readable forecast blocks (Base, BECMG, TEMPO, FM, PROB)."""
    if not raw_taf:
        return []
    clean = re.sub(r"\s+", " ", raw_taf.strip())
    # Split before BECMG / TEMPO / PROBxx / FMxxxxxx
    parts = re.split(r"\s+(?=(?:BECMG|TEMPO|PROB\d{2}|FM\d{6})\b)", clean)
    blocks = []
    for p in parts:
        p = p.strip()
        if not p:
            continue
        tag = "BASE"
        if p.startswith("TEMPO"):
            tag = "TEMPO"
        elif p.startswith("BECMG"):
            tag = "BECMG"
        elif p.startswith("PROB"):
            tag = p.split(" ", 1)[0]
        elif p.startswith("FM"):
            tag = "FM"
        blocks.append({"tag": tag, "text": p})
    return blocks


class AirportWeatherService:
    """Fast indexed airport lookup + cached live METAR/TAF & airport thumbnail service."""

    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._by_icao: Dict[str, Dict[str, Any]] = {}
        self._by_iata: Dict[str, Dict[str, Any]] = {}
        self._all_list: List[Dict[str, Any]] = []
        self._wx_cache: Dict[str, Tuple[float, Dict[str, Any]]] = {}
        self._photo_cache: Dict[str, Optional[str]] = {}
        self._load_db()

    def _load_db(self) -> None:
        p = resource_path("data", "airports.json.gz")
        if not os.path.exists(p):
            return
        try:
            with gzip.open(p, "rb") as f:
                data = json.loads(f.read().decode("utf-8"))
            for icao, ap in data.items():
                self._by_icao[icao] = ap
                iata = ap.get("iata") or ""
                if iata and iata not in self._by_iata:
                    self._by_iata[iata] = ap
                self._all_list.append(ap)
        except Exception:
            pass

    def get_airport(self, code: str) -> Optional[Dict[str, Any]]:
        c = (code or "").strip().upper()
        if not c:
            return None
        return self._by_icao.get(c) or self._by_iata.get(c)

    def search(self, query: str, limit: int = 12) -> List[Dict[str, Any]]:
        q = (query or "").strip().upper()
        if not q:
            return []
        exact = []
        prefix = []
        contains = []
        for ap in self._all_list:
            icao = ap["icao"]
            iata = ap.get("iata") or ""
            name = ap["name"].upper()
            city = ap["city"].upper()
            if icao == q or iata == q:
                exact.append(ap)
            elif icao.startswith(q) or (iata and iata.startswith(q)):
                prefix.append((0 if iata else 1, ap))
            elif len(q) >= 2 and (q in city or q in name):
                contains.append((0 if iata else 1, ap))
        prefix.sort(key=lambda x: (x[0], x[1]["icao"]))
        contains.sort(key=lambda x: (x[0], x[1]["icao"]))
        out = exact + [x[1] for x in prefix] + [x[1] for x in contains]
        return out[:limit]

    def find_nearest(self, lat: float, lon: float, max_nm: float = 35.0, prefer_iata: bool = True) -> Optional[Dict[str, Any]]:
        best: Optional[Tuple[float, Dict[str, Any]]] = None
        for ap in self._all_list:
            if prefer_iata and not ap.get("iata"):
                continue
            if abs(ap["lat"] - lat) > 1.5 or abs(ap["lon"] - lon) > 2.2:
                continue
            d = haversine_nm(lat, lon, ap["lat"], ap["lon"])
            if d <= max_nm and (best is None or d < best[0]):
                best = (d, ap)
        if best is None and prefer_iata:
            return self.find_nearest(lat, lon, max_nm=max_nm, prefer_iata=False)
        return best[1] if best else None

    def _fetch_awc(self, url: str, timeout: float = 5.5) -> Optional[Any]:
        try:
            req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
            with urllib.request.urlopen(req, timeout=timeout) as r:
                txt = r.read().decode("utf-8", "ignore").strip()
                return json.loads(txt) if txt else None
        except Exception:
            return None

    def _fetch_text(self, url: str, timeout: float = 5.5) -> Optional[str]:
        try:
            req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
            with urllib.request.urlopen(req, timeout=timeout) as r:
                return r.read().decode("utf-8", "ignore").strip()
        except Exception:
            return None

    def _fetch_airport_photo(self, ap: Dict[str, Any]) -> Optional[str]:
        icao = ap["icao"]
        with self._lock:
            if icao in self._photo_cache:
                return self._photo_cache[icao]
        name = (ap.get("name") or "").strip()
        if not name:
            return None
        # Query clean title -> English Wikipedia summary REST API (zero key!)
        candidates = [name, f"{ap.get('city', '')} Airport".strip()]
        img_url: Optional[str] = None
        for q in candidates:
            if not q or len(q) < 4:
                continue
            try:
                slug = urllib.parse.quote(q.replace(" ", "_"))
                data = self._fetch_awc(f"https://en.wikipedia.org/api/rest_v1/page/summary/{slug}", timeout=2.5)
                if isinstance(data, dict):
                    thumb = (data.get("thumbnail") or {}).get("source")
                    if thumb and not thumb.lower().endswith(".svg"):
                        img_url = thumb
                        break
            except Exception:
                pass
        with self._lock:
            self._photo_cache[icao] = img_url
        return img_url

    def get_airport_weather(
        self,
        code: str,
        simbrief_metar: str = "",
        simbrief_taf: str = "",
        force_refresh: bool = False,
    ) -> Dict[str, Any]:
        ap = self.get_airport(code)
        icao = ap["icao"] if ap else (code or "").strip().upper()
        now = time.time()

        if not force_refresh:
            with self._lock:
                cached = self._wx_cache.get(icao)
                if cached and (now - cached[0]) < 180.0:
                    res = dict(cached[1])
                    return res

        # 1. Fetch Airport extra metadata from AWC if missing in local DB
        awc_ap = None
        if not ap:
            res_ap = self._fetch_awc(f"https://aviationweather.gov/api/data/airport?ids={icao}&format=json")
            if isinstance(res_ap, list) and res_ap:
                awc_ap = res_ap[0]
                ap = {
                    "icao": awc_ap.get("icaoId") or icao,
                    "iata": awc_ap.get("iataId") or "",
                    "name": awc_ap.get("name") or icao,
                    "city": "",
                    "country": awc_ap.get("country") or "",
                    "elev": int(round(float(awc_ap.get("elev") or 0) * 3.28084)),
                    "lat": float(awc_ap.get("lat") or 0),
                    "lon": float(awc_ap.get("lon") or 0),
                    "tz": "",
                }

        # 2. Fetch live METAR (AWC primary -> NOAA TGFTP fallback -> SimBrief OFP fallback)
        awc_metar_list = self._fetch_awc(f"https://aviationweather.gov/api/data/metar?ids={icao}&format=json")
        awc_m = awc_metar_list[0] if isinstance(awc_metar_list, list) and awc_metar_list else None
        raw_metar = (awc_m or {}).get("rawOb") or ""
        source_metar = "NOAA AviationWeather"
        if not raw_metar:
            tg = self._fetch_text(f"https://tgftp.nws.noaa.gov/data/observations/metar/stations/{icao}.TXT")
            if tg:
                lines = [ln.strip() for ln in tg.splitlines() if ln.strip()]
                raw_metar = lines[-1] if lines else ""
                source_metar = "NOAA TGFTP"
        if not raw_metar and simbrief_metar:
            raw_metar = simbrief_metar
            source_metar = "SimBrief OFP"

        # 3. Fetch live TAF (AWC primary -> NOAA TGFTP fallback -> SimBrief OFP fallback)
        awc_taf_list = self._fetch_awc(f"https://aviationweather.gov/api/data/taf?ids={icao}&format=json")
        awc_t = awc_taf_list[0] if isinstance(awc_taf_list, list) and awc_taf_list else None
        raw_taf = (awc_t or {}).get("rawTAF") or ""
        source_taf = "NOAA AviationWeather"
        if not raw_taf:
            tg_t = self._fetch_text(f"https://tgftp.nws.noaa.gov/data/forecasts/taf/stations/{icao}.TXT")
            if tg_t:
                lines = tg_t.splitlines()
                # Line 0 is timestamp "2026/12/06 12:27"
                raw_taf = "\n".join(lines[1:] if len(lines) > 1 and "/" in lines[0] else lines).strip()
                source_taf = "NOAA TGFTP"
        if not raw_taf and simbrief_taf:
            raw_taf = simbrief_taf
            source_taf = "SimBrief OFP"

        metar_parsed = parse_metar_raw(raw_metar, awc_m) if raw_metar else {
            "raw": "", "flight_category": "N/D", "conditions": "Indisponible", "condition_icon": "partly",
            "temp_c": None, "dewp_c": None, "humidity_pct": None, "wind_dir": None, "wind_dir_str": "---",
            "wind_spd_kt": 0, "wind_gst_kt": None, "wind_text": "N/D", "pressure_hpa": None,
            "visibility": "N/D", "ceiling_ft": None, "age_min": None, "decoded_fr": "METAR indisponible",
        }
        taf_blocks = format_taf_lines(raw_taf)

        # Compute local time cleanly
        utc_now = dt.datetime.now(dt.timezone.utc)
        tz_off = estimate_tz_offset_hours(
            (ap or {}).get("tz", ""),
            float((ap or {}).get("lon") or 0.0),
            utc_now,
        )
        local_dt = utc_now + dt.timedelta(hours=tz_off)
        photo_url = self._fetch_airport_photo(ap) if ap else None

        payload = {
            "airport": ap or {"icao": icao, "iata": "", "name": icao, "city": "", "country": "", "elev": 0, "lat": 0.0, "lon": 0.0, "tz": ""},
            "local_time": local_dt.strftime("%H:%M LT"),
            "local_date": local_dt.strftime("%d %b"),
            "tz_offset_str": format_offset_str(tz_off),
            "photo_url": photo_url,
            "metar": metar_parsed,
            "metar_source": source_metar,
            "taf": {
                "raw": raw_taf,
                "blocks": taf_blocks,
                "source": source_taf,
            },
            "fetched_at": now,
        }

        with self._lock:
            self._wx_cache[icao] = (now, payload)
        return payload
