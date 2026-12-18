import { writeFile } from 'node:fs/promises'

// Keep old bookmarks working after switching from BrowserRouter to HashRouter.
await writeFile('pages-dist/404.html', `<!doctype html><meta charset="utf-8">
<script>
  location.replace('/#' + location.pathname + location.search)
</script><a href="/">Открыть журнал</a>`)

// Retire the Cloudflare build's root service worker without touching user data.
await writeFile('pages-dist/sw.js', `
self.addEventListener('install', event => event.waitUntil(self.skipWaiting()))
self.addEventListener('activate', event => event.waitUntil((async () => {
  await self.clients.claim()
  await self.registration.unregister()
})()))
`)
await writeFile('pages-dist/.nojekyll', '')
await writeFile('pages-dist/CNAME', 'newjournal.ru\n')
