// Shared by the browser and the scheduled notification job. All windows use Peru time.
const RainWatch = (() => {
  const point = {lat: -8.1128875, lon: -79.047265625, code: 'VXP3+R3X'};
  const radiusKm = 10;
  const hour = 3600000;
  const feeds = {
    gfs_seamless: 'gfsPrecip', ecmwf_ifs: 'ecmwfIfsPrecip', ecmwf_aifs025_single: 'ecmwfAifsPrecip',
    icon_seamless: 'iconPrecip', meteofrance_seamless: 'meteofrancePrecip', jma_seamless: 'jmaPrecip',
    ukmo_seamless: 'ukmoPrecip', gem_seamless: 'gemPrecip'
  };
  const centers = {
    Google: ['wn3PrecipMean'], CMA: ['cmaPrecip'], NOAA: ['gfsPrecip'], ECMWF: ['ecmwfIfsPrecip', 'ecmwfAifsPrecip'], DWD: ['iconPrecip'],
    'Météo-France': ['meteofrancePrecip'], JMA: ['jmaPrecip'], 'Met Office': ['ukmoPrecip'], Canadá: ['gemPrecip']
  };
  const date = time => new Date(Number(time) - 5 * hour).toISOString().slice(0,10);
  const clock = time => new Date(time).toLocaleTimeString('es-PE',{timeZone:'America/Lima',hour:'2-digit',minute:'2-digit'});
  function distance(zone) {
    const rad = Math.PI / 180;
    const a = Math.sin((zone.lat-point.lat)*rad/2)**2 + Math.cos(point.lat*rad)*Math.cos(zone.lat*rad)*Math.sin((zone.lon-point.lon)*rad/2)**2;
    return 12742 * Math.asin(Math.sqrt(a));
  }
  function votes(row) {
    const available = [], wet = [];
    for (const [name, fields] of Object.entries(centers)) {
      const values = fields.map(key=>row[key]).filter(Number.isFinite);
      if (!values.length) continue;
      available.push(name);
      // When two ECMWF variants are available, both must agree to count the center.
      if (values.every(mm=>mm>=0.1)) wet.push(name);
    }
    return {available,wet};
  }
  function current(data, now) {
    const age = now - Date.parse(data?.generatedAt);
    return data?.alertSchema === 1 && Number.isFinite(age) && age >= -5*60000 && age < 6*hour &&
      distance(data.location || {}) < 0.1;
  }
  function evaluate(data, now = Date.now()) {
    if (!current(data,now)) return [];
    const today = date(now), tomorrow = date(now+24*hour);
    const evening = Date.parse(today+'T18:00:00-05:00'), dawn = Date.parse(tomorrow+'T06:00:00-05:00');
    const upcoming = [
      {id:'3h',name:'Próximas 3 horas', includes:t=>t<=now+3*hour},
      {id:'5h',name:'Entre 3 y 5 horas', includes:t=>t>now+3*hour && t<=now+5*hour},
      {id:'noche',name:'Esta noche', includes:t=>t>=evening && t<dawn},
      {id:'manana',name:'Mañana', includes:t=>date(t)===tomorrow}
    ];
    const places = [{name:'Punto de referencia', km:0, rows:data.series || []},
      ...(data.zones || []).map(z=>({name:z.name,km:distance(z),rows:z.hourly || []})).filter(z=>z.km<=radiusKm)];
    const results = [];
    for (const window of upcoming) {
      let best = null;
      for (const place of places) for (const row of place.rows) {
        const t = Date.parse(row.time);
        if (!Number.isFinite(t) || t<now || !window.includes(t)) continue;
        const {wet,available} = votes(row);
        const p = row.precipProb;
        if (!(Number.isFinite(p) && p>50) && wet.length<3) continue;
        if (best && (best.t<t || (best.t===t && best.km<=place.km))) continue;
        const evidence = [];
        if (Number.isFinite(p)) evidence.push(p+' % de probabilidad');
        if (wet.length) evidence.push(wet.length+'/'+available.length+' centros prevén ≥0,1 mm ('+wet.join(', ')+')');
        best = {t,km:place.km, window:window.name, key:window.id+'-'+(window.id==='manana'?tomorrow:window.id==='noche'?today:Math.floor(t/hour)),
          text:place.name+' · '+(place.km?place.km.toFixed(1)+' km · ':'')+clock(t)+' · '+evidence.join(' · ')};
      }
      if (best) results.push(best);
    }
    return results;
  }
  function observed(report, now=Date.now()) {
    if (report?.icaoId!=='SPRU' || !Number.isFinite(report.obsTime) || !Number.isFinite(report.lat) || !Number.isFinite(report.lon)) return [];
    const t=report.obsTime*1000, km=distance(report);
    const rain=(report.wxString||'').split(/\s+/).some(w=>/^[-+]?(?:SH|TS|FZ)?(?:RA|DZ)/.test(w));
    if (!rain || km>radiusKm || t>now || now-t>90*60000) return [];
    return [{window:'Lluvia observada cerca',key:'obs-'+report.obsTime,t,km,
      text:'Aeropuerto de Huanchaco · '+km.toFixed(1)+' km del punto · '+clock(t)+' · reporte METAR'}];
  }
  return {point,radiusKm,feeds,distance,votes,evaluate,observed,current,date,clock,hour};
})();
if (typeof module !== 'undefined') module.exports = RainWatch;
