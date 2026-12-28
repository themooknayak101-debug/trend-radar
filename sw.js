/* ट्रेंड रडार — सर्विस वर्कर: ऑफ़लाइन चलना + (Android Chrome में) बंद ऐप में भी समय-समय पर जाँच */
const V = 'tr-v3';                 // इस फ़ाइल का कैश-ढाँचा बदलें तो संख्या बढ़ाएँ
const DATA = 'tr-data';            // data.json और सूचना-सेटिंग; संस्करण बदलने पर भी बचा रहता है
const SHELL = ['./', 'manifest.webmanifest', 'icons/icon-192.png', 'icons/icon-512.png', 'icons/favicon.svg', 'icons/rajan.webp', 'icons/rajan-face.webp',
  'fonts/anek-disp-devanagari.woff2', 'fonts/anek-body-devanagari.woff2', 'fonts/anek-bold-devanagari.woff2',
  'fonts/anek-disp-latin.woff2', 'fonts/anek-body-latin.woff2', 'fonts/anek-bold-latin.woff2'];
const url = p => new URL(p, self.registration.scope).href;

self.addEventListener('install', e => {
  e.waitUntil(caches.open(V).then(c => c.addAll(SHELL)).then(() => self.skipWaiting()));
});
self.addEventListener('activate', e => {
  e.waitUntil(caches.keys()
    .then(ks => Promise.all(ks.filter(k => k.startsWith('tr-') && k !== V && k !== DATA).map(k => caches.delete(k))))
    .then(() => self.clients.claim()));
});

// पहले नेटवर्क, विफल/धीमा हो तो सहेजी प्रति
async function netFirst(req, store, key, ms) {
  const c = await caches.open(store);
  const net = fetch(req).then(r => { if (r.ok) c.put(key, r.clone()); return r; });
  net.catch(() => {});
  const old = await c.match(key);
  if (!old) return net;
  try {
    const r = await Promise.race([net, new Promise((_, no) => setTimeout(() => no(new Error('slow')), ms))]);
    if (r.ok) return r;
  } catch (_) {}
  const h = new Headers(old.headers); h.set('x-tr-cache', '1');
  return new Response(await old.blob(), { status: 200, headers: h });
}

self.addEventListener('fetch', e => {
  const r = e.request, u = new URL(r.url);
  if (r.method !== 'GET') return;
  if (u.origin !== location.origin || !u.href.startsWith(self.registration.scope)) return;
  if (u.pathname.endsWith('/data.json')) e.respondWith(netFirst(r, DATA, url('data.json'), 8000));
  else if (u.pathname.includes('/fonts/')) e.respondWith(caches.match(r).then(m => m || fetch(r)));
  else if (r.mode === 'navigate') e.respondWith(netFirst(r, V, url('./'), 4000));
  else e.respondWith(netFirst(r, V, u.origin + u.pathname, 4000));
});

/* पृष्ठभूमि जाँच — ब्राउज़र तय करता है कि कब और चलाए या नहीं */
self.addEventListener('periodicsync', e => { if (e.tag === 'trends') e.waitUntil(check()); });
async function check() {
  const c = await caches.open(DATA), cr = await c.match(url('__cfg'));
  if (!cr) return;
  const cfg = await cr.json();
  if (cfg.notify === 'off') return;
  const r = await fetch(url('data.json'), { cache: 'no-cache' });
  if (!r.ok) return;
  c.put(url('data.json'), r.clone());
  const j = await r.json(), seen = new Set(cfg.seen), fresh = j.p.concat(j.m).filter(i => !seen.has(i.id));
  const nz = s => String(s || '').toLowerCase().replace(/\u093c/g, '');
  const hit = fresh.filter(i => cfg.watch.some(w => nz(i.t + ' ' + i.s + ' ' + i.c).includes(nz(w))));
  const list = cfg.notify === 'watch' ? hit : fresh;
  cfg.seen = j.p.concat(j.m).map(i => i.id);
  await c.put(url('__cfg'), new Response(JSON.stringify(cfg)));
  if (!list.length) return;
  const top = hit[0] || list[0];
  await self.registration.showNotification(hit.length ? 'आपके शब्द पर नई ख़बर' : list.length + ' नए ट्रेंड', {
    body: top.t, tag: 'trends', icon: url('icons/icon-192.png'), data: { id: top.id }, lang: 'hi'
  });
}
self.addEventListener('notificationclick', e => {
  e.notification.close();
  const id = e.notification.data && e.notification.data.id;
  e.waitUntil(self.clients.matchAll({ type: 'window' }).then(cs => {
    const c = cs.find(x => x.url.startsWith(self.registration.scope));
    if (c) { c.postMessage({ open: id }); return c.focus(); }
    return self.clients.openWindow(url(id ? './#t=' + id : './'));
  }));
});
