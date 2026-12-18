/* Service Worker Journal React
 *
 * Стратегии:
 *  - навигация (HTML): сеть → при офлайне кеш → /index.html;
 *  - статика того же происхождения (js/css/иконки/манифест): cache-first,
 *    свежая версия подкачивается в фоне (stale-while-revalidate);
 *  - /api/* и любые кросс-доменные запросы (fs.top-academy.ru, s3) —
 *    ТОЛЬКО сеть: API-ответы не кешируем, чтобы не показывать чужие оценки.
 */
const VERSION = 'journal-v2'
// Filled by the production build. Only public, hashed JS modules are listed.
const parts = {}

async function downloadPart(hash, index) {
  const url = '/assets/' + hash + '-' + index + '.bin'
  for (let attempt = 0; attempt < 6; attempt++) {
    try {
      const res = await fetch(url, { cache: attempt ? 'reload' : 'force-cache', signal: AbortSignal.timeout(8000) })
      if (!res.ok || res.headers.get('content-type')?.includes('text/html')) throw Error(url)
      return await res.arrayBuffer()
    } catch (error) {
      if (attempt === 5) throw error
    }
  }
}

async function loadModule(req, { count, hash }) {
  const cached = await caches.match(req)
  if (cached && cached.headers.get("content-type")?.includes("javascript")) return cached
  const buffers = []
  // Limit in-flight data and keep completed parts while retrying the rest.
  for (let i = 0; i < count; i += 2) {
    buffers.push(...await Promise.all(
      Array.from({ length: Math.min(2, count - i) }, (_, n) => downloadPart(hash, i + n))
    ))
  }
  const blob = new Blob(buffers)
  const digest = await crypto.subtle.digest('SHA-256', await blob.arrayBuffer())
  const actual = Array.from(new Uint8Array(digest), b => b.toString(16).padStart(2, '0')).join('')
  if (actual !== hash) throw Error('Invalid module')
  const stream = blob.stream().pipeThrough(new DecompressionStream('gzip'))
  const response = new Response(stream, { headers: { 'Content-Type': 'text/javascript; charset=utf-8' } })
  await caches.open(VERSION).then(cache => cache.put(req, response.clone())).catch(() => {})
  return response
}

// Do not block activation on optional downloads over a stalled connection.
self.addEventListener('install', event => event.waitUntil(self.skipWaiting()))

self.addEventListener('activate', (event) => {
  event.waitUntil(
    caches
      .keys()
      .then((keys) => Promise.all(keys.filter((k) => k !== VERSION).map((k) => caches.delete(k))))
      .then(() => self.clients.claim())
  )
})

self.addEventListener('fetch', (event) => {
  const req = event.request
  if (req.method !== 'GET') return

  const url = new URL(req.url)

  // API и внешние файловые сервисы — только сеть
  if (url.pathname.startsWith('/api/') || url.origin !== self.location.origin) return

  if (parts[url.pathname] && req.destination === 'script' && self.DecompressionStream) {
    event.respondWith(loadModule(req, parts[url.pathname]).catch(() => fetch(req)))
    return
  }

  // Навигация: сеть, при офлайне — кеш страницы
  if (req.mode === 'navigate') {
    event.respondWith(
      fetch(req)
        .then((res) => {
          const copy = res.clone()
          caches.open(VERSION).then((c) => c.put('/index.html', copy)).catch(() => {})
          return res
        })
        .catch(() => caches.match('/index.html'))
    )
    return
  }

  // Статика: из кеша мгновенно, свежая версия — в фон
  event.respondWith(
    caches.match(req).then((cached) => {
      const network = fetch(req)
        .then((res) => {
          if (res && res.status === 200 && res.type === 'basic') {
            const copy = res.clone()
            caches.open(VERSION).then((c) => c.put(req, copy)).catch(() => {})
          }
          return res
        })
        .catch(() => cached)
      return cached || network
    })
  )
})
