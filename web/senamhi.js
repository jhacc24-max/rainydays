'use strict';
const observatorio = 'https://observatorio.senamhi.gob.pe/';
let officialForecast = null;
let officialRequest = false;

function acceptOfficial(data) {
  if (!data || data.source !== observatorio || data.district !== 'Trujillo' ||
      data.region !== 'La Libertad' || !Array.isArray(data.days) || data.days.length !== 3) return false;
  const stamp = Date.parse(data.checkedAt);
  if (!Number.isFinite(stamp) || stamp > Date.now() + 300000 ||
      (officialForecast && stamp <= Date.parse(officialForecast.checkedAt))) return false;
  const valid = data.days.every((day, i) =>
    day && day.date === RainWatch.date(stamp + i * 86400000) &&
    Number.isFinite(day.low) && Number.isFinite(day.high) &&
    day.low >= -40 && day.low <= day.high && day.high <= 55 &&
    typeof day.icon === 'string' && /^\d{3}$/.test(day.icon));
  if (valid) officialForecast = data;
  return valid;
}

function pointRain(date, now) {
  if (!RainWatch.current(gData, now)) return 'Sin pronóstico reciente';
  const rows = gData.series.filter(r => RainWatch.date(Date.parse(r.time)) === date);
  const count = new Set(rows.map(r => Date.parse(r.time))).size;
  const complete = count === 24 && rows.length === 24;
  const probability = rows.map(r => r.precipProb).filter(Number.isFinite);
  const values = [];
  if (probability.length) {
    values.push('Máx. por hora ' + Math.max(...probability) + ' %' +
      (complete && probability.length === 24 ? '' : ' (parcial)'));
  }
  if (complete && rows.every(r => Number.isFinite(r.precipMean))) {
    const total = rows.reduce((sum,r) => sum + r.precipMean, 0);
    values.push(total.toFixed(2) + ' mm en 24 h');
  }
  return values.join(' · ') || 'Sin datos para esta fecha';
}

function renderOfficial() {
  const now = Date.now(), today = RainWatch.date(now);
  const data = officialForecast;
  const stamp = data && new Date(data.checkedAt);
  const dateLabel = date => date.toLocaleDateString('es-PE', {
    timeZone:'America/Lima', weekday:'short', day:'numeric', month:'short'
  });
  el('official-stamp').textContent = !stamp ? 'Sin ficha disponible. Consulta el Observatorio.' :
    (data.days[2].date < today ? 'Ficha vencida' :
      data.days[0].date < today ? 'Ficha anterior' : 'Ficha consultada') +
    ' · ' + dateLabel(stamp) + ' ' + data.days[0].date.slice(0,4) + ' · ' + RainWatch.clock(stamp) + ' (Perú)';
  const cards = ['Hoy','Mañana','Pasado mañana'].map((label,i) => {
    const date = new Date(now + i * 86400000);
    const key = RainWatch.date(+date);
    const entry = data?.days.find(day => day.date === key);
    const card = document.createElement('article');
    function line(tag, text) {
      const node = document.createElement(tag);
      node.textContent = text;
      card.append(node);
      return node;
    }
    line('h3',label + ' · ' + dateLabel(date));
    if (entry) {
      const img = document.createElement('img');
      img.alt = ['003','004'].includes(entry.icon) ? 'Sol y nubes' : 'Estado del cielo según SENAMHI';
      img.onerror = () => {
        const fallback = document.createElement('span');
        fallback.className = 'sky-fallback';
        fallback.textContent = ({'003':'🌤️','004':'⛅'})[entry.icon] || '';
        fallback.setAttribute('aria-label',img.alt);
        img.replaceWith(fallback);
      };
      img.src = observatorio + 'assets/images/icons/icon' + entry.icon + '.png';
      card.append(img);
      line('strong','Máx. ' + entry.high + ' °C');
      line('p','Mín. ' + entry.low + ' °C');
    } else {
      line('p','Sin ficha del SENAMHI para esta fecha.');
    }
    line('h4','Lluvia · Rainydays');
    line('p',pointRain(key, now));
    return card;
  });
  replaceContent(el('official-days'), ...cards);
}

async function loadOfficial() {
  if (officialRequest) return;
  officialRequest = true;
  if (!officialForecast) {
    acceptOfficial(window.RAIN_SENAMHI);
    acceptOfficial(saved('senamhi', null));
  }
  renderOfficial();
  const controller = new AbortController();
  const timeout = setTimeout(() => controller.abort(), 12000);
  try {
    const reply = await fetch(weatherFile('senamhi.json'), {cache:'no-store',signal:controller.signal});
    if (reply.ok && acceptOfficial(await reply.json())) {
      renderOfficial();
      remember('senamhi', officialForecast);
    }
  } catch {
    // The stored cards retain their original dates and consultation time.
  } finally {
    clearTimeout(timeout);
    officialRequest = false;
  }
}
document.addEventListener('visibilitychange', () => {
  if (!document.hidden) loadOfficial();
});
