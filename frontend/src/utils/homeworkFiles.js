// Сервер принимает одно поле file. Не меняем одиночное вложение.
export async function homeworkAttachment(files) {
  if (files.length < 2) return files[0] ?? ''

  const { Zip, ZipDeflate } = await import('fflate')
  const names = new Set()
  const chunks = []
  let size = 0
  const zip = new Zip((error, chunk) => {
    if (error) throw error
    size += chunk.length
    if (size >= 0xffffffff) throw new RangeError('ZIP32 size limit')
    chunks.push(chunk)
  })

  if (files.length >= 65535) throw new RangeError('ZIP32 entry limit')
  for (const file of files) {
    if (file.size >= 0xffffffff) throw new RangeError('ZIP32 entry size limit')
    const name = uniqueName(file.name, names)
    const entry = new ZipDeflate(name, { level: 1 })
    zip.add(entry)
    // Читаем по частям, чтобы не держать в памяти все исходные файлы.
    const step = 256 * 1024
    for (let offset = 0; offset < file.size; offset += step) {
      const buffer = await file.slice(offset, offset + step).arrayBuffer()
      entry.push(new Uint8Array(buffer))
    }
    entry.push(new Uint8Array(), true)
  }
  zip.end()
  return new File(chunks, 'homework.zip', { type: 'application/zip' })
}

function uniqueName(original, names) {
  const name = original.normalize().replace(/[\\/:*?"<>|\x00-\x1f]/g, '_').replace(/[. ]+$/, '') || 'file'
  const dot = name.lastIndexOf('.')
  const base = dot > 0 ? name.slice(0, dot) : name
  const ext = dot > 0 ? name.slice(dot) : ''
  let candidate = name
  for (let n = 2; names.has(candidate.toLowerCase()); n++) {
    candidate = `${base} (${n})${ext}`
  }
  names.add(candidate.toLowerCase())
  return candidate
}
