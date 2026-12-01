/**
 * Lluvia Trujillo PWA — app.js
 * Autónomo: si no hay servidor local, carga modelos directamente desde Open-Meteo.
 * Historial en localStorage. Mapa Leaflet con marcadores por zona.
 */

'use strict';

// ═══════════════════════════════════════════════════════════════════════════
// Constants
// ═══════════════════════════════════════════════════════════════════════════

const LAT = RainWatch.point.lat;
const LON = RainWatch.point.lon;
const HOURS = 168;
const LIMA_OFFSET = -5; // UTC-5

const OPEN_METEO_FORECAST = 'https://api.open-meteo.com/v1/forecast';
const OPEN_METEO_ENSEMBLE = 'https://ensemble-api.open-meteo.com/v1/ensemble';

const MULTIMODEL_IDS = Object.keys(RainWatch.feeds);

const TRUJILLO_ZONES = [
  {id:'trujillo_centro', name:'Trujillo Centro',      lat:-8.1116, lon:-79.0288, zoneType:'costa'},
  {id:'huanchaco',       name:'Huanchaco',            lat:-8.0815, lon:-79.1190, zoneType:'costa'},
  {id:'victor_larco',   name:'Víctor Larco',         lat:-8.1380, lon:-79.0480, zoneType:'costa'},
  {id:'moche_salaverry',name:'Moche / Salaverry',    lat:-8.1720, lon:-79.0090, zoneType:'valle'},
  {id:'el_porvenir',    name:'El Porvenir · Qda. San Ildefonso', lat:-8.0740, lon:-78.9850, zoneType:'quebrada'},
  {id:'la_esperanza',   name:'La Esperanza · Qda. León', lat:-8.0650, lon:-79.0450, zoneType:'quebrada'},
  {id:'laredo',         name:'Laredo',               lat:-8.0890, lon:-78.9600, zoneType:'valle'},
  {id:'simbal',         name:'Simbal · Cuenca Alta Moche', lat:-7.9750, lon:-78.8150, zoneType:'cuenca_alta'},
  {id:'viru',           name:'Virú',                 lat:-8.4170, lon:-78.7520, zoneType:'valle'},
];

const ALERT_ICONS = { critical:'🔴', warning:'🟠', watch:'🟡', info:'🔵' };

// ═══════════════════════════════════════════════════════════════════════════
// App state
// ═══════════════════════════════════════════════════════════════════════════

let gData        = null;   // current forecast JSON
let gMap         = null;   // Leaflet map instance
let gMarkers     = [];     // zone markers
let gRainLayer   = null;   // RainViewer radar layer
let gCurrentTab  = 'today';
let gAutoTimer   = null;
let gRainViewer  = null;   // {past:[...], nowcast:[...]}

// ═══════════════════════════════════════════════════════════════════════════
// Initialization
// ═══════════════════════════════════════════════════════════════════════════

document.addEventListener('DOMContentLoaded', () => {
  if ('serviceWorker' in navigator) {
    navigator.serviceWorker.register('./sw.js').catch(() => {});
  }
  initMap();
  loadForecast();
  setAutoRefresh(document.getElementById('auto-refresh-sel').value);

  window.addEventListener('online',  () => { hideOffline(); refreshNow(); });
  window.addEventListener('offline', showOffline);
});

// ═══════════════════════════════════════════════════════════════════════════
// Data loading
// ═══════════════════════════════════════════════════════════════════════════

async function loadForecast() {
  setRefreshStatus('⟳');
  try {
    let forecast;
    try {
      const response = await fetch('./forecast.json', { cache: 'no-store' });
      if (!response.ok) throw new Error('Pronóstico publicado no disponible');
      forecast = await response.json();
      if (!forecast.series?.length || !RainWatch.current(forecast,Date.now())) throw new Error('Pronóstico vacío');
    } catch (_) {
      const cached=forecast;
      try {
        forecast = await buildForecastFromOpenMeteo();
        saveHistoryToLocalStorage(forecast);
        forecast.todayComparison = buildComparisonFromLocalStorage();
      } catch (error) {
        if (!cached?.series?.length || cached.alertSchema!==1 || RainWatch.distance(cached.location)>=0.1) throw error;
        forecast=cached;
      }
    }
    gData = forecast;
    render();
    setRefreshStatus('');
  } catch (err) {
    console.error('loadForecast failed:', err);
    el('watch-headline').textContent='Sin pronóstico actualizado';
    el('personal-alerts').textContent='Sin datos para evaluar tus avisos.';
    setRefreshStatus('No se pudo actualizar');
  }
}

async function refreshNow() {
  const button = document.getElementById('btn-refresh');
  if (button.disabled) return;
  button.disabled = true;
  try {
    if (!location.hostname.endsWith('.github.io')) {
      const response = await fetch('./api/refresh', { method: 'POST' });
      if (!response.ok && ![404, 405, 501].includes(response.status)) {
        throw new Error('No se pudo generar el pronóstico');
      }
    }
    await loadForecast();
  } catch (_) {
    setRefreshStatus('No se pudo actualizar');
  } finally {
    button.disabled = false;
  }
}

function setAutoRefresh(seconds) {
  if (gAutoTimer) clearInterval(gAutoTimer);
  const s = parseInt(seconds, 10);
  if (s > 0) gAutoTimer = setInterval(()=>{loadForecast();station();}, s * 1000);
}

// ═══════════════════════════════════════════════════════════════════════════
// Open-Meteo standalone fallback (runs entirely in browser, no server needed)
// ═══════════════════════════════════════════════════════════════════════════

async function buildForecastFromOpenMeteo() {
  const baseTime = floorHour(new Date());

  // --- Multi-model ---
  const multiParams = new URLSearchParams({
    latitude: LAT, longitude: LON, hourly: 'precipitation,precipitation_probability',
    models: MULTIMODEL_IDS.join(','),
    timezone: 'America/Lima', forecast_days: 8,
  });
  const multiResp = await fetch(`${OPEN_METEO_FORECAST}?${multiParams}`).then(r => r.json());

  // --- Ensemble (ECMWF 50 members) ---
  const ensResp = await fetch(
    `${OPEN_METEO_ENSEMBLE}?latitude=${LAT}&longitude=${LON}&hourly=precipitation&models=ecmwf_ifs025&timezone=America%2FLima&forecast_days=8`
  ).then(r => r.json()).catch(() => ({}));
  const cmaParams = new URLSearchParams(multiParams);
  cmaParams.delete('models');
  cmaParams.set('hourly','precipitation');
  const cma = await fetch('https://api.open-meteo.com/v1/cma?'+cmaParams)
    .then(r=>r.json()).catch(()=>({}));
  const wnParams = new URLSearchParams({...Object.fromEntries(cmaParams),models:'google_weathernext3_ensemble_mean',hourly:'precipitation,cloud_cover_low'});
  const wn = await fetch(OPEN_METEO_ENSEMBLE+'?'+wnParams).then(r=>r.json()).catch(()=>({}));
  const wnByTime = new Map((wn.hourly?.time || []).map((t,i)=>[t,i]));
  const cmaByTime = new Map((cma.hourly?.time || []).map((t,i)=>[t,cma.hourly.precipitation?.[i]]));

  // --- Zone grid (batch) ---
  const gridParams = new URLSearchParams({
    latitude: TRUJILLO_ZONES.map(z => z.lat).join(','),
    longitude: TRUJILLO_ZONES.map(z => z.lon).join(','),
    hourly: 'precipitation,precipitation_probability',
    timezone: 'America/Lima', forecast_days: 8,
  });
  const gridResp = await fetch(`${OPEN_METEO_FORECAST}?${gridParams}`).then(r => r.json()).catch(()=>[]);


  // Build series
  const times = multiResp.hourly?.time || [];
  if (!times.length) throw new Error('Open-Meteo no devolvió horas de pronóstico');
  const series = times.map((t, i) => {
    const vals = MULTIMODEL_IDS
      .map(m => multiResp.hourly?.[`precipitation_${m}`]?.[i] ?? null)
      .filter(v => v !== null && !isNaN(v));
    const cmaMm = cmaByTime.get(t);
    if (Number.isFinite(cmaMm)) vals.push(cmaMm);
    const wnIndex=wnByTime.get(t);
    const wnMm=wn.hourly?.precipitation?.[wnIndex];
    if (Number.isFinite(wnMm)) vals.push(wnMm);
    const mean = vals.length ? vals.reduce((a,b)=>a+b,0)/vals.length : null;
    const ensIndex = ensResp.hourly?.time?.indexOf(t) ?? -1;
    const membVals = Object.entries(ensResp.hourly || {})
      .filter(([k])=>k==='precipitation' || k.startsWith('precipitation_member'))
      .map(([,v])=>v[ensIndex]).filter(Number.isFinite).sort((a,b)=>a-b);
    const probs = MULTIMODEL_IDS.map(m=>multiResp.hourly?.['precipitation_probability_'+m]?.[i]).filter(Number.isFinite);
    const prob = membVals.length ? 100*membVals.filter(mm=>mm>=0.1).length/membVals.length :
      probs.length ? probs.reduce((a,b)=>a+b,0)/probs.length : null;
    const p10 = membVals[Math.floor(membVals.length * 0.1)] ?? mean * 0.4;
    const p50 = membVals[Math.floor(membVals.length * 0.5)] ?? mean;
    const p90 = membVals[Math.floor(membVals.length * 0.9)] ?? mean * 1.5;

    const row = { time:t+'-05:00', cmaPrecip:cmaMm,wn3PrecipMean:wnMm,cloudCoverLow:wn.hourly?.cloud_cover_low?.[wnIndex] };
    MULTIMODEL_IDS.forEach(m => {
      const keyMap = RainWatch.feeds;
      const v = multiResp.hourly?.[`precipitation_${m}`]?.[i];
      if (v != null) row[keyMap[m]] = v;
    });
    return { ...row, precipMean: round2(mean), precipP10: round2(p10), precipP50: round2(p50),
             precipP90: round2(p90), precipProb: prob==null ? null : Math.round(prob),
             tempMean: null, windMean: null, source: 'open_meteo_client' };
  });

  // Build zones
  const zones = TRUJILLO_ZONES.map((z, zi) => {
    const zData = gridResp?.[zi];
    const zTimes = zData?.hourly?.time || [];
    const hourly = zTimes.map((t, ti) => ({
      time: t+'-05:00',
      precipMm: zData?.hourly?.precipitation?.[ti] ?? null,
      precipProb: zData?.hourly?.precipitation_probability?.[ti] ?? null,
    }));
    return { ...z, hourly };
  });

  // Build analytics client-side
  const horizons = buildHorizons(series, baseTime);
  const dailySummary = buildDailySummary(series, baseTime);
  const zonesOut = buildZoneSummaries(zones, baseTime);
  const alerts = buildAlerts(horizons, zonesOut);
  const generatedAt = new Date().toISOString();

  return {
    generatedAt, alertSchema:1,
    location: { name:'Trujillo, La Libertad, Perú', lat: LAT, lon: LON, tz:'America/Lima', utcOffset:-5 },
    sourcesStatus: { openMeteo: { status:'ok', mode:'client', rows: series.length } },
    horizons, dailySummary,
    todayComparison: { trend:'sin_historial' },
    zones: zonesOut, series, alerts,
  };
}

// ═══════════════════════════════════════════════════════════════════════════
// Client-side analytics (mirror of analytics/rain_summary.py)
// ═══════════════════════════════════════════════════════════════════════════

function floorHour(d) {
  return new Date(Date.UTC(d.getUTCFullYear(), d.getUTCMonth(), d.getUTCDate(), d.getUTCHours()));
}
function nowInLima() {
  const now = new Date();
  return new Date(now.getTime() + LIMA_OFFSET * 3600000);
}
function parseLima(ts) {
  return new Date(ts.endsWith('Z') ? ts : ts.replace(/([+-]\d{2}:\d{2})$/, 'Z').replace(/\+00:00$/, 'Z') ||
    new Date(ts).getTime() + (new Date(ts).getTimezoneOffset() * 60000));
}
function round2(v) { return v == null ? null : Math.round(v * 100) / 100; }

function sliceRows(series, baseTime, hoursFrom, hoursTo, todayDate) {
  const from = new Date(baseTime.getTime() + hoursFrom * 3600000);
  const to   = new Date(baseTime.getTime() + hoursTo   * 3600000);
  return series.filter(r => {
    const t = new Date(r.time);
    return t >= from && t < to;
  });
}

function summarizeSlice(rows, label) {
  if (!rows.length) return { label, totalMmMean:0, totalMmP90:0, maxProb:0, rainHoursCount:0, windows:[], modelTotals:{}, consensus:'medio', hoursAnalyzed:0 };
  const totalMm = rows.reduce((s,r) => s + (r.precipMean||0), 0);
  const totalP90 = rows.reduce((s,r) => s + (r.precipP90||0), 0);
  const maxProb = Math.max(...rows.map(r => r.precipProb||0));
  const rainHours = rows.filter(r => (r.precipProb||0) >= 25 || (r.precipP90||0) >= 0.2 || (r.precipMean||0) >= 0.1).length;
  const windows = detectWindows(rows);

  const modelCols = {gfs:'gfsPrecip',ecmwfIfs:'ecmwfIfsPrecip',ecmwfAifs:'ecmwfAifsPrecip',
    wn3:'wn3PrecipMean',cma:'cmaPrecip',icon:'iconPrecip',knmi:'knmiPrecip',meteofrance:'meteofrancePrecip',
    jma:'jmaPrecip',bom:'bomPrecip',ukmo:'ukmoPrecip',gem:'gemPrecip'};
  const modelTotals = {};
  for (const [k,col] of Object.entries(modelCols)) {
    const vals = rows.map(r => r[col]).filter(v => v != null);
    if (vals.length) modelTotals[k] = round2(vals.reduce((a,b)=>a+b,0));
  }
  const consensus = computeConsensus(modelTotals);

  return { label, totalMmMean:round2(totalMm), totalMmP90:round2(totalP90),
           maxProb, rainHoursCount:rainHours, windows, modelTotals, consensus,
           hoursAnalyzed: rows.length,
           peakMmHr: round2(Math.max(...rows.map(r => r.precipMean||0))),
  };
}

function detectWindows(rows) {
  const isRain = rows.map(r => (r.precipProb||0)>=25||(r.precipP90||0)>=0.2||(r.precipMean||0)>=0.1);
  const bridged = [...isRain];
  for (let i=1; i<rows.length-1; i++) if (!bridged[i]&&isRain[i-1]&&isRain[i+1]) bridged[i]=true;
  const windows = []; let start = null;
  for (let i=0; i<bridged.length; i++) {
    if (bridged[i] && start===null) start=i;
    else if (!bridged[i] && start!==null) { flushWin(start, i-1); start=null; }
  }
  if (start!==null) flushWin(start, rows.length-1);
  function flushWin(s,e) {
    const chunk = rows.slice(s, e+1);
    windows.push({ start:chunk[0].time, end:chunk[chunk.length-1].time,
      label: fmtWindow(chunk[0].time, chunk[chunk.length-1].time),
      mmMean: round2(chunk.reduce((a,r)=>a+(r.precipMean||0),0)),
      mmP90:  round2(chunk.reduce((a,r)=>a+(r.precipP90||0),0)),
      maxProb: Math.max(...chunk.map(r=>r.precipProb||0)),
      hoursCount: chunk.length });
  }
  return windows;
}

function fmtWindow(startTs, endTs) {
  const s = new Date(startTs); const e = new Date(endTs);
  const sh = String((s.getUTCHours()+19)%24).padStart(2,'0');
  const eh = String((e.getUTCHours()+20) % 24).padStart(2,'0');
  return `${sh}:00–${eh}:00`;
}

function computeConsensus(totals) {
  const vals = Object.values(totals).filter(v=>v!=null);
  if (vals.length < 2) return 'medio';
  const spread = Math.max(...vals) - Math.min(...vals);
  const avg = vals.reduce((a,b)=>a+b,0)/vals.length;
  if (spread <= 1.0 || (avg > 0 && spread/avg <= 0.45)) return 'alto';
  if (spread <= 3.5 || (avg > 0 && spread/avg <= 0.9))  return 'medio';
  return 'bajo';
}

function buildHorizons(series, baseTime) {
  const todayStart = new Date(RainWatch.date(baseTime)+'T00:00:00-05:00');
  const tomorrowStart = new Date(todayStart.getTime() + 86400000);
  const h72  = new Date(baseTime.getTime() + 72  * 3600000);
  const h120 = new Date(baseTime.getTime() + 120 * 3600000);
  const h168 = new Date(baseTime.getTime() + 168 * 3600000);

  const future = series.filter(r => new Date(r.time) >= baseTime);
  const todayRows    = future.filter(r => { const t=new Date(r.time); return t < tomorrowStart; });
  const evening=todayStart.getTime()+18*3600000, dawn=tomorrowStart.getTime()+6*3600000;
  const tonightRows=future.filter(r=>Date.parse(r.time)>=evening && Date.parse(r.time)<dawn);
  const fullTodayRows = series.filter(r => { const t=new Date(r.time); return t>=todayStart && t<tomorrowStart; });
  const tomorrowRows = future.filter(r => { const t=new Date(r.time); return t>=tomorrowStart && t<new Date(tomorrowStart.getTime()+86400000); });
  const h3Rows  = future.filter(r => new Date(r.time) < h72);
  const h5Rows  = future.filter(r => new Date(r.time) < h120);
  const h7Rows  = future.filter(r => new Date(r.time) < h168);

  const today = summarizeSlice(todayRows, 'Hoy (resto del día)');
  today.tonight = summarizeSlice(tonightRows, 'Esta noche (18:00–06:00)');
  today.fullDay = summarizeSlice(fullTodayRows, 'Hoy (día completo)');
  const d1 = summarizeSlice(tomorrowRows, 'Mañana (1 día)');
  d1.next24h = summarizeSlice(future.slice(0,24), 'Próximas 24 horas');
  return { today: today, '1d': d1, '3d': summarizeSlice(h3Rows,'Próximos 3 días'),
           '5d': summarizeSlice(h5Rows,'Próximos 5 días'), '7d': summarizeSlice(h7Rows,'Próximos 7 días') };
}

function buildDailySummary(series, baseTime) {
  const byDay = {};
  const today = new Date(RainWatch.date(baseTime)+'T00:00:00-05:00');
  series.forEach(r => {
    const t = new Date(r.time);
    if (t < today) return;
    const key = RainWatch.date(t);
    (byDay[key] = byDay[key]||[]).push(r);
  });
  const DAYS_ES = ['Lun','Mar','Mié','Jue','Vie','Sáb','Dom'];
  const MONTHS_ES = ['ene','feb','mar','abr','may','jun','jul','ago','sep','oct','nov','dic'];
  const todayStr = today.toISOString().slice(0,10);
  const tomorrowStr = new Date(today.getTime()+86400000).toISOString().slice(0,10);
  return Object.keys(byDay).sort().slice(0,8).map(k => {
    const rows = byDay[k];
    const d = new Date(k+'T12:00:00Z');
    const label = k===todayStr ? 'Hoy' : k===tomorrowStr ? 'Mañana' :
      `${DAYS_ES[d.getUTCDay()===0?6:d.getUTCDay()-1]} ${d.getUTCDate()} ${MONTHS_ES[d.getUTCMonth()]}`;
    const s = summarizeSlice(rows, label);
    const temps = rows.map(r=>r.tempMean).filter(v=>v!=null);
    const winds = rows.map(r=>r.windMean).filter(v=>v!=null);
    return { ...s, date:k, dayLabel:label,
      tempMin: temps.length ? round2(Math.min(...temps)) : null,
      tempMax: temps.length ? round2(Math.max(...temps)) : null,
      windMax: winds.length ? round2(Math.max(...winds)) : null };
  });
}

function buildZoneSummaries(zones, baseTime) {
  const todayStart = new Date(RainWatch.date(baseTime)+'T00:00:00-05:00');
  const tomorrowStart = new Date(todayStart.getTime()+86400000);
  return zones.map(z => {
    const future = z.hourly.filter(h => new Date(h.time) >= baseTime);
    const agg = items => ({
      totalMm: round2(items.reduce((s,h)=>s+(h.precipMm||0),0)),
      maxProb: items.length ? Math.max(...items.map(h=>h.precipProb||0)) : 0,
    });
    const tonight18 = future.filter(h => Date.parse(h.time)>=todayStart.getTime()+18*3600000 && Date.parse(h.time)<tomorrowStart.getTime()+6*3600000);
    return { ...z,
      horizons: {
        today:   agg(future.filter(h=>new Date(h.time)<tomorrowStart)),
        tonight: agg(tonight18),
        '1d':    agg(future.filter(h=>{const t=new Date(h.time);return t>=tomorrowStart&&t<new Date(tomorrowStart.getTime()+86400000);})),
        '3d':    agg(future.filter(h=>new Date(h.time)<new Date(baseTime.getTime()+72*3600000))),
        '5d':    agg(future.filter(h=>new Date(h.time)<new Date(baseTime.getTime()+120*3600000))),
        '7d':    agg(future.filter(h=>new Date(h.time)<new Date(baseTime.getTime()+168*3600000))),
      },
      hourly: future.slice(0,168),
    };
  });
}

function buildAlerts(horizons, zones) {
  const alerts = [];
  const tonight = horizons.today?.tonight || {};
  if ((tonight.maxProb||0) >= 40 || (tonight.totalMmP90||0) >= 1) {
    alerts.push({ id:'tonight-rain', level:(tonight.maxProb||0)>=65?'warning':'watch',
      variable:'Lluvia esta noche', window: tonight.windows?.[0]?.label||'Esta noche 18–24h',
      message:`Prob. hasta ${tonight.maxProb}% esta noche (${(tonight.totalMmMean||0).toFixed(1)} mm media · P90 ${(tonight.totalMmP90||0).toFixed(1)} mm).`,
      confidence: tonight.maxProb||0, issuedFrom:'Multi-modelo' });
  }
  const riskZones = [];
  zones.forEach(z => {
    if (!['quebrada','cuenca_alta'].includes(z.zoneType)) return;
    const mm24 = (z.horizons.today?.totalMm||0) + (z.horizons['1d']?.totalMm||0);
    const prob24 = Math.max(z.horizons.today?.maxProb||0, z.horizons['1d']?.maxProb||0);
    if (mm24 >= 5 || prob24 >= 60) riskZones.push(`${z.name} (${mm24.toFixed(1)} mm, ${prob24}%)`);
  });
  if (riskZones.length) alerts.push({ id:'basin-quebrada-watch', level:'warning',
    variable:'Quebradas / Cuenca Alta', window:'Hoy – Mañana',
    message:'Señal de lluvia en quebradas/cuenca: ' + riskZones.join('; '),
    confidence:70, issuedFrom:'Grilla Trujillo' });
  const h7 = horizons['7d'] || {};
  if ((h7.maxProb||0) >= 40 || (h7.totalMmMean||0) >= 2) {
    alerts.push({ id:'precip-7d', level:(h7.totalMmMean||0)>=10?'warning':'watch',
      variable:'Lluvia a 7 días', window: h7.windows?.[0]?.label||'Próximos 7 días',
      message:`Acumulado 7d: ${(h7.totalMmMean||0).toFixed(1)} mm media (P90 ${(h7.totalMmP90||0).toFixed(1)} mm), consenso ${h7.consensus||'medio'}.`,
      confidence: h7.maxProb||50, issuedFrom:'Consenso 7d' });
  }
  if (!alerts.length) alerts.push({ id:'all-clear', level:'info',
    variable:'General', window:'Hoy – 7 días',
    message:'Sin lluvias significativas previstas en Trujillo ni en las quebradas cercanas.',
    confidence:85, issuedFrom:'Multi-modelo' });
  return alerts;
}

// ═══════════════════════════════════════════════════════════════════════════
// LocalStorage history (for standalone mode)
// ═══════════════════════════════════════════════════════════════════════════

const LS_KEY = 'trujillo_ref_v1_history';

function saveHistoryToLocalStorage(data) {
  try {
    const hist = JSON.parse(localStorage.getItem(LS_KEY) || '{"runsByDate":{}}');
    const today = nowInLima().toISOString().slice(0,10);
    const daily = (data.dailySummary||[]).reduce((acc,d) => { if(d.date) acc[d.date]={totalMmMean:d.totalMmMean,totalMmP90:d.totalMmP90,maxProb:d.maxProb}; return acc; },{});
    (hist.runsByDate[today] = hist.runsByDate[today]||[]).push({ generatedAt:data.generatedAt, targets:daily });
    hist.runsByDate[today] = hist.runsByDate[today].slice(-12);
    // Prune old keys
    Object.keys(hist.runsByDate).sort().slice(0,-14).forEach(k => delete hist.runsByDate[k]);
    localStorage.setItem(LS_KEY, JSON.stringify(hist));
  } catch(_) {}
}

function buildComparisonFromLocalStorage() {
  try {
    const hist = JSON.parse(localStorage.getItem(LS_KEY)||'{}');
    const runs = hist.runsByDate || {};
    const today = nowInLima().toISOString().slice(0,10);
    const prevDates = Object.keys(runs).filter(k=>k<today).sort();
    if (!prevDates.length) return { trend:'sin_historial' };
    const prevKey = prevDates[prevDates.length-1];
    const prevRuns = runs[prevKey]||[];
    for (let i=prevRuns.length-1; i>=0; i--) {
      const target = prevRuns[i]?.targets?.[today];
      if (target) {
        const curRuns = (runs[today]||[]);
        const cur = curRuns[curRuns.length-1]?.targets?.[today];
        const dMm = cur&&target.totalMmMean!=null&&cur.totalMmMean!=null ? round2(cur.totalMmMean-target.totalMmMean) : null;
        const dProb = cur&&target.maxProb!=null&&cur.maxProb!=null ? Math.round(cur.maxProb-target.maxProb) : null;
        let trend = 'sin_historial';
        if (dMm!=null&&Math.abs(dMm)>=0.3) trend = dMm>0?'aumento':'disminucion';
        else if (dProb!=null&&Math.abs(dProb)>=10) trend = dProb>0?'aumento':'disminucion';
        else if (dMm!=null) trend = 'sin_cambios';
        return { trend, deltaMmVsYesterday:dMm, deltaProbVsYesterday:dProb, yesterdayRunAt:prevRuns[i].generatedAt };
      }
    }
  } catch(_) {}
  return { trend:'sin_historial' };
}

// ═══════════════════════════════════════════════════════════════════════════
// Render
// ═══════════════════════════════════════════════════════════════════════════

function render() {
  if (!gData) return;
  renderWatch();
  renderHeader();
  renderTodayCard();
  renderTab(gCurrentTab);
  renderDailySummary();
  renderAlerts();
  renderSources();
  updateMapMarkers(document.getElementById('map-period-sel').value || 'today');
}

function renderHeader() {
  const d = gData;
  const dt = d.generatedAt ? new Date(d.generatedAt) : new Date();
  const fmtDate = dt.toLocaleString('es-PE', {weekday:'short', day:'numeric', month:'short', hour:'2-digit', minute:'2-digit', timeZone:'America/Lima'});
  document.getElementById('last-updated').textContent = `Actualizado: ${fmtDate} hora Lima`;
  const today = nowInLima();
  const dayNames=['Domingo','Lunes','Martes','Miércoles','Jueves','Viernes','Sábado'];
  const months=['ene','feb','mar','abr','may','jun','jul','ago','sep','oct','nov','dic'];
  document.getElementById('today-date-label').textContent =
    `${dayNames[today.getUTCDay()]} ${today.getUTCDate()} ${months[today.getUTCMonth()]}`;
}

function renderTodayCard() {
  const hz = gData.horizons || {};
  const today = hz.today || {};
  const tonight = today.tonight || {};
  const cmp = gData.todayComparison || {};

  document.getElementById('today-mm').textContent   = fmt1(today.totalMmMean);
  document.getElementById('today-p90').textContent  = `P90: ${fmt1(today.totalMmP90)} mm`;
  document.getElementById('today-prob').textContent = gData.series.some(r=>r.time.slice(0,10)===RainWatch.date(Date.now()) && Date.parse(r.time)>=Date.now() && Number.isFinite(r.precipProb)) ? today.maxProb+' %' : 'Sin dato';
  document.getElementById('tonight-mm').textContent = fmt1(tonight.totalMmMean);

  const trend = cmp.trend || 'sin_historial';
  const badge = document.getElementById('today-trend-badge');
  badge.className = `comparison-badge badge-${trend}`;
  const arrows = { aumento:'↑', disminucion:'↓', sin_cambios:'→', sin_historial:'?' };
  const dMm = cmp.deltaMmVsYesterday; const dProb = cmp.deltaProbVsYesterday;
  let lbl = trend === 'sin_historial' ? 'Sin historial' :
            trend === 'sin_cambios'   ? 'Sin cambios' :
            trend === 'aumento'       ? `+${dMm!=null?dMm.toFixed(1):'?'} mm ↑` :
                                        `${dMm!=null?dMm.toFixed(1):'?'} mm ↓`;
  badge.textContent = `${arrows[trend]} ${lbl}`;
  document.getElementById('today-trend-label').textContent =
    cmp.yesterdayRunAt ? `vs ayer ${new Date(cmp.yesterdayRunAt).toLocaleTimeString('es-PE',{hour:'2-digit',minute:'2-digit'})}` : 'vs corrida anterior';
}

function selectTab(period) {
  gCurrentTab = period;
  document.querySelectorAll('.tab-btn').forEach(b => {
    b.classList.toggle('active', b.dataset.period === period);
  });
  renderTab(period);
  document.getElementById('map-period-sel').value = period;
  document.getElementById('map-period-label').textContent =
    {today:'Hoy',tonight:'Esta noche','1d':'Mañana','3d':'3 días','5d':'5 días','7d':'7 días'}[period]||period;
  updateMapMarkers(period);
}

function renderTab(period) {
  if (!gData) return;
  const hz = gData.horizons || {};
  const data = period==='today' ? hz.today :
               period==='1d'   ? hz['1d'] :
               period==='3d'   ? hz['3d'] :
               period==='5d'   ? hz['5d'] :
               period==='7d'   ? hz['7d'] : {};
  if (!data) return;

  // Stats boxes
  const statsEl = document.getElementById('hz-stats');
  statsEl.innerHTML = `
    <div class="stat-box">
      <div class="label">Media</div>
      <div class="num">${fmt1(data.totalMmMean)}</div>
      <div class="sub">mm total</div>
    </div>
    <div class="stat-box">
      <div class="label">P90</div>
      <div class="num">${fmt1(data.totalMmP90)}</div>
      <div class="sub">mm P90</div>
    </div>
    <div class="stat-box">
      <div class="label">Prob. máx.</div>
      <div class="num">${data.maxProb||0}%</div>
      <div class="sub">probabilidad</div>
    </div>
    <div class="stat-box">
      <div class="label">Horas lluvia</div>
      <div class="num">${data.rainHoursCount||0}</div>
      <div class="sub">h con señal</div>
    </div>
    <div class="stat-box">
      <div class="label">Pico mm/h</div>
      <div class="num">${fmt2(data.peakMmHr)}</div>
      <div class="sub">mm/hora pico</div>
    </div>
    <div class="stat-box" style="display:flex;flex-direction:column;justify-content:center;align-items:center">
      <div class="label">Consenso</div>
      <div class="consensus-badge consensus-${data.consensus||'medio'}" style="margin-top:.3rem">${data.consensus||'medio'}</div>
    </div>
  `;

  // Tonight sub-section only for 'today'
  if (period === 'today' && data.tonight) {
    const tn = data.tonight;
    statsEl.innerHTML += `
      <div class="stat-box" style="grid-column:1/-1;border-left:3px solid var(--warn)">
        <div class="label">Esta noche (18:00–06:00)</div>
        <div class="flex-row" style="gap:1rem;margin-top:.3rem">
          <span>Media: <strong>${fmt1(tn.totalMmMean)} mm</strong></span>
          <span>P90: <strong>${fmt1(tn.totalMmP90)} mm</strong></span>
          <span>Prob: <strong>${tn.maxProb||0}%</strong></span>
          <span>Horas: <strong>${tn.rainHoursCount||0}</strong></span>
        </div>
      </div>`;
  }

  // Rain windows
  const winEl = document.getElementById('hz-windows');
  if (data.windows && data.windows.length) {
    winEl.innerHTML = '<div class="section-label">Ventanas de lluvia probable</div>' +
      data.windows.map(w => `
        <div class="window-item">
          <span class="wlabel">${w.label||fmtWindow(w.start,w.end)}</span>
          <span class="wmm">${fmt1(w.mmMean)} mm <small style="color:var(--warn)">(P90 ${fmt1(w.mmP90)})</small></span>
          <span class="wprob">${w.maxProb}% · ${w.hoursCount}h</span>
        </div>`).join('');
  } else {
    winEl.innerHTML = '<div class="no-rain">No se prevén ventanas de lluvia en este período.</div>';
  }

  // Chart
  renderChart(period);

  // Model breakdown
  const mdEl = document.getElementById('hz-models');
  if (data.modelTotals && Object.keys(data.modelTotals).length) {
    const modelLabels = { gfs:'GFS (EE.UU)', ecmwfIfs:'ECMWF IFS', ecmwfAifs:'ECMWF AIFS (AI)',
      cma:'CMA GRAPES (China)', icon:'ICON (Alemania)', knmi:'KNMI (Holanda)', meteofrance:'Météo-France',
      jma:'JMA (Japón)', bom:'BOM (Australia)', ukmo:'Met Office (UK)', gem:'GEM (Canadá)', wn3:'WeatherNext 3' };
    mdEl.innerHTML = `
      <div class="section-label">Desglose por modelo</div>
      <table class="model-table">
        <thead><tr><th>Modelo</th><th>Total mm</th></tr></thead>
        <tbody>${Object.entries(data.modelTotals).map(([k,v]) =>
          `<tr><td>${modelLabels[k]||k}</td><td>${fmt2(v)} mm</td></tr>`).join('')}</tbody>
      </table>`;
  } else {
    mdEl.innerHTML = '';
  }
}

function renderChart(period) {
  const canvas = document.getElementById('rain-chart');
  if (!canvas) return;
  const ctx = canvas.getContext('2d');
  const series = gData.series || [];
  const baseTime = floorHour(new Date());

  const hourLimit = { today:24, '1d':48, '3d':72, '5d':120, '7d':168 }[period]||168;
  const rows = series.filter(r => {
    const t = new Date(r.time);
    return t >= baseTime && t < new Date(baseTime.getTime() + hourLimit * 3600000);
  }).slice(0, 168);

  if (!rows.length) { ctx.clearRect(0,0,canvas.width,canvas.height); return; }

  // Responsive canvas
  const W = canvas.clientWidth || 600;
  const H = 160;
  canvas.width = W; canvas.height = H;
  ctx.clearRect(0,0,W,H);

  const pad = { l:36, r:8, t:8, b:28 };
  const cW = W - pad.l - pad.r;
  const cH = H - pad.t - pad.b;

  const mmVals = rows.map(r => r.precipP90||0);
  const maxMm = Math.max(...mmVals, 0.5);

  function xOf(i) { return pad.l + (i / (rows.length-1||1)) * cW; }
  function yOf(mm) { return pad.t + cH - (mm/maxMm)*cH; }

  // P10–P90 band
  ctx.beginPath();
  rows.forEach((r,i) => {
    const x = xOf(i); const y = yOf(r.precipP90||0);
    if (i===0) ctx.moveTo(x,y); else ctx.lineTo(x,y);
  });
  for (let i=rows.length-1; i>=0; i--) {
    ctx.lineTo(xOf(i), yOf(rows[i].precipP10||0));
  }
  ctx.closePath();
  ctx.fillStyle = 'rgba(30,136,229,0.18)';
  ctx.fill();

  // Bars (precipMean)
  const barW = Math.max(1, cW/rows.length - 1);
  rows.forEach((r,i) => {
    const mm = r.precipMean||0;
    if (mm < 0.01) return;
    const x = xOf(i) - barW/2;
    const bH = (mm/maxMm)*cH;
    const prob = r.precipProb||0;
    const alpha = 0.4 + 0.6*(prob/100);
    ctx.fillStyle = mm > 2 ? `rgba(239,83,80,${alpha})` :
                    mm > 0.5 ? `rgba(255,152,0,${alpha})` :
                               `rgba(66,165,245,${alpha})`;
    ctx.fillRect(x, pad.t+cH-bH, barW, bH);
  });

  // P50 line
  ctx.beginPath();
  ctx.strokeStyle = '#42a5f5'; ctx.lineWidth = 1.5;
  rows.forEach((r,i) => {
    const x=xOf(i), y=yOf(r.precipP50||0);
    if(i===0) ctx.moveTo(x,y); else ctx.lineTo(x,y);
  });
  ctx.stroke();

  // Prob% dashed line (secondary axis — simple overlay)
  ctx.beginPath();
  ctx.strokeStyle = 'rgba(255,238,88,0.5)'; ctx.lineWidth=1; ctx.setLineDash([3,3]);
  rows.forEach((r,i) => {
    const x=xOf(i), prob=r.precipProb||0;
    const y = pad.t + cH - (prob/100)*cH;
    if(i===0) ctx.moveTo(x,y); else ctx.lineTo(x,y);
  });
  ctx.stroke(); ctx.setLineDash([]);

  // Y axis labels
  ctx.fillStyle='#36516a'; ctx.font='10px IBM Plex Mono,monospace'; ctx.textAlign='right';
  [0, maxMm/2, maxMm].forEach(v => {
    ctx.fillText(fmt2(v)+'mm', pad.l-3, yOf(v)+3);
  });

  // X axis — show every 6h or 24h
  ctx.textAlign='center'; ctx.fillStyle='#36516a';
  const step = rows.length > 72 ? 24 : 6;
  rows.forEach((r,i) => {
    const h = (new Date(r.time).getUTCHours()+19)%24;
    if (h % step === 0) {
      ctx.fillText(`${String(h).padStart(2,'0')}h`, xOf(i), H-6);
    }
  });
}

function renderDailySummary() {
  const tbody = document.getElementById('daily-tbody');
  const rows = gData.dailySummary || [];
  tbody.innerHTML = rows.map(d => `
    <tr>
      <td><strong>${d.dayLabel||d.date}</strong></td>
      <td>${fmt1(d.totalMmMean)}</td>
      <td style="color:var(--warn)">${fmt1(d.totalMmP90)}</td>
      <td>${d.maxProb||0}%</td>
      <td>${d.rainHoursCount||0}h</td>
      <td>${d.tempMin!=null?d.tempMin+'°':'-'}</td>
      <td>${d.tempMax!=null?d.tempMax+'°':'-'}</td>
      <td>${d.windMax!=null?d.windMax+' km/h':'-'}</td>
      <td><span class="consensus-badge consensus-${d.consensus||'medio'}">${d.consensus||'medio'}</span></td>
    </tr>`).join('');
}

function renderAlerts() {
  const alerts = (gData.alerts || []).filter(a=>a.id!=='all-clear');
  document.getElementById('alerts-list').innerHTML = alerts.map(a => `
    <div class="alert-card ${a.level||'info'}">
      <div class="alert-icon">${ALERT_ICONS[a.level||'info']||'ℹ'}</div>
      <div class="alert-body">
        <div class="title">${a.variable||''} · <span style="color:var(--muted);font-weight:400">${a.window||''}</span></div>
        <div class="msg">${a.message||''}</div>
      </div>
      <div class="alert-conf"><small>${a.issuedFrom||''}</small></div>
    </div>`).join('') || '<div class="no-rain">Sin alertas.</div>';
}

function renderSources() {
  const ss = gData.sourcesStatus || {};
  const wrap = document.getElementById('sources-status-wrap');
  wrap.innerHTML = Object.entries(ss).map(([k,v]) => {
    const cls = v.status==='ok'?'src-ok':v.status==='skipped'?'src-skip':'src-err';
    const icon = v.status==='ok'?'✓':v.status==='skipped'?'–':'✗';
    return `<span class="src-pill ${cls}">${icon} ${k}</span>`;
  }).join('') || '—';
}

// ═══════════════════════════════════════════════════════════════════════════
// Leaflet map
// ═══════════════════════════════════════════════════════════════════════════

function initMap() {
  if (gMap) return;
  if (!window.L) {
    document.getElementById('map-container').textContent = 'Mapa no disponible';
    return;
  }
  gMap = L.map('map-container', { zoomControl: true }).setView([LAT, LON], 12);
  L.circle([LAT,LON],{radius:RainWatch.radiusKm*1000,weight:1,fillOpacity:0.025,color:'#194f96'}).addTo(gMap);
  L.marker([LAT,LON]).bindTooltip('Mi punto · VXP3+R3X',{permanent:true,direction:'top'}).addTo(gMap);

  const dark = L.tileLayer('https://{s}.basemaps.cartocdn.com/light_all/{z}/{x}/{y}{r}.png', {
    attribution:'© OpenStreetMap © CARTO', maxZoom:19,
  });
  const satellite = L.tileLayer(
    'https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/{z}/{y}/{x}', {
    attribution:'Tiles © Esri', maxZoom:19,
  });
  const topo = L.tileLayer('https://{s}.tile.opentopomap.org/{z}/{x}/{y}.png', {
    attribution:'© OpenTopoMap', maxZoom:17,
  });

  dark.addTo(gMap);
  L.control.layers({'Calles':dark,'Satélite':satellite,'Topográfico':topo}).addTo(gMap);

  // RainViewer radar overlay (loaded async)
  loadRainViewer();
}

async function loadRainViewer() {
  try {
    const data = await fetch('https://api.rainviewer.com/public/weather-maps.json').then(r=>r.json());
    gRainViewer = data;
    addRainViewerLayer(data);
  } catch(_) {}
}

function addRainViewerLayer(rv) {
  if (!gMap || !rv) return;
  const frames = (rv.radar?.past || []).concat(rv.radar?.nowcast || []);
  if (!frames.length) return;
  const latest = frames[frames.length - 1];
  if (gRainLayer) gMap.removeLayer(gRainLayer);
  gRainLayer = L.tileLayer(
    `https://tilecache.rainviewer.com${latest.path}/256/{z}/{x}/{y}/2/1_1.png`,
    { opacity:0.4, attribution:'RainViewer', maxZoom:18 }
  );
  const overlay = { 'Radar lluvia (RainViewer)': gRainLayer };
  L.control.layers({}, overlay).addTo(gMap);
}

function updateMapMarkers(period) {
  if (!gMap) return;
  document.getElementById('map-period-label').textContent =
    {today:'Hoy',tonight:'Esta noche','1d':'Mañana','3d':'3 días','5d':'5 días','7d':'7 días'}[period]||period;

  gMarkers.forEach(m => gMap.removeLayer(m));
  gMarkers = [];
  if (!gData || !gData.zones) return;

  gData.zones.forEach(z => {
    const hz = z.horizons?.[period] || {};
    const mm = hz.totalMm ?? 0;
    const prob = hz.maxProb ?? 0;
    const color = mm >= 5 ? '#ef5350' : mm >= 1 ? '#ff9800' : mm >= 0.1 ? '#ffee58' : '#546e7a';
    const isBasin = ['quebrada','cuenca_alta'].includes(z.zoneType);
    const radius = Math.max(8, Math.min(28, 8 + mm * 4));

    let marker;
    if (isBasin) {
      // Triangle icon for quebradas/cuencas
      const icon = L.divIcon({
        html: `<svg width="28" height="28" viewBox="0 0 28 28"><polygon points="14,2 26,24 2,24" fill="${color}" stroke="#0b1220" stroke-width="1.5" opacity="0.9"/></svg>`,
        iconSize:[28,28], className:'',
      });
      marker = L.marker([z.lat, z.lon], { icon });
    } else {
      marker = L.circleMarker([z.lat, z.lon], {
        radius, color: '#0b1220', weight:1.5, fillColor:color, fillOpacity:0.85,
      });
    }

    const popupHtml = `
      <div style="font-family:IBM Plex Sans,sans-serif;font-size:13px;min-width:200px">
        <strong>${z.name}</strong>
        <span style="color:#888;font-size:11px"> · ${z.zoneType}</span><hr style="border-color:#333;margin:5px 0">
        <table style="width:100%;font-size:12px">
          <tr><td>Media</td><td><strong>${fmt2(mm)} mm</strong></td></tr>
          <tr><td>Prob. máx.</td><td><strong>${prob}%</strong></td></tr>
          ${z.horizons?.today?.totalMm!=null?`<tr><td>Hoy</td><td>${fmt2(z.horizons.today.totalMm)} mm</td></tr>`:''}
          ${z.horizons?.['1d']?.totalMm!=null?`<tr><td>Mañana</td><td>${fmt2(z.horizons['1d'].totalMm)} mm</td></tr>`:''}
          ${z.horizons?.['7d']?.totalMm!=null?`<tr><td>7 días</td><td>${fmt2(z.horizons['7d'].totalMm)} mm</td></tr>`:''}
        </table>
      </div>`;
    marker.bindTooltip(z.name,{permanent:true,direction:'auto',className:'zone-name'});
    marker.bindPopup(popupHtml, { maxWidth:260 });
    marker.addTo(gMap);
    gMarkers.push(marker);
  });
}

// ═══════════════════════════════════════════════════════════════════════════
// UI helpers
// ═══════════════════════════════════════════════════════════════════════════

function fmt1(v) { return v!=null ? v.toFixed(1) : '—'; }
function fmt2(v) { return v!=null ? v.toFixed(2) : '—'; }

function setRefreshStatus(html) {
  document.getElementById('refresh-status').innerHTML = html;
}

function showOffline() { document.getElementById('offline-toast').style.display='block'; }
function hideOffline() { document.getElementById('offline-toast').style.display='none'; }
