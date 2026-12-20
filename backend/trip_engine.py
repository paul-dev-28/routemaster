from datetime import datetime, timedelta, timezone
import json
import math
import os
import re
import time
import requests
from dotenv import load_dotenv

load_dotenv(".env")
API_KEY = os.getenv("RAILRADAR_API_KEY")
HEADERS = {"Authorization": f"Bearer {API_KEY}"} if API_KEY else {}
BASE = "https://api.railradar.in/v1"
IST = timezone(timedelta(hours=5, minutes=30))

CACHE_DIR = "data/raw/cache"
TRAIN_CACHE = os.path.join(CACHE_DIR, "trains")
LIVE_CACHE = os.path.join(CACHE_DIR, "live")
BOARD_CACHE = os.path.join(CACHE_DIR, "boards")
WEATHER_CACHE = os.path.join(CACHE_DIR, "weather.json")
ROAD_CACHE = os.path.join(CACHE_DIR, "roads.json")
STATION_SEARCH_CACHE = os.path.join(CACHE_DIR, "station_search.json")
TRAIN_SEARCH_CACHE = os.path.join(CACHE_DIR, "train_search.json")
CORRIDOR_PATH = "data/raw/corridor.json"

SEED_STATIONS = [
    {"code": "ASN", "name": "Asansol Jn", "lat": 23.69132, "lng": 86.97534},
    {"code": "RNG", "name": "Raniganj", "lat": 23.6199, "lng": 87.1204},
    {"code": "UDL", "name": "Andal Jn", "lat": 23.5724, "lng": 87.1856},
    {"code": "DGR", "name": "Durgapur", "lat": 23.4958, "lng": 87.3198},
    {"code": "PAN", "name": "Panagarh", "lat": 23.4455, "lng": 87.4342},
    {"code": "MNAE", "name": "Mankar", "lat": 23.4282, "lng": 87.5608},
    {"code": "BWN", "name": "Bardhaman", "lat": 23.24976, "lng": 87.87004},
    {"code": "SKG", "name": "Shaktigarh", "lat": 23.1972, "lng": 87.9718},
    {"code": "MYM", "name": "Memari", "lat": 23.1757, "lng": 88.0972},
    {"code": "BDC", "name": "Bandel Jn", "lat": 22.9225, "lng": 88.3788},
    {"code": "SRP", "name": "Serampore", "lat": 22.7556, "lng": 88.3471},
    {"code": "HWH", "name": "Howrah Jn", "lat": 22.58382, "lng": 88.34221},
    {"code": "SDAH", "name": "Sealdah", "lat": 22.5675, "lng": 88.3708},
    {"code": "KOAA", "name": "Kolkata", "lat": 22.6012, "lng": 88.3849},
    {"code": "SHM", "name": "Shalimar", "lat": 22.5567, "lng": 88.3186},
    {"code": "GAYA", "name": "Gaya Jn", "lat": 24.8035, "lng": 84.9994},
    {"code": "DDU", "name": "Pt. Deen Dayal Upadhyaya Jn", "lat": 25.2768, "lng": 83.1197},
    {"code": "PRYJ", "name": "Prayagraj Jn", "lat": 25.4461, "lng": 81.8299},
    {"code": "CNB", "name": "Kanpur Central", "lat": 26.4539, "lng": 80.3510},
    {"code": "NDLS", "name": "New Delhi", "lat": 28.6429, "lng": 77.2191}
]
SEED_MAP = {s["code"]: s for s in SEED_STATIONS}
ER_MAIN_LINE = ["NDLS", "CNB", "PRYJ", "DDU", "GAYA", "ASN", "RNG", "UDL", "DGR", "PAN", "MNAE", "BWN", "SKG", "MYM", "BDC", "SRP", "HWH"]
KOLKATA_TERMINALS = {"HWH", "SDAH", "KOAA", "SHM"}
DELHI_TERMINALS = {"NDLS", "ANVT", "NZM", "DLI", "DEC"}
TERMINAL_NAMES = {
    "HWH": "Howrah Jn", "SDAH": "Sealdah", "KOAA": "Kolkata", "SHM": "Shalimar",
    "SRC": "Santragachi", "NDLS": "New Delhi", "ANVT": "Anand Vihar Terminal",
    "NZM": "Hazrat Nizamuddin", "DLI": "Old Delhi Jn", "DEC": "Delhi Cantt"
}

STATION_TRANSFER_MIN = {
    "HWH": 14, "SDAH": 14, "ASN": 10, "BWN": 10, "DGR": 8,
    "RNG": 7, "UDL": 8, "PAN": 7, "MNAE": 7, "SKG": 7,
    "MYM": 7, "BDC": 10, "SRP": 8, "NDLS": 15, "CNB": 12,
    "PRYJ": 12, "DDU": 12, "GAYA": 10
}

BUS_STAND_WALK_MIN = {
    "HWH": 12, "ASN": 10, "BWN": 10, "DGR": 10,
    "RNG": 8, "UDL": 10, "PAN": 8, "BDC": 10, "SRP": 8
}

WMO_LABELS = {
    0: "Clear", 1: "Mostly clear", 2: "Partly cloudy", 3: "Overcast",
    45: "Fog", 48: "Rime fog", 51: "Light drizzle", 53: "Drizzle",
    55: "Dense drizzle", 61: "Light rain", 63: "Rain", 65: "Heavy rain",
    80: "Showers", 81: "Rain showers", 82: "Heavy showers", 95: "Thunderstorm"
}


def _read_json(path, default):
    if os.path.exists(path):
        with open(path) as f:
            return json.load(f)
    return default


def _write_json(path, data):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w") as f:
        json.dump(data, f)


def norm_platform(p):
    if p is None:
        return ""
    s = str(p).strip().upper()
    s = re.sub(r"^(PF|PLAT|PLATFORM|P)\s*\.?\s*", "", s)
    m = re.match(r"^0*(\d+[A-Z]?)$", s)
    return m.group(1) if m else ("" if s in ("TBD", "NA", "NONE", "-") else s)


def parse_iso_ist(val, ref_dt=None):
    if not val:
        return None
    if isinstance(val, datetime):
        return val.astimezone(IST) if val.tzinfo else val.replace(tzinfo=IST)
    s = str(val).strip()
    if re.fullmatch(r"\d{1,2}:\d{2}", s):
        h, m = map(int, s.split(":"))
        base = ref_dt or datetime.now(IST)
        dt = base.replace(hour=h, minute=m, second=0, microsecond=0)
        if dt < base - timedelta(hours=6):
            dt += timedelta(days=1)
        return dt
    try:
        dt = datetime.fromisoformat(s.replace("Z", "+00:00"))
        return dt.astimezone(IST) if dt.tzinfo else dt.replace(tzinfo=IST)
    except Exception:
        return None


def fmt_dt(dt):
    return dt.strftime("%H:%M") if dt else "--:--"


def haversine_km(lat1, lng1, lat2, lng2):
    if None in (lat1, lng1, lat2, lng2):
        return None
    r = 6371.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp, dl = math.radians(lat2 - lat1), math.radians(lng2 - lng1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return round(2 * r * math.asin(math.sqrt(a)), 2)


def round_to(val, step):
    return int(round(val / step) * step)


def estimate_fares(dist_km):
    d = max(1.0, float(dist_km))
    bus_lo = max(12, round_to(d * 1.15, 5))
    bus_hi = max(bus_lo + 10, round_to(d * 2.0, 5))
    taxi_lo = max(120, round_to(110 + d * 14, 10))
    taxi_hi = max(taxi_lo + 40, round_to(150 + d * 19, 10))
    return {
        "bus_min_inr": bus_lo,
        "bus_max_inr": bus_hi,
        "bus_label": f"₹{bus_lo}–₹{bus_hi}",
        "taxi_min_inr": taxi_lo,
        "taxi_max_inr": taxi_hi,
        "taxi_label": f"₹{taxi_lo}–₹{taxi_hi}"
    }


def weather_speed_factor(w):
    if not w:
        return 1.0, 120.0
    vis = w.get("visibility_m")
    label = (w.get("label") or "").lower()
    if vis is not None:
        if vis < 200:
            return 0.45, 45.0
        if vis < 500:
            return 0.62, 60.0
        if vis < 1000:
            return 0.80, 80.0
    if "heavy" in label or "thunder" in label:
        return 0.78, 75.0
    if "rain" in label or "drizzle" in label or "shower" in label:
        return 0.90, 95.0
    return 1.0, 130.0


def _api_get(path, params=None):
    if not API_KEY:
        raise ValueError("RAILRADAR_API_KEY is missing in .env")
    r = requests.get(f"{BASE}{path}", params=params, headers=HEADERS, timeout=15)
    if r.status_code == 404:
        return None
    if r.status_code == 429:
        raise ValueError("RailRadar free-tier limit reached. Please retry in a moment.")
    r.raise_for_status()
    return r.json().get("data")


def search_stations(query):
    q = (query or "").strip()
    if not q:
        return SEED_STATIONS[:12]
    ql = q.lower()
    local_hits = [s for s in SEED_STATIONS if ql in s["name"].lower() or ql in s["code"].lower()]
    if len(q) < 3 and local_hits:
        return local_hits[:8]
    cache = _read_json(STATION_SEARCH_CACHE, {})
    if ql in cache:
        return cache[ql]
    if local_hits and len(local_hits) >= 3:
        return local_hits[:8]
    try:
        data = _api_get("/stations/search", {"q": q}) or []
        out = [
            {
                "code": d.get("code"),
                "name": d.get("name") or d.get("code"),
                "lat": d.get("lat"),
                "lng": d.get("lng")
            }
            for d in data if d.get("code")
        ][:10]
        if out:
            cache[ql] = out
            _write_json(STATION_SEARCH_CACHE, cache)
            return out
    except Exception:
        pass
    return local_hits[:8]


def search_trains(query):
    q = (query or "").strip()
    cached = list_cached_trains()
    if not q:
        return cached[:12]
    ql = q.lower()
    local_hits = [t for t in cached if ql in t["number"].lower() or ql in t["name"].lower()]
    if len(q) < 3:
        return local_hits[:10]
    cache = _read_json(TRAIN_SEARCH_CACHE, {})
    if ql in cache:
        return cache[ql]
    try:
        data = _api_get("/trains/search", {"q": q}) or []
        out = [
            {
                "number": str(d.get("number")),
                "name": d.get("name") or str(d.get("number")),
                "source_name": d.get("sourceName") or d.get("source") or "",
                "dest_name": d.get("destName") or d.get("destination") or d.get("dest") or ""
            }
            for d in data if d.get("number")
        ][:10]
        if out:
            cache[ql] = out
            _write_json(TRAIN_SEARCH_CACHE, cache)
            return out
    except Exception:
        pass
    return local_hits[:10]


def list_cached_trains():
    out = {}
    if os.path.exists(CORRIDOR_PATH):
        for item in _read_json(CORRIDOR_PATH, {}).get("trains", []):
            info = item.get("train", {})
            if info.get("number"):
                out[str(info["number"])] = info.get("name", str(info["number"]))
    for folder in (TRAIN_CACHE, LIVE_CACHE):
        if os.path.exists(folder):
            for fname in os.listdir(folder):
                if fname.endswith(".json"):
                    raw = _read_json(os.path.join(folder, fname), {})
                    data = raw.get("data", raw)
                    info = data.get("train", {}) if isinstance(data, dict) else {}
                    num = info.get("number") or data.get("trainNumber")
                    name = info.get("name") or data.get("trainName") or num
                    if num:
                        out[str(num)] = name
    return [{"number": k, "name": v} for k, v in sorted(out.items())]


def load_static_train(num):
    num = str(num).strip()
    path = os.path.join(TRAIN_CACHE, f"{num}.json")
    if os.path.exists(path):
        return _read_json(path, {})
    if os.path.exists(CORRIDOR_PATH):
        for item in _read_json(CORRIDOR_PATH, {}).get("trains", []):
            if str(item.get("train", {}).get("number")) == num:
                _write_json(path, item)
                return item
    data = _api_get(f"/trains/{num}", {"haltsOnly": "true"})
    if not data or not data.get("route"):
        raise ValueError(f"Train {num} was not found.")
    _write_json(path, data)
    return data


def load_live_train(num, refresh=False, train_date=None):
    num = str(num).strip()
    if not re.fullmatch(r"\d{4,5}", num):
        raise ValueError(f"Enter a valid 4 or 5-digit train number (got {num}).")
    path = os.path.join(LIVE_CACHE, f"{num}.json")
    now = int(time.time())
    if not refresh and os.path.exists(path):
        saved = _read_json(path, {})
        if now - saved.get("_fetched_ts", 0) < 60 and saved.get("data"):
            return saved["data"]
    if not refresh and num == "12301" and os.path.exists("data/raw/cache/live_12301.json"):
        raw = _read_json("data/raw/cache/live_12301.json", {})
        if raw.get("data") and not os.path.exists(path):
            _write_json(path, {"_fetched_ts": now, "data": raw["data"]})
            return raw["data"]
    try:
        data = _api_get(f"/trains/{num}/live", {"date": train_date} if train_date else None)
        if data and data.get("route"):
            _write_json(path, {"_fetched_ts": now, "data": data})
            return data
    except ValueError:
        raise
    except Exception:
        pass
    static = load_static_train(num)
    return {
        "trainNumber": num,
        "trainName": static["train"]["name"],
        "isLive": False,
        "status": "scheduled",
        "trackingMode": "timetable",
        "lastUpdatedAt": None,
        "delayMinutes": 0,
        "currentLocation": None,
        "previousHalt": None,
        "nextHalt": None,
        "train": static["train"],
        "route": static["route"]
    }


def load_station_board(code, refresh=False):
    code = code.upper().strip()
    path = os.path.join(BOARD_CACHE, f"{code}.json")
    now = int(time.time())
    if not refresh and os.path.exists(path):
        saved = _read_json(path, {})
        if now - saved.get("_fetched_ts", 0) < 120 and saved.get("data"):
            return saved["data"]
    data = _api_get(f"/stations/{code}/live")
    if data:
        _write_json(path, {"_fetched_ts": now, "data": data})
    return data or {"station": SEED_MAP.get(code, {"code": code, "name": code}), "trains": []}


def get_station_meta(code):
    code = code.upper().strip()
    if code in SEED_MAP:
        return SEED_MAP[code]
    for hits in _read_json(STATION_SEARCH_CACHE, {}).values():
        for s in hits:
            if s.get("code") == code:
                return s
    hits = search_stations(code)
    for s in hits:
        if s.get("code") == code:
            return s
    return {"code": code, "name": code, "lat": None, "lng": None}


def get_weather(code, lat, lng):
    if lat is None or lng is None:
        return {"temp_c": None, "visibility_m": None, "label": "No coords", "foggy": False}
    cache = _read_json(WEATHER_CACHE, {})
    now = int(time.time())
    hit = cache.get(code)
    if hit and now - hit.get("ts", 0) < 900:
        return hit["data"]
    try:
        r = requests.get(
            "https://api.open-meteo.com/v1/forecast",
            params={
                "latitude": lat, "longitude": lng,
                "current": "temperature_2m,relative_humidity_2m,wind_speed_10m,weather_code",
                "hourly": "visibility", "forecast_days": 1
            },
            timeout=10
        )
        r.raise_for_status()
        d = r.json()
        cur = d.get("current", {})
        hourly = d.get("hourly", {})
        times = hourly.get("time", [])
        vis_list = hourly.get("visibility", [])
        vis = vis_list[0] if vis_list else None
        cur_hour = (cur.get("time") or "")[:13]
        for idx, t in enumerate(times):
            if t.startswith(cur_hour) and idx < len(vis_list):
                vis = vis_list[idx]
                break
        wcode = cur.get("weather_code")
        label = WMO_LABELS.get(wcode, "Clear" if (vis is None or vis >= 1500) else "Haze")
        foggy = (vis is not None and vis < 1000) or wcode in (45, 48)
        data = {
            "temp_c": cur.get("temperature_2m"),
            "humidity": cur.get("relative_humidity_2m"),
            "wind_speed": cur.get("wind_speed_10m"),
            "visibility_m": int(vis) if vis is not None else None,
            "label": "Dense fog" if (vis is not None and vis < 200) else label,
            "foggy": foggy
        }
        cache[code] = {"ts": now, "data": data}
        _write_json(WEATHER_CACHE, cache)
        return data
    except Exception:
        return {"temp_c": None, "visibility_m": None, "label": "Unavailable", "foggy": False}



def get_weather_batch(stations):
    cache = _read_json(WEATHER_CACHE, {})
    now = int(time.time())
    out = {}
    need = []
    for st in stations:
        code = st.get("code")
        if not code:
            continue
        hit = cache.get(code)
        if hit and now - hit.get("ts", 0) < 900:
            out[code] = hit["data"]
            continue
        lat, lng = st.get("lat"), st.get("lng")
        if lat is None or lng is None:
            meta = get_station_meta(code)
            lat, lng = meta.get("lat"), meta.get("lng")
        if lat is None or lng is None:
            out[code] = {"temp_c": None, "visibility_m": None, "label": "No coords", "foggy": False}
            continue
        need.append((code, lat, lng))

    if need:
        try:
            lats = ",".join(f"{x[1]:.4f}" for x in need)
            lngs = ",".join(f"{x[2]:.4f}" for x in need)
            r = requests.get(
                "https://api.open-meteo.com/v1/forecast",
                params={
                    "latitude": lats,
                    "longitude": lngs,
                    "current": "temperature_2m,weather_code",
                    "hourly": "visibility",
                    "forecast_days": 1
                },
                timeout=12
            )
            r.raise_for_status()
            payload = r.json()
            items = payload if isinstance(payload, list) else [payload]
            for (code, _, _), d in zip(need, items):
                cur = d.get("current", {})
                hourly = d.get("hourly", {})
                times = hourly.get("time", [])
                vis_list = hourly.get("visibility", [])
                vis = vis_list[0] if vis_list else None
                cur_hour = (cur.get("time") or "")[:13]
                for idx, t in enumerate(times):
                    if t.startswith(cur_hour) and idx < len(vis_list):
                        vis = vis_list[idx]
                        break
                wcode = cur.get("weather_code")
                label = WMO_LABELS.get(wcode, "Clear" if (vis is None or vis >= 1500) else "Haze")
                foggy = (vis is not None and vis < 1000) or wcode in (45, 48)
                data = {
                    "temp_c": cur.get("temperature_2m"),
                    "visibility_m": int(vis) if vis is not None else None,
                    "label": "Dense fog" if (vis is not None and vis < 200) else label,
                    "foggy": foggy
                }
                cache[code] = {"ts": now, "data": data}
                out[code] = data
            _write_json(WEATHER_CACHE, cache)
        except Exception as e:
            for code, _, _ in need:
                out[code] = {"temp_c": None, "visibility_m": None, "label": f"Weather err", "foggy": False}
    return out

def get_road(a, b):
    if None in (a.get("lat"), a.get("lng"), b.get("lat"), b.get("lng")):
        return None
    cache = _read_json(ROAD_CACHE, {})
    key = f"{a['code']}_{b['code']}"
    if a["code"] != "GPS" and b["code"] != "GPS" and key in cache:
        return cache[key]
    try:
        url = f"https://router.project-osrm.org/route/v1/driving/{a['lng']},{a['lat']};{b['lng']},{b['lat']}"
        r = requests.get(url, params={"overview": "false"}, timeout=10)
        r.raise_for_status()
        route = r.json()["routes"][0]
        car_min = max(1, round(route["duration"] / 60))
        dist_km = round(route["distance"] / 1000, 1)
        val = {
            "from": a["code"], "from_name": a["name"],
            "to": b["code"], "to_name": b["name"],
            "distance_km": dist_km,
            "car_min": car_min,
            "bus_min": math.ceil(car_min * 1.25),
            "taxi_min": math.ceil(car_min * 1.05),
            "fares": estimate_fares(dist_km)
        }
        if a["code"] != "GPS" and b["code"] != "GPS":
            cache[key] = val
            _write_json(ROAD_CACHE, cache)
        return val
    except Exception:
        d = haversine_km(a["lat"], a["lng"], b["lat"], b["lng"])
        if d is None:
            return None
        road_d = round(d * 1.22, 1)
        car_min = max(5, round(road_d / 38 * 60))
        return {
            "from": a["code"], "from_name": a["name"],
            "to": b["code"], "to_name": b["name"],
            "distance_km": road_d,
            "car_min": car_min,
            "bus_min": math.ceil(car_min * 1.25),
            "taxi_min": math.ceil(car_min * 1.05),
            "fares": estimate_fares(road_d)
        }


def _norm_entry(e, ref_dt):
    st_obj = e.get("station") if isinstance(e.get("station"), dict) else {}
    code = e.get("stationCode") or st_obj.get("code") or ""
    name = e.get("stationName") or st_obj.get("name") or SEED_MAP.get(code, {}).get("name", code)
    lat = e.get("lat") or st_obj.get("lat") or SEED_MAP.get(code, {}).get("lat")
    lng = e.get("lng") or st_obj.get("lng") or SEED_MAP.get(code, {}).get("lng")
    sched_arr = parse_iso_ist(e.get("scheduledArrival") or e.get("arrival"), ref_dt)
    sched_dep = parse_iso_ist(e.get("scheduledDeparture") or e.get("departure"), ref_dt)
    rep_arr = parse_iso_ist(e.get("expectedArrival") or e.get("estimatedArrival") or e.get("actualArrival"), ref_dt)
    rep_dep = parse_iso_ist(e.get("expectedDeparture") or e.get("estimatedDeparture") or e.get("actualDeparture"), ref_dt)
    return {
        "seq": int(e.get("sequence") or 0),
        "code": code,
        "name": name,
        "lat": lat,
        "lng": lng,
        "is_halt": bool(e.get("isHalt", True)),
        "status": e.get("status") or "",
        "distance": float(e.get("distance") or 0),
        "speed_next": e.get("speedToNextStationKmph"),
        "halt_min": float(e.get("haltMinutes") or 2),
        "platform": norm_platform(e.get("platform") or e.get("expectedPlatform")),
        "sched_arr": sched_arr,
        "sched_dep": sched_dep,
        "rep_arr": rep_arr,
        "rep_dep": rep_dep,
        "delay_min": e.get("arrivalDelay") if e.get("arrivalDelay") is not None else e.get("delayMinutes")
    }


def _route_stops(live_data, ref_dt):
    return [_norm_entry(e, ref_dt) for e in live_data.get("route", [])]


def _estimate_train_progress(live_data, entries, target_code):
    now_ist = datetime.now(IST)
    last_dt = parse_iso_ist(live_data.get("lastUpdatedAt"), now_ist) or now_ist
    staleness_min = max(0, round((now_ist - last_dt).total_seconds() / 60)) if live_data.get("isLive") else 0
    delay_min = int(live_data.get("delayMinutes") or 0)
    cur = live_data.get("currentLocation") or {}
    cur_seq = int(cur.get("sequence") or 0)
    cur_dist = cur.get("distanceFromOriginKm")
    if cur_dist is None and cur_seq:
        match = next((e for e in entries if e["seq"] == cur_seq), None)
        cur_dist = match["distance"] if match else 0.0
    cur_dist = float(cur_dist or 0.0)

    target_idx = next((i for i, e in enumerate(entries) if e["code"] == target_code), None)
    if target_idx is None:
        return None

    anchor_idx = 0
    if live_data.get("isLive") and cur_seq:
        for i, e in enumerate(entries):
            if e["seq"] <= cur_seq:
                anchor_idx = i
            else:
                break

    already_passed = live_data.get("isLive") and anchor_idx > target_idx
    if already_passed:
        return {
            "already_passed": True,
            "last_dt": last_dt,
            "staleness_min": staleness_min,
            "delay_min": delay_min,
            "cur_dist": cur_dist,
            "target": entries[target_idx],
            "upcoming_halts": [],
            "anchor": entries[anchor_idx]
        }

    upcoming_slice = entries[anchor_idx:target_idx + 1]
    halts_with_wx = []
    fog_stops = []
    halts_only = [e for e in upcoming_slice if e["is_halt"]]
    for e in halts_only:
        if e["lat"] is None or e["lng"] is None:
            meta = get_station_meta(e["code"])
            e["lat"] = meta.get("lat")
            e["lng"] = meta.get("lng")
    wx_map = get_weather_batch(halts_only[:12])
    for e in upcoming_slice:
        if e["is_halt"]:
            w = wx_map.get(e["code"]) or {"temp_c": None, "visibility_m": None, "label": "Unavailable", "foggy": False}
            e["weather"] = w
            if w.get("foggy"):
                fog_stops.append(e["name"])
        else:
            e["weather"] = None

    anchor_wx = next((e["weather"] for e in upcoming_slice if e.get("weather")), None)
    elapsed_min = 0.0
    prev_dist = max(cur_dist, entries[anchor_idx]["distance"]) if live_data.get("isLive") else entries[anchor_idx]["distance"]
    base_time = last_dt if live_data.get("isLive") else (entries[anchor_idx]["sched_dep"] or entries[anchor_idx]["sched_arr"] or now_ist)

    for i in range(anchor_idx, target_idx + 1):
        e = entries[i]
        if i > anchor_idx:
            seg_km = max(0.0, e["distance"] - prev_dist)
            prev = entries[i - 1]
            speed = prev.get("speed_next")
            if not speed or speed < 15:
                if prev["sched_dep"] and (e["sched_arr"] or e["sched_dep"]):
                    t1 = prev["sched_dep"]
                    t2 = e["sched_arr"] or e["sched_dep"]
                    mins = max(1.0, (t2 - t1).total_seconds() / 60)
                    speed = (max(0.1, e["distance"] - prev["distance"]) / mins) * 60
                else:
                    speed = 55.0
            speed = max(15.0, min(135.0, float(speed)))
            wx = e.get("weather") or prev.get("weather") or anchor_wx
            factor, cap = weather_speed_factor(wx)
            eff_speed = max(12.0, min(cap, speed * factor))
            elapsed_min += (seg_km / eff_speed) * 60.0
            prev_dist = max(prev_dist, e["distance"])
        physics_arr = base_time + timedelta(minutes=elapsed_min)
        if e["is_halt"]:
            if e["rep_arr"]:
                reported_arr = e["rep_arr"]
            elif e["sched_arr"]:
                reported_arr = e["sched_arr"] + timedelta(minutes=delay_min if live_data.get("isLive") else 0)
            else:
                reported_arr = e["sched_dep"] + timedelta(minutes=delay_min if live_data.get("isLive") else 0) if e["sched_dep"] else physics_arr

            if live_data.get("isLive") and reported_arr:
                blended = physics_arr if physics_arr > reported_arr + timedelta(minutes=10) else (
                    physics_arr + timedelta(minutes=((reported_arr - physics_arr).total_seconds() / 60) * 0.45)
                )
            else:
                blended = physics_arr

            if i < target_idx and i > anchor_idx:
                elapsed_min += e["halt_min"]
            physics_dep = base_time + timedelta(minutes=elapsed_min)
            dist_left = max(0.0, round(e["distance"] - prev_dist, 1)) if i == anchor_idx else max(0.0, round(e["distance"] - (cur_dist if live_data.get("isLive") else entries[anchor_idx]["distance"]), 1))
            halts_with_wx.append({
                "code": e["code"],
                "name": e["name"],
                "lat": e["lat"],
                "lng": e["lng"],
                "platform": e["platform"] or "TBD",
                "distance_km": round(e["distance"], 1),
                "dist_from_now_km": dist_left,
                "sched_arr_fmt": fmt_dt(e["sched_arr"] or e["sched_dep"]),
                "sched_arr_dt": e["sched_arr"] or e["sched_dep"],
                "physics_eta": physics_arr,
                "reported_eta": reported_arr,
                "eta_dt": blended,
                "eta_fmt": fmt_dt(blended),
                "dep_dt": physics_dep if i < target_idx else blended,
                "dep_fmt": fmt_dt(physics_dep if i < target_idx else blended),
                "weather": e["weather"] or {"temp_c": None, "visibility_m": None, "label": "Unknown", "foggy": False}
            })

    target_halt = halts_with_wx[-1] if halts_with_wx else None
    uncert = max(2, round(staleness_min * 0.4 + (7 if fog_stops else 2))) if live_data.get("isLive") else 4
    low_dt = target_halt["eta_dt"] - timedelta(minutes=max(1, uncert // 2)) if target_halt else None
    high_dt = target_halt["eta_dt"] + timedelta(minutes=uncert) if target_halt else None

    return {
        "already_passed": False,
        "last_dt": last_dt,
        "staleness_min": staleness_min,
        "delay_min": delay_min,
        "cur_dist": cur_dist,
        "target": target_halt,
        "upcoming_halts": halts_with_wx,
        "fog_stops": sorted(set(fog_stops)),
        "uncertainty_min": uncert,
        "eta_low_fmt": fmt_dt(low_dt),
        "eta_high_fmt": fmt_dt(high_dt),
        "anchor": entries[anchor_idx]
    }


def _corridor_serves(junction_code, target_code, dest_code):
    if not dest_code:
        return "unknown"
    if dest_code == target_code:
        return "direct_dest"
    if dest_code in KOLKATA_TERMINALS and target_code in KOLKATA_TERMINALS:
        return "nearby_terminal"
    if dest_code in DELHI_TERMINALS and target_code in DELHI_TERMINALS:
        return "nearby_terminal"
    if junction_code in ER_MAIN_LINE and target_code in ER_MAIN_LINE:
        ji = ER_MAIN_LINE.index(junction_code)
        ti = ER_MAIN_LINE.index(target_code)
        if ti > ji and dest_code in KOLKATA_TERMINALS:
            return "likely_via"
        if ti < ji and dest_code in DELHI_TERMINALS:
            return "likely_via"
        if dest_code in ER_MAIN_LINE:
            di = ER_MAIN_LINE.index(dest_code)
            if ji < ti <= di or di <= ti < ji:
                return "likely_via"
    return "unverified"


def _parse_board_trains(board_data, junction_code, target_code, exclude_num, after_dt, ref_dt):
    trains = board_data.get("trains") or []
    out = []
    for item in trains:
        tr = item.get("train") if isinstance(item.get("train"), dict) else {}
        stop = item.get("stop") if isinstance(item.get("stop"), dict) else {}
        live = item.get("live") if isinstance(item.get("live"), dict) else {}
        if stop.get("isHalt") is False:
            continue
        live_type = str(live.get("type") or "").lower()
        if live_type in ("cancelled", "departed"):
            continue
        num = str(tr.get("number") or item.get("trainNumber") or item.get("number") or "").strip()
        if not num or num == str(exclude_num):
            continue
        name = tr.get("name") or item.get("trainName") or item.get("name") or f"Train {num}"
        dest_obj = tr.get("destination") or item.get("destination") or item.get("to") or ""
        if isinstance(dest_obj, dict):
            dest_code = (dest_obj.get("code") or "").upper()
            dest_name = dest_obj.get("name") or TERMINAL_NAMES.get(dest_code) or SEED_MAP.get(dest_code, {}).get("name", dest_code)
        else:
            dest_code = str(dest_obj).upper()
            dest_name = TERMINAL_NAMES.get(dest_code) or SEED_MAP.get(dest_code, {}).get("name", dest_code)
        dep_raw = (
            live.get("expectedDepartureTime")
            or live.get("expectedArrivalTime")
            or stop.get("departure")
            or stop.get("arrival")
            or item.get("expectedDeparture")
            or item.get("scheduledDeparture")
        )
        dep_dt = parse_iso_ist(dep_raw, ref_dt)
        if not dep_dt:
            continue
        if after_dt and dep_dt < after_dt - timedelta(minutes=2):
            continue
        plat = norm_platform(live.get("expectedPlatform") or live.get("platform") or stop.get("platform") or item.get("platform"))
        delay = int(live.get("delayMinutes") or item.get("delayMinutes") or 0)
        cached_match = None
        for folder in (LIVE_CACHE, TRAIN_CACHE):
            cp = os.path.join(folder, f"{num}.json")
            if os.path.exists(cp):
                raw = _read_json(cp, {})
                d = raw.get("data", raw)
                route = d.get("route") or []
                codes = [((r.get("stationCode") or (r.get("station") or {}).get("code") or "").upper()) for r in route]
                if junction_code in codes and target_code in codes and codes.index(junction_code) < codes.index(target_code):
                    cached_match = "verified_stop"
                    break
        match_kind = cached_match or _corridor_serves(junction_code, target_code, dest_code)
        if match_kind == "unverified":
            continue
        out.append({
            "number": num,
            "name": name,
            "dest_code": dest_code,
            "dest_name": dest_name,
            "dep_dt": dep_dt,
            "dep_fmt": fmt_dt(dep_dt),
            "platform": plat or "TBD",
            "delay_min": delay,
            "is_live": bool(live and live_type not in ("", "scheduled")),
            "match_kind": match_kind
        })
    out.sort(key=lambda x: x["dep_dt"])
    return out



BETWEEN_CACHE = os.path.join(CACHE_DIR, "between")

def connection_probability(eta_dt, dep_dt, req_transfer_min, fog_count, staleness_min, is_live_1, is_live_2, dist_left_km=None):
    mu = (dep_dt - eta_dt).total_seconds() / 60.0 - req_transfer_min
    d_km = float(dist_left_km) if dist_left_km is not None else 120.0
    sigma1 = 3.0 + (0.04 * min(d_km, 800.0)) + (fog_count * 4.5) + (staleness_min * 0.35)
    if not is_live_1:
        sigma1 += 8.0
    sigma2 = 4.0 + (2.5 * fog_count) + (0.0 if is_live_2 else 8.0)
    sigma = max(4.0, math.sqrt(sigma1 * sigma1 + sigma2 * sigma2))
    z = mu / (sigma * math.sqrt(2.0))
    prob = 0.5 * (1.0 + math.erf(z))
    return max(0, min(100, round(prob * 100))), round(sigma, 1)


def _fmt_dur(mins):
    if mins is None or mins < 0:
        return ""
    h, m = divmod(int(mins), 60)
    if h and m:
        return f"{h}h {m}m"
    return f"{h}h" if h else f"{m}m"

def _fmt_day_time(dt, ref_date=None):
    if not dt:
        return ""
    t = dt.strftime("%H:%M")
    if ref_date and dt.date() != ref_date:
        diff = (dt.date() - ref_date).days
        if diff == 1:
            return f"{t} (tomorrow)"
        return f"{dt.strftime('%a %d %b')} {t}"
    return f"{t}"

def _plain_status(cp, margin, same_platform):
    if margin < 0:
        return f"Likely miss ({abs(margin)}m short)"
    cap = min(95, int(cp))
    if same_platform and margin <= 4:
        return f"Tight · same platform (~{cap}%)"
    if cap >= 85:
        return f"Easy catch (~{cap}%)"
    if cap >= 65:
        return f"Likely (~{cap}%)"
    return f"Risky (~{cap}%)"

def _parse_hhmm_on_date(hhmm, date_obj, tz):
    if not hhmm or not isinstance(hhmm, str) or ":" not in hhmm:
        return None
    try:
        hh, mm = hhmm.strip().split(":", 1)
        return datetime(date_obj.year, date_obj.month, date_obj.day, int(hh), int(mm), tzinfo=tz)
    except Exception:
        return None


def fetch_trains_between(junction_code, target_code, exclude_num, after_dt, ref_dt, refresh=False):
    cache_path = os.path.join(BETWEEN_CACHE, f"{junction_code}_{target_code}_v2.json")
    now = int(time.time())
    data = None
    if not refresh and os.path.exists(cache_path):
        saved = _read_json(cache_path, {})
        if now - saved.get("_fetched_ts", 0) < 21600 and saved.get("data") is not None:
            data = saved["data"]
    if data is None:
        exact = _api_get(f"/trains/between/{junction_code}/{target_code}", {"live": "true", "byCity": "false"})
        exact_list = exact if isinstance(exact, list) else ((exact or {}).get("trains") or (exact or {}).get("results") or (exact or {}).get("data") or [])
        if exact_list:
            data = exact
        else:
            data = _api_get(f"/trains/between/{junction_code}/{target_code}", {"live": "true", "byCity": "true"}) or exact
        if data is not None:
            _write_json(cache_path, {"_fetched_ts": now, "data": data})
    if not data:
        return []
    raw_list = data if isinstance(data, list) else (data.get("trains") or data.get("results") or data.get("data") or [])
    tz = (after_dt or ref_dt).tzinfo or IST
    anchor = after_dt or ref_dt
    out = []
    for item in raw_list:
        tr = item.get("train") if isinstance(item.get("train"), dict) else item
        from_obj = item.get("from") or item.get("fromStop") or item.get("sourceStop") or item.get("stop") or {}
        to_obj = item.get("to") or item.get("toStop") or item.get("destStop") or tr.get("destination") or item.get("destination") or {}
        live = item.get("live") if isinstance(item.get("live"), dict) else {}
        num = str(tr.get("number") or tr.get("trainNumber") or item.get("trainNumber") or "").strip()
        if not num or num == str(exclude_num):
            continue
        name = tr.get("name") or tr.get("trainName") or item.get("trainName") or f"Train {num}"
        from_code = str(from_obj.get("code") or junction_code).upper()
        from_name = from_obj.get("name") or from_code
        dest_code = str((to_obj.get("code") if isinstance(to_obj, dict) else to_obj) or target_code).upper()
        dest_name = (to_obj.get("name") if isinstance(to_obj, dict) else None) or TERMINAL_NAMES.get(dest_code, dest_code)
        from_day = int(from_obj.get("day") or 1)
        to_day = int(to_obj.get("day") or from_day) if isinstance(to_obj, dict) else from_day
        duration_min = item.get("duration")
        run_days = {str(d).strip().lower()[:3] for d in (tr.get("runDays") or []) if d}
        delay = int(live.get("delayMinutes") or item.get("delayMinutes") or 0)
        live_active = bool(live and (str(live.get("type") or "").lower() not in ("", "scheduled") or live.get("isLive") is True))

        dep_dt = None
        row_is_live = False
        row_delay = 0

        dep_live_raw = (
            live.get("expectedDepartureTime")
            or live.get("expectedDeparture")
            or from_obj.get("expectedDeparture")
            or live.get("expectedArrivalTime")
        )
        if live_active and dep_live_raw:
            cand = parse_iso_ist(dep_live_raw, ref_dt)
            if cand and cand >= anchor - timedelta(minutes=2):
                dep_dt = cand
                row_is_live = True
                row_delay = delay

        dep_raw = from_obj.get("departure") or item.get("departure") or item.get("departureTime")
        if dep_dt is None and isinstance(dep_raw, str):
            if "T" in dep_raw:
                cand = parse_iso_ist(dep_raw, ref_dt)
                if cand:
                    while cand < anchor - timedelta(hours=3):
                        cand += timedelta(days=1)
                    if cand >= anchor - timedelta(minutes=2):
                        dep_dt = cand
            elif ":" in dep_raw:
                for offset in range(8):
                    d_obj = anchor.date() + timedelta(days=offset)
                    origin_d = d_obj - timedelta(days=max(0, from_day - 1))
                    if run_days and origin_d.strftime("%a").lower()[:3] not in run_days:
                        continue
                    cand = _parse_hhmm_on_date(dep_raw, d_obj, tz)
                    if not cand:
                        continue
                    if cand >= anchor - timedelta(minutes=2):
                        dep_dt = cand
                        break
        if not dep_dt:
            continue

        dest_arr_dt = None
        if isinstance(duration_min, (int, float)) and duration_min > 0:
            dest_arr_dt = dep_dt + timedelta(minutes=int(duration_min))
        elif isinstance(to_obj, dict) and to_obj.get("arrival"):
            arr_date = dep_dt.date() + timedelta(days=max(0, to_day - from_day))
            cand_arr = _parse_hhmm_on_date(to_obj["arrival"], arr_date, tz)
            if cand_arr:
                while cand_arr <= dep_dt:
                    cand_arr += timedelta(days=1)
                dest_arr_dt = cand_arr

        plat_raw = (live.get("expectedPlatform") or live.get("platform")) if row_is_live else None
        plat = norm_platform(plat_raw or from_obj.get("platform") or item.get("platform"))
        out.append({
            "number": num,
            "name": name,
            "from_code": from_code,
            "from_name": from_name,
            "dest_code": dest_code,
            "dest_name": dest_name,
            "dep_dt": dep_dt,
            "dep_fmt": fmt_dt(dep_dt),
            "dest_arr_dt": dest_arr_dt,
            "dest_arr_fmt": fmt_dt(dest_arr_dt) if dest_arr_dt else None,
            "platform": plat or "TBD",
            "delay_min": row_delay,
            "is_live": row_is_live,
            "match_kind": "verified_stop" if (from_code == junction_code and dest_code == target_code) else "nearby_terminal"
        })
    out.sort(key=lambda x: x["dep_dt"])
    return out

def _compute_transfer(leg1_arr_dt, leg2_dep_dt, p1, p2, junction_code, junc_foggy):
    np1 = norm_platform(p1)
    np2 = norm_platform(p2)
    both_known = bool(np1 and np2)
    same_platform = both_known and (np1 == np2)
    if same_platform:
        required_min = 1
    elif both_known:
        required_min = STATION_TRANSFER_MIN.get(junction_code, 10) + (2 if junc_foggy else 0)
    else:
        required_min = max(6, STATION_TRANSFER_MIN.get(junction_code, 10) - 2)
    raw_gap = round((leg2_dep_dt - leg1_arr_dt).total_seconds() / 60)
    margin = raw_gap - required_min
    return {
        "arr_platform": np1 or "TBD",
        "dep_platform": np2 or "TBD",
        "same_platform": same_platform,
        "platforms_known": both_known,
        "required_transfer_min": required_min,
        "raw_buffer_min": raw_gap,
        "rail_margin_min": margin
    }


try:
    from .delay_model import predict_delay_distribution, connection_probability as model_conn_prob
    from .feasibility import evaluate_road_bailout, direct_road_allowed, should_scan_alt_hubs, rank_hubs
except ImportError:
    from delay_model import predict_delay_distribution, connection_probability as model_conn_prob
    from feasibility import evaluate_road_bailout, direct_road_allowed, should_scan_alt_hubs, rank_hubs

def evaluate_journey(leg1_train, junction, destination, leg2_train=None, user_lat=None, user_lng=None, refresh=False, leg1_date=None):
    j_code = (junction or "BWN").upper().strip()
    d_code = (destination or "HWH").upper().strip()
    j_meta = get_station_meta(j_code)
    d_meta = get_station_meta(d_code)

    now_ist = datetime.now(IST)
    live1 = load_live_train(leg1_train, refresh=refresh, train_date=leg1_date)
    ref_dt = parse_iso_ist(live1.get("lastUpdatedAt"), now_ist) or now_ist
    entries1 = _route_stops(live1, ref_dt)
    prog1 = _estimate_train_progress(live1, entries1, j_code)
    if not prog1:
        raise ValueError(f"Train {leg1_train} does not stop at {j_meta['name']}.")
    if prog1["already_passed"]:
        raise ValueError(f"Train {leg1_train} has already passed {j_meta['name']}.")

    j_halt1 = prog1["target"]
    j_foggy = j_halt1["weather"].get("foggy", False)
    cur_loc = live1.get("currentLocation") or {}
    cur_station_name = cur_loc.get("stationName") or prog1["anchor"]["name"]
    cur_dist_left = round(max(0.0, j_halt1["distance_km"] - prog1["cur_dist"]), 1) if live1.get("isLive") else None

    gps_info = None
    if user_lat is not None and user_lng is not None:
        dist_j = haversine_km(user_lat, user_lng, j_meta.get("lat"), j_meta.get("lng"))
        dist_d = haversine_km(user_lat, user_lng, d_meta.get("lat"), d_meta.get("lng"))
        gps_info = {
            "dist_to_junction_km": dist_j,
            "dist_to_dest_km": dist_d,
            "at_junction": dist_j is not None and dist_j <= 3.0
        }

    board = {}
    board_trains = []
    try:
        board_trains = fetch_trains_between(j_code, d_code, leg1_train, j_halt1["eta_dt"] - timedelta(minutes=2), now_ist, refresh=refresh)
    except Exception as e:
        print(f"[between] {j_code}->{d_code}: {e}", flush=True)
        board_trains = []
    if not board_trains:
        try:
            board = load_station_board(j_code, refresh=refresh)
            board_trains = _parse_board_trains(board, j_code, d_code, leg1_train, j_halt1["eta_dt"] - timedelta(minutes=2), now_ist)
        except Exception:
            board_trains = []

    selected_leg2 = None
    leg2_info = None
    if leg2_train and str(leg2_train).strip():
        l2_num = str(leg2_train).strip()
        live2 = load_live_train(l2_num, refresh=refresh)
        ref2 = parse_iso_ist(live2.get("lastUpdatedAt"), now_ist) or now_ist
        entries2 = _route_stops(live2, ref2)
        idx_j2 = next((i for i, e in enumerate(entries2) if e["code"] == j_code), None)
        idx_d2 = next((i for i, e in enumerate(entries2) if e["code"] == d_code), None)
        if idx_j2 is None:
            raise ValueError(f"Connecting train {l2_num} does not stop at {j_meta['name']}.")
        if idx_d2 is None or idx_d2 <= idx_j2:
            raise ValueError(f"Connecting train {l2_num} does not reach {d_meta['name']} after {j_meta['name']}.")

        e_j2 = entries2[idx_j2]
        e_d2 = entries2[idx_d2]
        delay2 = int(live2.get("delayMinutes") or 0)
        dep2_dt = e_j2["rep_dep"] or (e_j2["sched_dep"] + timedelta(minutes=delay2 if live2.get("isLive") else 0) if e_j2["sched_dep"] else None)
        arr_d2 = e_d2["rep_arr"] or (e_d2["sched_arr"] + timedelta(minutes=delay2 if live2.get("isLive") else 0) if e_d2["sched_arr"] else None)
        if not dep2_dt:
            raise ValueError(f"Departure time unavailable for train {l2_num} at {j_meta['name']}.")
        _sched_arr1 = j_halt1.get("sched_arr") or j_halt1.get("sched_arr_dt") or j_halt1.get("sched_dep")
        _d1 = j_halt1.get("delay_min") if j_halt1.get("delay_min") is not None else j_halt1.get("delay")
        _live1 = locals().get("live1")
        if _d1 is None and isinstance(_live1, dict):
            _d1 = _live1.get("delayMinutes")
        if _d1 is None:
            _d1 = locals().get("delay1") or locals().get("leg1_delay") or 0
        _anchor1 = _sched_arr1 if isinstance(_sched_arr1, datetime) else (j_halt1["eta_dt"] - timedelta(minutes=max(0, int(_d1 or 0))))
        while dep2_dt < _anchor1 - timedelta(hours=3):
            dep2_dt += timedelta(days=1)
            if arr_d2:
                arr_d2 += timedelta(days=1)
        leg2_stops = []
        for e in entries2[idx_j2:idx_d2 + 1]:
            if e["is_halt"]:
                dt_show = e["rep_arr"] or ((e["sched_arr"] or e["sched_dep"]) + timedelta(minutes=delay2 if live2.get("isLive") else 0)) if (e["sched_arr"] or e["sched_dep"]) else None
                w = get_weather(e["code"], e["lat"] or SEED_MAP.get(e["code"], {}).get("lat"), e["lng"] or SEED_MAP.get(e["code"], {}).get("lng"))
                leg2_stops.append({
                    "code": e["code"], "name": e["name"],
                    "platform": e["platform"] or "TBD",
                    "eta_fmt": fmt_dt(dt_show),
                    "weather": w
                })
        selected_leg2 = {
            "number": l2_num,
            "name": live2.get("trainName") or live2.get("train", {}).get("name") or l2_num,
            "dep_dt": dep2_dt, "dep_fmt": fmt_dt(dep2_dt),
            "dest_arr_fmt": fmt_dt(arr_d2),
            "platform": e_j2["platform"] or "TBD",
            "delay_min": delay2,
            "is_live": bool(live2.get("isLive", False))
        }
        leg2_info = {**selected_leg2, "stops": leg2_stops}
    elif board_trains:
        pick = next(
            (bt for bt in board_trains if _compute_transfer(j_halt1["eta_dt"], bt["dep_dt"], j_halt1["platform"], bt["platform"], j_code, j_foggy)["rail_margin_min"] >= 0),
            board_trains[0]
        )
        selected_leg2 = {
            "number": pick["number"], "name": pick["name"],
            "dep_dt": pick["dep_dt"], "dep_fmt": pick["dep_fmt"],
            "dest_arr_fmt": pick.get("dest_arr_fmt") or "Check train",
            "platform": pick["platform"], "delay_min": pick["delay_min"],
            "is_live": pick["is_live"], "auto_picked": True
        }

    vis_vals = [
        h["weather"]["visibility_m"]
        for h in prog1.get("upcoming_halts", [])
        if isinstance(h.get("weather"), dict) and h["weather"].get("visibility_m") is not None
    ]
    min_vis_m = min(vis_vals) if vis_vals else None
    _wx_list = [h["weather"] for h in prog1.get("upcoming_halts", []) if isinstance(h.get("weather"), dict)]
    _j_wx = _wx_list[-1] if _wx_list else {}
    _hum_vals = [w["humidity"] for w in _wx_list if w.get("humidity") is not None]
    _tmp_vals = [w["temp_c"] for w in _wx_list if w.get("temp_c") is not None]
    _wnd_vals = [w["wind_speed"] for w in _wx_list if w.get("wind_speed") is not None]
    _max_hum = max(_hum_vals) if _hum_vals else _j_wx.get("humidity")
    _min_tmp = min(_tmp_vals) if _tmp_vals else _j_wx.get("temp_c")
    _avg_wnd = (sum(_wnd_vals) / len(_wnd_vals)) if _wnd_vals else _j_wx.get("wind_speed")
    leg1_features = {
        "train_number": leg1_train,
        "station_code": j_code,
        "dist_left_km": cur_dist_left,
        "current_delay_min": int(live1.get("delayMinutes") or 0),
        "fog_count": len(prog1["fog_stops"]),
        "min_vis_m": min_vis_m,
        "humidity": _max_hum,
        "temperature": _min_tmp,
        "wind_speed": _avg_wnd,
        "staleness_min": prog1["staleness_min"],
        "hour_ist": j_halt1["eta_dt"].hour + j_halt1["eta_dt"].minute / 60.0,
        "sched_dow": j_halt1["eta_dt"].weekday(),
        "is_live": bool(live1.get("isLive", False)),
    }
    pred1 = predict_delay_distribution(leg1_features, is_leg2=False)
    ml_extra_min = round(float(pred1.get("extra_delay_min") or 0.0))
    live_eta1_fmt = fmt_dt(j_halt1["eta_dt"])
    adj_eta1 = j_halt1["eta_dt"] + timedelta(minutes=ml_extra_min)

    transfer = None
    if selected_leg2:
        pred2 = predict_delay_distribution(
            {
                "train_number": selected_leg2.get("number"),
                "station_code": j_code,
                "hour_ist": selected_leg2["dep_dt"].hour + selected_leg2["dep_dt"].minute / 60.0,
                "sched_dow": selected_leg2["dep_dt"].weekday(),
                "fog_count": 1 if j_foggy else 0,
                "min_vis_m": _j_wx.get("visibility_m", min_vis_m),
                "humidity": _j_wx.get("humidity", _max_hum),
                "temperature": _j_wx.get("temp_c", _min_tmp),
                "wind_speed": _j_wx.get("wind_speed", _avg_wnd),
                "is_live": bool(selected_leg2.get("is_live", False)),
            },
            is_leg2=True,
        )
        ml_extra2 = round(float(pred2.get("extra_delay_min") or 0.0))
        adj_dep_dt = selected_leg2["dep_dt"] + timedelta(minutes=ml_extra2)
        t_calc = _compute_transfer(adj_eta1, adj_dep_dt, j_halt1["platform"], selected_leg2["platform"], j_code, j_foggy)
        catch_prob, spread_min = model_conn_prob(
            adj_eta1, adj_dep_dt, t_calc["required_transfer_min"],
            pred1["sigma_min"], pred2["sigma_min"],
        )
        transfer = {
            "station": j_code, "station_name": j_meta["name"],
            "leg1_arr_fmt": j_halt1["eta_fmt"],
            "leg1_window": f"{prog1['eta_low_fmt']}–{prog1['eta_high_fmt']}",
            "leg2_dep_fmt": selected_leg2["dep_fmt"],
            "catch_prob_pct": catch_prob,
            "spread_min": spread_min,
            "predicted_extra_delay_min": pred1["extra_delay_min"],
            "delay_model": pred1["model"],
            **t_calc
        }

    bailout_options = []
    prior_halts = prog1["upcoming_halts"][:-1]
    if selected_leg2:
        for s in prior_halts[-3:]:
            air_km = haversine_km(s.get("lat"), s.get("lng"), j_meta.get("lat"), j_meta.get("lng"))
            if air_km is not None and air_km > 55.0:
                continue
            road = get_road(s, j_meta)
            if not road:
                continue
            stop_foggy = j_foggy or bool(s.get("weather", {}).get("foggy")) if isinstance(s.get("weather"), dict) else j_foggy
            bus_ev = evaluate_road_bailout("BUS", road["distance_km"], road["bus_min"], s["eta_dt"], selected_leg2["dep_dt"], foggy=stop_foggy)
            taxi_ev = evaluate_road_bailout("TAXI", road["distance_km"], road["taxi_min"], s["eta_dt"], selected_leg2["dep_dt"], foggy=stop_foggy)
            if not (bus_ev["feasible"] or taxi_ev["feasible"]):
                continue
            bus_arr = bus_ev.get("effective_arr") or (s["eta_dt"] + timedelta(minutes=road["bus_min"] + 35))
            taxi_arr = taxi_ev.get("effective_arr") or (s["eta_dt"] + timedelta(minutes=road["taxi_min"] + 15))
            bailout_options.append({
                "station": s["code"], "station_name": s["name"],
                "get_off_at": s["eta_fmt"],
                "distance_km": road["distance_km"],
                "bus_min": road["bus_min"],
                "bus_arr_dt": bus_arr, "bus_arr_fmt": fmt_dt(bus_arr),
                "bus_beats_rail_min": round((j_halt1["eta_dt"] - bus_arr).total_seconds() / 60),
                "bus_feasible": bus_ev["feasible"],
                "bus_reason": bus_ev["reason"],
                "bus_margin_min": bus_ev.get("margin_min", -999),
                "bus_overhead_min": bus_ev.get("overhead_min", 0),
                "taxi_min": road["taxi_min"],
                "taxi_arr_dt": taxi_arr, "taxi_arr_fmt": fmt_dt(taxi_arr),
                "taxi_beats_rail_min": round((j_halt1["eta_dt"] - taxi_arr).total_seconds() / 60),
                "taxi_feasible": taxi_ev["feasible"],
                "taxi_reason": taxi_ev["reason"],
                "taxi_margin_min": taxi_ev.get("margin_min", -999),
                "taxi_overhead_min": taxi_ev.get("overhead_min", 0),
                "fares": road["fares"]
            })

    best_bailout = None
    if bailout_options:
        best_bailout = max(
            bailout_options,
            key=lambda x: max(
                x["bus_margin_min"] if x["bus_feasible"] else -9999,
                x["taxi_margin_min"] if x["taxi_feasible"] else -9999,
            ),
        )

    origin_for_direct = prog1["upcoming_halts"][0] if prog1["upcoming_halts"] else j_meta
    if gps_info and user_lat is not None and user_lng is not None and not live1.get("isLive"):
        origin_for_direct = {"code": "GPS", "name": "Your location", "lat": user_lat, "lng": user_lng}
    direct_air_km = haversine_km(origin_for_direct.get("lat"), origin_for_direct.get("lng"), d_meta.get("lat"), d_meta.get("lng"))
    direct_road = get_road(origin_for_direct, d_meta) if (direct_air_km is None or direct_air_km <= 160.0) else None
    road_ref_dt = prog1["upcoming_halts"][0]["eta_dt"] if prog1["upcoming_halts"] else j_halt1["eta_dt"]
    direct_bus_ok = bool(direct_road and direct_road_allowed("BUS", direct_road["distance_km"], road_ref_dt))
    direct_taxi_ok = bool(direct_road and direct_road_allowed("TAXI", direct_road["distance_km"], road_ref_dt))
    if not (direct_bus_ok or direct_taxi_ok):
        direct_road = None

    options = []
    ref_day = j_halt1["eta_dt"].date()
    idx_j1 = next((i for i, e in enumerate(entries1) if e["code"] == j_code), None)
    idx_d1 = next((i for i, e in enumerate(entries1) if e["code"] == d_code and e.get("is_halt")), None)
    direct_on_leg1 = False
    direct_dest_eta = None
    if idx_j1 is not None and idx_d1 is not None and idx_d1 > idx_j1:
        direct_on_leg1 = True
        e_j1, e_d1 = entries1[idx_j1], entries1[idx_d1]
        if e_d1.get("rep_arr"):
            direct_dest_eta = e_d1["rep_arr"]
        elif e_d1.get("sched_arr") and e_j1.get("sched_arr"):
            direct_dest_eta = adj_eta1 + (e_d1["sched_arr"] - e_j1["sched_arr"])
        options.append({
            "mode": "TRAIN",
            "title": f"Stay on {leg1_train} to {d_meta['name']}",
            "subtitle": f"No train change · Ask the TTE before {j_meta['name']} to extend your ticket",
            "time_label": f"Arrives {_fmt_day_time(direct_dest_eta, ref_day)}" if direct_dest_eta else "Same train",
            "platform": "Stay onboard",
            "status": "Best if TTE approves",
            "fare": "Extra ticket fare (TTE)",
            "train_number": str(leg1_train),
            "from_code": j_code,
            "to_code": d_code,
            "dep_date": j_halt1["eta_dt"].strftime("%Y-%m-%d"),
            "can_make": True,
            "wait_min": 0,
            "ride_min": int((direct_dest_eta - adj_eta1).total_seconds() // 60) if direct_dest_eta else None,
            "total_min": int((direct_dest_eta - adj_eta1).total_seconds() // 60) if direct_dest_eta else None,
            "dep_ts": int(j_halt1["eta_dt"].timestamp()),
            "duration_label": f"No wait · Ride {_fmt_dur((direct_dest_eta - adj_eta1).total_seconds() // 60)}" if direct_dest_eta else "No wait · stay onboard",
            "predicted_delay_min": pred1.get("predicted_delay_min"),
            "risk_level": pred1.get("risk_level"),
            "delay_model": pred1.get("model"),
            "_sort_arr": direct_dest_eta or (j_halt1["eta_dt"] + timedelta(days=2)),
            "_rank_group": 0,
        })

    seen_trains = set()
    primary_scored = []
    max_dep_day = ref_day + timedelta(days=1)
    for bt in board_trains:
        if bt["number"] in seen_trains:
            continue
        if bt["dep_dt"].date() > max_dep_day:
            continue
        p2 = predict_delay_distribution(
            {
                "train_number": bt.get("number"),
                "station_code": j_code,
                "hour_ist": bt["dep_dt"].hour + bt["dep_dt"].minute / 60.0,
                "sched_dow": bt["dep_dt"].weekday(),
                "fog_count": 1 if j_foggy else 0,
                "min_vis_m": _j_wx.get("visibility_m", min_vis_m),
                "humidity": _j_wx.get("humidity", _max_hum),
                "temperature": _j_wx.get("temp_c", _min_tmp),
                "wind_speed": _j_wx.get("wind_speed", _avg_wnd),
                "is_live": bool(bt.get("is_live", False)),
            },
            is_leg2=True,
        )
        ml_extra2 = round(float(p2.get("extra_delay_min") or 0.0))
        adj_dep_dt = bt["dep_dt"] + timedelta(minutes=ml_extra2)
        tc = _compute_transfer(adj_eta1, adj_dep_dt, j_halt1["platform"], bt["platform"], j_code, j_foggy)
        cp, _ = model_conn_prob(adj_eta1, adj_dep_dt, tc["required_transfer_min"], pred1["sigma_min"], p2["sigma_min"])
        seen_trains.add(bt["number"])
        can_make = tc["rail_margin_min"] >= 0
        primary_scored.append({**bt, "catch_prob_pct": cp, "can_make": can_make, "margin_min": tc["rail_margin_min"]})
        dep_lbl = _fmt_day_time(bt["dep_dt"], ref_day)
        arr_lbl = _fmt_day_time(bt.get("dest_arr_dt"), ref_day) if bt.get("dest_arr_dt") else ""
        options.append({
            "mode": "TRAIN",
            "title": f"{bt['number']} · {bt['name']}",
            "subtitle": f"Board at {bt.get('from_name', j_meta['name'])} → {bt.get('dest_name', d_meta['name'])}",
            "time_label": f"Dep {dep_lbl} → Arr {arr_lbl}" if arr_lbl else f"Dep {dep_lbl}",
            "platform": f"Platform {bt['platform']}" if bt["platform"] != "TBD" else "Check board",
            "status": _plain_status(cp, tc["rail_margin_min"], tc["same_platform"]),
            "fare": "Check IRCTC fare",
            "train_number": bt["number"],
            "from_code": bt.get("from_code") or j_code,
            "to_code": bt.get("dest_code") or d_code,
            "dep_date": bt["dep_dt"].strftime("%Y-%m-%d"),
            "can_make": can_make,
            "predicted_delay_min": p2.get("predicted_delay_min"),
            "risk_level": p2.get("risk_level"),
            "delay_model": p2.get("model"),
            "wait_min": max(0, int((bt["dep_dt"] - adj_eta1).total_seconds() // 60)),
            "ride_min": int((bt["dest_arr_dt"] - bt["dep_dt"]).total_seconds() // 60) if bt.get("dest_arr_dt") else None,
            "total_min": int((bt["dest_arr_dt"] - adj_eta1).total_seconds() // 60) if bt.get("dest_arr_dt") else None,
            "dep_ts": int(bt["dep_dt"].timestamp()),
            "arr_ts": int(bt["dest_arr_dt"].timestamp()) if bt.get("dest_arr_dt") else int(bt["dep_dt"].timestamp()),
            "same_day": bt["dep_dt"].date() == ref_day,
            "duration_label": (
                f"Wait {_fmt_dur((bt['dep_dt'] - adj_eta1).total_seconds() // 60)} · Ride {_fmt_dur((bt['dest_arr_dt'] - bt['dep_dt']).total_seconds() // 60)}"
                if bt.get("dest_arr_dt") else f"Wait {_fmt_dur((bt['dep_dt'] - adj_eta1).total_seconds() // 60)}"
            ),
            "_sort_arr": bt.get("dest_arr_dt") or bt["dep_dt"],
            "_rank_group": 1 if can_make else 3,
        })

    viable_primary = [t for t in primary_scored if t["can_make"]]
    best_primary_prob = max((t["catch_prob_pct"] for t in viable_primary), default=0)
    alt_hub_pick = None
    if prior_halts and should_scan_alt_hubs(viable_primary, best_primary_prob):
        hc = prior_halts[-1]
        if hc["code"] not in (j_code, d_code):
            h_fog = bool(hc.get("weather", {}).get("foggy")) if isinstance(hc.get("weather"), dict) else j_foggy
            try:
                htrains = fetch_trains_between(hc["code"], d_code, leg1_train, hc["eta_dt"] - timedelta(minutes=2), now_ist, refresh=refresh)
            except Exception:
                htrains = []
            h_new = []
            for bt in htrains:
                if bt["number"] in seen_trains:
                    continue
                if bt["dep_dt"].date() > max_dep_day:
                    continue
                tc_h = _compute_transfer(hc["eta_dt"], bt["dep_dt"], hc.get("platform") or "TBD", bt["platform"], hc["code"], h_fog)
                if tc_h["rail_margin_min"] < 0:
                    continue
                p2_h = predict_delay_distribution({"fog_count": 1 if h_fog else 0, "is_live": bool(bt.get("is_live", False))}, is_leg2=True)
                cp_h, _ = model_conn_prob(hc["eta_dt"], bt["dep_dt"], tc_h["required_transfer_min"], pred1["sigma_min"], p2_h["sigma_min"])
                h_new.append({**bt, "catch_prob_pct": cp_h, "can_make": True, "margin_min": tc_h["rail_margin_min"]})
            if h_new:
                h_new.sort(key=lambda x: x.get("dest_arr_dt") or x["dep_dt"])
                alt_hub_pick = {"code": hc["code"], "name": hc["name"], "backup_count": len(h_new), "viable_trains": h_new}
                for bt in h_new[:2]:
                    seen_trains.add(bt["number"])
                    dep_lbl = _fmt_day_time(bt["dep_dt"], ref_day)
                    arr_lbl = _fmt_day_time(bt.get("dest_arr_dt"), ref_day) if bt.get("dest_arr_dt") else ""
                    options.append({
                        "mode": "TRAIN",
                        "title": f"{bt['number']} · {bt['name']} (from {hc['name']})",
                        "subtitle": f"Get off early at {hc['name']} · extra train not stopping at {j_meta['name']}",
                        "time_label": f"Dep {dep_lbl} → Arr {arr_lbl}" if arr_lbl else f"Dep {dep_lbl}",
                        "platform": f"Platform {bt['platform']}" if bt["platform"] != "TBD" else "Check board",
                        "status": _plain_status(bt["catch_prob_pct"], bt["margin_min"], False),
                        "fare": "Fresh ticket / TQ",
                        "train_number": bt["number"],
                        "from_code": bt.get("from_code") or hc["code"],
                        "to_code": bt.get("dest_code") or d_code,
                        "dep_date": bt["dep_dt"].strftime("%Y-%m-%d"),
                        "can_make": True,
                        "wait_min": max(0, int((bt["dep_dt"] - hc["eta_dt"]).total_seconds() // 60)),
                        "ride_min": int((bt["dest_arr_dt"] - bt["dep_dt"]).total_seconds() // 60) if bt.get("dest_arr_dt") else None,
                        "total_min": int((bt["dest_arr_dt"] - adj_eta1).total_seconds() // 60) if bt.get("dest_arr_dt") else None,
                        "dep_ts": int(bt["dep_dt"].timestamp()),
            "arr_ts": int(bt["dest_arr_dt"].timestamp()) if bt.get("dest_arr_dt") else int(bt["dep_dt"].timestamp()),
            "same_day": bt["dep_dt"].date() == ref_day,
                        "duration_label": (
                            f"Wait {_fmt_dur((bt['dep_dt'] - hc['eta_dt']).total_seconds() // 60)} · Ride {_fmt_dur((bt['dest_arr_dt'] - bt['dep_dt']).total_seconds() // 60)}"
                            if bt.get("dest_arr_dt") else f"Wait {_fmt_dur((bt['dep_dt'] - hc['eta_dt']).total_seconds() // 60)}"
                        ),
                        "_sort_arr": bt.get("dest_arr_dt") or bt["dep_dt"],
                        "_rank_group": 2,
                    })

    show_bailout = bool(best_bailout and transfer and (transfer["rail_margin_min"] < 0 or transfer.get("catch_prob_pct", 100) < 65))
    if show_bailout:
        if best_bailout["bus_feasible"]:
            options.append({
                "mode": "BUS",
                "title": f"Bus from {best_bailout['station_name']} to {j_meta['name']}",
                "subtitle": f"Exit at {best_bailout['get_off_at']} · {best_bailout['distance_km']} km road",
                "time_label": f"Reaches {best_bailout['bus_arr_fmt']}",
                "platform": "Highway bus stand",
                "status": f"{best_bailout['bus_margin_min']}m spare",
                "fare": best_bailout["fares"]["bus_label"] + " (est.)",
                "can_make": True,
                "_sort_arr": best_bailout["bus_arr_dt"],
                "_rank_group": 2,
            })
        if best_bailout["taxi_feasible"]:
            options.append({
                "mode": "TAXI",
                "title": f"Taxi from {best_bailout['station_name']} to {j_meta['name']}",
                "subtitle": f"Exit at {best_bailout['get_off_at']} · {best_bailout['distance_km']} km road",
                "time_label": f"Reaches {best_bailout['taxi_arr_fmt']}",
                "platform": "Station taxi stand",
                "status": f"{best_bailout['taxi_margin_min']}m spare",
                "fare": best_bailout["fares"]["taxi_label"] + " (est.)",
                "can_make": True,
                "_sort_arr": best_bailout["taxi_arr_dt"],
                "_rank_group": 2,
            })

    if direct_road:
        if direct_bus_ok:
            options.append({
                "mode": "BUS",
                "title": f"Direct bus to {d_meta['name']}",
                "subtitle": f"{direct_road['distance_km']} km from {direct_road['from_name']}",
                "time_label": f"~{direct_road['bus_min']} min ride",
                "platform": "Road backup",
                "status": "Backup option",
                "fare": direct_road["fares"]["bus_label"] + " (est.)",
                "can_make": True,
                "_sort_arr": j_halt1["eta_dt"] + timedelta(minutes=direct_road["bus_min"]),
                "_rank_group": 2,
            })
        if direct_taxi_ok:
            options.append({
                "mode": "TAXI",
                "title": f"Direct taxi to {d_meta['name']}",
                "subtitle": f"{direct_road['distance_km']} km from {direct_road['from_name']}",
                "time_label": f"~{direct_road['taxi_min']} min ride",
                "platform": "Road backup",
                "status": "Backup option",
                "fare": direct_road["fares"]["taxi_label"] + " (est.)",
                "can_make": True,
                "_sort_arr": j_halt1["eta_dt"] + timedelta(minutes=direct_road["taxi_min"]),
                "_rank_group": 2,
            })

    options.sort(key=lambda o: (o.get("_rank_group", 9), o.get("_sort_arr") or datetime.max.replace(tzinfo=IST)))
    for o in options:
        o.pop("_sort_arr", None)
        o.pop("_rank_group", None)

    for idx, opt in enumerate(options, 1):
        opt["serial"] = idx

    verdict = "STAY_ON_TRAIN"
    risk_label = "On track"
    steps = []
    if transfer and selected_leg2:
        m = transfer["rail_margin_min"]
        sp = transfer["same_platform"]
        if m >= 0:
            if sp and m <= 2:
                risk_label = "Same platform — tight"
                headline = f"Stay on {leg1_train} — Train {selected_leg2['number']} is on the same platform ({transfer['arr_platform']})."
                summary = f"You arrive at {j_halt1['eta_fmt']} and {selected_leg2['number']} leaves at {selected_leg2['dep_fmt']} ({transfer['raw_buffer_min']} min gap, no platform change needed)."
            elif m <= 4:
                risk_label = "Tight connection"
                headline = f"Stay on {leg1_train}, move promptly at {j_meta['name']}."
                summary = f"Gap is {transfer['raw_buffer_min']} min (need {transfer['required_transfer_min']} min; {m} min spare)."
            else:
                eta1_lbl = _fmt_day_time(j_halt1["eta_dt"], ref_day)
                dep2_lbl = _fmt_day_time(selected_leg2["dep_dt"], ref_day)
                is_next_day = selected_leg2["dep_dt"].date() > j_halt1["eta_dt"].date()
                is_long_wait = transfer["raw_buffer_min"] >= 360
                risk_label = ("Next-day wait" if is_next_day else "Long wait") if is_long_wait else "Safe"
                headline = (
                    f"Long wait at {j_meta['name']} before {selected_leg2['number']}."
                    if is_long_wait
                    else f"Stay on {leg1_train} — comfortable connection at {j_meta['name']}."
                )
                summary = f"Estimated arrival {eta1_lbl} ({transfer['leg1_window']}) vs. {selected_leg2['number']} departure {dep2_lbl} ({m} min spare)."
            steps = [
                f"Ride {leg1_train} to {j_meta['name']}, arriving around {_fmt_day_time(j_halt1['eta_dt'], ref_day)} (Platform {transfer['arr_platform']}).",
                "Stay on the same platform and watch the coach position board." if sp else f"Cross to Platform {transfer['dep_platform']} (allow ~{transfer['required_transfer_min']} min).",
                f"Board {selected_leg2['number']} ({selected_leg2['name']}) at {_fmt_day_time(selected_leg2['dep_dt'], ref_day)} toward {d_meta['name']}."
            ]
        else:
            taxi_saves = bool(best_bailout and best_bailout.get("taxi_feasible"))
            bus_saves = bool(best_bailout and best_bailout.get("bus_feasible"))
            if bus_saves or taxi_saves:
                verdict = "BAIL_OUT_BUS"
                mode_word = "bus or taxi" if (bus_saves and taxi_saves) else ("bus" if bus_saves else "taxi")
                risk_label = f"Exit early — {mode_word}"
                headline = f"Get off at {best_bailout['station_name']} and take a {mode_word} to {j_meta['name']}."
                arr_t = best_bailout["bus_arr_fmt"] if bus_saves else best_bailout["taxi_arr_fmt"]
                buf_t = best_bailout["bus_margin_min"] if bus_saves else best_bailout["taxi_margin_min"]
                fare_t = best_bailout["fares"]["bus_label"] if bus_saves else best_bailout["fares"]["taxi_label"]
                summary = f"Staying on {leg1_train} misses {selected_leg2['number']} by {abs(m)} min. Exiting at {best_bailout['station_name']} ({best_bailout['distance_km']} km road) reaches {j_meta['name']} around {arr_t} with ~{buf_t}m buffer (est. {fare_t})."
                steps = [
                    f"Get off {leg1_train} at {best_bailout['station_name']} at {best_bailout['get_off_at']}.",
                    f"Take a {mode_word} to {j_meta['name']} ({best_bailout['distance_km']} km, est. {fare_t}).",
                    f"Reach {j_meta['name']} around {arr_t} and board {selected_leg2['number']} at Platform {transfer['dep_platform']} ({selected_leg2['dep_fmt']})."
                ]
            else:
                verdict = "IMPOSSIBLE"
                risk_label = "Will miss train"
                headline = f"Not possible — you will miss Train {selected_leg2['number']} at {j_meta['name']}."
                summary = f"Estimated arrival {j_halt1['eta_fmt']} misses {selected_leg2['dep_fmt']} by {abs(m)} min; no practical short-distance road bail-out meets the buffer limit."
                next_train = (next((o for o in options if o["mode"] == "TRAIN" and o["can_make"] and o.get("train_number") not in (selected_leg2["number"], str(leg1_train))), None) or next((o for o in options if o["mode"] == "TRAIN" and o["can_make"] and o.get("train_number") != selected_leg2["number"]), None))
                steps = [f"Skip rushing for {selected_leg2['number']} — the math shows you arrive {abs(m)} min short."]
                if next_train:
                    steps.append(f"Best next rail option: {next_train['title']} ({next_train['time_label']}, {next_train['platform']}).")
                if direct_road:
                    steps.append(f"Road backup from {direct_road['from_name']} to {d_meta['name']}: Bus {direct_road['fares']['bus_label']} (~{direct_road['bus_min']}m) or Taxi {direct_road['fares']['taxi_label']} (~{direct_road['taxi_min']}m).")
    else:
        headline = f"Train {leg1_train} reaches {j_meta['name']} around {j_halt1['eta_fmt']}."
        summary = f"No live connecting trains showed up in the {j_meta['name']} board window right now."
        steps = [f"Check platform {j_halt1['platform']} at {j_meta['name']} upon arrival ({j_halt1['eta_fmt']})."]
        if direct_road:
            steps.append("A short-distance road backup is listed below.")

    if direct_on_leg1:
        steps.append(f"If you want to stay on {leg1_train} past {j_meta['name']} (arrives ~{fmt_dt(direct_dest_eta) if direct_dest_eta else 'later'}), speak to the TTE before {j_meta['name']} for a point-to-point extension ticket (berth subject to availability).")
    if alt_hub_pick:
        summary += f" Earlier hub on your ticket: {alt_hub_pick['name']} has {alt_hub_pick['backup_count']} viable train(s) to {d_meta['name']}."
        steps.append(f"Or get down early at {alt_hub_pick['name']} — {alt_hub_pick['backup_count']} viable train(s) to {d_meta['name']} (check seats before exiting).")
    _l2_name = (selected_leg2["name"] if selected_leg2 else "").lower()
    _reserved_only = any(k in _l2_name for k in ("rajdhani", "shatabdi", "vande bharat", "duronto", "tejas", "gatimaan", "garib rath", "humsafar"))
    if _reserved_only:
        steps.append("If reserved seats are Waitlist, check Tatkal (TQ), Premium Tatkal, or alternate trains on the RailOne app (no general/unreserved coaches on this service).")
    else:
        steps.append("If reserved seats are Waitlist, check Tatkal (TQ), General/unreserved counter tickets, or RailOne app at the station.")

    if prog1["fog_stops"]:
        summary += f" Visibility slowdown factored in near {', '.join(prog1['fog_stops'][:3])}."

    return {
        "verdict": verdict,
        "risk_label": risk_label,
        "headline": headline,
        "summary": summary,
        "spoken_summary": f"{headline} {summary}",
        "steps": steps,
        "leg1": {
            "number": str(live1.get("trainNumber") or leg1_train),
            "name": live1.get("trainName") or live1.get("train", {}).get("name") or leg1_train,
            "is_live": bool(live1.get("isLive", False)),
            "status": live1.get("status") or "scheduled",
            "delay_min": prog1["delay_min"],
            "current_station_name": cur_station_name,
            "segment_progress": cur_loc.get("segmentProgress"),
            "distance_to_junction_km": cur_dist_left,
            "last_updated_fmt": fmt_dt(prog1["last_dt"]) if live1.get("isLive") else None,
            "staleness_min": prog1["staleness_min"],
            "live_eta_fmt": live_eta1_fmt, "ml_extra_min": ml_extra_min, "eta_window": f"{prog1['eta_low_fmt']}–{prog1['eta_high_fmt']}",
            "stops": [
                {
                    "code": s["code"], "name": s["name"],
                    "platform": s["platform"],
                    "dist_from_now_km": s["dist_from_now_km"],
                    "sched_arr_fmt": s["sched_arr_fmt"],
                    "eta_fmt": s["eta_fmt"],
                    "weather": s["weather"]
                }
                for s in prog1["upcoming_halts"]
            ]
        },
        "leg2": leg2_info,
        "transfer": transfer,
        "best_bailout": best_bailout,
        "direct_road": direct_road,
        "options": options,
        "gps": gps_info,
        "data_quality": {
            "is_live": bool(live1.get("isLive", False)),
            "staleness_min": prog1["staleness_min"],
            "fog_stops": prog1["fog_stops"],
            "uncertainty_min": prog1["uncertainty_min"]
        }
    }


_VOICE_DIGIT_WORDS = {
    "zero": "0", "oh": "0", "o": "0", "one": "1", "two": "2", "to": "2", "too": "2",
    "three": "3", "four": "4", "for": "4", "five": "5", "six": "6", "seven": "7",
    "eight": "8", "nine": "9",
}
_VOICE_DIGIT_ONLY_WORDS = {"zero", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine"}

_VOICE_ALIASES = {
    "BWN": ["bardhaman", "barddhaman", "burdwan", "vardhaman", "bardaman", "burdman"],
    "HWH": ["howrah", "haora", "howra"],
    "NDLS": ["new delhi", "delhi"],
    "PRYJ": ["prayagraj", "allahabad", "prayag"],
    "CNB": ["kanpur"],
    "DDU": ["mughalsarai", "mughal sarai", "deen dayal upadhyaya", "deen dayal", "dd upadhyaya"],
    "SRP": ["serampore", "serampur"],
    "BDC": ["bandel"],
    "UDL": ["andal"],
    "SDAH": ["sealdah"],
    "SHM": ["shalimar"],
    "KOAA": ["kolkata", "calcutta"],
}
_VOICE_JUNCTION_WORDS = {"at", "via", "through", "change", "changing", "changes", "connect", "connecting", "connection", "junction", "down", "off", "alight", "alighting", "stop", "halt"}
_VOICE_DEST_WORDS = {"to", "reach", "reaching", "towards", "toward", "destination", "going", "bound", "heading", "head"}
_VOICE_ORIGIN_WORDS = {"from"}
_VOICE_BOARD_WORDS = {"catch", "board", "boarding", "take", "connecting", "connection", "connect", "next", "second", "onward"}
_VOICE_TRAIN_TYPE_WORDS = {
    "rajdhani", "express", "exp", "mail", "superfast", "sf", "duronto", "shatabdi", "garib", "rath",
    "passenger", "special", "intercity", "local", "vande", "fast", "jan", "yuva", "sampark", "kranti",
}
_VOICE_FILLER_WORDS = {"the", "a", "an", "station", "railway", "jn", "junction", "of", "in"}
_VOICE_NOT_PLACES = {
    "train", "number", "today", "tomorrow", "tonight", "yesterday", "now", "will", "make", "catch", "have",
    "this", "that", "there", "here", "home", "time", "next", "then", "just", "also", "please", "check",
    "myself", "again", "late", "delay", "delayed", "running", "reach", "which", "what", "where", "when",
}
_VOICE_HOMOPHONES = {"to": "2", "too": "2", "for": "4", "fore": "4", "won": "1", "ate": "8", "tree": "3"}


def _voice_normalize(text):
    t = (text or "").lower()
    t = t.replace("\u2019", "'")
    t = re.sub(r"(\d),(?=\d)", r"\1", t)
    t = re.sub(r"\b(double|triple)\s+(\w+)", lambda m: (_VOICE_DIGIT_WORDS.get(m.group(2), m.group(2)) * (2 if m.group(1) == "double" else 3)) if m.group(2) in _VOICE_DIGIT_WORDS or m.group(2).isdigit() else m.group(0), t)
    t = re.sub(r"\b(?:[a-z]\s){2,3}[a-z]\b", lambda m: m.group(0).replace(" ", ""), t)
    return t


def _voice_train_numbers(norm):
    tokens = re.findall(r"[a-z]+|\d+", norm)
    found = []
    buf = ""

    def flush():
        nonlocal buf
        if len(buf) == 5 and buf not in found:
            found.append(buf)
        buf = ""

    def digitish(t):
        return bool(t) and (t.isdigit() or t in _VOICE_DIGIT_ONLY_WORDS)

    for i, tok in enumerate(tokens):
        nxt = tokens[i + 1] if i + 1 < len(tokens) else ""
        if tok.isdigit():
            if len(tok) >= 5:
                buf = tok
                flush()
            else:
                buf += tok
                if len(buf) >= 5:
                    flush()
            continue
        if tok in _VOICE_DIGIT_ONLY_WORDS:
            buf += _VOICE_DIGIT_WORDS[tok]
        elif tok in ("oh", "o") and buf:
            buf += "0"
        elif tok in _VOICE_HOMOPHONES:
            if buf and (len(buf) == 4 or digitish(nxt)):
                buf += _VOICE_HOMOPHONES[tok]
            elif not buf and ((nxt.isdigit() and len(nxt) <= 4) or nxt in _VOICE_DIGIT_ONLY_WORDS):
                buf = _VOICE_HOMOPHONES[tok]
            else:
                buf = ""
        else:
            buf = ""
            continue
        if len(buf) >= 5:
            flush()
    return found


def _voice_skeleton(w):
    return re.sub(r"[aeiouy]", "", w)


def _voice_is_subsequence(small, big):
    it = iter(big)
    return all(ch in it for ch in small)


def _voice_fuzzy_score(token, alias):
    import difflib
    r1 = difflib.SequenceMatcher(None, token, alias).ratio()
    r2 = difflib.SequenceMatcher(None, _voice_skeleton(token), _voice_skeleton(alias)).ratio() * 0.95
    score = max(r1, r2)
    sk_a, sk_t = _voice_skeleton(alias), _voice_skeleton(token)
    if len(sk_a) >= 4 and token[0] == alias[0] and len(alias) <= len(token) <= 2 * len(alias) + 1 and _voice_is_subsequence(sk_a, sk_t):
        score = max(score, 0.83)
    return score


def _voice_alias_table():
    table = []
    for s in SEED_STATIONS:
        code = s["code"]
        names = {s["name"].lower().replace(" jn", "").strip()}
        names.update(_VOICE_ALIASES.get(code, []))
        for n in names:
            n = n.replace(" ", "")
            if len(n) >= 4:
                table.append((code, s["name"], n))
    return table


def _voice_station_hits(norm):
    hits = []
    seen = set()
    for s in SEED_STATIONS:
        code = s["code"]
        base = s["name"].lower()
        keys = {base, base.replace(" jn", "").strip(), code.lower()}
        keys.update(_VOICE_ALIASES.get(code, []))
        best = None
        for k in sorted(keys, key=len, reverse=True):
            if not k:
                continue
            m = re.search(r"(?<![a-z0-9])" + re.escape(k) + r"(?![a-z0-9])", norm)
            if m and (best is None or m.start() < best[0]):
                best = (m.start(), m.end())
        if best and code not in seen:
            seen.add(code)
            hits.append({"pos": best[0], "end": best[1], "code": code, "name": s["name"], "heard": None})

    cue_words = _VOICE_JUNCTION_WORDS | _VOICE_DEST_WORDS | _VOICE_ORIGIN_WORDS
    toks = list(re.finditer(r"[a-z]+", norm))
    table = _voice_alias_table()

    def best_match(word):
        return max(((_voice_fuzzy_score(word, a), c, nm) for c, nm, a in table), default=(0, None, None))

    def usable(word):
        return len(word) >= 4 and word not in _VOICE_NOT_PLACES and word not in cue_words and word not in _VOICE_TRAIN_TYPE_WORDS and word not in _VOICE_FILLER_WORDS

    def take(start, end, word, score_needed):
        if any(h["pos"] < end and start < h["end"] for h in hits):
            return False
        score, code, name = best_match(word)
        if score >= score_needed and code not in seen:
            seen.add(code)
            hits.append({"pos": start, "end": end, "code": code, "name": name, "heard": norm[start:end]})
            return True
        return False

    stop_words = cue_words | _VOICE_NOT_PLACES | _VOICE_TRAIN_TYPE_WORDS | {"connecting", "connection", "train", "board", "boarded", "yesterday", "today", "tomorrow"}

    def dynamic_lookup(start, end, phrase):
        if any(h["pos"] < end and start < h["end"] for h in hits):
            return False
        q = phrase.strip()
        if len(q) < 3:
            return False
        try:
            res = search_stations(q) or []
        except Exception:
            res = []
        if not res:
            return False
        ql = q.lower()
        pick = next(
            (r for r in res if ql == (r.get("code") or "").lower() or ql in (r.get("name") or "").lower()),
            res[0],
        )
        code = (pick.get("code") or "").upper()
        name = pick.get("name") or code
        if code and code not in seen:
            seen.add(code)
            hits.append({"pos": start, "end": end, "code": code, "name": name, "heard": norm[start:end]})
            return True
        return False

    for i, m in enumerate(toks):
        if m.group(0) not in cue_words:
            continue
        j = i + 1
        while j < len(toks) and toks[j].group(0) in _VOICE_FILLER_WORDS:
            j += 1
        if j >= len(toks):
            continue
        t = toks[j]
        word = t.group(0)
        if len(word) < 3 or word in _VOICE_NOT_PLACES or word in cue_words or word in _VOICE_TRAIN_TYPE_WORDS:
            continue
        end_idx = j + 1
        while end_idx < len(toks) and end_idx < j + 3:
            w_next = toks[end_idx].group(0)
            if w_next in stop_words or w_next.isdigit():
                break
            end_idx += 1
        phrase = " ".join(toks[k].group(0) for k in range(j, end_idx))
        span_end = toks[end_idx - 1].end()
        if j + 1 < len(toks):
            t2 = toks[j + 1]
            w2 = t2.group(0)
            if w2 not in cue_words and w2 not in _VOICE_NOT_PLACES and w2 not in _VOICE_TRAIN_TYPE_WORDS and take(t.start(), t2.end(), word + w2, 0.85):
                continue
        if usable(word) and take(t.start(), span_end, word, 0.82):
            continue
        if phrase not in stop_words:
            dynamic_lookup(t.start(), span_end, phrase)
    for t in toks:
        word = t.group(0)
        if len(word) >= 6 and usable(word):
            take(t.start(), t.end(), word, 0.9)

    hits = [h for h in hits if not any(o is not h and o["pos"] <= h["pos"] and o["end"] >= h["end"] and (o["end"] - o["pos"]) > (h["end"] - h["pos"]) for o in hits)]
    kept = []
    for h in hits:
        nxt = re.match(r"\s+([a-z]+)", norm[h["end"]:])
        if nxt and nxt.group(1) in _VOICE_TRAIN_TYPE_WORDS:
            continue
        kept.append(h)
    kept.sort(key=lambda h: h["pos"])
    return kept


def _voice_cue(before):
    words = re.findall(r"[a-z]+", before)[-4:]
    for w in reversed(words):
        if w in _VOICE_ORIGIN_WORDS:
            if any(b in _VOICE_BOARD_WORDS for b in re.findall(r"[a-z]+", before)):
                return "J"
            return "O"
        if w in _VOICE_DEST_WORDS:
            return "D"
        if w in _VOICE_JUNCTION_WORDS:
            return "J"
    return None


def _voice_correct_text(raw, hits):
    out = raw
    out = re.sub(r"\b(?:trend|trained|tren|trane|trade|drain|rain)\b(?=\s+(?:number|no\.?|num\b|\d))", "train", out, flags=re.I)
    out = re.sub(r"\b(?:no|num)\.?(?=\s*\d)", "no.", out, flags=re.I)
    for h in hits:
        if h.get("heard"):
            out = re.sub(r"\b" + r"\s+".join(re.escape(w) for w in h["heard"].split()) + r"\b", h["name"].replace(" Jn", ""), out, flags=re.I)
    return out


def parse_voice_query(text):
    raw = text or ""
    norm = _voice_normalize(raw)
    trains = _voice_train_numbers(norm)
    hits = _voice_station_hits(norm)

    junction = None
    destination = None
    candidates = []
    for h in hits:
        before = norm[max(0, h["pos"] - 60):h["pos"]]
        kind = _voice_cue(before)
        if kind == "O":
            continue
        candidates.append((h, kind))

    for h, kind in candidates:
        if kind == "J" and junction is None:
            junction = h
        elif kind == "D" and destination is None:
            destination = h

    rest = [h for h, k in candidates if k is None and h is not junction and h is not destination]
    if junction is None and destination is None and len(rest) >= 2:
        junction, destination = rest[0], rest[-1]
    else:
        for h in rest:
            if junction is None and destination is not None and h["pos"] < destination["pos"]:
                junction = h
            elif destination is None and junction is not None and h["pos"] > junction["pos"]:
                destination = h
            elif junction is None and destination is None:
                if h["code"] in KOLKATA_TERMINALS or h["code"] in DELHI_TERMINALS:
                    destination = h
                else:
                    junction = h

    if junction and destination and junction["code"] == destination["code"]:
        destination = None

    leg1_date = None
    if re.search(r"\bday before yesterday\b", norm):
        leg1_date = (datetime.now(IST) - timedelta(days=2)).date().isoformat()
    elif re.search(r"\byesterday\b", norm):
        leg1_date = (datetime.now(IST) - timedelta(days=1)).date().isoformat()

    used = [h for h in (junction, destination) if h]
    fuzzy = [{"heard": h["heard"], "matched": h["name"]} for h in used if h.get("heard")]
    return {
        "raw_text": raw,
        "corrected_text": _voice_correct_text(raw, used),
        "fuzzy": fuzzy,
        "leg1_train": trains[0] if len(trains) >= 1 else None,
        "leg2_train": trains[1] if len(trains) >= 2 else None,
        "leg1_date": leg1_date,
        "junction": junction["code"] if junction else None,
        "junction_name": junction["name"] if junction else None,
        "destination": destination["code"] if destination else None,
        "destination_name": destination["name"] if destination else None,
    }


def parse_voice_with_alternatives(text, alternatives=None):
    primary = parse_voice_query(text)
    seen = {(text or "").strip()}
    for alt in (alternatives or [])[:4]:
        if not isinstance(alt, str) or not alt.strip() or alt.strip() in seen:
            continue
        seen.add(alt.strip())
        a = parse_voice_query(alt)
        if primary["leg1_train"] is None and a["leg1_train"]:
            primary["leg1_train"] = a["leg1_train"]
            primary["leg2_train"] = primary["leg2_train"] or a["leg2_train"]
        elif primary["leg2_train"] is None and a["leg2_train"] and a["leg1_train"] == primary["leg1_train"]:
            primary["leg2_train"] = a["leg2_train"]
        for key, name_key in (("junction", "junction_name"), ("destination", "destination_name")):
            if primary[key] is None and a[key] and a[key] != primary["destination" if key == "junction" else "junction"]:
                primary[key], primary[name_key] = a[key], a[name_key]
                primary["fuzzy"] = primary["fuzzy"] + [f for f in a["fuzzy"] if f["matched"] == a[name_key]]
        if primary["leg1_date"] is None and a["leg1_date"]:
            primary["leg1_date"] = a["leg1_date"]
    return primary
