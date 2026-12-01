const test=require('node:test');
const assert=require('node:assert/strict');
const watch=require('../web/rain-watch.js');
const now=Date.parse('2026-12-01T17:00:00-05:00');
const row=(hours,extra)=>({time:new Date(now+hours*watch.hour).toISOString(),...extra});
const data=(series,zones=[])=>({series,zones,location:watch.point,alertSchema:1,generatedAt:new Date(now).toISOString()});
test('strict threshold and 3/5-hour boundaries',()=>{
  const a=watch.evaluate(data([row(3,{precipProb:50}),row(5,{precipProb:51})]),now);
  assert.deepEqual(a.map(x=>x.window),['Entre 3 y 5 horas','Esta noche']);
});
test('three separate centers at one location and hour',()=>{
  const ec={ecmwfIfsPrecip:1,ecmwfAifsPrecip:2};
  assert.equal(watch.evaluate(data([row(2,{...ec,gfsPrecip:.2})]),now).length,0);
  assert.equal(watch.evaluate(data([row(2,{...ec,gfsPrecip:.2,cmaPrecip:.1})]),now)[0].window,'Próximas 3 horas');
});
test('after midnight uses Lima date for tomorrow and tonight',()=>{
  assert.deepEqual(watch.evaluate(data([row(9,{precipProb:51})]),now).map(a=>a.window),['Esta noche','Mañana']);
});
test('near zones qualify, remote zones and old forecasts do not',()=>{
  const z={...watch.point,name:'zona',hourly:[row(1,{precipProb:55})]};
  assert.ok(watch.evaluate(data([],[z]),now).length);
  assert.equal(watch.evaluate(data([],[{...z,lat:-7.8}]),now).length,0);
  assert.equal(watch.evaluate({...data([],[z]),generatedAt:new Date(now-7*watch.hour).toISOString()},now).length,0);
});
test('no alert when percentage and independent guidance are missing',()=>{
  assert.equal(watch.evaluate(data([row(1,{precipMean:.9})]),now).length,0);
});
test('airport rain must be current, on site and inside the radius',()=>{
  const obs={icaoId:'SPRU',lat:-8.08,lon:-79.1,wxString:'-DZ',obsTime:now/1000};
  assert.equal(watch.observed(obs,now).length,1);
  assert.equal(watch.observed({...obs,wxString:'VCRA BR'},now).length,0);
  assert.equal(watch.observed({...obs,wxString:'BR',rawOb:'RMK RAE40'},now).length,0);
  assert.equal(watch.observed(obs,now+2*watch.hour).length,0);
});
