"""Compact run history storage and yesterday-vs-today forecast comparison."""

from __future__ import annotations

import json
from datetime import date, timedelta
from pathlib import Path
from typing import Any


def _load_history(path: Path) -> dict[str, Any]:
    if not path.exists():
        return {"runsByDate": {}}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(data, dict) and isinstance(data.get("runsByDate"), dict):
            return data
    except Exception:  # noqa: BLE001
        pass
    return {"runsByDate": {}}


def _classify_trend(delta_mm: float | None, delta_prob: int | None) -> str:
    if delta_mm is None and delta_prob is None:
        return "sin_historial"
    if delta_mm is not None and abs(delta_mm) >= 0.3:
        return "aumento" if delta_mm > 0 else "disminucion"
    if delta_prob is not None and abs(delta_prob) >= 10:
        return "aumento" if delta_prob > 0 else "disminucion"
    return "sin_cambios"


def update_and_compare_history(
    history_path: str,
    today_str: str,
    daily_targets: dict[str, dict[str, Any]],
    generated_at: str,
    max_days: int = 14,
) -> dict[str, Any]:
    """Save current run snapshots and compare today's forecast against yesterday & earlier runs."""
    path = Path(history_path)
    history = _load_history(path)
    runs_by_date: dict[str, list[dict[str, Any]]] = history["runsByDate"]

    # Find yesterday's latest run predicting `today_str`
    all_dates = sorted(d for d in runs_by_date.keys() if d < today_str)
    yesterday_for_today = None
    yesterday_run_at = None
    if all_dates:
        prev_date = all_dates[-1]
        for run in reversed(runs_by_date[prev_date]):
            target = (run.get("targets") or {}).get(today_str)
            if target is not None:
                yesterday_for_today = target
                yesterday_run_at = run.get("generatedAt")
                break

    # Find earlier run on the same day (`today_str`)
    same_day_runs = runs_by_date.get(today_str, [])
    prev_run_for_today = None
    prev_run_at = None
    for run in reversed(same_day_runs):
        if run.get("generatedAt") == generated_at:
            continue
        target = (run.get("targets") or {}).get(today_str)
        if target is not None:
            prev_run_for_today = target
            prev_run_at = run.get("generatedAt")
            break

    cur_today = daily_targets.get(today_str, {})
    cur_mm = cur_today.get("totalMmMean")
    cur_prob = cur_today.get("maxProb")

    delta_mm_yest = (
        round(cur_mm - yesterday_for_today["totalMmMean"], 2)
        if cur_mm is not None and yesterday_for_today and yesterday_for_today.get("totalMmMean") is not None
        else None
    )
    delta_prob_yest = (
        int(cur_prob - yesterday_for_today["maxProb"])
        if cur_prob is not None and yesterday_for_today and yesterday_for_today.get("maxProb") is not None
        else None
    )
    delta_mm_prev = (
        round(cur_mm - prev_run_for_today["totalMmMean"], 2)
        if cur_mm is not None and prev_run_for_today and prev_run_for_today.get("totalMmMean") is not None
        else None
    )
    delta_prob_prev = (
        int(cur_prob - prev_run_for_today["maxProb"])
        if cur_prob is not None and prev_run_for_today and prev_run_for_today.get("maxProb") is not None
        else None
    )

    # Trend prioritizes same-day evolution if we have an earlier run today, otherwise vs yesterday
    trend = (
        _classify_trend(delta_mm_prev, delta_prob_prev)
        if prev_run_for_today is not None
        else _classify_trend(delta_mm_yest, delta_prob_yest)
    )

    # Persist snapshot (keep up to 12 runs per day and max_days total days)
    runs_by_date.setdefault(today_str, []).append(
        {"generatedAt": generated_at, "targets": daily_targets}
    )
    runs_by_date[today_str] = runs_by_date[today_str][-12:]
    for old_key in sorted(runs_by_date.keys())[:-max_days]:
        runs_by_date.pop(old_key, None)

    tmp_path = path.with_suffix(".tmp")
    tmp_path.write_text(json.dumps(history, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp_path.replace(path)

    prior_day_forecasts = {}
    for issued_day, runs in runs_by_date.items():
        next_day = (date.fromisoformat(issued_day) + timedelta(days=1)).isoformat()
        for run in runs:
            prediction = run["targets"].get(next_day, {})
            if prediction.get("completeDay") and prediction.get("totalMmMean") is not None:
                prior_day_forecasts[next_day] = {"issued": run["generatedAt"], "mm": prediction["totalMmMean"],
                                                 "models": prediction.get("models", {})}

    return {
        "priorDayForecasts": prior_day_forecasts,
        "targetDate": today_str,
        "currentToday": cur_today,
        "yesterdayForToday": yesterday_for_today,
        "yesterdayRunAt": yesterday_run_at,
        "previousRunForToday": prev_run_for_today,
        "previousRunAt": prev_run_at,
        "deltaMmVsYesterday": delta_mm_yest,
        "deltaProbVsYesterday": delta_prob_yest,
        "deltaMmVsPrevRun": delta_mm_prev,
        "deltaProbVsPrevRun": delta_prob_prev,
        "trend": trend,
    }
