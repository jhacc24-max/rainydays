'use strict';
// Older Android WebViews implement append() but may lack replaceChildren().
function replaceContent(element,...nodes){
  element.textContent='';
  element.append(...nodes);
}
const publishedRoot='https://jhacc24-max.github.io/rainydays/';
function weatherFile(name){return window.RAIN_PACKAGED ? publishedRoot+name : './'+name;}
const svgNS='http://www.w3.org/2000/svg';
function svgPart(name,attributes,text){
  const item=document.createElementNS(svgNS,name);
  for(const [key,value] of Object.entries(attributes))item.setAttribute(key,String(value));
  if(text!=null)item.textContent=text;
  return item;
}
function onActivate(item,fn){
  item.addEventListener('click',fn);
  item.addEventListener('keydown',e=>{if(e.key==='Enter'||e.key===' '){e.preventDefault();fn();}});
}
function projectZone(z){return [(z.lon+79.185)*3050,(-8.01-z.lat)*3080];}
const shortNames={trujillo_centro:'Centro',huanchaco:'Huanchaco',victor_larco:'Víctor Larco',moche_salaverry:'Moche',el_porvenir:'San Ildefonso',la_esperanza:'Qda. León',laredo:'Laredo',simbal:'Simbal',viru:'Virú'};
function syncDistrictMap(move=false){
  const svg=el('district-map'), group=el('local-pins'), choice=el('zone-menu').value;
  const [cx,cy]=projectZone(RainWatch.point);
  replaceContent(group,svgPart('ellipse',{cx,cy,rx:277,ry:277,fill:'#319aa210',stroke:'#277e80','stroke-dasharray':'8 8','stroke-width':3}));
  const zones=[{id:'',name:'Mi punto',...RainWatch.point},...TRUJILLO_ZONES];
  for(const zone of zones){
    const [x,y]=projectZone(zone), chosen=zone.id===choice;
    const reading=gData?.zones?.find(z=>z.id===zone.id)?.horizons?.[el('map-period-sel').value]?.totalMm;
    const color=zone.id===''?'#ad492e':!Number.isFinite(reading)?'#7d868a':reading>=5?'#ae382e':reading>=1?'#ae5a03':reading>=0.1?'#877015':'#316f78';
    const node=svgPart('g',{transform:'translate('+x+' '+y+')',class:'pin'+(chosen?' chosen':''),role:'button',tabindex:0,'aria-label':zone.name,'aria-pressed':chosen});
    node.append(svgPart('title',{},zone.name),svgPart('circle',{r:27,fill:'transparent'}));
    if(['quebrada','cuenca_alta'].includes(zone.zoneType)) node.append(svgPart('path',{d:'M0 -13 L13 10 L-13 10Z',fill:color,stroke:'white','stroke-width':3}));
    else node.append(svgPart('circle',{r:chosen?11:8,fill:color,stroke:'white','stroke-width':3}));
    const left=['','huanchaco','la_esperanza','victor_larco'].includes(zone.id);
    node.append(svgPart('text',{x:left?-15:14,y:zone.id===''?-10:5,'text-anchor':left?'end':'start'},shortNames[zone.id]||zone.name));
    onActivate(node,()=>{el('zone-menu').value=zone.id;zoneInfo(true);});
    group.append(node);
    if(chosen && move)svg.setAttribute('viewBox',zone.id ? [x-400,y-315,800,630].join(' ') : '0 0 800 630');
  }
  if(!gData?.zones?.some(z=>z.id===choice) && choice){
    const z=zones.find(z=>z.id===choice);
    el('zone-info').textContent=z.name+' · '+RainWatch.distance(z).toFixed(1)+' km · Sin pronóstico disponible.';
  }
}
let currentRows=[];
function hourRows(period,now){
  const day=RainWatch.date(now),tomorrow=RainWatch.date(now+86400000);
  const start=Math.floor(now/RainWatch.hour)*RainWatch.hour;
  return (gData?.series||[]).filter(r=>{
    const time=Date.parse(r.time);
    if(time<start)return false;
    if(period==='today')return RainWatch.date(time)===day;
    if(period==='1d')return RainWatch.date(time)===tomorrow;
    return time<start+({'3d':72,'5d':120,'7d':168}[period]||24)*RainWatch.hour;
  });
}
function drawWeatherPlot(period=gCurrentTab){
  const plot=el('weather-plot'),slider=el('chart-cursor'),field=el('chart-measure').value;
  currentRows=hourRows(period,forecastClock());
  slider.max=Math.max(0,currentRows.length-1);slider.value=Math.min(Number(slider.value),Number(slider.max));
  const vals=currentRows.map(r=>r[field]), numeric=vals.filter(Number.isFinite);
  plot.textContent='';slider.disabled=!numeric.length;
  if(!numeric.length){plot.textContent='Sin datos horarios para este período.';el('chart-value').textContent='';return;}
  const max=field==='precipProb'?100:Math.max(.1,...numeric);
  const w=760,h=200,x=i=>55+i*680/Math.max(1,vals.length-1),y=v=>150-(v/max)*120;
  const chart=svgPart('svg',{viewBox:'0 0 '+w+' '+h,role:'img','aria-label':field==='precipProb'?'Probabilidad horaria de lluvia':'Lluvia prevista por hora'});
  for(let i=0;i<=2;i++){const v=max*i/2;chart.append(svgPart('path',{d:'M55 '+y(v)+'H735',class:'gridline'}),svgPart('text',{x:47,y:y(v)+5,'text-anchor':'end'},field==='precipProb'?v+'%':v.toFixed(1)));}
  let path='',prev=false;
  vals.forEach((v,i)=>{if(!Number.isFinite(v)){prev=false;return;}path+=(prev?' L':' M')+x(i)+' '+y(v);prev=true;});
  if(field==='precipProb')chart.append(svgPart('path',{d:path,fill:'none',stroke:'#157d81','stroke-width':4,'stroke-linejoin':'round'}));
  else vals.forEach((v,i)=>{if(Number.isFinite(v))chart.append(svgPart('rect',{x:x(i)-2,y:y(v),width:Math.max(2,Math.min(19,490/vals.length)),height:Math.max(1,150-y(v)),rx:2,fill:'#258bba'}));});
  for(const i of new Set([0,Math.floor((vals.length-1)/2),vals.length-1])){
    const t=new Date(currentRows[i].time);
    chart.append(svgPart('text',{x:x(i),y:183,'text-anchor':i===0?'start':i===vals.length-1?'end':'middle'},period==='today'||period==='1d'?RainWatch.clock(t):t.toLocaleString('es-PE',{timeZone:'America/Lima',day:'numeric',month:'short',hour:'2-digit'})));
  }
  const cursor=svgPart('line',{y1:20,y2:152,stroke:'#b87547','stroke-dasharray':'3 4'});
  const dot=svgPart('circle',{r:5,fill:'#fff',stroke:'#115a63','stroke-width':3});
  chart.append(cursor,dot);plot.append(chart);
  function highlight(){
    const i=Number(slider.value),v=vals[i];
    cursor.setAttribute('x1',x(i));cursor.setAttribute('x2',x(i));dot.setAttribute('cx',x(i));dot.setAttribute('cy',Number.isFinite(v)?y(v):-30);
    el('chart-value').textContent=RainWatch.clock(currentRows[i].time)+' · '+(Number.isFinite(v)?v.toLocaleString('es-PE',{maximumFractionDigits:2})+(field==='precipProb'?' %':' mm'):'Sin dato');
  }
  slider.oninput=highlight;
  chart.onpointerdown=e=>{const pt=chart.createSVGPoint();pt.x=e.clientX;pt.y=e.clientY;const pos=pt.matrixTransform(chart.getScreenCTM().inverse());slider.value=Math.round(Math.max(0,Math.min(1,(pos.x-55)/680))*(vals.length-1));highlight();};
  highlight();
}
function forecastClock(){
  return RainWatch.current(gData,Date.now()) ? Date.now() : Date.parse(gData?.generatedAt)||Date.now();
}
function paintDashboard(){
  const time=forecastClock(),fresh=RainWatch.current(gData,Date.now());
  const next=gData.series.find(r=>Date.parse(r.time)>=time && Number.isFinite(r.precipProb));
  el('hero-percent').textContent=next?Math.round(next.precipProb):'—';
  el('hero-hour').textContent=next?('Probabilidad a las '+RainWatch.clock(next.time)+(fresh?'':' · Archivo del '+new Date(next.time).toLocaleDateString('es-PE',{timeZone:'America/Lima',day:'numeric',month:'short'}))):'Probabilidad horaria sin dato';
  const strip=gData.series.filter(r=>Date.parse(r.time)>=time).slice(0,5);
  replaceContent(el('next-hours'),...strip.map(r=>{
    const tile=document.createElement('span'),icon=document.createElement('b'),value=document.createElement('strong');
    const p=r.precipProb;icon.textContent=p==null?'—':p>50?'🌧':p>15?'🌦':'⛅';
    value.textContent=Number.isFinite(p)?p+' %':'—';
    tile.append(document.createTextNode(RainWatch.clock(r.time)),icon,value);return tile;
  }));
}
function setupDashboard(){
  const menu=el('zone-menu');replaceContent(menu,new Option('Mi punto · VXP3+R3X',''),...TRUJILLO_ZONES.map(z=>new Option(z.name,z.id)));
  syncDistrictMap();
  el('reset-map').onclick=()=>{menu.value='';zoneInfo(true);};
  el('chart-measure').onchange=()=>drawWeatherPlot();
  const online=document.querySelector('.online-map');
  online.addEventListener('toggle',()=>{
    if(!online.open)return;
    if(gMap){setTimeout(()=>gMap.invalidateSize(),100);return;}
    if(window.L){initMap();updateMapMarkers(el('map-period-sel').value);return;}
    if(online.dataset.loading)return;
    online.dataset.loading='1';
    const css=document.createElement('link');css.rel='stylesheet';css.href='https://unpkg.com/leaflet@1.9.4/dist/leaflet.css';document.head.append(css);
    const script=document.createElement('script');script.src='https://unpkg.com/leaflet@1.9.4/dist/leaflet.js';
    script.onload=()=>{initMap();updateMapMarkers(el('map-period-sel').value);};
    script.onerror=()=>{delete online.dataset.loading;el('map-container').textContent='Cartografía en línea no disponible. El plano distrital está disponible arriba.';};
    document.head.append(script);
  });
}
