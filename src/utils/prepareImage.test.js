import test from 'node:test'
import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import { MB, QUALITIES, SLOTS, compress, fitWithin, formatBytes, isAnimatedGif, prepare, sniff } from './prepareImageCore.js'

const JPEG = new Uint8Array([0xff, 0xd8, 0xff, 0xe0, 0, 0])
const PNG = new Uint8Array([0x89, 0x50, 0x4e, 0x47, 13, 10, 26, 10])
const bytesOf = (text) => new Uint8Array([...text].map(c => c.charCodeAt(0)))
const file = (size, type = 'image/jpeg') => ({ size, type })
// a fake picture: the weight of what comes out grows with the pixels and the quality
const picture = (width, height, perPixel = 0.4) => ({ width, height, encode: async (w, h, q) => ({ size: Math.round(w * h * q * perPixel), type: 'image/webp' }) })
const reading = (head, decoded) => ({ read: async () => head, decode: async () => { if (!decoded) throw new Error('can not read'); return decoded } })

test('a big photo is shrunk to the size of its place and under the target weight', async () => {
  const out = await prepare(file(8.2 * MB), 'background', reading(JPEG, picture(6000, 4000)))
  assert.equal(out.originalBytes, 8.2 * MB)
  assert.ok(out.bytes <= SLOTS.background.target, String(out.bytes))
  assert.ok(Math.max(out.width, out.height) <= 2560)
  assert.ok(Math.abs(out.width / out.height - 1.5) < 0.01, 'the proportion is kept')
  const card = await prepare(file(8 * MB), 'card', reading(JPEG, picture(4000, 3000)))
  assert.ok(Math.max(card.width, card.height) <= 1200 && card.bytes <= SLOTS.card.target)
})

test('the quality goes down first, the size only after, and never under the minimum quality', async () => {
  const tried = []
  await compress({ width: 4000, height: 3000 }, 'card', async (w, h, q) => { tried.push([w, q]); return { size: w * h * q } })
  assert.deepEqual(tried.slice(0, QUALITIES.length).map(item => item[1]), QUALITIES)
  assert.ok(tried.every(([, q]) => q >= 0.6))
  assert.ok(tried.at(-1)[0] < 1200)
})

test('the picture is never made bigger, and a light one is sent as it is', async () => {
  assert.deepEqual(fitWithin(300, 200, 2560), { width: 300, height: 200 })
  const small = file(10 * 1024)
  const out = await prepare(small, 'card', reading(JPEG, picture(300, 200)))
  assert.equal(out.blob, small)
})

test('SVG, unknown files and a big animated GIF are refused; a small animated GIF goes as it is', async () => {
  for (const head of [bytesOf('<svg xmlns="x"></svg>'), bytesOf('<?xml version="1.0"?><svg/>'), bytesOf('hello world!')]) {
    await assert.rejects(prepare(file(1000), 'card', reading(head, picture(10, 10))), { code: 'format' })
  }
  const gif = new Uint8Array([...bytesOf('GIF89a'), 0x21, 0xf9, 0x04, 0, 0, 0x21, 0xf9, 0x04, 0])
  assert.equal(isAnimatedGif(gif), true)
  assert.equal(isAnimatedGif(gif.slice(0, 11)), false)
  await assert.rejects(prepare(file(3 * MB, 'image/gif'), 'card', reading(gif, null)), { code: 'gif' })
  const small = file(MB, 'image/gif')
  assert.equal((await prepare(small, 'card', reading(gif, null))).blob, small)
})

test('when the browser can not shrink it: the original if the server takes it, else a clear error', async () => {
  const original = file(9 * MB)
  assert.equal((await prepare(original, 'card', reading(JPEG, null))).blob, original)
  await assert.rejects(prepare(file(20 * MB), 'card', reading(PNG, null)), { code: 'shrink' })
  const heic = new Uint8Array([0, 0, 0, 24, ...bytesOf('ftypheic')])
  assert.equal(sniff(heic), 'heic')
  await assert.rejects(prepare(file(2 * MB, 'image/heic'), 'card', reading(heic, null)), { code: 'format' })
  const converted = await prepare(file(2 * MB, 'image/heic'), 'card', reading(heic, picture(3000, 2000)))      // an iPhone can read it
  assert.ok(converted.bytes < 2 * MB)
})

test('orientation and transparency: the browser is asked to apply the camera turn and PNG is used when WebP is missing', () => {
  const source = readFileSync(new URL('./prepareImage.js', import.meta.url), 'utf8')
  assert.match(source, /createImageBitmap\(file, \{ imageOrientation: 'from-image' \}\)/)
  assert.match(source, /transparent \? 'image\/png' : 'image\/jpeg'/)
})

test('a picture far too heavy is made smaller at once instead of trying every quality, and a huge one in pixels is refused', async () => {
  let tries = 0
  await compress({ width: 5000, height: 3500 }, 'background', async (w, h, q) => { tries += 1; return { size: w * h * q * 3 } })
  assert.ok(tries <= 12, String(tries))
  await assert.rejects(prepare(file(MB), 'background', reading(PNG, picture(20000, 20000))), { code: 'shrink' })
  const fiftyMp = await prepare(file(12 * MB), 'background', reading(JPEG, picture(8160, 6120)))
  assert.ok(fiftyMp.width <= 2560)
})

test('sizes are written the way each language writes them', () => {
  assert.equal(formatBytes(8.2 * MB, 'es'), '8,2 MB')
  assert.equal(formatBytes(8.2 * MB, 'en'), '8.2 MB')
  assert.equal(formatBytes(640 * 1024, 'es'), '640 KB')
})
