// Shrinks a photo in the browser before it is sent: the decisions (pure, tested in prepareImage.test.js). The browser part (reading the
// picture, drawing it, encoding it) is in prepareImage.js. The server checks and processes everything again (backend/images.py).

export const MB = 1024 * 1024
export const MAX_SEND_BYTES = 15 * MB                  // what the server accepts
export const MAX_GIF_BYTES = 2 * MB
export const MAX_PIXELS = 60_000_000             // the same limit as the server: a 48 / 50 MP phone photo passes, 20000 x 20000 does not
// where the image goes -> longest side and target weight (the same as backend/images.py)
export const SLOTS = {
  background: { side: 2560, target: 900 * 1024 },
  card: { side: 1200, target: 400 * 1024 },
  logo: { side: 800, target: 200 * 1024 },
  avatar: { side: 800, target: 200 * 1024 }
}
export const QUALITIES = [0.84, 0.78, 0.72, 0.66, 0.6]     // never below this: a smaller picture looks better than a blurry one
const MIN_SIDE = 640

export class PrepareError extends Error {
  constructor(code) {                                   // 'format' | 'gif' | 'shrink'
    super(code)
    this.name = 'PrepareError'
    this.code = code
  }
}

/** What the first bytes say the file is: 'jpeg' | 'png' | 'webp' | 'gif' | 'heic' | 'svg' | '' (the name is not trusted). */
export function sniff(bytes) {
  const ascii = (from, to) => String.fromCharCode(...bytes.slice(from, to))
  if (bytes[0] === 0xff && bytes[1] === 0xd8 && bytes[2] === 0xff) return 'jpeg'
  if (bytes[0] === 0x89 && ascii(1, 4) === 'PNG') return 'png'
  if (ascii(0, 4) === 'RIFF' && ascii(8, 12) === 'WEBP') return 'webp'
  if (ascii(0, 4) === 'GIF8') return 'gif'
  if (ascii(4, 8) === 'ftyp' && /^(heic|heix|hevc|mif1|msf1|heim|heis)/.test(ascii(8, 12))) return 'heic'
  if (/^(<\?xml|<svg|<!DOCTYPE svg)/i.test(ascii(0, 32).replace(/^\uFEFF|^\s+/, ''))) return 'svg'
  return ''
}

/** More than one picture in a GIF: counts the "graphic control extension" blocks. */
export function isAnimatedGif(bytes) {
  let frames = 0
  for (let i = 0; i < bytes.length - 3; i += 1) {
    if (bytes[i] === 0x21 && bytes[i + 1] === 0xf9 && bytes[i + 2] === 0x04) {
      frames += 1
      if (frames > 1) return true
    }
  }
  return false
}

export function fitWithin(width, height, side) {
  const scale = Math.min(1, side / Math.max(width, height))      // never bigger than the original
  return { width: Math.max(1, Math.round(width * scale)), height: Math.max(1, Math.round(height * scale)) }
}

/** "8,2 MB" / "640 KB" in the language of the panel. */
export function formatBytes(bytes, language = 'es') {
  const locale = language === 'en' ? 'en-GB' : 'es-ES'
  if (bytes >= MB) return `${new Intl.NumberFormat(locale, { maximumFractionDigits: 1 }).format(bytes / MB)} MB`
  return `${Math.max(1, Math.round(bytes / 1024))} KB`
}

/** Tries the qualities from the best down; if even the last is too heavy, a smaller picture. `encode(width, height, quality)` -> Blob. */
export async function compress(size, slot, encode) {
  const { side, target } = SLOTS[slot] || SLOTS.card
  let { width, height } = fitWithin(size.width, size.height, side)
  for (;;) {
    let blob = null
    for (const quality of QUALITIES) {
      blob = await encode(width, height, quality)
      if (!blob) throw new PrepareError('shrink')
      if (blob.size <= target) return { blob, width, height }
      // far too heavy even at the best quality: a smaller picture straight away instead of trying every quality (much faster)
      if (quality === QUALITIES[0] && blob.size > target * 2.5 && Math.max(width, height) > MIN_SIDE) break
    }
    if (Math.max(width, height) <= MIN_SIDE) return { blob, width, height }
    const factor = Math.max(0.5, Math.min(0.85, Math.sqrt((target * 1.1) / blob.size)))
    width = Math.max(1, Math.round(width * factor))
    height = Math.max(1, Math.round(height * factor))
  }
}

/**
 * The file to send. `read(file)` -> bytes; `decode(file)` -> { width, height, encode, close } with the picture already turned the way
 * the camera meant. When the browser can not read or shrink a JPG / PNG / WebP, the original goes as it is if the server accepts its weight.
 */
export async function prepare(file, slot, { read, decode }) {
  const bytes = await read(file)
  const kind = sniff(bytes)
  const result = (blob, extra = {}) => ({ blob, originalBytes: file.size, bytes: blob.size, ...extra })
  const original = (reason) => {
    if (['jpeg', 'png', 'webp'].includes(kind) && file.size <= MAX_SEND_BYTES) return result(file)
    throw new PrepareError(reason)
  }
  if (!kind || kind === 'svg') throw new PrepareError('format')
  if (kind === 'gif' && isAnimatedGif(bytes)) {
    if (file.size > MAX_GIF_BYTES) throw new PrepareError('gif')
    return result(file)
  }
  let picture
  try {
    picture = await decode(file)
  } catch {
    return original(kind === 'heic' ? 'format' : 'shrink')     // HEIC: only some browsers (iPhone) can read it
  }
  if (picture.width * picture.height > MAX_PIXELS) {
    picture.close?.()
    throw new PrepareError('shrink')
  }
  try {
    const { blob, width, height } = await compress(picture, slot, picture.encode)
    // a picture that was already light and small is not made heavier (the server removes its metadata anyway)
    if (blob.size >= file.size && ['jpeg', 'png', 'webp'].includes(kind) && Math.max(picture.width, picture.height) <= (SLOTS[slot] || SLOTS.card).side) {
      return result(file, { width: picture.width, height: picture.height })
    }
    return result(blob, { width, height })
  } catch {
    return original('shrink')
  } finally {
    picture.close?.()
  }
}
