"""ECMWF Open Data client with 7-day steps and incremental precipitation conversion."""

from __future__ import annotations

from datetime import timedelta, timezone
from pathlib import Path
from typing import Any

import pandas as pd

LIMA_TZ = timezone(timedelta(hours=-5))


def build_ecmwf_steps(hours: int = 168) -> list[int]:
    """Return ECMWF Open Data forecast step hours up to `hours` (max 240h)."""
    capped = max(0, min(int(hours), 240))
    steps_3h = list(range(0, min(capped, 144) + 1, 3))
    if capped <= 144:
        return steps_3h
    steps_6h = list(range(150, capped + 1, 6))
    return steps_3h + steps_6h


def compute_incremental_precip_mm_hr(
    steps_hours: list[int],
    cumulative_tp_m: list[float | None],
) -> list[float | None]:
    """Convert cumulative total precipitation (m since step=0) to mm/h rates."""
    if len(steps_hours) != len(cumulative_tp_m):
        raise ValueError("steps_hours and cumulative_tp_m must have the same length")

    rates: list[float | None] = []
    prev_step: int | None = None
    prev_val: float | None = None

    for step_h, raw_m in zip(steps_hours, cumulative_tp_m):
        if raw_m is None:
            rates.append(None)
            continue
        cur_m = float(raw_m)
        if prev_val is None or prev_step is None or step_h <= prev_step:
            rates.append(0.0 if step_h == 0 else None)
        else:
            delta_h = step_h - prev_step
            delta_mm = max(0.0, (cur_m - prev_val) * 1000.0)
            rates.append(round(delta_mm / delta_h, 3))
        prev_step = step_h
        prev_val = cur_m
    return rates


def fetch_ecmwf_opendata(
    lat: float,
    lon: float,
    hours: int = 168,
    target_path: str = "ecmwf_latest.grib2",
) -> tuple[pd.DataFrame, dict[str, Any]]:
    """Download ECMWF IFS 0.25deg open data and extract incremental hourly rates."""
    try:
        import cfgrib
        from ecmwf.opendata import Client
    except ImportError as exc:
        return pd.DataFrame(), {"status": "skipped", "reason": f"missing dependency: {exc}"}

    steps = build_ecmwf_steps(hours)
    client = Client(source="ecmwf")
    try:
        result = client.retrieve(
            type="fc",
            param=["2t", "tp", "10u", "10v"],
            step=steps,
            target=target_path,
        )
        datasets = cfgrib.open_datasets(target_path)
    except Exception as exc:  # noqa: BLE001
        return pd.DataFrame(), {"status": "error", "reason": str(exc)}
    finally:
        # Leave workspace clean if grib index files were generated only transiently
        idx_file = Path(f"{target_path}.5b7b6.idx")
        if idx_file.exists():
            try:
                idx_file.unlink()
            except OSError:
                pass

    run_time = result.datetime
    if run_time.tzinfo is None:
        run_time = run_time.replace(tzinfo=timezone.utc)

    lon_360 = lon % 360
    var_frames: dict[str, Any] = {}
    for ds in datasets:
        available = [v for v in ("t2m", "tp", "u10", "v10") if v in ds.variables]
        if not available:
            continue
        point_ds = ds.sel(latitude=lat, longitude=lon_360, method="nearest")
        for var in available:
            var_frames[var] = point_ds[var]

    raw_rows = []
    valid_steps = []
    tp_cum_vals: list[float | None] = []
    for step_h in steps:
        step_td = pd.Timedelta(hours=step_h)
        t_lima = (run_time + step_td).astimezone(LIMA_TZ)
        try:
            temp_c = float(var_frames["t2m"].sel(step=step_td)) - 273.15 if "t2m" in var_frames else None
            tp_m = float(var_frames["tp"].sel(step=step_td)) if "tp" in var_frames else None
            u = float(var_frames["u10"].sel(step=step_td)) if "u10" in var_frames else None
            v = float(var_frames["v10"].sel(step=step_td)) if "v10" in var_frames else None
        except (KeyError, ValueError):
            continue
        wind_kmh = round(((u**2 + v**2) ** 0.5) * 3.6, 1) if u is not None and v is not None else None
        valid_steps.append(step_h)
        tp_cum_vals.append(tp_m)
        raw_rows.append(
            {
                "time": t_lima.strftime("%Y-%m-%dT%H:%M-05:00"),
                "ecmwfTempC": round(temp_c, 2) if temp_c is not None else None,
                "ecmwfWindKmh": wind_kmh,
            }
        )

    rates = compute_incremental_precip_mm_hr(valid_steps, tp_cum_vals)
    for row, rate in zip(raw_rows, rates):
        row["ecmwfPrecipMmHr"] = rate

    status = "ok" if raw_rows else "empty"
    return pd.DataFrame(raw_rows), {"status": status, "count": len(raw_rows)}
