/* Архивариус: оболочка приложения доступна без сети, данные – всегда свежие с ПК. */
const SHELL = 'arh-shell-v2';
const FILES = ['/app', '/app/icon-192.png', '/app/manifest.webmanifest'];
self.addEventListener('install', e => { e.waitUntil(caches.open(SHELL).then(c => c.addAll(FILES)).then(() => self.skipWaiting())); });
self.addEventListener('activate', e => { e.waitUntil(caches.keys().then(ks => Promise.all(ks.filter(k => k !== SHELL).map(k => caches.delete(k)))).then(() => self.clients.claim())); });
self.addEventListener('fetch', e => {
  const u = new URL(e.request.url);
  if (e.request.method !== 'GET' || u.pathname.startsWith('/api/')) return;  // API – только сеть
  if (FILES.includes(u.pathname)) {
    e.respondWith(fetch(e.request).then(r => { if (r.ok && !r.redirected) { const c = r.clone(); caches.open(SHELL).then(x => x.put(e.request, c)); } return r; })
      .catch(() => caches.match(e.request)));
  }
});
