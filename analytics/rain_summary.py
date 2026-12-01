"""Rainfall aggregation, probable hour windows, horizons, and alerts for Trujillo."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
import math
from typing import Any

import pandas as pd

LIMA_TZ = timezone(timedelta(hours=-5))
MONTHS_ES = ["ene", "feb", "mar", "abr", "may", "jun", "jul", "ago", "sep", "oct", "nov", "dic"]
DAYS_ES = ["Lun", "Mar", "Mié", "Jue", "Vie", "Sáb", "Dom"]

THRESHOLDS = {
    "precip_watch_prob": 40,
    "precip_warning_prob": 65,
    "wind_watch_kmh": 35,
    "wind_warning_kmh": 50,
    "goes_cold_cloud_top_k": 245,
    "imerg_active_rain_mmhr": 1.0,
    "basin_rain_watch_24h_mm": 5.0,
    "basin_rain_watch_prob": 60,
}


def parse_lima_dt(ts: str) -> datetime:
    dt = datetime.fromisoformat(ts.replace("Z", "+00:00"))
    if dt.tzinfo is None:
        return dt.replace(tzinfo=LIMA_TZ)
    return dt.astimezone(LIMA_TZ)


def _floor_hour(dt: datetime) -> datetime:
    dt_lima = dt.astimezone(LIMA_TZ) if dt.tzinfo else dt.replace(tzinfo=LIMA_TZ)
    return dt_lima.replace(minute=0, second=0, microsecond=0)


def _safe_float(val: Any) -> float | None:
    if val is None:
        return None
    try:
        f = float(val)
        return None if math.isnan(f) else f
    except (TypeError, ValueError):
        return None


def _format_window_label(start_dt: datetime, end_dt: datetime, today_date=None) -> str:
    s_date = start_dt.date()
    if today_date is not None and s_date == today_date:
        prefix = "Hoy"
    elif today_date is not None and s_date == (today_date + timedelta(days=1)):
        prefix = "Mañana"
    else:
        prefix = f"{DAYS_ES[start_dt.weekday()]} {start_dt.day:02d} {MONTHS_ES[start_dt.month - 1]}"
    end_display = (end_dt + timedelta(hours=1)).strftime("%H:%M")
    return f"{prefix} {start_dt.strftime('%H:%M')}–{end_display}"


def merge_hourly_series(
    multi_df: pd.DataFrame | None,
    ensemble_df: pd.DataFrame | None,
    wn3_df: pd.DataFrame | None = None,
    ecmwf_df: pd.DataFrame | None = None,
) -> list[dict[str, Any]]:
    """Merge multi-model, ensemble, optional WeatherNext 3, and ECMWF Open Data by time."""
    by_time: dict[str, dict[str, Any]] = {}

    def ingest(df: pd.DataFrame | None):
        if df is None or df.empty:
            return
        for _, row in df.iterrows():
            t = row.get("time")
            if not t:
                continue
            entry = by_time.setdefault(str(t), {"time": str(t)})
            for col, val in row.items():
                if col == "time":
                    continue
                if isinstance(val, float) and math.isnan(val):
                    continue
                if val is not None:
                    entry[col] = val

    # Ingest multi-model first, then ensemble to supply P10/P50/P90/prob, then optional sources
    if multi_df is not None and not multi_df.empty:
        for _, row in multi_df.iterrows():
            t = str(row["time"])
            entry = by_time.setdefault(t, {"time": t})
            for col in (
                "tempMean",
                "windMean",
                "precipProbModel",
                "ecmwfIfsPrecip",
                "ecmwfAifsPrecip",
                "gfsPrecip",
                "iconPrecip",
                "cmaPrecip",
                "wn3PrecipMean",
                "cloudCoverLow",
                "knmiPrecip",
                "meteofrancePrecip",
                "jmaPrecip",
                "bomPrecip",
                "ukmoPrecip",
                "gemPrecip",
            ):
                val = _safe_float(row.get(col))
                if val is not None:
                    entry[col] = val
            mm_p = _safe_float(row.get("precipMean"))
            if mm_p is not None:
                entry["multiPrecipMean"] = mm_p

    if ensemble_df is not None and not ensemble_df.empty:
        for _, row in ensemble_df.iterrows():
            t = str(row["time"])
            entry = by_time.setdefault(t, {"time": t})
            for col in ("precipP10", "precipP50", "precipP90", "precipProb", "ensembleMembers"):
                val = _safe_float(row.get(col))
                if val is not None:
                    entry[col] = int(round(val)) if col in ("precipProb", "ensembleMembers") else val
            ens_p = _safe_float(row.get("precipMean"))
            if ens_p is not None:
                entry["ensemblePrecipMean"] = ens_p

    ingest(wn3_df)
    ingest(ecmwf_df)

    merged: list[dict[str, Any]] = []
    for t in sorted(by_time.keys()):
        raw = by_time[t]
        multi_p = _safe_float(raw.get("multiPrecipMean"))
        ens_p = _safe_float(raw.get("ensemblePrecipMean"))
        wn3_p = _safe_float(raw.get("wn3PrecipMean"))

        blend_candidates = [v for v in (multi_p, ens_p, wn3_p) if v is not None]
        precip_mean = round(sum(blend_candidates) / len(blend_candidates), 3) if blend_candidates else 0.0

        temp_mean = _safe_float(raw.get("wn3TempMean")) or _safe_float(raw.get("tempMean"))
        wind_mean = _safe_float(raw.get("wn3WindMean")) or _safe_float(raw.get("windMean"))
        precip_p10 = _safe_float(raw.get("precipP10"))
        precip_p50 = _safe_float(raw.get("precipP50"))
        precip_p90 = _safe_float(raw.get("precipP90")) or _safe_float(raw.get("wn3PrecipP90"))
        if precip_p10 is None:
            precip_p10 = round(precip_mean * 0.4, 3)
        if precip_p50 is None:
            precip_p50 = precip_mean
        if precip_p90 is None:
            precip_p90 = round(precip_mean * 1.5, 3)

        precip_prob = raw.get("precipProb")
        if precip_prob is None:
            precip_prob = next((raw[k] for k in ("precipProbModel", "wn3PrecipProb") if raw.get(k) is not None), None)

        source_label = "weathernext3+multimodel" if wn3_p is not None else "open_meteo_multimodel"

        merged.append(
            {
                "time": t,
                "tempMean": round(temp_mean, 2) if temp_mean is not None else None,
                "tempP10": round(temp_mean - 0.8, 2) if temp_mean is not None else None,
                "tempP90": round(temp_mean + 0.8, 2) if temp_mean is not None else None,
                "precipProb": int(round(precip_prob)) if precip_prob is not None else None,
                "precipMean": precip_mean if blend_candidates else None,
                "precipP10": round(precip_p10, 3),
                "precipP50": round(precip_p50, 3),
                "precipP90": round(precip_p90, 3),
                "windMean": round(wind_mean, 1) if wind_mean is not None else None,
                "windP90": round(wind_mean * 1.25, 1) if wind_mean is not None else None,
                "ecmwfIfsPrecip": _safe_float(raw.get("ecmwfIfsPrecip")),
                "ecmwfAifsPrecip": _safe_float(raw.get("ecmwfAifsPrecip")),
                "gfsPrecip": _safe_float(raw.get("gfsPrecip")),
                "cmaPrecip": _safe_float(raw.get("cmaPrecip")),
                "iconPrecip": _safe_float(raw.get("iconPrecip")),
                "knmiPrecip": _safe_float(raw.get("knmiPrecip")),
                "meteofrancePrecip": _safe_float(raw.get("meteofrancePrecip")),
                "jmaPrecip": _safe_float(raw.get("jmaPrecip")),
                "bomPrecip": _safe_float(raw.get("bomPrecip")),
                "ukmoPrecip": _safe_float(raw.get("ukmoPrecip")),
                "gemPrecip": _safe_float(raw.get("gemPrecip")),
                "wn3PrecipMean": wn3_p,
                "cloudCoverLow": _safe_float(raw.get("cloudCoverLow")),
                "ecmwfOpenDataPrecip": _safe_float(raw.get("ecmwfPrecipMmHr")),
                "source": source_label,
            }
        )
    return merged


def detect_rain_windows(
    rows: list[dict[str, Any]],
    prob_threshold: float = 25.0,
    mm_p90_threshold: float = 0.2,
    today_date=None,
) -> list[dict[str, Any]]:
    """Group contiguous rain hours (bridging 1-hour dry gaps) into probable windows."""
    if not rows:
        return []

    is_rain = [
        ((r.get("precipProb") or 0) >= prob_threshold)
        or (r.get("precipP90", 0.0) >= mm_p90_threshold)
        or ((r.get("precipMean") or 0) >= 0.1)
        for r in rows
    ]

    # Bridge isolated 1-hour dry gaps
    bridged = list(is_rain)
    for i in range(1, len(rows) - 1):
        if not bridged[i] and is_rain[i - 1] and is_rain[i + 1]:
            bridged[i] = True

    windows: list[dict[str, Any]] = []
    start_idx: int | None = None

    def flush(s_idx: int, e_idx: int):
        chunk = rows[s_idx : e_idx + 1]
        s_dt = parse_lima_dt(chunk[0]["time"])
        e_dt = parse_lima_dt(chunk[-1]["time"])
        windows.append(
            {
                "start": chunk[0]["time"],
                "end": chunk[-1]["time"],
                "label": _format_window_label(s_dt, e_dt, today_date=today_date),
                "mmMean": round(sum(r.get("precipMean") or 0.0 for r in chunk), 2),
                "mmP90": round(sum(r.get("precipP90") or 0.0 for r in chunk), 2),
                "maxProb": max(int(r.get("precipProb") or 0) for r in chunk),
                "hoursCount": len(chunk),
            }
        )

    for idx, flag in enumerate(bridged):
        if flag and start_idx is None:
            start_idx = idx
        elif not flag and start_idx is not None:
            flush(start_idx, idx - 1)
            start_idx = None
    if start_idx is not None:
        flush(start_idx, len(rows) - 1)

    return windows


def _compute_consensus(model_totals: dict[str, float]) -> str:
    vals = [v for v in model_totals.values() if v is not None]
    if len(vals) < 2:
        return "medio"
    spread = max(vals) - min(vals)
    avg = sum(vals) / len(vals)
    if spread <= 1.0 or (avg > 0 and spread / avg <= 0.45):
        return "alto"
    if spread <= 3.5 or (avg > 0 and spread / avg <= 0.9):
        return "medio"
    return "bajo"


def _summarize_slice(rows: list[dict[str, Any]], label: str, today_date) -> dict[str, Any]:
    # All free global models tracked for consensus:
    model_cols = {
        "gfs": "gfsPrecip",           # NOAA / USA
        "ecmwfIfs": "ecmwfIfsPrecip", # ECMWF IFS / Europe
        "ecmwfAifs": "ecmwfAifsPrecip",# ECMWF AIFS / Europe (AI)
        "cma": "cmaPrecip",
        "icon": "iconPrecip",          # DWD / Germany
        "knmi": "knmiPrecip",          # KNMI / Netherlands
        "meteofrance": "meteofrancePrecip", # Météo-France / France
        "jma": "jmaPrecip",            # JMA / Japan
        "bom": "bomPrecip",            # BOM / Australia
        "ukmo": "ukmoPrecip",          # Met Office / UK
        "gem": "gemPrecip",            # CMC / Canada
        "wn3": "wn3PrecipMean",        # WeatherNext 3 / Google (optional)
    }
    model_totals: dict[str, float] = {}
    for m_key, col in model_cols.items():
        vals = [r.get(col) for r in rows if r.get(col) is not None]
        if vals:
            model_totals[m_key] = round(sum(float(v) for v in vals), 2)

    windows = detect_rain_windows(rows, today_date=today_date)
    rain_hours = sum(
        1
        for r in rows
        if ((r.get("precipProb") or 0) >= 25)
        or (r.get("precipP90", 0.0) >= 0.2)
        or ((r.get("precipMean") or 0) >= 0.1)
    )
    return {
        "label": label,
        "hoursAnalyzed": len(rows),
        "totalMmMean": round(sum(r.get("precipMean") or 0.0 for r in rows), 2),
        "totalMmP50": round(sum(r.get("precipP50") or 0.0 for r in rows), 2),
        "totalMmP90": round(sum(r.get("precipP90") or 0.0 for r in rows), 2),
        "peakMmHr": round(max((r.get("precipMean") or 0.0 for r in rows), default=0.0), 2),
        "maxProb": max((int(r.get("precipProb") or 0) for r in rows), default=0),
        "rainHoursCount": rain_hours,
        "windows": windows,
        "modelTotals": model_totals,
        "consensus": _compute_consensus(model_totals),
    }


def build_horizons_summary(series: list[dict[str, Any]], now_lima: datetime) -> dict[str, Any]:
    """Compute rainfall summaries for today (incl. tonight), 1d, 3d, 5d, and 7d."""
    anchor = _floor_hour(now_lima)
    today_date = anchor.date()
    tomorrow_date = today_date + timedelta(days=1)

    parsed = [(parse_lima_dt(r["time"]), r) for r in series]
    future = [(dt, r) for dt, r in parsed if dt >= anchor]

    today_rows = [r for dt, r in future if dt.date() == today_date]
    tonight_rows = [r for dt, r in future if (dt.date() == today_date and dt.hour >= 18) or (dt.date() == tomorrow_date and dt.hour < 6)]
    full_today_rows = [r for dt, r in parsed if dt.date() == today_date]

    tomorrow_rows = [r for dt, r in future if dt.date() == tomorrow_date]
    next24_rows = [r for dt, r in future if dt < anchor + timedelta(hours=24)]
    h3_rows = [r for dt, r in future if dt < anchor + timedelta(hours=72)]
    h5_rows = [r for dt, r in future if dt < anchor + timedelta(hours=120)]
    h7_rows = [r for dt, r in future if dt < anchor + timedelta(hours=168)]

    today_summary = _summarize_slice(today_rows, "Hoy (resto del día)", today_date)
    today_summary["tonight"] = _summarize_slice(tonight_rows, "Esta noche (18:00–06:00)", today_date)
    today_summary["fullDay"] = _summarize_slice(full_today_rows, "Hoy (día completo)", today_date)

    tomorrow_summary = _summarize_slice(tomorrow_rows, "Mañana (1 día)", today_date)
    tomorrow_summary["next24h"] = _summarize_slice(next24_rows, "Próximas 24 horas", today_date)

    return {
        "today": today_summary,
        "1d": tomorrow_summary,
        "3d": _summarize_slice(h3_rows, "Próximos 3 días", today_date),
        "5d": _summarize_slice(h5_rows, "Próximos 5 días", today_date),
        "7d": _summarize_slice(h7_rows, "Próximos 7 días", today_date),
    }


def build_daily_summary(series: list[dict[str, Any]], now_lima: datetime) -> list[dict[str, Any]]:
    """Build day-by-day summary table across the forecast horizon."""
    today_date = _floor_hour(now_lima).date()
    by_day: dict[str, list[dict[str, Any]]] = {}
    for row in series:
        dt = parse_lima_dt(row["time"])
        if dt.date() < today_date:
            continue
        key = dt.date().isoformat()
        by_day.setdefault(key, []).append(row)

    out: list[dict[str, Any]] = []
    for day_str in sorted(by_day.keys())[:8]:
        rows = by_day[day_str]
        d_obj = datetime.fromisoformat(day_str).date()
        if d_obj == today_date:
            label = "Hoy"
        elif d_obj == today_date + timedelta(days=1):
            label = "Mañana"
        else:
            label = f"{DAYS_ES[d_obj.weekday()]} {d_obj.day:02d} {MONTHS_ES[d_obj.month - 1]}"
        temps = [r["tempMean"] for r in rows if r.get("tempMean") is not None]
        winds = [r["windMean"] for r in rows if r.get("windMean") is not None]
        summary = _summarize_slice(rows, label, today_date)
        fields = {"GFS": "gfsPrecip", "IFS": "ecmwfIfsPrecip", "AIFS": "ecmwfAifsPrecip",
                  "ICON": "iconPrecip", "ARPEGE": "meteofrancePrecip", "GSM": "jmaPrecip",
                  "Met Office": "ukmoPrecip", "GEM": "gemPrecip", "CMA GRAPES": "cmaPrecip",
                  "WeatherNext 3": "wn3PrecipMean"}
        summary["completeModelTotals"] = {
            name: round(sum(r[field] for r in rows), 3) for name, field in fields.items()
            if len(rows) == 24 and all(r.get(field) is not None for r in rows)
        }
        summary["completeDay"] = len(rows) == 24 and all(r.get("precipMean") is not None for r in rows)
        summary["date"] = day_str
        summary["dayLabel"] = label
        summary["tempMin"] = round(min(temps), 1) if temps else None
        summary["tempMax"] = round(max(temps), 1) if temps else None
        summary["windMax"] = round(max(winds), 1) if winds else None
        out.append(summary)
    return out


def build_zone_summaries(grid_data: list[dict[str, Any]], now_lima: datetime) -> list[dict[str, Any]]:
    """Summarize each Trujillo & hydrographic basin zone across horizons."""
    anchor = _floor_hour(now_lima)
    today_date = anchor.date()
    tomorrow_date = today_date + timedelta(days=1)

    zones_out: list[dict[str, Any]] = []
    for zone in grid_data:
        hourly = zone.get("hourly", [])
        parsed = [(parse_lima_dt(h["time"]), h) for h in hourly]
        future = [(dt, h) for dt, h in parsed if dt >= anchor]

        def agg(items):
            mm = round(sum(float(h.get("precipMm") or 0.0) for _, h in items), 2)
            prob = max((int(h.get("precipProb") or 0) for _, h in items), default=0)
            return {"totalMm": mm, "maxProb": prob}

        tonight_items = [(dt, h) for dt, h in future if (dt.date() == today_date and dt.hour >= 18) or (dt.date() == tomorrow_date and dt.hour < 6)]
        horizons = {
            "today": agg([(dt, h) for dt, h in future if dt.date() == today_date]),
            "tonight": agg(tonight_items),
            "1d": agg([(dt, h) for dt, h in future if dt.date() == tomorrow_date]),
            "3d": agg([(dt, h) for dt, h in future if dt < anchor + timedelta(hours=72)]),
            "5d": agg([(dt, h) for dt, h in future if dt < anchor + timedelta(hours=120)]),
            "7d": agg([(dt, h) for dt, h in future if dt < anchor + timedelta(hours=168)]),
        }
        zones_out.append(
            {
                "id": zone["id"],
                "name": zone["name"],
                "lat": zone["lat"],
                "lon": zone["lon"],
                "zoneType": zone.get("zoneType", "ciudad"),
                "horizons": horizons,
                "hourly": [h for _, h in future[:168]],
            }
        )
    return zones_out


def build_enhanced_alerts(
    horizons: dict[str, Any],
    zones: list[dict[str, Any]],
    goes_df: pd.DataFrame | None = None,
    imerg_df: pd.DataFrame | None = None,
    now_lima: datetime | None = None,
) -> list[dict[str, Any]]:
    """Build prioritized alerts for tonight, 3d/5d/7d rain, basin/quebrada, and nowcast."""
    alerts: list[dict[str, Any]] = []

    # 1. GOES-19 + IMERG immediate nowcast
    goes_active = False
    goes_min_temp = None
    if goes_df is not None and not goes_df.empty and "irBrightnessTempK" in goes_df:
        clean = goes_df.dropna(subset=["irBrightnessTempK"])
        if not clean.empty:
            goes_min_temp = float(clean["irBrightnessTempK"].min())
            goes_active = goes_min_temp <= THRESHOLDS["goes_cold_cloud_top_k"]

    imerg_active = False
    imerg_max = None
    if imerg_df is not None and not imerg_df.empty and "imergPrecipMmHr" in imerg_df:
        clean = imerg_df.dropna(subset=["imergPrecipMmHr"])
        if not clean.empty:
            imerg_max = float(clean["imergPrecipMmHr"].max())
            imerg_active = imerg_max >= THRESHOLDS["imerg_active_rain_mmhr"]

    if goes_active and imerg_active:
        alerts.append(
            {
                "id": "nowcast-fusion",
                "level": "critical",
                "variable": "Nowcast (0–3h)",
                "window": "Ahora · próximas 3h",
                "message": f"GOES-19 ({goes_min_temp:.0f} K) + IMERG ({imerg_max:.1f} mm/h) confirman lluvia convectiva activa.",
                "confidence": 85,
                "issuedFrom": "GOES-19 + IMERG",
            }
        )
    elif goes_active or imerg_active:
        msg = (
            f"Nubes frías GOES-19 ({goes_min_temp:.0f} K) cerca de Trujillo."
            if goes_active
            else f"Lluvia satelital IMERG detectada ({imerg_max:.1f} mm/h)."
        )
        alerts.append(
            {
                "id": "nowcast-fusion",
                "level": "watch",
                "variable": "Nowcast (0–3h)",
                "window": "Ahora · próximas 3h",
                "message": msg,
                "confidence": 55,
                "issuedFrom": "GOES-19 / IMERG",
            }
        )

    # 2. Tonight / Today alert
    tonight = horizons.get("today", {}).get("tonight", {})
    if tonight.get("maxProb", 0) >= THRESHOLDS["precip_watch_prob"] or tonight.get("totalMmP90", 0) >= 1.0:
        level = "warning" if tonight.get("maxProb", 0) >= THRESHOLDS["precip_warning_prob"] else "watch"
        win_lbl = tonight["windows"][0]["label"] if tonight.get("windows") else "Esta noche (18:00–06:00)"
        alerts.append(
            {
                "id": "tonight-rain",
                "level": level,
                "variable": "Lluvia esta noche",
                "window": win_lbl,
                "message": (
                    f"Probabilidad hasta {tonight['maxProb']}% hoy en la noche "
                    f"({tonight['totalMmMean']:.1f} mm media · hasta {tonight['totalMmP90']:.1f} mm P90)."
                ),
                "confidence": tonight["maxProb"],
                "issuedFrom": "Multi-modelo + Ensemble",
            }
        )

    # 3. Basin / Quebradas alert (Simbal, San Ildefonso, León)
    risk_zones = []
    for z in zones:
        if z.get("zoneType") in ("quebrada", "cuenca_alta"):
            z1d = z["horizons"].get("1d", {})
            ztoday = z["horizons"].get("today", {})
            mm24 = round(ztoday.get("totalMm", 0) + z1d.get("totalMm", 0), 2)
            prob24 = max(ztoday.get("maxProb", 0), z1d.get("maxProb", 0))
            if mm24 >= THRESHOLDS["basin_rain_watch_24h_mm"] or prob24 >= THRESHOLDS["basin_rain_watch_prob"]:
                risk_zones.append(f"{z['name']} ({mm24:.1f} mm, {prob24}%)")

    if risk_zones:
        alerts.append(
            {
                "id": "basin-quebrada-watch",
                "level": "warning",
                "variable": "Quebradas / Cuenca Alta",
                "window": "Hoy – Mañana",
                "message": "Señal de lluvia en zona de quebradas/cuenca: " + "; ".join(risk_zones),
                "confidence": 70,
                "issuedFrom": "Grilla Trujillo / Cuenca",
            }
        )

    # 4. 7-day outlook summary alert
    h7 = horizons.get("7d", {})
    if h7.get("maxProb", 0) >= THRESHOLDS["precip_watch_prob"] or h7.get("totalMmMean", 0) >= 2.0:
        level = "warning" if h7.get("totalMmMean", 0) >= 10.0 or h7.get("maxProb", 0) >= 65 else "watch"
        alerts.append(
            {
                "id": "precip-7d-outlook",
                "level": level,
                "variable": "Lluvia a 7 días",
                "window": h7["windows"][0]["label"] if h7.get("windows") else "Próximos 7 días",
                "message": (
                    f"Acumulado 7d: {h7['totalMmMean']:.1f} mm media (P90 {h7['totalMmP90']:.1f} mm), "
                    f"consenso {h7.get('consensus', 'medio')}."
                ),
                "confidence": h7.get("maxProb", 50),
                "issuedFrom": "Consenso 7 días",
            }
        )

    if not alerts:
        alerts.append(
            {
                "id": "all-clear",
                "level": "info",
                "variable": "General",
                "window": "Hoy – 7 días",
                "message": "Sin lluvias significativas previstas en Trujillo ni en las quebradas cercanas.",
                "confidence": 85,
                "issuedFrom": "Multi-modelo + Ensemble",
            }
        )
    return alerts
