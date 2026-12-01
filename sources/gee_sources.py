"""Optional Google Earth Engine sources: WeatherNext 3, IMERG V07, GOES-19, GFS."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any

import pandas as pd

LIMA_TZ = timezone(timedelta(hours=-5))

GRIDDED_COLLECTION = "projects/gcp-public-data-weathernext/assets/weathernext_3_0_0_0p1deg"
GOES_COLLECTION = "NOAA/GOES/19/MCMIPF"
IMERG_COLLECTION = "NASA/GPM_L3/IMERG_V07"
GFS_COLLECTION = "NOAA/GFS0P25"
RAIN_THRESHOLD_M = 0.0001


def normalize_goes_brightness_k(
    raw_val: float | None,
    scale: float | None = None,
    offset: float | None = None,
) -> float | None:
    """Normalize GOES-19 CMI_C13 brightness temperature to Kelvin."""
    if raw_val is None:
        return None
    val = float(raw_val)
    if scale is not None and offset is not None:
        return round(val * float(scale) + float(offset), 2)
    if 150.0 <= val <= 360.0:
        return round(val, 2)
    # GOES ABI CMI_C13 raw DN fallback (~0.06145332 * DN + 89.62)
    if 500.0 < val <= 5000.0:
        return round(val * 0.06145332 + 89.62, 2)
    return None


def _ms_to_lima_iso(ms: int | float) -> str:
    dt = datetime.fromtimestamp(ms / 1000.0, tz=timezone.utc).astimezone(LIMA_TZ)
    return dt.strftime("%Y-%m-%dT%H:%M-05:00")


def _utc_iso_to_lima(ts: str) -> str:
    dt = datetime.fromisoformat(ts.replace("Z", "+00:00"))
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(LIMA_TZ).strftime("%Y-%m-%dT%H:%M-05:00")


def _discover_wn3_bands(image) -> dict[str, str | None]:
    names = image.bandNames().getInfo()

    def find(bases: list[str], stat: str) -> str | None:
        for base in bases:
            cand = f"{base}_{stat}"
            if cand in names:
                return cand
        return None

    return {
        "tempMean": find(["temperature_2m"], "mean"),
        "tempP10": find(["temperature_2m"], "p10"),
        "tempP90": find(["temperature_2m"], "p90"),
        "precipMean": find(["total_precipitation_1hr", "total_precipitation", "precipitation"], "mean"),
        "precipP10": find(["total_precipitation_1hr", "total_precipitation", "precipitation"], "p10"),
        "precipP50": find(["total_precipitation_1hr", "total_precipitation", "precipitation"], "p50"),
        "precipP90": find(["total_precipitation_1hr", "total_precipitation", "precipitation"], "p90"),
        "windMean": find(["wind_speed_10m"], "mean"),
        "windP90": find(["wind_speed_10m"], "p90"),
    }


def fetch_weathernext3(lat: float, lon: float, hours: int = 168) -> pd.DataFrame:
    import ee

    point = ee.Geometry.Point([lon, lat])
    wn3 = ee.ImageCollection(GRIDDED_COLLECTION)
    latest_init = wn3.sort("start_time", False).first().get("start_time")
    run = wn3.filter(ee.Filter.eq("start_time", latest_init)).filter(
        ee.Filter.lte("forecast_hour", hours)
    )
    first_image = run.sort("forecast_hour").first()
    if first_image is None:
        return pd.DataFrame()

    band_map = _discover_wn3_bands(first_image)
    real_bands = [b for b in band_map.values() if b is not None]
    run = run.select(real_bands)

    def sample_image(img):
        stats = img.reduceRegion(reducer=ee.Reducer.first(), geometry=point, scale=11132)
        return (
            ee.Feature(None, stats)
            .set("start_time", img.get("start_time"))
            .set("forecast_hour", img.get("forecast_hour"))
        )

    features = run.map(sample_image).getInfo()["features"]
    rows = []
    for feat in features:
        p = feat["properties"]
        valid_ms = p["start_time"] + p["forecast_hour"] * 3600 * 1000
        precip_mean_m = p.get(band_map["precipMean"]) if band_map["precipMean"] else None
        precip_stats_m = [
            p.get(band_map[k])
            for k in ("precipP10", "precipP50", "precipP90", "precipMean")
            if band_map.get(k) is not None and p.get(band_map[k]) is not None
        ]
        prob_est = (
            round(100 * sum(v >= RAIN_THRESHOLD_M for v in precip_stats_m) / len(precip_stats_m))
            if precip_stats_m
            else 0
        )
        rows.append(
            {
                "time": _ms_to_lima_iso(valid_ms),
                "wn3TempMean": round(p[band_map["tempMean"]] - 273.15, 2)
                if band_map["tempMean"] and p.get(band_map["tempMean"]) is not None
                else None,
                "wn3PrecipMean": round(precip_mean_m * 1000, 3) if precip_mean_m is not None else None,
                "wn3PrecipP90": round(p[band_map["precipP90"]] * 1000, 3)
                if band_map["precipP90"] and p.get(band_map["precipP90"]) is not None
                else None,
                "wn3PrecipProb": prob_est,
                "wn3WindMean": round(p[band_map["windMean"]] * 3.6, 1)
                if band_map["windMean"] and p.get(band_map["windMean"]) is not None
                else None,
            }
        )
    return pd.DataFrame(rows).sort_values("time").reset_index(drop=True) if rows else pd.DataFrame()


def fetch_imerg(lat: float, lon: float, hours: int = 6) -> pd.DataFrame:
    import ee

    point = ee.Geometry.Point([lon, lat])
    now = ee.Date(datetime.now(timezone.utc).isoformat())
    collection = (
        ee.ImageCollection(IMERG_COLLECTION)
        .filterDate(now.advance(-hours, "hour"), now)
        .filterBounds(point)
    )

    def sample(img):
        val = img.reduceRegion(reducer=ee.Reducer.first(), geometry=point, scale=11132).get("precipitation")
        return ee.Feature(None, {"time": img.date().format("YYYY-MM-dd'T'HH:mm'Z'"), "imergPrecipMmHr": val})

    rows = [r["properties"] for r in collection.map(sample).getInfo()["features"]]
    for row in rows:
        row["time"] = _utc_iso_to_lima(row["time"])
    return pd.DataFrame(rows)


def fetch_goes_convective(lat: float, lon: float, hours: int = 3) -> pd.DataFrame:
    import ee

    point = ee.Geometry.Point([lon, lat])
    now = ee.Date(datetime.now(timezone.utc).isoformat())
    collection = (
        ee.ImageCollection(GOES_COLLECTION)
        .filterDate(now.advance(-hours, "hour"), now)
        .filterBounds(point)
    )

    def sample(img):
        val = img.select(["CMI_C13"]).reduceRegion(
            reducer=ee.Reducer.first(), geometry=point, scale=2000
        ).get("CMI_C13")
        return ee.Feature(
            None,
            {
                "time": img.date().format("YYYY-MM-dd'T'HH:mm'Z'"),
                "rawBrightness": val,
                "scale": img.get("CMI_C13_scale"),
                "offset": img.get("CMI_C13_offset"),
            },
        )

    raw_rows = [r["properties"] for r in collection.map(sample).getInfo()["features"]]
    out = []
    for row in raw_rows:
        temp_k = normalize_goes_brightness_k(
            row.get("rawBrightness"),
            scale=row.get("scale"),
            offset=row.get("offset"),
        )
        out.append({"time": _utc_iso_to_lima(row["time"]), "irBrightnessTempK": temp_k})
    return pd.DataFrame(out)


def fetch_gee_bundle(
    project: str | None,
    lat: float,
    lon: float,
    hours: int = 168,
) -> dict[str, Any]:
    """Non-blocking fetch of optional GEE datasets (WeatherNext 3, IMERG, GOES-19)."""
    status = {
        "weathernext3": {"status": "skipped", "reason": "GCP project not provided"},
        "imerg": {"status": "skipped", "reason": "GCP project not provided"},
        "goes19": {"status": "skipped", "reason": "GCP project not provided"},
    }
    empty_result = {
        "weathernextAvailable": False,
        "wn3Df": pd.DataFrame(),
        "imergDf": pd.DataFrame(),
        "goesDf": pd.DataFrame(),
        "sourcesStatus": status,
    }
    if not project:
        return empty_result

    try:
        import ee

        ee.Initialize(project=project)
    except Exception as exc:  # noqa: BLE001
        reason = f"Earth Engine init failed (non-interactive): {exc}"
        for key in status:
            status[key] = {"status": "skipped", "reason": reason}
        return empty_result

    wn3_df = pd.DataFrame()
    wn3_ok = False
    try:
        wn3_df = fetch_weathernext3(lat, lon, hours=hours)
        wn3_ok = not wn3_df.empty
        status["weathernext3"] = {
            "status": "ok" if wn3_ok else "empty",
            "count": len(wn3_df),
        }
    except Exception as exc:  # noqa: BLE001
        status["weathernext3"] = {"status": "error", "reason": str(exc)}

    imerg_df = pd.DataFrame()
    try:
        imerg_df = fetch_imerg(lat, lon)
        status["imerg"] = {"status": "ok" if not imerg_df.empty else "empty", "count": len(imerg_df)}
    except Exception as exc:  # noqa: BLE001
        status["imerg"] = {"status": "error", "reason": str(exc)}

    goes_df = pd.DataFrame()
    try:
        goes_df = fetch_goes_convective(lat, lon)
        status["goes19"] = {"status": "ok" if not goes_df.empty else "empty", "count": len(goes_df)}
    except Exception as exc:  # noqa: BLE001
        status["goes19"] = {"status": "error", "reason": str(exc)}

    return {
        "weathernextAvailable": wn3_ok,
        "wn3Df": wn3_df,
        "imergDf": imerg_df,
        "goesDf": goes_df,
        "sourcesStatus": status,
    }
