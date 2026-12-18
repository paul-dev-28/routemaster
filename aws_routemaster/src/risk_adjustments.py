import time

# Default platform-change buffers (minutes) for major junctions
STATION_INTERCHANGE_MIN = {
    "HWH": 25,
    "SDAH": 22,
    "NDLS": 25,
    "DLI": 22,
    "CNB": 20,
    "BSB": 18,
    "DDU": 18,
    "PNBE": 20,
    "ASN": 15,
    "DHN": 16,
    "BRR": 12,
    "KGP": 18,
    "CSMT": 25,
    "MAS": 22,
    "SBC": 20,
    "AGC": 18,
    "LKO": 20,
}

DEFAULT_INTERCHANGE_MIN = 15

def station_buffer_min(junction_code: str, user_buffer_min: int | None = None) -> int:
    code = (junction_code or "").strip().upper()
    station_min = STATION_INTERCHANGE_MIN.get(code, DEFAULT_INTERCHANGE_MIN)
    if user_buffer_min is None or user_buffer_min <= 0:
        return station_min
    return max(int(user_buffer_min), station_min)

def staleness_adjustment(last_gps_epoch: float | int | None, now_epoch: float | None = None) -> dict:
    now = now_epoch if now_epoch is not None else time.time()
    if not last_gps_epoch:
        return {
            "stale_min": None,
            "confidence": "LOW",
            "extra_buffer_min": 10,
            "reason": "no_gps_timestamp",
        }
    age_min = max(0, round((now - float(last_gps_epoch)) / 60))
    if age_min <= 15:
        return {"stale_min": age_min, "confidence": "HIGH", "extra_buffer_min": 0, "reason": "fresh"}
    if age_min <= 30:
        return {"stale_min": age_min, "confidence": "MEDIUM", "extra_buffer_min": 5, "reason": "aging"}
    return {"stale_min": age_min, "confidence": "LOW", "extra_buffer_min": 15, "reason": "stale"}

def compute_effective_buffer(
    junction_code: str,
    user_buffer_min: int | None,
    last_gps_epoch: float | int | None,
    now_epoch: float | None = None,
) -> dict:
    base_buf = station_buffer_min(junction_code, user_buffer_min)
    stale = staleness_adjustment(last_gps_epoch, now_epoch)
    return {
        "base_buffer_min": base_buf,
        "extra_buffer_min": stale["extra_buffer_min"],
        "effective_buffer_min": base_buf + stale["extra_buffer_min"],
        "gps_age_min": stale["stale_min"],
        "confidence": stale["confidence"],
        "staleness_reason": stale["reason"],
    }
