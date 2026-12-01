"""Open-Meteo multi-model, ensemble, and Trujillo spatial grid client."""

from __future__ import annotations

import math
import time
from typing import Any

import pandas as pd
import requests

FORECAST_URL = "https://api.open-meteo.com/v1/forecast"
ENSEMBLE_URL = "https://ensemble-api.open-meteo.com/v1/ensemble"
DEFAULT_TIMEOUT_S = 20
LIMA_OFFSET = "-05:00"

# Global feeds used in Peru. Only count a model when precipitation is present.
MULTIMODEL_IDS = [
    ("gfs_seamless", "gfsPrecip"),
    ("ecmwf_ifs", "ecmwfIfsPrecip"),
    ("ecmwf_aifs025_single", "ecmwfAifsPrecip"),
    ("icon_seamless", "iconPrecip"),
    ("meteofrance_seamless", "meteofrancePrecip"),
    ("jma_seamless", "jmaPrecip"),
    ("ukmo_seamless", "ukmoPrecip"),
    ("gem_seamless", "gemPrecip"),
]

TRUJILLO_ZONES = [
    {"id": "trujillo_centro", "name": "Trujillo Centro", "lat": -8.1116, "lon": -79.0288, "zoneType": "costa"},
    {"id": "huanchaco", "name": "Huanchaco", "lat": -8.0815, "lon": -79.1190, "zoneType": "costa"},
    {"id": "victor_larco", "name": "Víctor Larco", "lat": -8.1380, "lon": -79.0480, "zoneType": "costa"},
    {"id": "moche_salaverry", "name": "Moche / Salaverry", "lat": -8.1720, "lon": -79.0090, "zoneType": "valle"},
    {"id": "el_porvenir", "name": "El Porvenir · Qda. San Ildefonso", "lat": -8.0740, "lon": -78.9850, "zoneType": "quebrada"},
    {"id": "la_esperanza", "name": "La Esperanza · Qda. León", "lat": -8.0650, "lon": -79.0450, "zoneType": "quebrada"},
    {"id": "laredo", "name": "Laredo", "lat": -8.0890, "lon": -78.9600, "zoneType": "valle"},
    {"id": "simbal", "name": "Simbal · Cuenca Alta Moche", "lat": -7.9750, "lon": -78.8150, "zoneType": "cuenca_alta"},
    {"id": "viru", "name": "Virú", "lat": -8.4170, "lon": -78.7520, "zoneType": "valle"},
]


def _get_json(url: str, params: dict[str, Any], session: Any = None, retries: int = 2) -> Any:
    """Perform GET with timeout and short retry backoff."""
    client = session or requests
    last_err: Exception | None = None
    for attempt in range(retries + 1):
        try:
            resp = client.get(url, params=params, timeout=DEFAULT_TIMEOUT_S)
            resp.raise_for_status()
            return resp.json()
        except Exception as exc:  # noqa: BLE001
            last_err = exc
            if attempt < retries:
                time.sleep(0.6 * (attempt + 1))
    raise RuntimeError(f"Open-Meteo request failed for {url}: {last_err}") from last_err


def _to_lima_iso(ts: str) -> str:
    """Attach America/Lima offset when API returns local naive timestamps."""
    if ts.endswith("Z") or ("+" in ts[10:]) or ("-" in ts[10:]):
        return ts
    return f"{ts}{LIMA_OFFSET}"


def _mean_non_null(values: list[float | None]) -> float | None:
    clean = [float(v) for v in values if v is not None and not (isinstance(v, float) and math.isnan(v))]
    return round(sum(clean) / len(clean), 3) if clean else None


def _quantile_linear(sorted_vals: list[float], q: float) -> float:
    if not sorted_vals:
        return 0.0
    if len(sorted_vals) == 1:
        return float(sorted_vals[0])
    pos = q * (len(sorted_vals) - 1)
    lo = int(math.floor(pos))
    hi = int(math.ceil(pos))
    if lo == hi:
        return float(sorted_vals[lo])
    frac = pos - lo
    return float(sorted_vals[lo] + frac * (sorted_vals[hi] - sorted_vals[lo]))


def _forecast_days(hours: int) -> int:
    # Request +1 day buffer so slicing from current hour always covers `hours`.
    return max(2, min(16, math.ceil(hours / 24) + 1))


def fetch_open_meteo_multimodel(
    lat: float,
    lon: float,
    hours: int = 168,
    session: Any = None,
) -> tuple[pd.DataFrame, dict[str, Any]]:
    """Fetch hourly multi-model forecast from Open-Meteo in America/Lima time."""
    params = {
        "latitude": lat,
        "longitude": lon,
        "hourly": "temperature_2m,precipitation,precipitation_probability,wind_speed_10m",
        "models": ",".join(m for m, _ in MULTIMODEL_IDS),
        "timezone": "America/Lima",
        "forecast_days": _forecast_days(hours),
    }
    payload = _get_json(FORECAST_URL, params, session=session)
    hourly = payload.get("hourly", {})
    times = hourly.get("time", [])

    # Isolate the intermittently available CMA feed from the other centers.
    cma = {}
    try:
        cma_params = {k: v for k, v in params.items() if k != "models"}
        cma_params["hourly"] = "precipitation"
        cma_hours = _get_json("https://api.open-meteo.com/v1/cma", cma_params,
                              session=session, retries=0).get("hourly", {})
        cma = dict(zip(cma_hours.get("time", []), cma_hours.get("precipitation", [])))
    except (RuntimeError, ValueError):
        pass

    # Hourly WeatherNext 3 ensemble summaries, without Earth Engine credentials.
    wn_by_time = {}
    try:
        wn_params = {**params, "models": "google_weathernext3_ensemble_mean",
                     "hourly": "precipitation,cloud_cover_low"}
        wn_hours = _get_json(ENSEMBLE_URL, wn_params, session=session, retries=0).get("hourly", {})
        rain = wn_hours.get("precipitation", [])
        cloud = wn_hours.get("cloud_cover_low", [])
        wn_by_time = {t: (rain[i] if i < len(rain) else None, cloud[i] if i < len(cloud) else None)
                      for i, t in enumerate(wn_hours.get("time", []))}
    except (RuntimeError, ValueError):
        pass

    rows: list[dict[str, Any]] = []
    active_models: set[str] = set()
    for idx, raw_t in enumerate(times):
        temps = []
        precips = []
        probs = []
        winds = []
        per_model_precip: dict[str, float | None] = {}

        for model_id, col_name in MULTIMODEL_IDS:
            t_val = (hourly.get(f"temperature_2m_{model_id}") or [None] * len(times))[idx]
            p_val = (hourly.get(f"precipitation_{model_id}") or [None] * len(times))[idx]
            pr_val = (hourly.get(f"precipitation_probability_{model_id}") or [None] * len(times))[idx]
            w_val = (hourly.get(f"wind_speed_10m_{model_id}") or [None] * len(times))[idx]
            if p_val is not None:
                active_models.add(model_id)
            if t_val is not None:
                temps.append(t_val)
            if p_val is not None:
                precips.append(p_val)
            if pr_val is not None:
                probs.append(pr_val)
            if w_val is not None:
                winds.append(w_val)
            per_model_precip[col_name] = round(float(p_val), 3) if p_val is not None else None

        wn_mm, low_cloud = wn_by_time.get(raw_t, (None, None))
        if wn_mm is not None:
            active_models.add("google_weathernext3_ensemble_mean")
        cma_value = cma.get(raw_t)
        if cma_value is not None:
            precips.append(cma_value)
            active_models.add("cma_grapes_global")
        row = {
            "cmaPrecip": cma_value,
            "wn3PrecipMean": wn_mm,
            "cloudCoverLow": low_cloud,
            "time": _to_lima_iso(raw_t),
            "tempMean": _mean_non_null(temps),
            "precipMean": _mean_non_null(precips),
            "precipProbModel": round(_mean_non_null(probs)) if probs else None,
            "windMean": round(_mean_non_null(winds), 1) if winds else None,
            **per_model_precip,
        }
        rows.append(row)

    meta = {
        "status": "ok" if rows else "empty",
        "models": sorted(active_models),
        "count": len(rows),
    }
    return pd.DataFrame(rows), meta


def fetch_open_meteo_ensemble(
    lat: float,
    lon: float,
    hours: int = 168,
    session: Any = None,
    rain_threshold_mm: float = 0.1,
) -> pd.DataFrame:
    """Fetch ensemble precipitation members and compute P10/P50/P90/prob."""
    params = {
        "latitude": lat,
        "longitude": lon,
        "hourly": "precipitation",
        "models": "ecmwf_ifs025",
        "timezone": "America/Lima",
        "forecast_days": _forecast_days(hours),
    }
    payload = _get_json(ENSEMBLE_URL, params, session=session)
    hourly = payload.get("hourly", {})
    times = hourly.get("time", [])
    member_keys = [
        k for k in hourly.keys() if k == "precipitation" or k.startswith("precipitation_member")
    ]
    if not times or not member_keys:
        return pd.DataFrame()

    rows: list[dict[str, Any]] = []
    for idx, raw_t in enumerate(times):
        vals = []
        for k in member_keys:
            v = hourly[k][idx]
            if v is not None:
                vals.append(max(0.0, float(v)))
        if not vals:
            continue
        vals.sort()
        rain_count = sum(1 for v in vals if v >= rain_threshold_mm)
        rows.append(
            {
                "time": _to_lima_iso(raw_t),
                "precipMean": round(sum(vals) / len(vals), 3),
                "precipP10": round(_quantile_linear(vals, 0.10), 3),
                "precipP50": round(_quantile_linear(vals, 0.50), 3),
                "precipP90": round(_quantile_linear(vals, 0.90), 3),
                "precipProb": round(100 * rain_count / len(vals)),
                "ensembleMembers": len(vals),
            }
        )
    return pd.DataFrame(rows)


def fetch_trujillo_grid(hours: int = 168, session: Any = None) -> list[dict[str, Any]]:
    """Fetch hourly rainfall across the 9 Trujillo and basin monitoring zones."""
    params = {
        "latitude": ",".join(str(z["lat"]) for z in TRUJILLO_ZONES),
        "longitude": ",".join(str(z["lon"]) for z in TRUJILLO_ZONES),
        "hourly": "precipitation,precipitation_probability",
        "models": "ecmwf_ifs025,gfs_seamless",
        "timezone": "America/Lima",
        "forecast_days": _forecast_days(hours),
    }
    payload = _get_json(FORECAST_URL, params, session=session)
    items = payload if isinstance(payload, list) else [payload]

    zones_out: list[dict[str, Any]] = []
    for zone, item in zip(TRUJILLO_ZONES, items):
        hourly = item.get("hourly", {})
        times = hourly.get("time", [])
        ecmwf_p = hourly.get("precipitation_ecmwf_ifs025") or [None] * len(times)
        gfs_p = hourly.get("precipitation_gfs_seamless") or [None] * len(times)
        ecmwf_pr = hourly.get("precipitation_probability_ecmwf_ifs025") or [None] * len(times)
        gfs_pr = hourly.get("precipitation_probability_gfs_seamless") or [None] * len(times)

        zone_hourly = []
        for idx, raw_t in enumerate(times):
            p_mean = _mean_non_null([ecmwf_p[idx], gfs_p[idx]])
            pr_mean = _mean_non_null([ecmwf_pr[idx], gfs_pr[idx]])
            zone_hourly.append(
                {
                    "time": _to_lima_iso(raw_t),
                    "precipMm": p_mean,
                    "precipProb": round(pr_mean) if pr_mean is not None else None,
                }
            )
        zones_out.append({**zone, "hourly": zone_hourly})
    return zones_out
