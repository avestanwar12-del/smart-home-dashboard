// PWA Service Worker
const CACHE_NAME = 'smart-home-v1';
const urlsToCache = [
  '/',
  '/static/style.css',
  'https://cdn.plot.ly/plotly-latest.min.js'
];

self.addEventListener('install', event => {
  event.waitUntil(
    caches.open(CACHE_NAME)
      .then(cache => cache.addAll(urlsToCache))
  );
});

self.addEventListener('fetch', event => {
  event.respondWith(
    caches.match(event.request)
      .then(response => response || fetch(event.request))
  );
});
