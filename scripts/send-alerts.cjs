// Run after forecast generation. RAIN_NTFY_TOPIC is a secret configured by the subscriber.
const fs=require('node:fs');
const watch=require('../web/rain-watch.js');
async function main() {
  const topic=process.env.RAIN_NTFY_TOPIC;
  if (!topic) return;
  if (!/^[A-Za-z0-9_-]{1,64}$/.test(topic)) throw Error('Invalid ntfy topic');
  const stateFile='rain-sent.json';
  const sent=fs.existsSync(stateFile)?JSON.parse(fs.readFileSync(stateFile,'utf8')):[];
  const obs=fs.existsSync('web/observation.json')?JSON.parse(fs.readFileSync('web/observation.json','utf8')):null;
  const alerts=watch.observed(obs).concat(watch.evaluate(JSON.parse(fs.readFileSync('web/forecast.json','utf8'))))
    .filter(a=>!sent.includes(a.key));
  if(!alerts.length) return;
  const result=await fetch('https://ntfy.sh/'+topic,{method:'POST',headers:{Title:'Lluvia en Trujillo'},
    body:alerts.map(a=>a.window+' · '+a.text).join('\n')});
  if(!result.ok) throw Error('ntfy HTTP '+result.status);
  fs.writeFileSync(stateFile,JSON.stringify(sent.concat(alerts.map(a=>a.key)).slice(-100)));
}
main().catch(e=>{console.error(e.message);process.exitCode=1;});
