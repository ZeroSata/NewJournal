import { gzipSync } from 'node:zlib'
import { createHash } from 'node:crypto'
import { readFile, writeFile } from 'node:fs/promises'
import { join } from 'node:path'

// Keep ordinary modules for browsers without service workers and for rollback.
export function smallDownloads() {
  const limit = 12 * 1024
  return {
    name: 'small-downloads',
    apply: (_, env) => env.command === 'build' && env.mode === 'production',
    async writeBundle({ dir }, bundle) {
      const manifest = {}
      for (const file of Object.values(bundle)) {
        if (file.type !== 'chunk') continue
        const path = join(dir, file.fileName)
        const data = gzipSync(await readFile(path))
        if (data.length <= limit) continue
        const hash = createHash('sha256').update(data).digest('hex')
        const count = Math.ceil(data.length / limit)
        manifest['/' + file.fileName] = { count, hash }
        for (let i = 0; i < count; i++) {
          await writeFile(join(dir, 'assets', hash + '-' + i + '.bin'),
            data.subarray(i * limit, (i + 1) * limit))
        }
      }
      const worker = join(dir, 'sw.js')
      const source = await readFile(worker, 'utf8')
      await writeFile(worker, source.replace('const parts = {}', 'const parts = ' + JSON.stringify(manifest)))
    },
    transformIndexHtml(html, { chunk }) {
      const entry = chunk.fileName
      const tag = /<script type="module"[^>]+src="[^"]+"[^>]*><\/script>/
      if (!html.match(tag)?.[0].includes(entry)) throw new Error('Missing Vite entry')
      return html.replace(tag, `<script type="module">
        async function prepare() {
          const sw = navigator.serviceWorker
          if (!sw || !window.DecompressionStream) return
          const registration = await sw.register('/sw.js?v=3')
          const next = registration.installing || registration.waiting
          if (next && sw.controller && next.state !== 'activated') {
            await new Promise(resolve => next.addEventListener('statechange', () => {
              if (next.state === 'activated' || next.state === 'redundant') resolve()
            }))
          }
          await sw.ready
          if (!sw.controller) await new Promise(resolve =>
            sw.addEventListener('controllerchange', resolve, { once: true }))
        }
        const root = document.getElementById('root')
        root.textContent = 'Загрузка журнала…'
        const timer = setTimeout(() => {
          if (root.childElementCount === 0) root.textContent = 'Загрузка затянулась. Обновите страницу.'
        }, 15000)
        await Promise.race([prepare().catch(() => {}), new Promise(r => setTimeout(r, 15000))])
        try {
          await import('/${entry}')
        } catch {
          root.textContent = 'Не удалось загрузить журнал. Проверьте соединение и обновите страницу.'
        } finally {
          clearTimeout(timer)
        }
      </script>`)
    },
  }
}
