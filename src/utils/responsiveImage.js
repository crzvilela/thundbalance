// How a landing image is drawn: its smaller copies for phones (srcset), its size (no layout jump), its colour / tiny preview while it loads,
// the point that must stay visible when it is cut (focal point), black and white, and the estimated contrast of the text over it.
// Pure functions (responsiveImage.test.js). An image without metadata (an old upload, an external link) is drawn exactly as before.
//
// Where it lives in the landing content:
//   content.imageMeta[<uuid of the file>] = { w, h, v: [[640, url], ...], c: '#rrggbb', q: 'data:...' }   (written when it is uploaded)
//   options of a place: background.{focal, grayscale, alt, decorative} for a section background, `<path>Options` for any other image
//   (sections.x.items.0.imageOptions for sections.x.items.0.image).

const KEY = /\/uploads\/([0-9a-f]{32})\.(?:webp|jpe?g|gif|png)(?:$|[?#])/

/** The uuid of an uploaded file ("/uploads/<uuid>.webp", also with the API address in front), or null. */
export function imageKey(url) {
  const match = KEY.exec(String(url || ''))
  return match ? match[1] : null
}

/** What the editor keeps from the server's answer to an upload (short keys: the content has a size limit). */
export function metaFromUpload(data) {
  if (!data || !data.width) return null
  const meta = { w: data.width, h: data.height, v: (data.variants || []).map(item => [item.width, item.url]) }
  if (data.color) meta.c = data.color
  if (data.lqip && data.lqip.length <= 480) meta.q = data.lqip
  return meta
}

export const metaOf = (content, url) => {
  const key = imageKey(url)
  return key ? content?.imageMeta?.[key] || null : null
}

/** The `srcset` of an image with copies: each copy and the image itself with their widths. Empty when there are no copies. */
export function srcSetOf(url, meta, resolve = (value) => value) {
  if (!meta?.v?.length || !url) return undefined
  return [...meta.v.map(([width, copy]) => `${resolve(copy)} ${width}w`), `${resolve(url)} ${meta.w}w`].join(', ')
}

const clampPercent = (value) => Math.min(100, Math.max(0, Math.round(Number(value) || 0)))

/** "x% y%" from the focal point (percentages), or the fallback ("center", the old position keyword). */
export function focalPosition(options, fallback = 'center') {
  const focal = options?.focal
  if (!focal || !Number.isFinite(Number(focal.x)) || !Number.isFinite(Number(focal.y))) return fallback
  return `${clampPercent(focal.x)}% ${clampPercent(focal.y)}%`
}

export const focalFromClick = (x, y, width, height) => ({ x: clampPercent((x / width) * 100), y: clampPercent((y / height) * 100) })

/** The attributes of the <img>: only what the image has; an old image keeps exactly its old attributes. */
export function imageAttributes({ url, meta, options, sizes = '100vw', fallbackPosition, resolve }) {
  const attributes = {}
  const style = {}
  const srcSet = srcSetOf(url, meta, resolve)
  if (srcSet) { attributes.srcSet = srcSet; attributes.sizes = sizes }
  if (meta?.w && meta?.h) { attributes.width = meta.w; attributes.height = meta.h }
  if (meta?.c) style.backgroundColor = meta.c
  if (meta?.q) { style.backgroundImage = `url("${meta.q}")`; style.backgroundSize = 'cover'; style.backgroundPosition = focalPosition(options, fallbackPosition || 'center') }
  if (options?.focal) style.objectPosition = focalPosition(options)
  else if (fallbackPosition) style.objectPosition = fallbackPosition
  if (options?.grayscale) style.filter = 'grayscale(1)'
  return { attributes, style }
}

/** The text alternative: nothing for a decorative image, else the text the admin wrote (or the one the page gives). */
export function altOf(options, fallback = '') {
  if (options?.decorative) return ''
  return String(options?.alt || fallback || '').slice(0, 200)
}

/** The content without the metadata of images that nothing mentions any more (a replaced or removed image). */
export function pruneImageMeta(content) {
  if (!content?.imageMeta) return content
  const { imageMeta, ...rest } = content
  const text = JSON.stringify(rest)
  const kept = Object.fromEntries(Object.entries(imageMeta).filter(([key]) => text.includes(key)))
  return { ...rest, imageMeta: kept }
}

// ---------------------------------------------------------------------------------------------- contrast (WCAG)
function channels(hex) {
  const value = String(hex || '').replace('#', '')
  const full = value.length === 3 ? value.split('').map(c => c + c).join('') : value
  if (!/^[0-9a-f]{6}$/i.test(full)) return null
  return [0, 2, 4].map(i => parseInt(full.slice(i, i + 2), 16))
}

function luminance(rgb) {
  const [r, g, b] = rgb.map(v => {
    const s = v / 255
    return s <= 0.03928 ? s / 12.92 : ((s + 0.055) / 1.055) ** 2.4
  })
  return 0.2126 * r + 0.7152 * g + 0.0722 * b
}

export function contrastRatio(a, b) {
  const one = channels(a)
  const two = channels(b)
  if (!one || !two) return null
  const [light, dark] = [luminance(one), luminance(two)].sort((x, y) => y - x)
  return (light + 0.05) / (dark + 0.05)
}

/**
 * The contrast of the text over the image (its average colour) with the darkening on top. The overlay of the sections is a gradient whose
 * lightest part is 75% of the chosen opacity: that part is used (the worst case). null when the colour of the image is not known.
 */
export function textContrastOver({ imageColor, overlayColor = '#000000', overlayOpacity = 0, textColor = '#ffffff' }) {
  const image = channels(imageColor)
  const overlay = channels(overlayColor) || [0, 0, 0]
  if (!image) return null
  const alpha = Math.min(1, Math.max(0, Number(overlayOpacity) || 0)) * 0.75
  const mixed = image.map((value, i) => Math.round(overlay[i] * alpha + value * (1 - alpha)))
  return contrastRatio(`#${mixed.map(v => v.toString(16).padStart(2, '0')).join('')}`, textColor)
}

export const AA_TEXT = 4.5
