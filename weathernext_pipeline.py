"""
Pipeline de pronóstico de lluvia multi-modelo para Trujillo, La Libertad, Perú.

Usa modelos globales (JMA, ECMWF, GFS, ICON, Météo-France,
UKMO, GEM) + ensemble ECMWF 50 miembros vía Open-Meteo (sin API key),
ECMWF Open Data, y GEE/WeatherNext 3 de forma opcional y no-bloqueante.

Uso:
  python weathernext_pipeline.py [--project GCP_PROJECT] \\
      [--lat -8.1116] [--lon -79.0288] [--hours 168] [--out forecast.json]

La salida forecast.json incluye:
  series, alerts, horizons (Hoy/tonight/1d/3d/5d/7d),
  dailySummary, todayComparison, zones (9 zonas Trujillo),
  sourcesStatus, location, generatedAt
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import pandas as pd

# ---------------------------------------------------------------------------
# Local modules (sources/ and analytics/)
# ---------------------------------------------------------------------------
from sources.open_meteo import (
    fetch_open_meteo_multimodel,
    fetch_open_meteo_ensemble,
    fetch_trujillo_grid,
)
from sources.ecmwf_ifs import fetch_ecmwf_opendata
from sources.gee_sources import fetch_gee_bundle
from analytics.rain_summary import (
    merge_hourly_series,
    build_horizons_summary,
    build_daily_summary,
    build_zone_summaries,
    build_enhanced_alerts,
)
from analytics.history import update_and_compare_history

LIMA_TZ = timezone(timedelta(hours=-5))
DEFAULT_LAT = -8.1128875
DEFAULT_LON = -79.047265625
DEFAULT_HOURS = 168
DEFAULT_OUT = "forecast.json"
DEFAULT_HISTORY = "forecast_history.json"


# ---------------------------------------------------------------------------
# Main pipeline function (callable from server.py or CLI)
# ---------------------------------------------------------------------------

def run_pipeline(
    lat: float = DEFAULT_LAT,
    lon: float = DEFAULT_LON,
    hours: int = DEFAULT_HOURS,
    out_path: str = DEFAULT_OUT,
    project: str | None = None,
    history_path: str = DEFAULT_HISTORY,
) -> dict[str, Any]:
    """Run the full multi-model rain forecast pipeline and write forecast.json.

    Returns the forecast dict. On total failure, preserves existing out_path
    (atomic write: only replaces on success).
    """
    now_lima = datetime.now(LIMA_TZ)
    generated_at = now_lima.isoformat()
    today_str = now_lima.date().isoformat()

    sources_status: dict[str, Any] = {}
    multi_df: pd.DataFrame | None = None
    ensemble_df: pd.DataFrame | None = None
    ecmwf_df: pd.DataFrame | None = None
    wn3_df: pd.DataFrame | None = None
    goes_df: pd.DataFrame | None = None
    imerg_df: pd.DataFrame | None = None
    grid_data: list[dict[str, Any]] = []

    # ------------------------------------------------------------------
    # 1. Open-Meteo multi-model (10 free global NWP models)
    # ------------------------------------------------------------------
    try:
        multi_res = fetch_open_meteo_multimodel(lat=lat, lon=lon, hours=hours)
        if isinstance(multi_res, tuple):
            multi_df, multi_meta = multi_res
        else:
            multi_df, multi_meta = multi_res, {}
        rows_ok = len(multi_df) if multi_df is not None and not multi_df.empty else 0
        sources_status["openMeteo"] = {
            "status": "ok",
            "rows": rows_ok,
            **({"models": multi_meta.get("models")} if multi_meta.get("models") else {}),
        }
        print(f"[open-meteo] multi-model: {rows_ok} rows", file=sys.stderr)
    except Exception as exc:
        multi_df = None
        sources_status["openMeteo"] = {"status": "error", "error": str(exc)}
        print(f"[open-meteo] multi-model FAILED: {exc}", file=sys.stderr)

    # ------------------------------------------------------------------
    # 2. Open-Meteo ensemble (ECMWF 50 members → P10/P50/P90/prob)
    # ------------------------------------------------------------------
    try:
        ensemble_df = fetch_open_meteo_ensemble(lat=lat, lon=lon, hours=hours)
        rows_ok = len(ensemble_df) if ensemble_df is not None and not ensemble_df.empty else 0
        sources_status["openMeteoEnsemble"] = {"status": "ok", "rows": rows_ok}
        print(f"[open-meteo] ensemble: {rows_ok} rows", file=sys.stderr)
    except Exception as exc:
        sources_status["openMeteoEnsemble"] = {"status": "error", "error": str(exc)}
        print(f"[open-meteo] ensemble FAILED: {exc}", file=sys.stderr)

    # ------------------------------------------------------------------
    # 3. Trujillo spatial grid (9 zones)
    # ------------------------------------------------------------------
    try:
        grid_data = fetch_trujillo_grid(hours=hours)
        sources_status["trujilloGrid"] = {"status": "ok", "zones": len(grid_data)}
        print(f"[open-meteo] grid: {len(grid_data)} zones", file=sys.stderr)
    except Exception as exc:
        sources_status["trujilloGrid"] = {"status": "error", "error": str(exc)}
        grid_data = []
        print(f"[open-meteo] grid FAILED: {exc}", file=sys.stderr)

    # ------------------------------------------------------------------
    # 4. ECMWF Open Data (supplementary, non-blocking)
    # ------------------------------------------------------------------
    try:
        ecmwf_res = fetch_ecmwf_opendata(lat=lat, lon=lon, hours=hours)
        if isinstance(ecmwf_res, tuple):
            ecmwf_df, ecmwf_meta = ecmwf_res
        else:
            ecmwf_df, ecmwf_meta = ecmwf_res, {}
        rows_ok = len(ecmwf_df) if ecmwf_df is not None and not ecmwf_df.empty else 0
        status_val = ecmwf_meta.get("status") or ("ok" if rows_ok else "empty")
        sources_status["ecmwfOpenData"] = {"status": status_val, "rows": rows_ok}
        print(f"[ecmwf-opendata]: status={status_val}, {rows_ok} rows", file=sys.stderr)
    except Exception as exc:
        sources_status["ecmwfOpenData"] = {"status": "error", "error": str(exc)}
        ecmwf_df = None
        print(f"[ecmwf-opendata] FAILED (non-blocking): {exc}", file=sys.stderr)

    # ------------------------------------------------------------------
    # 5. GEE / WeatherNext 3 / GOES-19 / IMERG (optional, non-blocking)
    # ------------------------------------------------------------------
    gee_bundle: dict[str, Any] = {"status": "skipped", "wn3": None, "goes": None, "imerg": None}
    try:
        gee_bundle = fetch_gee_bundle(project=project, lat=lat, lon=lon, hours=hours)
        sources_status["gee"] = {"status": gee_bundle.get("status", "skipped")}
        if gee_bundle.get("status") not in ("skipped", "error"):
            if gee_bundle.get("wn3") is not None:
                wn3_df = gee_bundle["wn3"]
            if gee_bundle.get("goes") is not None:
                goes_df = gee_bundle["goes"]
            if gee_bundle.get("imerg") is not None:
                imerg_df = gee_bundle["imerg"]
        print(f"[gee] status={gee_bundle.get('status', 'skipped')}", file=sys.stderr)
    except Exception as exc:
        sources_status["gee"] = {"status": "error", "error": str(exc)}
        print(f"[gee] FAILED (non-blocking): {exc}", file=sys.stderr)

    # ------------------------------------------------------------------
    # Check we have at least one primary source
    # ------------------------------------------------------------------
    has_data = (multi_df is not None and not multi_df.empty) or \
               (ensemble_df is not None and not ensemble_df.empty)
    if not has_data:
        # Preserve existing forecast.json; return empty dict so caller knows
        print("[pipeline] No primary source data available; preserving existing forecast.json", file=sys.stderr)
        raise RuntimeError("All primary Open-Meteo sources failed — forecast not updated")

    # ------------------------------------------------------------------
    # 6. Merge hourly series
    # ------------------------------------------------------------------
    series = merge_hourly_series(
        multi_df=multi_df,
        ensemble_df=ensemble_df,
        wn3_df=wn3_df,
        ecmwf_df=ecmwf_df,
    )
    print(f"[analytics] merged series: {len(series)} hours", file=sys.stderr)

    # ------------------------------------------------------------------
    # 7. Build analytics
    # ------------------------------------------------------------------
    horizons = build_horizons_summary(series, now_lima)
    daily_summary = build_daily_summary(series, now_lima)
    zones = build_zone_summaries(grid_data, now_lima) if grid_data else []
    alerts = build_enhanced_alerts(
        horizons=horizons,
        zones=zones,
        goes_df=goes_df,
        imerg_df=imerg_df,
        now_lima=now_lima,
    )

    # ------------------------------------------------------------------
    # 8. Build daily_targets dict for history (keyed by YYYY-MM-DD)
    # ------------------------------------------------------------------
    daily_targets: dict[str, dict[str, Any]] = {
        d["date"]: {
            "totalMmMean": d.get("totalMmMean"),
            "totalMmP90": d.get("totalMmP90"),
            "maxProb": d.get("maxProb"),
            "completeDay": d.get("completeDay", False),
            "models": d.get("completeModelTotals", {}),
        }
        for d in daily_summary
        if "date" in d
    }

    # ------------------------------------------------------------------
    # 9. History comparison (yesterday-vs-today, same-day runs)
    # ------------------------------------------------------------------
    today_comparison: dict[str, Any] = {}
    try:
        today_comparison = update_and_compare_history(
            history_path=history_path,
            today_str=today_str,
            daily_targets=daily_targets,
            generated_at=generated_at,
        )
        print(f"[history] trend={today_comparison.get('trend', '?')}", file=sys.stderr)
    except Exception as exc:
        today_comparison = {"error": str(exc), "trend": "sin_historial"}
        print(f"[history] FAILED (non-blocking): {exc}", file=sys.stderr)

    # ------------------------------------------------------------------
    # 10. Assemble forecast document
    # ------------------------------------------------------------------
    forecast: dict[str, Any] = {
        "generatedAt": generated_at,
        "alertSchema": 1,
        "location": {
            "name": "Trujillo, La Libertad, Perú",
            "lat": lat,
            "lon": lon,
            "tz": "America/Lima",
            "utcOffset": -5,
        },
        "sourcesStatus": sources_status,
        "horizons": horizons,
        "dailySummary": daily_summary,
        "todayComparison": today_comparison,
        "zones": zones,
        "series": series,
        "alerts": alerts,
    }

    # ------------------------------------------------------------------
    # 11. Atomic write (temp file → replace)
    # ------------------------------------------------------------------
    out = Path(out_path)
    tmp = out.with_suffix(".tmp")
    try:
        tmp.write_text(json.dumps(forecast, ensure_ascii=False, indent=2), encoding="utf-8")
        tmp.replace(out)
        print(f"[pipeline] wrote {out} ({out.stat().st_size // 1024} KB)", file=sys.stderr)
    except Exception as exc:
        # Clean up temp on failure
        if tmp.exists():
            tmp.unlink(missing_ok=True)
        raise RuntimeError(f"Failed to write {out}: {exc}") from exc

    return forecast


# ---------------------------------------------------------------------------
# CLI entry point
# ---------------------------------------------------------------------------

def main() -> None:
    parser = argparse.ArgumentParser(description="Trujillo multi-model rain forecast pipeline")
    parser.add_argument("--project", default=None, help="GCP project for GEE (optional)")
    parser.add_argument("--lat", type=float, default=DEFAULT_LAT)
    parser.add_argument("--lon", type=float, default=DEFAULT_LON)
    parser.add_argument("--hours", type=int, default=DEFAULT_HOURS)
    parser.add_argument("--out", default=DEFAULT_OUT)
    parser.add_argument("--history", default=DEFAULT_HISTORY)
    args = parser.parse_args()

    try:
        result = run_pipeline(
            lat=args.lat,
            lon=args.lon,
            hours=args.hours,
            out_path=args.out,
            project=args.project,
            history_path=args.history,
        )
        horizons = result.get("horizons", {})
        today = horizons.get("today", {})
        h7 = horizons.get("7d", {})
        print(
            f"✓ Pronóstico escrito en '{args.out}'\n"
            f"  Hoy: {today.get('totalMmMean', 0):.1f} mm media "
            f"(P90 {today.get('totalMmP90', 0):.1f} mm), prob {today.get('maxProb', 0)}%\n"
            f"  7 días: {h7.get('totalMmMean', 0):.1f} mm media "
            f"(P90 {h7.get('totalMmP90', 0):.1f} mm), consenso {h7.get('consensus', '?')}"
        )
    except RuntimeError as exc:
        print(f"✗ Error: {exc}", file=sys.stderr)
        sys.exit(1)


if __name__ == "__main__":
    main()
