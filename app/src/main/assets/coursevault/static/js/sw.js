// Offline-first shell: static assets and pages are cached after first load.
const CACHE = "coursevault-v4";
self.addEventListener("install", e => { self.skipWaiting(); e.waitUntil(caches.open(CACHE).then(c => c.addAll(["/"])).catch(() => {})); });
self.addEventListener("activate", e => e.waitUntil(
  caches.keys().then(ks => Promise.all(ks.filter(k => k !== CACHE).map(k => caches.delete(k)))).then(() => self.clients.claim())));
self.addEventListener("fetch", e => {
  const r = e.request, u = new URL(r.url);
  if (r.method !== "GET" || u.origin !== location.origin) return;
  if (/^\/api\/modules\/[^/]+\/files\//.test(u.pathname)) return; // never cache user files
  const fresh = fetch(r).then(res => { if (res.ok) caches.open(CACHE).then(c => c.put(r, res.clone())); return res; });
  if (u.pathname.startsWith("/static/") || u.pathname.startsWith("/media/"))
    e.respondWith(caches.match(r).then(hit => hit || fresh)); // cache-first
  else
    e.respondWith(fresh.catch(() => caches.match(r).then(hit => hit || caches.match("/")))); // network-first
});
