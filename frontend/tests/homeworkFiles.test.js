import test from 'node:test'
import assert from 'node:assert/strict'
import { File } from 'node:buffer'
import { unzipSync } from 'fflate'
import { homeworkAttachment } from '../src/utils/homeworkFiles.js'

test('text only and a single file keep the original upload format', async () => {
  const file = new File(['report'], 'report.pdf')
  assert.equal(await homeworkAttachment([]), '')
  assert.equal(await homeworkAttachment([file]), file)
})

test('two files produce one ZIP with intact binary content across chunks', async () => {
  const bytes = Uint8Array.from({ length: 600001 }, (_, i) => i % 251)
  const archive = await homeworkAttachment([
    new File([bytes], 'макет.bin'),
    new File([], 'empty.md'),
  ])
  assert.equal(archive.name, 'homework.zip')
  assert.equal(archive.type, 'application/zip')
  const entries = unzipSync(new Uint8Array(await archive.arrayBuffer()))
  assert.deepEqual(entries['макет.bin'], bytes)
  assert.equal(entries['empty.md'].length, 0)
})

test('duplicate filenames never overwrite the generated answer or other files', async () => {
  const archive = await homeworkAttachment([
    new File(['answer'], 'hw.md'),
    new File(['first'], 'hw (2).md'),
    new File(['second'], 'HW.md'),
  ])
  const entries = unzipSync(new Uint8Array(await archive.arrayBuffer()))
  assert.equal(new TextDecoder().decode(entries['hw.md']), 'answer')
  assert.equal(new TextDecoder().decode(entries['hw (2).md']), 'first')
  assert.equal(new TextDecoder().decode(entries['HW (3).md']), 'second')
})
