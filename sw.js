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

/* सूचनाएँ। दो रास्ते: (1) वेब पुश — GitHub का रन पूरा होते ही, ऐप बंद हो तब भी; (2) periodicsync — पुश न जुड़ा हो तो ब्राउज़र जब चलाए */
const nz = s => String(s || '').toLowerCase().replace(/\u093c/g, '');
async function conf() {
  const c = await caches.open(DATA), r = await c.match(url('__cfg'));
  return Object.assign({ notify: 'all', acct: '', watch: [], seen: [] }, r ? await r.json() : {});
}
async function notice(items, total, cfg) {
  const L = items.filter(i => !cfg.acct || i.m === cfg.acct);
  const hit = L.filter(i => cfg.watch.some(w => nz(i.t + ' ' + i.c).includes(nz(w)))), quiet = cfg.notify === 'watch' && !hit.length;
  if (!L.length) { L.push(...items.slice(0, 1)); total = 1; }
  const top = hit.concat(L.filter(i => !hit.includes(i))), n = Math.max(total, L.length);
  if (self.navigator.setAppBadge) self.navigator.setAppBadge(n).catch(() => {});
  return self.registration.showNotification(hit.length ? 'अलर्ट: ' + hit[0].t : n > 1 ? n + ' नए ट्रेंड' : top[0].t, {
    body: hit.length || n < 2 ? top.slice(1, 4).map(i => '• ' + i.t).join('\n') || top[0].c : top.slice(0, 4).map(i => '• ' + i.t).join('\n'),
    tag: 'trends', renotify: !quiet, silent: quiet || cfg.notify === 'off', lang: 'hi', timestamp: Date.now(),
    icon: url('icons/icon-192.png'), badge: url('icons/badge-96.png'),
    data: { id: top[0].id, ids: top.map(i => i.id) },
    actions: [{ action: 'top', title: 'पहली ख़बर खोलें' }, { action: 'all', title: 'सभी नए देखें' }]
  });
}
self.addEventListener('push', e => e.waitUntil((async () => {
  let j = {}; try { j = e.data.json(); } catch (_) {}
  const items = Array.isArray(j.i) ? j.i : [], cfg = await conf();
  const cs = await self.clients.matchAll({ type: 'window' });
  cs.forEach(c => c.postMessage({ refresh: 1 }));       // खुला पेज तुरंत ताज़ा हो जाए
  try {                                                  // बंद ऐप भी अगली बार ताज़ा डेटा से खुले
    const r = await fetch(url('data.json'), { cache: 'no-cache' });
    if (r.ok) await (await caches.open(DATA)).put(url('data.json'), r);
  } catch (_) {}
  if (j.test) return self.registration.showNotification('सूचनाएँ चालू हैं', {
    body: 'यह जाँच-सूचना है। अब नया ट्रेंड आते ही यहाँ दिखेगा, ऐप बंद हो तब भी।' + (items.length ? '\nअभी नया: ' + items[0].t : ''),
    tag: 'test', lang: 'hi', icon: url('icons/icon-192.png'), badge: url('icons/badge-96.png'), data: { ids: items.map(i => i.id) }
  });
  if (!items.length) return self.registration.showNotification('ट्रेंड रडार अपडेट हुआ', { tag: 'trends', silent: true, lang: 'hi', icon: url('icons/icon-192.png'), badge: url('icons/badge-96.png') });
  const total = cfg.acct ? j[cfg.acct] : (j.p || 0) + (j.m || 0);
  return notice(items, total || 0, cfg);
})()));
self.addEventListener('periodicsync', e => { if (e.tag === 'trends') e.waitUntil(check()); });
async function check() {
  if (self.registration.pushManager && await self.registration.pushManager.getSubscription() && (await conf()).push) return;
  const c = await caches.open(DATA), cfg = await conf();
  if (cfg.notify === 'off' || !cfg.seen.length) return;
  const r = await fetch(url('data.json'), { cache: 'no-cache' });
  if (!r.ok) return;
  c.put(url('data.json'), r.clone());
  const j = await r.json(), seen = new Set(cfg.seen), all = j.p.map(i => ({ ...i, m: 'p' })).concat(j.m.map(i => ({ ...i, m: 'm' })));
  const fresh = all.filter(i => !seen.has(i.id) && (!cfg.acct || i.m === cfg.acct));
  cfg.seen = all.map(i => i.id);
  await c.put(url('__cfg'), new Response(JSON.stringify(cfg)));
  const list = cfg.notify === 'watch' ? fresh.filter(i => cfg.watch.some(w => nz(i.t + ' ' + i.c).includes(nz(w)))) : fresh;
  if (list.length) await notice(list, list.length, cfg);
}
self.addEventListener('notificationclick', e => {
  e.notification.close();
  const d = e.notification.data || {}, one = d.id && (e.action === 'top' || !(d.ids && d.ids.length > 1)), ids = (d.ids || []).slice(0, 20);
  const msg = one ? { open: d.id } : { fresh: ids }, to = one ? './#t=' + d.id : ids.length ? './#n=' + ids.join(',') : './';
  if (self.navigator.clearAppBadge) self.navigator.clearAppBadge().catch(() => {});
  e.waitUntil(self.clients.matchAll({ type: 'window' }).then(async cs => {
    const c = cs.find(x => x.url.startsWith(self.registration.scope));
    if (c) { try { await c.focus(); } catch (_) {} c.postMessage(msg); return; }
    return self.clients.openWindow(url(to));
  }));
});
