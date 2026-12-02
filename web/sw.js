// Service Worker — Lluvia Trujillo PWA
// Cache-first for app shell, network-first for data

const CACHE_NAME = 'lluvia-tru-v7';
const APP_SHELL = [
  './',
  './index.html',
  './styles.css',
  './art/costa.webp', './dashboard.js', './senamhi.js', './dashboard.css',
  './app.js', './rain-watch.js', './watch-ui.js',
  './manifest.webmanifest',
  './icons/icon-192.png',
  './icons/icon-512.png',
];

self.addEventListener('install', e => {
  e.waitUntil(
    caches.open(CACHE_NAME).then(c => c.addAll(APP_SHELL))
  );
  self.skipWaiting();
});

self.addEventListener('activate', e => {
  e.waitUntil(
    caches.keys().then(keys =>
      Promise.all(keys.filter(k => k.startsWith('lluvia-tru-') && k !== CACHE_NAME).map(k => caches.delete(k)))
    )
  );
  self.clients.claim();
});

self.addEventListener('fetch', e => {
  const url = new URL(e.request.url);
  if (e.request.method !== 'GET' || url.origin !== self.location.origin ||
      !url.href.startsWith(self.registration.scope)) return;
  // Network-first for forecast data
  if (url.pathname.endsWith('/senamhi.json') || url.pathname.endsWith('/forecast.json') || url.pathname.endsWith('/observation.json')) {
    e.respondWith(
      fetch(e.request)
        .then(r => {
          if (r.ok) {
            const clone = r.clone();
            caches.open(CACHE_NAME).then(c => c.put(e.request, clone));
          }
          return r;
        })
        .catch(async () => (await caches.match(e.request)) || Response.error())
    );
    return;
  }
  // Cache-first for app shell
  e.respondWith(
    caches.match(e.request).then(cached => {
      if (cached) return cached;
      return fetch(e.request).then(r => {
        if (r && r.ok) {
          const clone = r.clone();
          caches.open(CACHE_NAME).then(c => c.put(e.request, clone));
        }
        return r;
      });
    })
  );
});
