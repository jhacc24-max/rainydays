'use strict';
let airportReport=null;
const el = id => document.getElementById(id);
const saved = (key, fallback) => {
  try { return JSON.parse(localStorage.getItem('rain-point-'+key)) ?? fallback; }
  catch { return fallback; }
};
function remember(key,value) {localStorage.setItem('rain-point-'+key,JSON.stringify(value));}
function showComparison() {
  const day=el('gauge-date').value, reading=saved('gauge',{})[day];
  const stored=saved('forecast',{})[day], remote=gData?.todayComparison?.priorDayForecasts?.[day];
  const prior=remote && (!stored || Date.parse(remote.issued)>stored.stamp)?remote:stored;
  el('gauge-mm').value=reading ?? '';
  const pieces=[prior ? 'Previsto el día anterior: '+prior.mm.toFixed(2)+' mm.' : 'Sin pronóstico completo guardado el día anterior.',
    reading==null ? 'Medición pendiente.' : 'Medido en el punto: '+reading.toFixed(2)+' mm.'];
  if (reading!=null && prior) pieces.push('Diferencia (medido menos previsto): '+(reading-prior.mm).toFixed(2)+' mm.');
  el('comparison').textContent=pieces.join(' ');
  const modelRows=Object.entries(prior?.models || {}).sort((a,b)=>reading==null?0:Math.abs(a[1]-reading)-Math.abs(b[1]-reading));
  replaceContent(el('model-record'),...modelRows.map(([model,mm])=>{
    const p=document.createElement('li');
    p.textContent=model+' · '+mm.toFixed(2)+' mm previstos'+(reading==null?'':' · error absoluto '+Math.abs(mm-reading).toFixed(2)+' mm');
    return p;
  }));
}
function snapshot(data) {
  const stamp=Date.parse(data.generatedAt), target=RainWatch.date(stamp+24*RainWatch.hour);
  const rows=data.series.filter(r=>r.time.startsWith(target));
  if (new Set(rows.map(r=>r.time)).size!==24 || rows.length!==24 || rows.some(r=>!Number.isFinite(r.precipMean))) return;
  const forecasts=saved('forecast',{});
  if ((forecasts[target]?.stamp ?? 0)>=stamp) return;
  const models={};
  const fields={GFS:'gfsPrecip',IFS:'ecmwfIfsPrecip',AIFS:'ecmwfAifsPrecip',ICON:'iconPrecip',ARPEGE:'meteofrancePrecip',GSM:'jmaPrecip','Met Office':'ukmoPrecip',GEM:'gemPrecip','CMA GRAPES':'cmaPrecip','WeatherNext 3':'wn3PrecipMean'};
  for(const [model,field] of Object.entries(fields)){
    if(rows.every(r=>Number.isFinite(r[field]))) models[model]=rows.reduce((sum,r)=>sum+r[field],0);
  }
  forecasts[target]={stamp,models,mm:rows.reduce((total,r)=>total+r.precipMean,0)};
  for (const key of Object.keys(forecasts).sort().slice(0,-60)) delete forecasts[key];
  remember('forecast',forecasts);
}
function zoneInfo(move=false) {
  const selected=gData?.zones?.find(z=>z.id===el('zone-menu').value);
  const period=el('map-period-sel').value;
  el('zone-info').textContent=selected ? selected.name+' · '+RainWatch.distance(selected).toFixed(1)+' km del punto · '+
    (selected.hourly?.length ? (selected.horizons?.[period]?.totalMm ?? '—')+' mm previstos en el período seleccionado.' : 'Sin pronóstico de zona.') :
    'Punto de referencia · VXP3+R3X, Trujillo.';
  syncDistrictMap(move);
  if (move && gMap) gMap.setView(selected?[selected.lat,selected.lon]:[LAT,LON],13);
}
async function notifyDevice(alerts) {
  if (!alerts.length || !saved('notify',false) || !('Notification' in window) || Notification.permission!=='granted' || !('serviceWorker' in navigator)) return;
  const reg=await navigator.serviceWorker.getRegistration();
  if (!reg) return;
  const before=saved('sent',[]), fresh=alerts.filter(a=>!before.includes(a.key));
  if (!fresh.length) return;
  await reg.showNotification('Aviso de lluvia · Trujillo',{body:fresh.map(a=>a.window+' · '+a.text).join('\n'),tag:'trujillo-local'});
  remember('sent',before.concat(fresh.map(a=>a.key)).slice(-100));
}
function renderWatch() {
  const now=Date.now(), ok=RainWatch.current(gData,now);
  const alerts=RainWatch.observed(airportReport,now).concat(RainWatch.evaluate(gData,now));
  const hours=gData.series.filter(r=>Date.parse(r.time)>=now && Date.parse(r.time)<=now+5*RainWatch.hour);
  const first=alerts[0];
  el('watch-headline').textContent=first ? (first.key.startsWith('obs-') ? first.window : first.window+' · lluvia probable') :
    ok ? 'Sin aviso de lluvia en los datos disponibles' : 'Pronóstico pendiente de actualización';
  el('watch-detail').textContent=first?.text || 'Vigilancia del punto y de las zonas consultadas a un máximo de 10 km.';
  const cloudHour=hours.find(r=>Number.isFinite(r.cloudCoverLow));
  if(cloudHour) el('watch-detail').textContent+=' Nubosidad baja prevista a las '+RainWatch.clock(cloudHour.time)+': '+Math.round(cloudHour.cloudCoverLow)+' % (WeatherNext 3).';
  paintDashboard();
  replaceContent(el('personal-alerts'),...alerts.map(a=>{const p=document.createElement('p');p.textContent=a.window+' · '+a.text;return p;}));
  if (!alerts.length) el('personal-alerts').textContent=ok?'Sin avisos que cumplan tus criterios.':'Pronóstico desactualizado.';
  const prior=el('zone-menu').value;
  replaceContent(el('zone-menu'),new Option('Mi punto · VXP3+R3X',''),...TRUJILLO_ZONES.map(z=>new Option(z.name,z.id)));
  el('zone-menu').value=prior;
  zoneInfo();
  if (ok) snapshot(gData);
  showComparison();
  notifyDevice(alerts).catch(()=>{el('permission-info').textContent='No se pudo enviar el aviso al dispositivo.';});
}
async function station() {
  try {
    const response=await fetch(weatherFile('observation.json'),{cache:'no-store'});
    if (!response.ok) throw Error();
    const data=await response.json();
    if (!data.rawOb || !Number.isFinite(data.obsTime)) throw Error();
    airportReport=data;
    if (gData) renderWatch();
    else notifyDevice(RainWatch.observed(data)).catch(()=>{});
    const when=new Date(data.obsTime*1000);
    const wx=(data.wxString||'').split(/\s+/);
    const rain=wx.some(w=>/^[-+]?(?:SH|TS|FZ)?(?:RA|DZ)/.test(w));
    el('station-status').textContent=when.toLocaleString('es-PE',{timeZone:'America/Lima'})+' hora Perú · '+
      (rain?'Lluvia o llovizna observada en el aeropuerto.':'El reporte no indica lluvia en curso en el aeropuerto.')+
      (Date.now()-when>2*RainWatch.hour?' Reporte anterior.':'')+' '+data.rawOb;
  } catch {el('station-status').textContent='Sin reporte disponible de la estación.';}
}
document.addEventListener('DOMContentLoaded',()=>{
  const yesterday=RainWatch.date(Date.now()-24*RainWatch.hour);
  el('gauge-date').max=yesterday;el('gauge-date').value=yesterday;
  el('gauge-date').onchange=showComparison;showComparison();
  el('gauge-form').onsubmit=e=>{e.preventDefault();const g=saved('gauge',{});g[el('gauge-date').value]=el('gauge-mm').valueAsNumber;remember('gauge',g);showComparison();};
  el('zone-menu').onchange=()=>zoneInfo(true);
  el('map-period-sel').addEventListener('change',()=>zoneInfo());
  const toggle=el('enable-alerts');
  function caption(){toggle.textContent=saved('notify',false)?'Desactivar avisos en este dispositivo':'Activar avisos en este dispositivo';}
  caption();
  if(window.RAIN_PACKAGED){
    toggle.hidden=true;
    toggle.style.display='none';
    el('permission-info').textContent='Aquí verás los avisos del punto. Para recibirlos con la aplicación cerrada, configura ntfy.';
  }
  toggle.onclick=async()=>{
    if(saved('notify',false)){remember('notify',false);caption();return;}
    if(!('Notification' in window) || !('serviceWorker' in navigator)){el('permission-info').textContent='Este navegador no admite avisos del sistema. Los avisos siguen visibles aquí.';return;}
    const permitted=(await Notification.requestPermission())==='granted';
    remember('notify',permitted);caption();
    el('permission-info').textContent=permitted?'Avisos activos mientras la web esté abierta.':'Permiso de notificación pendiente en tu navegador.';
    if(gData) renderWatch();
  };
  station();
});
