# Trujillo Rain Forecast & Interactive PWA Map Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Build a resilient multi-model rainfall forecasting pipeline (Hoy/esta noche, Mañana 1d, 3d, 5d, 7d in mm and probable local hours) with daily run-to-run history comparison, an interactive Trujillo & hydrographic basin Leaflet map, and an installable Android PWA dashboard in `c:\Users\jhacc\wether`.

**Architecture:** Modular Python backend (`sources/`, `analytics/`, `weathernext_pipeline.py`, `server.py`) using Open-Meteo multi-model + ensemble as zero-config primary data, corrected ECMWF Open Data (`tp` differencing) and optional Google Earth Engine (`WeatherNext 3`, `IMERG V07`, `GOES-19` with Kelvin scaling guard), outputting a backwards-compatible enriched `forecast.json`. A vanilla JS/HTML/CSS PWA (`web/`) renders the 5 horizons, tonight focus, yesterday-vs-today comparison, interactive Leaflet Trujillo map + RainViewer overlay, and falls back to direct browser Open-Meteo + `localStorage` history when running standalone on Android.

**Tech Stack:** Python 3.14 (`requests`, `pandas`, `xarray`, `cfgrib`, `ecmwf-opendata`, `ee`, `unittest`, `http.server`), HTML5/CSS3/ES6 JS, Leaflet (CDN), Open-Meteo API, Service Worker + Web App Manifest.

**Spec:** [docs/superpowers/specs/2026-11-30-trujillo-rain-forecast-design.md](../specs/2026-11-30-trujillo-rain-forecast-design.md)

## Global Constraints

- Workspace root: `c:\Users\jhacc\wether`
- Target point: Trujillo Centro (`-8.1116, -79.0288`), timezone `America/Lima` (`UTC-5`)
- Spatial grid points (9): `trujillo_centro`, `huanchaco`, `victor_larco`, `moche_salaverry`, `el_porvenir`, `la_esperanza`, `laredo`, `simbal`, `viru`
- Horizons: `today` (remaining local day + `tonight` 18:00–23:59), `1d` (tomorrow + next 24h), `3d` (72h), `5d` (120h), `7d` (168h)
- Rain window threshold: `precipProb >= 25` or `precipP90 >= 0.2`, merging 1-hour gaps
- Test runner: `python -m unittest discover -s tests -v` (pytest is not installed)
- No local `earth2studio` inference module

---

### Task 1: Open-Meteo Multi-Model, Ensemble & Trujillo Basin Grid Source

**Files:**
- Create: `sources/__init__.py`
- Create: `sources/open_meteo.py`
- Create: `tests/__init__.py`
- Test: `tests/test_open_meteo.py`

**Interfaces:**
- Produces:
  - `TRUJILLO_ZONES: list[dict]` (`id`, `name`, `lat`, `lon`, `zoneType`)
  - `fetch_open_meteo_multimodel(lat: float, lon: float, hours: int = 168, session=None) -> tuple[pd.DataFrame, dict]`
  - `fetch_open_meteo_ensemble(lat: float, lon: float, hours: int = 168, session=None) -> pd.DataFrame`
  - `fetch_trujillo_grid(hours: int = 168, session=None) -> list[dict]`

- [ ] **Step 1: Write failing tests in `tests/test_open_meteo.py`**

Create `tests/__init__.py` (empty) and `tests/test_open_meteo.py` testing:
1. Merging multi-model Open-Meteo response (`ecmwf_ifs025`, `ecmwf_aifs025`, `gfs_seamless`, `icon_seamless`) into `America/Lima` (`-05:00`) hourly rows with per-model precipitation columns.
2. Computing ensemble `precipP10`, `precipP50`, `precipP90`, `precipMean`, and `precipProb` (% of members `>= 0.1 mm/h`) from member columns `precipitation_member01...`.
3. Fetching the 9 Trujillo zones in a batch request and returning structured zone series.

- [ ] **Step 2: Run test to verify it fails**

Run: `python -m unittest tests.test_open_meteo -v`
Expected: FAIL with `ModuleNotFoundError: No module named 'sources'`

- [ ] **Step 3: Implement `sources/__init__.py` and `sources/open_meteo.py`**

Implement `TRUJILLO_ZONES`, HTTP helper with 20s timeout and 2 retries, `fetch_open_meteo_multimodel`, `fetch_open_meteo_ensemble`, and `fetch_trujillo_grid` normalizing all timestamps to `America/Lima` (`-05:00`).

- [ ] **Step 4: Run tests to verify pass**

Run: `python -m unittest tests.test_open_meteo -v`
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add sources/__init__.py sources/open_meteo.py tests/__init__.py tests/test_open_meteo.py
git commit -m "feat(sources): add Open-Meteo multi-model, ensemble, and Trujillo grid client"
```

---

### Task 2: Fix ECMWF Open Data (`tp` Differencing) & Optional GEE (`WeatherNext 3`, `IMERG`, `GOES-19` Kelvin Guard)

**Files:**
- Create: `sources/ecmwf_ifs.py`
- Create: `sources/gee_sources.py`
- Test: `tests/test_ecmwf_and_gee.py`

**Interfaces:**
- Produces:
  - `compute_incremental_precip_mm_hr(steps_hours: list[int], cumulative_tp_m: list[float | None]) -> list[float | None]`
  - `fetch_ecmwf_opendata(lat: float, lon: float, hours: int = 168) -> pd.DataFrame`
  - `normalize_goes_brightness_k(raw_val: float | None) -> float | None`
  - `fetch_gee_bundle(project: str | None, lat: float, lon: float, hours: int = 168) -> dict`

- [ ] **Step 1: Write failing tests in `tests/test_ecmwf_and_gee.py`**

Test:
1. `compute_incremental_precip_mm_hr([0, 3, 6, 9], [0.0, 0.003, 0.003, 0.009])` produces `[0.0, 1.0, 0.0, 2.0]` (mm/h) and clamps tiny negative float noise to `0.0`.
2. `normalize_goes_brightness_k` converts raw scaled integer values like `2955` -> `295.5` K (values `> 500` and `<= 5000` divided by 10, `> 5000` scaled appropriately or `None` if invalid) while preserving already-valid Kelvin like `235.4`.
3. `fetch_gee_bundle(None, ...)` cleanly skips GEE without raising and returns `sourcesStatus` indicating skipped/not configured.

- [ ] **Step 2: Run test to verify it fails**

Run: `python -m unittest tests.test_ecmwf_and_gee -v`
Expected: FAIL with `ModuleNotFoundError`

- [ ] **Step 3: Implement `sources/ecmwf_ifs.py` and `sources/gee_sources.py`**

Implement incremental `tp` conversion, 7-day ECMWF step list (`0..144` step 3, `150..168` step 6), non-interactive GEE initialization (`ee.Initialize(project=project)` without blocking on interactive `ee.Authenticate()`), WeatherNext 3 up to `hours`, IMERG V07, and GOES-19 with `normalize_goes_brightness_k`.

- [ ] **Step 4: Run tests to verify pass**

Run: `python -m unittest tests.test_ecmwf_and_gee -v`
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add sources/ecmwf_ifs.py sources/gee_sources.py tests/test_ecmwf_and_gee.py
git commit -m "feat(sources): add incremental ECMWF tp and non-blocking GEE with GOES Kelvin normalization"
```

---

### Task 3: Rain Analytics (Hoy/Esta Noche, 1d, 3d, 5d, 7d) & History Comparison

**Files:**
- Create: `analytics/__init__.py`
- Create: `analytics/rain_summary.py`
- Create: `analytics/history.py`
- Test: `tests/test_rain_summary.py`
- Test: `tests/test_history.py`

**Interfaces:**
- Produces:
  - `merge_hourly_series(multi_df: pd.DataFrame, ensemble_df: pd.DataFrame, wn3_df: pd.DataFrame | None, ecmwf_df: pd.DataFrame | None, gfs_gee_df: pd.DataFrame | None) -> list[dict]`
  - `detect_rain_windows(rows: list[dict], prob_threshold: float = 25.0, mm_p90_threshold: float = 0.2) -> list[dict]`
  - `build_horizons_summary(series: list[dict], now_lima: datetime) -> dict`
  - `build_daily_summary(series: list[dict]) -> list[dict]`
  - `build_zone_summaries(grid_data: list[dict], now_lima: datetime) -> list[dict]`
  - `update_and_compare_history(history_path: str, today_str: str, current_today_summary: dict, generated_at: str) -> dict`

- [ ] **Step 1: Write failing tests in `tests/test_rain_summary.py` and `tests/test_history.py`**

Test:
1. `detect_rain_windows` groups contiguous rain hours (`precipProb >= 25` or `precipP90 >= 0.2`), bridges a 1-hour dry gap, and computes `mmMean`, `mmP90`, `maxProb`, `start`, `end`, `label`.
2. `build_horizons_summary` produces exact slices and totals for `today` (remaining hours of current Lima date + `tonight` 18:00–23:59), `1d` (tomorrow calendar day + next 24h), `3d`, `5d`, `7d`, per-model totals, and `consensus` (`alto`/`medio`/`bajo`).
3. `update_and_compare_history` records snapshots in a temp JSON file, keeps up to 14 days, and returns `yesterdayForToday`, `previousRunForToday`, and `trend` (`aumento` / `disminucion` / `sin_cambios` / `sin_historial`).

- [ ] **Step 2: Run tests to verify they fail**

Run: `python -m unittest tests.test_rain_summary tests.test_history -v`
Expected: FAIL with `ModuleNotFoundError`

- [ ] **Step 3: Implement `analytics/__init__.py`, `analytics/rain_summary.py`, and `analytics/history.py`**

Implement series merging (preferring ensemble P10/P50/P90/prob + multi-model mean, blending WeatherNext 3 when available), horizon summaries, daily 7-day table, zone summaries, alerts (including basin/quebrada alerts when Simbal/San Ildefonso/León exceed thresholds), and compact history persistence.

- [ ] **Step 4: Run tests to verify pass**

Run: `python -m unittest tests.test_rain_summary tests.test_history -v`
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add analytics/__init__.py analytics/rain_summary.py analytics/history.py tests/test_rain_summary.py tests/test_history.py
git commit -m "feat(analytics): add Hoy/1d/3d/5d/7d rain windows, basin alerts, and history comparison"
```

---

### Task 4: Pipeline Orchestrator (`weathernext_pipeline.py`) & Local Refresh Server (`server.py`)

**Files:**
- Modify: `weathernext_pipeline.py`
- Create: `server.py`
- Test: `tests/test_pipeline_schema.py`

**Interfaces:**
- Produces:
  - `run_pipeline(project: str | None = None, lat: float = -8.1116, lon: float = -79.0288, hours: int = 168, out_path: str = "forecast.json", history_path: str = "forecast_history.json") -> dict`
  - `server.py` CLI (`--host`, `--port`) serving `web/`, `/forecast.json`, and `POST /api/refresh`.

- [ ] **Step 1: Write failing test in `tests/test_pipeline_schema.py`**

Test `run_pipeline` with mocked `sources.open_meteo`, `sources.ecmwf_ifs`, and `sources.gee_sources` (including partial failure when GEE and ECMWF fail), verifying:
- Top-level keys exist: `series`, `alerts`, `horizons`, `dailySummary`, `todayComparison`, `zones`, `sourcesStatus`, `location`, `generatedAt`.
- `horizons` contains `today`, `1d`, `3d`, `5d`, `7d`.
- Atomic write preserves valid JSON and does not clobber existing `forecast.json` if all sources fail.

- [ ] **Step 2: Run test to verify it fails**

Run: `python -m unittest tests.test_pipeline_schema -v`
Expected: FAIL

- [ ] **Step 3: Refactor `weathernext_pipeline.py` and create `server.py`**

Make `--project` optional in `weathernext_pipeline.py`, default `--lat -8.1116 --lon -79.0288 --hours 168`, wire `sources/*` + `analytics/*`, and add `server.py` with `ThreadingHTTPServer`, static serving for `web/`, `/forecast.json`, and `POST /api/refresh` with a lock.

- [ ] **Step 4: Run full Python test suite**

Run: `python -m unittest discover -s tests -v`
Expected: All tests PASS

- [ ] **Step 5: Commit**

```bash
git add weathernext_pipeline.py server.py tests/test_pipeline_schema.py
git commit -m "feat(pipeline): wire multi-model pipeline, 7-day horizons, and local refresh server"
```

---

### Task 5: Unified Trujillo Rain Dashboard, Interactive Map & Android PWA (`web/`)

**Files:**
- Create: `web/index.html`
- Create: `web/styles.css`
- Create: `web/app.js`
- Create: `web/manifest.webmanifest`
- Create: `web/sw.js`
- Create: `web/icons/icon-192.svg`
- Create: `web/icons/icon-512.svg`
- Create: `web/icons/icon-192.png`
- Create: `web/icons/icon-512.png`

**Interfaces:**
- Consumes: `forecast.json`, `POST /api/refresh`, or direct Open-Meteo CORS endpoints when standalone on mobile/HTTPS.
- Produces: Installable Android PWA (`manifest.webmanifest` + `sw.js` + PNG icons) with Hoy/esta noche banner, yesterday-vs-today comparison, 5 horizon tabs (`today`, `1d`, `3d`, `5d`, `7d`), probable hour windows, multi-model hourly SVG/Canvas chart, basin alerts, and interactive Leaflet map of Trujillo & quebradas with Satellite/Topo/Dark base layers, RainViewer live radar toggle, and hour slider.

- [ ] **Step 1: Generate clean PNG icons (`192x192`, `512x512`) and create `web/manifest.webmanifest` + `web/sw.js`**

Write a tiny stdlib Python PNG generator (or PIL/zlib) so Chrome Android recognizes valid `192x192` and `512x512` PNG icons in `manifest.webmanifest`, plus `sw.js` caching app shell and handling network-first for `forecast.json`.

- [ ] **Step 2: Create `web/index.html` and `web/styles.css`**

Mobile-first responsive layout with Leaflet CSS/JS CDN, PWA meta tags (`theme-color`, `apple-mobile-web-app-capable`), horizon tabs, tonight card, yesterday-vs-today diff badge, Trujillo map container, hourly rain chart, and alerts list.

- [ ] **Step 3: Create `web/app.js`**

Implement:
1. Data loader: tries `/forecast.json`, falls back to direct browser Open-Meteo multi-model + ensemble + 9-zone Trujillo fetch when static/standalone, and updates `localStorage` daily history for autonomous *ayer vs hoy* comparison on Android.
2. Refresh button (`POST /api/refresh` with automatic fallback to client-side Open-Meteo refresh) + configurable auto-refresh timer (1h / 3h / off).
3. Interactive Leaflet map centered on Trujillo (`-8.1116, -79.0288`), Satellite/Topo/Dark layers, RainViewer radar layer toggle, proportional rain markers & basin polygons/circles updating dynamically by selected horizon or hour slider.
4. Interactive hourly rain chart (mm/h bars, P10–P90 uncertainty band, probability %, and model comparison lines).

- [ ] **Step 4: Commit**

```bash
git add web/
git commit -m "feat(web): add unified Trujillo rain dashboard, Leaflet basin map, and Android PWA"
```

---

### Task 6: End-to-End Live Verification & Final Polish

**Files:**
- Generate live `forecast.json` via `python weathernext_pipeline.py`
- Verify `server.py` HTTP endpoints and browser rendering

- [ ] **Step 1: Run full unit test suite**

Run: `python -m unittest discover -s tests -v`
Expected: PASS (0 failures)

- [ ] **Step 2: Run live pipeline to generate fresh 7-day `forecast.json` for Trujillo**

Run: `python weathernext_pipeline.py --hours 168 --out forecast.json`
Expected: Exit 0, prints active sources, writes `forecast.json` and `forecast_history.json` with valid Hoy/1d/3d/5d/7d horizons and 9 Trujillo zones.

- [ ] **Step 3: Verify `server.py` serves `web/` and `forecast.json` + PWA manifest**

Start `server.py` briefly, verify HTTP 200 on `/`, `/forecast.json`, `/manifest.webmanifest`, `/sw.js`, and inspect in headless browser / `browser` subagent if needed to confirm zero console errors and map rendering.

- [ ] **Step 4: Commit final verified artifacts**

```bash
git add forecast.json
git commit -m "chore: update forecast.json with live 7-day multi-model Trujillo data"
```
