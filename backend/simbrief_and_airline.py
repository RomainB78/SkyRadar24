"""SimBrief OFP fetcher, airline directory, aircraft model resolver, and adsbdb callsign fallback."""

from __future__ import annotations

import json
import threading
import time
import urllib.parse
import urllib.request
from typing import Any, Dict, List, Optional

USER_AGENT = "SkyRadar24-MSFS-Tracker/1.0"

# Clean lookup for major real-world airlines (ICAO & IATA -> Name)
AIRLINE_NAMES: Dict[str, str] = {
    "AFR": "Air France", "AF": "Air France",
    "UAE": "Emirates", "EK": "Emirates",
    "FWI": "Air Caraïbes", "TX": "Air Caraïbes",
    "CRL": "Corsair International", "SS": "Corsair International",
    "FBU": "French bee", "BF": "French bee",
    "BAW": "British Airways", "BA": "British Airways",
    "DLH": "Lufthansa", "LH": "Lufthansa",
    "SWR": "SWISS", "LX": "SWISS",
    "KLM": "KLM Royal Dutch Airlines", "KL": "KLM Royal Dutch Airlines",
    "EZY": "easyJet", "EJU": "easyJet Europe", "U2": "easyJet",
    "RYR": "Ryanair", "FR": "Ryanair",
    "VLG": "Vueling", "VY": "Vueling",
    "IBE": "Iberia", "IB": "Iberia",
    "TAP": "TAP Air Portugal", "TP": "TAP Air Portugal",
    "ITY": "ITA Airways", "AZ": "ITA Airways",
    "AUA": "Austrian Airlines", "OS": "Austrian Airlines",
    "BEL": "Brussels Airlines", "SN": "Brussels Airlines",
    "SAS": "SAS Scandinavian", "SK": "SAS Scandinavian",
    "FIN": "Finnair", "AY": "Finnair",
    "EIN": "Aer Lingus", "EI": "Aer Lingus",
    "QTR": "Qatar Airways", "QR": "Qatar Airways",
    "ETD": "Etihad Airways", "EY": "Etihad Airways",
    "THY": "Turkish Airlines", "TK": "Turkish Airlines",
    "SVA": "Saudia", "SV": "Saudia",
    "ACA": "Air Canada", "AC": "Air Canada",
    "TSC": "Air Transat", "TS": "Air Transat",
    "UAL": "United Airlines", "UA": "United Airlines",
    "DAL": "Delta Air Lines", "DL": "Delta Air Lines",
    "AAL": "American Airlines", "AA": "American Airlines",
    "SWA": "Southwest Airlines", "WN": "Southwest Airlines",
    "JBU": "JetBlue Airways", "B6": "JetBlue Airways",
    "VIR": "Virgin Atlantic", "VS": "Virgin Atlantic",
    "SIA": "Singapore Airlines", "SQ": "Singapore Airlines",
    "CPA": "Cathay Pacific", "CX": "Cathay Pacific",
    "ANA": "All Nippon Airways", "NH": "All Nippon Airways",
    "JAL": "Japan Airlines", "JL": "Japan Airlines",
    "KAL": "Korean Air", "KE": "Korean Air",
    "QFA": "Qantas", "QF": "Qantas",
    "ANZ": "Air New Zealand", "NZ": "Air New Zealand",
    "TAM": "LATAM Airlines", "LA": "LATAM Airlines",
    "RAM": "Royal Air Maroc", "AT": "Royal Air Maroc",
    "TVF": "Transavia France", "TO": "Transavia France",
    "TRA": "Transavia", "HV": "Transavia",
    "OCN": "Discover Airlines", "4Y": "Discover Airlines",
    "CFG": "Condor", "DE": "Condor",
    "VOE": "Volotea", "V7": "Volotea",
    "HOP": "Air France Hop", "A5": "Air France Hop",
    "WZZ": "Wizz Air", "W6": "Wizz Air",
    "FDX": "FedEx Express", "FX": "FedEx Express",
    "UPS": "UPS Airlines", "5X": "UPS Airlines",
    "DHL": "DHL Aviation",
}

AIRCRAFT_NAMES: Dict[str, str] = {
    "A388": "Airbus A380-800", "A380": "Airbus A380-800",
    "A359": "Airbus A350-900", "A35K": "Airbus A350-1000", "A350": "Airbus A350",
    "A339": "Airbus A330-900neo", "A333": "Airbus A330-300", "A332": "Airbus A330-200",
    "A321": "Airbus A321", "A21N": "Airbus A321neo",
    "A320": "Airbus A320", "A20N": "Airbus A320neo",
    "A319": "Airbus A319", "A318": "Airbus A318",
    "BCS3": "Airbus A220-300", "BCS1": "Airbus A220-100",
    "B77W": "Boeing 777-300ER", "B77L": "Boeing 777-200LR", "B772": "Boeing 777-200", "B77F": "Boeing 777F",
    "B789": "Boeing 787-9", "B788": "Boeing 787-8", "B78X": "Boeing 787-10",
    "B748": "Boeing 747-8", "B744": "Boeing 747-400",
    "B738": "Boeing 737-800", "B38M": "Boeing 737 MAX 8", "B737": "Boeing 737-700", "B739": "Boeing 737-900",
    "E190": "Embraer E190", "E195": "Embraer E195", "E295": "Embraer E195-E2",
    "AT76": "ATR 72-600", "CRJ9": "CRJ-900", "C172": "Cessna 172", "TBM9": "Daher TBM 930",
}


def resolve_airline_name(code_or_name: str, callsign: str = "") -> str:
    raw = (code_or_name or "").strip()
    if raw.upper() in AIRLINE_NAMES:
        return AIRLINE_NAMES[raw.upper()]
    if raw and len(raw) > 3:
        return raw
    cs = (callsign or "").strip().upper()
    if len(cs) >= 3 and cs[:3] in AIRLINE_NAMES:
        return AIRLINE_NAMES[cs[:3]]
    if len(cs) >= 2 and cs[:2] in AIRLINE_NAMES:
        return AIRLINE_NAMES[cs[:2]]
    return raw or "Flight Simulator"


def resolve_aircraft_display(icao_type: str, title: str = "") -> str:
    code = (icao_type or "").strip().upper()
    if code in AIRCRAFT_NAMES:
        return AIRCRAFT_NAMES[code]
    t = (title or "").strip()
    up = t.upper()
    for key, label in AIRCRAFT_NAMES.items():
        if key in up:
            return label
    for hint, label in [
        ("A380", "Airbus A380-800"), ("A350", "Airbus A350"), ("A330-300", "Airbus A330-300"),
        ("A330-200", "Airbus A330-200"), ("A330-900", "Airbus A330-900neo"),
        ("A320NEO", "Airbus A320neo"), ("A320", "Airbus A320"), ("A321", "Airbus A321"),
        ("A220", "Airbus A220"), ("777-300", "Boeing 777-300ER"), ("787", "Boeing 787 Dreamliner"),
        ("737-800", "Boeing 737-800"), ("747", "Boeing 747"), ("CESSNA 172", "Cessna 172"),
    ]:
        if hint in up:
            return label
    return t[:42] if t else (code or "Aircraft")


def _safe_str(v: Any) -> str:
    if isinstance(v, (dict, list)) or v is None:
        return ""
    return str(v).strip()


def _safe_float(v: Any, default: float = 0.0) -> float:
    try:
        return float(v)
    except Exception:
        return default


def _safe_int(v: Any, default: int = 0) -> int:
    try:
        return int(round(float(v)))
    except Exception:
        return default


class SimBriefService:
    """Thread-safe SimBrief OFP client + adsbdb callsign route fallback."""

    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._userid = ""
        self._ofp: Optional[Dict[str, Any]] = None
        self._last_fetch = 0.0
        self._last_error = ""
        self._callsign_cache: Dict[str, Optional[Dict[str, Any]]] = {}
        self._aircraft_photo_cache: Dict[str, Optional[str]] = {}

    def get_cached_ofp(self) -> Optional[Dict[str, Any]]:
        with self._lock:
            return dict(self._ofp) if self._ofp else None

    def fetch_ofp(self, user_or_id: str, force: bool = False) -> Optional[Dict[str, Any]]:
        uid = (user_or_id or "").strip()
        if not uid:
            with self._lock:
                self._ofp = None
                self._last_error = ""
            return None

        now = time.time()
        with self._lock:
            if not force and uid == self._userid and self._ofp and (now - self._last_fetch) < 18.0:
                return dict(self._ofp)

        param = f"userid={urllib.parse.quote(uid)}" if uid.isdigit() else f"username={urllib.parse.quote(uid)}"
        url = f"https://www.simbrief.com/api/xml.fetcher.php?{param}&json=1"
        try:
            req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
            with urllib.request.urlopen(req, timeout=10) as r:
                raw = json.loads(r.read().decode("utf-8", "ignore"))
        except Exception as e:
            with self._lock:
                self._last_error = f"SimBrief indisponible ({e})"
                return dict(self._ofp) if self._ofp else None

        fetch_status = _safe_str((raw.get("fetch") or {}).get("status"))
        if fetch_status and "success" not in fetch_status.lower():
            with self._lock:
                self._last_error = fetch_status
                return None

        gen = raw.get("general") or {}
        orig = raw.get("origin") or {}
        dest = raw.get("destination") or {}
        altn = raw.get("alternate") or {}
        acft = raw.get("aircraft") or {}
        times = raw.get("times") or {}
        fuel = raw.get("fuel") or {}
        weights = raw.get("weights") or {}
        atc = raw.get("atc") or {}
        params = raw.get("params") or {}

        # Extract navlog waypoints
        fixes_raw = ((raw.get("navlog") or {}).get("fix") or [])
        if isinstance(fixes_raw, dict):
            fixes_raw = [fixes_raw]
        waypoints: List[Dict[str, Any]] = []
        for fx in fixes_raw:
            ident = _safe_str(fx.get("ident"))
            lat = _safe_float(fx.get("pos_lat"), 999.0)
            lon = _safe_float(fx.get("pos_long"), 999.0)
            if not ident or lat > 90 or lon > 180:
                continue
            # Collapse duplicate coordinate consecutive entries cleanly
            waypoints.append({
                "ident": ident,
                "name": _safe_str(fx.get("name")) or ident,
                "lat": round(lat, 5),
                "lon": round(lon, 5),
                "alt_ft": _safe_int(fx.get("altitude_feet")),
                "stage": _safe_str(fx.get("stage")),
                "airway": _safe_str(fx.get("via_airway")),
            })

        airline_code = _safe_str(gen.get("icao_airline"))
        flt_num = _safe_str(gen.get("flight_number"))
        callsign = _safe_str(atc.get("callsign")) or (f"{airline_code}{flt_num}" if airline_code or flt_num else "")

        parsed = {
            "request_id": _safe_str(params.get("request_id")),
            "time_generated": _safe_int(params.get("time_generated")),
            "airac": _safe_str(params.get("airac")),
            "units": _safe_str(params.get("units")) or "kgs",
            "callsign": callsign,
            "airline_code": airline_code,
            "flight_number": f"{airline_code}{flt_num}".strip(),
            "airline_name": resolve_airline_name(airline_code, callsign),
            "route_str": _safe_str((raw.get("api_params") or {}).get("route")) or _safe_str(atc.get("route")),
            "initial_alt_ft": _safe_int(gen.get("initial_altitude")),
            "cost_index": _safe_str(gen.get("costindex")),
            "origin": {
                "icao": _safe_str(orig.get("icao_code")).upper(),
                "iata": _safe_str(orig.get("iata_code")).upper(),
                "name": _safe_str(orig.get("name")),
                "lat": _safe_float(orig.get("pos_lat")),
                "lon": _safe_float(orig.get("pos_long")),
                "elev": _safe_int(orig.get("elevation")),
                "plan_rwy": _safe_str(orig.get("plan_rwy")),
                "timezone": _safe_float(orig.get("timezone")),
                "metar": _safe_str(orig.get("metar")),
                "taf": _safe_str(orig.get("taf")),
            },
            "destination": {
                "icao": _safe_str(dest.get("icao_code")).upper(),
                "iata": _safe_str(dest.get("iata_code")).upper(),
                "name": _safe_str(dest.get("name")),
                "lat": _safe_float(dest.get("pos_lat")),
                "lon": _safe_float(dest.get("pos_long")),
                "elev": _safe_int(dest.get("elevation")),
                "plan_rwy": _safe_str(dest.get("plan_rwy")),
                "timezone": _safe_float(dest.get("timezone")),
                "metar": _safe_str(dest.get("metar")),
                "taf": _safe_str(dest.get("taf")),
            },
            "alternate": {
                "icao": _safe_str(altn.get("icao_code")).upper(),
                "iata": _safe_str(altn.get("iata_code")).upper(),
                "name": _safe_str(altn.get("name")),
                "lat": _safe_float(altn.get("pos_lat")),
                "lon": _safe_float(altn.get("pos_long")),
            },
            "aircraft": {
                "icao": _safe_str(acft.get("icao_code") or acft.get("icaocode")).upper(),
                "iata": _safe_str(acft.get("iata_code") or acft.get("iatacode")).upper(),
                "name": resolve_aircraft_display(_safe_str(acft.get("icao_code")), _safe_str(acft.get("name"))),
                "raw_name": _safe_str(acft.get("name")),
                "reg": _safe_str(acft.get("reg")).upper(),
                "engines": _safe_str(acft.get("engines")),
                "selcal": _safe_str(acft.get("selcal")),
            },
            "times": {
                "sched_out": _safe_int(times.get("sched_out")),
                "sched_off": _safe_int(times.get("sched_off")),
                "sched_on": _safe_int(times.get("sched_on")),
                "sched_in": _safe_int(times.get("sched_in")),
                "est_out": _safe_int(times.get("est_out")),
                "est_off": _safe_int(times.get("est_off")),
                "est_on": _safe_int(times.get("est_on")),
                "est_in": _safe_int(times.get("est_in")),
                "est_ete_sec": _safe_int(times.get("est_time_enroute")),
                "sched_ete_sec": _safe_int(times.get("sched_time_enroute")),
            },
            "fuel": {
                "plan_ramp_kg": _safe_int(fuel.get("plan_ramp")),
                "plan_landing_kg": _safe_int(fuel.get("plan_landing")),
                "enroute_burn_kg": _safe_int(fuel.get("enroute_burn")),
            },
            "weights": {
                "pax": _safe_int(weights.get("pax_count")),
                "est_zfw_kg": _safe_int(weights.get("est_zfw")),
                "est_tow_kg": _safe_int(weights.get("est_tow")),
                "est_ldw_kg": _safe_int(weights.get("est_ldw")),
            },
            "waypoints": waypoints,
        }

        with self._lock:
            self._userid = uid
            self._ofp = parsed
            self._last_fetch = now
            self._last_error = ""
        return dict(parsed)

    def lookup_callsign_route(self, callsign: str) -> Optional[Dict[str, Any]]:
        """Free zero-key fallback lookup via api.adsbdb.com/v0/callsign/{callsign}."""
        cs = "".join(c for c in (callsign or "").upper() if c.isalnum())
        if len(cs) < 3:
            return None
        with self._lock:
            if cs in self._callsign_cache:
                return self._callsign_cache[cs]

        res_data: Optional[Dict[str, Any]] = None
        try:
            req = urllib.request.Request(f"https://api.adsbdb.com/v0/callsign/{cs}", headers={"User-Agent": USER_AGENT})
            with urllib.request.urlopen(req, timeout=4.0) as r:
                raw = json.loads(r.read().decode("utf-8", "ignore"))
            route = ((raw.get("response") or {}).get("flightroute") or {})
            if route.get("origin") and route.get("destination"):
                orig = route["origin"]
                dest = route["destination"]
                airl = route.get("airline") or {}
                res_data = {
                    "callsign": route.get("callsign") or cs,
                    "callsign_iata": route.get("callsign_iata") or "",
                    "airline_name": airl.get("name") or resolve_airline_name(airl.get("icao", ""), cs),
                    "origin_icao": (orig.get("icao_code") or "").upper(),
                    "dest_icao": (dest.get("icao_code") or "").upper(),
                }
        except Exception:
            res_data = None

        with self._lock:
            self._callsign_cache[cs] = res_data
        return res_data

    def _search_wikimedia_aircraft(self, query: str, require_token: str = "") -> Optional[str]:
        """Search Wikimedia Commons for a clean landscape aircraft photo matching optional token."""
        try:
            u = "https://commons.wikimedia.org/w/api.php?" + urllib.parse.urlencode({
                "action": "query",
                "generator": "search",
                "gsrsearch": query,
                "gsrnamespace": 6,
                "gsrlimit": 8,
                "prop": "imageinfo",
                "iiprop": "url|mime|size",
                "iiurlwidth": 800,
                "format": "json",
            })
            req = urllib.request.Request(u, headers={"User-Agent": USER_AGENT})
            with urllib.request.urlopen(req, timeout=4.0) as r:
                data = json.loads(r.read().decode("utf-8", "ignore"))
        except Exception:
            return None

        best_score = -1
        best_url: Optional[str] = None
        tok_up = (require_token or "").strip().upper().replace("Ï", "I").replace("É", "E").replace("È", "E")
        for page in (data.get("query") or {}).get("pages", {}).values():
            title = (page.get("title") or "").upper().replace("Ï", "I").replace("É", "E").replace("È", "E")
            if tok_up and tok_up not in title:
                continue
            info = (page.get("imageinfo") or [{}])[0]
            mime = (info.get("mime") or "").lower()
            if not mime.startswith("image/") or "svg" in mime:
                continue
            w = int(info.get("width") or 0)
            h = int(info.get("height") or 0)
            if w < 500 or h <= 0 or w <= h:
                continue
            ratio = w / float(h)
            if ratio < 1.15 or ratio > 2.4:
                continue
            score = 10
            if w >= 900:
                score += 3
            if any(bad in title for bad in ("COCKPIT", "CABIN", "SEAT", "INTERIOR", "WINGLET", "NOSE CONE", "ENGINE")):
                score -= 6
            cand_url = info.get("thumburl") or info.get("url")
            if cand_url and score > best_score:
                best_score = score
                best_url = cand_url
        return best_url

    def get_aircraft_photo(
        self,
        aircraft_name: str,
        aircraft_icao: str = "",
        reg: str = "",
        airline: str = "",
    ) -> Optional[str]:
        reg_u = (reg or "").strip().upper()
        airline_c = (airline or "").strip()
        icao_u = (aircraft_icao or "").strip().upper()
        name_c = (aircraft_name or "").strip()
        key = f"{reg_u}|{airline_c.upper()}|{icao_u}|{name_c.upper()}"
        if key == "|||":
            return None
        with self._lock:
            if key in self._aircraft_photo_cache:
                return self._aircraft_photo_cache[key]

        url: Optional[str] = None
        # 1. Exact registration lookup via Wikimedia Commons (high-res real airframe livery photo)
        if reg_u and reg_u not in ("---", "NONE", "N/A"):
            url = self._search_wikimedia_aircraft(f'"{reg_u}"', require_token=reg_u)

        # 2. Airline + base aircraft type lookup (avoids generic mismatched livery like Delta on Air Caraibes)
        base_type = (name_c.split("-")[0] or icao_u).strip()
        if not url and airline_c and airline_c not in ("Private / Sim", "SimFlight") and base_type:
            clean_airl = airline_c.replace("ï", "i").replace("Ï", "I").replace("é", "e").replace("É", "E")
            airl_tokens = [w for w in clean_airl.upper().split() if w not in ("AIR", "LINES", "AIRWAYS", "AIRLINES") and len(w) >= 3]
            req_tok = airl_tokens[0][:6] if airl_tokens else clean_airl.upper()
            url = self._search_wikimedia_aircraft(f"{clean_airl} {base_type}", require_token=req_tok)

        # 3. Free airport-data.com registration thumbnail fallback
        if not url and reg_u and reg_u not in ("---", "NONE", "N/A"):
            try:
                req = urllib.request.Request(
                    f"https://airport-data.com/api/ac_thumb.json?r={urllib.parse.quote(reg_u)}&n=1",
                    headers={"User-Agent": USER_AGENT},
                )
                with urllib.request.urlopen(req, timeout=3.0) as r:
                    ad = json.loads(r.read().decode("utf-8", "ignore"))
                if ad.get("data"):
                    url = ad["data"][0].get("image") or None
            except Exception:
                url = None

        # 4. Generic Wikipedia model summary fallback
        if not url:
            wiki_titles = {
                "A388": "Airbus_A380", "A380": "Airbus_A380",
                "A359": "Airbus_A350", "A35K": "Airbus_A350",
                "A333": "Airbus_A330", "A332": "Airbus_A330", "A339": "Airbus_A330neo",
                "A320": "Airbus_A320_family", "A20N": "Airbus_A320neo_family",
                "A321": "Airbus_A321", "A21N": "Airbus_A321",
                "BCS3": "Airbus_A220", "BCS1": "Airbus_A220",
                "B77W": "Boeing_777", "B789": "Boeing_787_Dreamliner", "B738": "Boeing_737_Next_Generation",
                "B38M": "Boeing_737_MAX", "B748": "Boeing_747-8",
            }
            slug = wiki_titles.get(icao_u) or urllib.parse.quote((name_c or icao_u).replace(" ", "_"))
            if slug:
                try:
                    req = urllib.request.Request(
                        f"https://en.wikipedia.org/api/rest_v1/page/summary/{slug}",
                        headers={"User-Agent": USER_AGENT},
                    )
                    with urllib.request.urlopen(req, timeout=3.0) as r:
                        d = json.loads(r.read().decode("utf-8", "ignore"))
                    thumb = (d.get("thumbnail") or {}).get("source")
                    if thumb and not thumb.lower().endswith(".svg"):
                        url = thumb
                except Exception:
                    url = None

        with self._lock:
            self._aircraft_photo_cache[key] = url
        return url
