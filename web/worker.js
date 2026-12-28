/** Keeps a copy of the page itself, so the app on the phone opens even when the hub is away. Never keeps data. */
const NAME = 'control-hub-5';
const SHELL = ['/', '/style.css', '/sheet.css', '/app.js', '/kit.js', '/apps.js', '/pages.js', '/memory.js', '/detail.js', '/more.js', '/phone.js', '/icon-180.png'];

self.addEventListener('install', (event) => event.waitUntil(caches.open(NAME).then((c) => c.addAll(SHELL)).then(() => self.skipWaiting())));
self.addEventListener('activate', (event) => event.waitUntil(caches.keys()
  .then((names) => Promise.all(names.filter((n) => n !== NAME).map((n) => caches.delete(n)))).then(() => self.clients.claim())));
self.addEventListener('fetch', (event) => {
  const { pathname } = new URL(event.request.url);
  if (event.request.method !== 'GET' || !SHELL.includes(pathname)) return;
  event.respondWith(fetch(event.request).then((answer) => {
    if (answer.ok) { const copy = answer.clone(); caches.open(NAME).then((c) => c.put(pathname, copy)); }
    return answer;
  }).catch(() => caches.match(pathname)));
});

self.addEventListener('push', (event) => {
  let message = {};
  try { message = event.data.json(); } catch { /* a message without readable text still has to be shown */ }
  event.waitUntil(self.registration.showNotification(message.title || 'Control Hub', { body: message.text || '', icon: '/icon-180.png', data: { page: message.page || 'apps' } }));
});
self.addEventListener('notificationclick', (event) => {
  event.notification.close();
  const { page } = event.notification.data;
  event.waitUntil(self.clients.matchAll({ type: 'window' }).then((open) => {
    if (!open.length) return self.clients.openWindow(`/#${page}`);
    open[0].postMessage({ page });
    return open[0].focus();
  }));
});
