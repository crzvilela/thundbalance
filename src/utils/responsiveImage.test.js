import test from 'node:test'
import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import { AA_TEXT, altOf, contrastRatio, focalFromClick, focalPosition, imageAttributes, imageKey, metaFromUpload, metaOf, pruneImageMeta, srcSetOf, textContrastOver } from './responsiveImage.js'

const UUID = '0123456789abcdef0123456789abcdef'
const URL = `https://api.example.test/uploads/${UUID}.webp`
const answer = {
  url: `/uploads/${UUID}.webp`, width: 2560, height: 1440, color: '#334455', lqip: 'data:image/webp;base64,AAAA',
  variants: [{ width: 640, url: `/uploads/${UUID}-640.webp` }, { width: 1024, url: `/uploads/${UUID}-1024.webp` }, { width: 1600, url: `/uploads/${UUID}-1600.webp` }]
}
const meta = metaFromUpload(answer)

test('the metadata of an upload is short and found again by the uuid of the file, whatever address is in front', () => {
  assert.deepEqual(meta, { w: 2560, h: 1440, v: [[640, answer.variants[0].url], [1024, answer.variants[1].url], [1600, answer.variants[2].url]], c: '#334455', q: 'data:image/webp;base64,AAAA' })
  assert.equal(imageKey(URL), UUID)
  assert.equal(imageKey(`/uploads/${UUID}.jpg`), UUID)
  assert.equal(imageKey('/site-images/hero.jpg'), null)
  assert.equal(metaOf({ imageMeta: { [UUID]: meta } }, URL), meta)
  assert.equal(metaFromUpload({ url: '/x' }), null)
  assert.equal(metaFromUpload({ ...answer, lqip: 'x'.repeat(600) }).q, undefined)          // never over the size the content allows
})

test('the phone gets a small copy: srcset with every width, sizes, and width / height against layout jumps', () => {
  const resolve = (path) => `https://api.example.test${path}`
  assert.equal(srcSetOf(answer.url, meta, resolve), `${resolve(answer.variants[0].url)} 640w, ${resolve(answer.variants[1].url)} 1024w, ${resolve(answer.variants[2].url)} 1600w, ${resolve(answer.url)} 2560w`)
  const { attributes, style } = imageAttributes({ url: answer.url, meta, sizes: '100vw', resolve })
  assert.equal(attributes.sizes, '100vw')
  assert.deepEqual([attributes.width, attributes.height], [2560, 1440])
  assert.equal(style.backgroundColor, '#334455')
  assert.match(style.backgroundImage, /^url\("data:image\/webp/)
})

test('an old image without metadata keeps exactly its old attributes', () => {
  const { attributes, style } = imageAttributes({ url: '/uploads/old.jpg', meta: null, fallbackPosition: 'top' })
  assert.deepEqual(attributes, {})
  assert.deepEqual(style, { objectPosition: 'top' })
  assert.deepEqual(imageAttributes({ url: '/uploads/old.jpg', meta: null }), { attributes: {}, style: {} })
})

test('the focal point becomes object-position and black and white is a filter, only when switched on', () => {
  assert.equal(focalPosition({ focal: { x: 20, y: 75 } }), '20% 75%')
  assert.equal(focalPosition({}, 'bottom'), 'bottom')
  assert.equal(focalPosition({ focal: { x: 140, y: -3 } }), '100% 0%')
  assert.deepEqual(focalFromClick(50, 30, 200, 100), { x: 25, y: 30 })
  assert.equal(imageAttributes({ url: answer.url, meta, options: { focal: { x: 10, y: 90 } } }).style.objectPosition, '10% 90%')
  assert.equal(imageAttributes({ url: answer.url, meta, options: { grayscale: true } }).style.filter, 'grayscale(1)')
  assert.equal(imageAttributes({ url: answer.url, meta, options: {} }).style.filter, undefined)
})

test('the text alternative: empty for a decorative image', () => {
  assert.equal(altOf({ alt: 'Entrenamiento', decorative: true }), '')
  assert.equal(altOf({ alt: 'Entrenamiento' }), 'Entrenamiento')
  assert.equal(altOf(null, 'Logo'), 'Logo')
})

test('the contrast of white text: a light image warns, the darkening fixes it', () => {
  assert.ok(Math.abs(contrastRatio('#ffffff', '#000000') - 21) < 0.01)
  const light = textContrastOver({ imageColor: '#e8e8e8', overlayOpacity: 0 })
  assert.ok(light < AA_TEXT)
  assert.ok(textContrastOver({ imageColor: '#e8e8e8', overlayOpacity: 0.8 }) >= AA_TEXT)
  assert.ok(textContrastOver({ imageColor: '#202020' }) >= AA_TEXT)
  assert.equal(textContrastOver({ imageColor: null }), null)
})

test('the metadata of an image nothing uses any more is dropped when the content is saved', () => {
  const other = 'fedcba9876543210fedcba9876543210'
  const content = { sections: { hero: { background: { image: URL } } }, imageMeta: { [UUID]: meta, [other]: { w: 1, h: 1, v: [] } } }
  assert.deepEqual(Object.keys(pruneImageMeta(content).imageMeta), [UUID])
  assert.equal(pruneImageMeta({ a: 1 }).imageMeta, undefined)
})

test('the testimonials use the copies of an upload too, and keep the old drawing for old photos', () => {
  const source = readFileSync(new globalThis.URL('../components/Testimonials.jsx', import.meta.url), 'utf8')
  assert.match(source, /metaOf\(content, item\.url\)/)
  assert.match(source, /if \(!meta\) return <OptimizedPicture/)
  assert.match(source, /\{\.\.\.responsive\.attributes\}/)
})
