// prepareImage(file, { slot }): the browser's side of prepareImageCore.js. The picture is read with the orientation of the camera applied,
// drawn on a canvas at the size of the place it goes to and saved as WebP (JPEG, or PNG to keep transparency, where WebP is not supported).
// Drawing it again also drops its metadata.
import { prepare } from './prepareImageCore'

const toBlob = (canvas, type, quality) => new Promise(resolve => canvas.toBlob(resolve, type, quality))

function hasTransparency(bitmap) {
  const probe = document.createElement('canvas')
  probe.width = 64
  probe.height = 64
  const context = probe.getContext('2d', { willReadFrequently: true })
  context.drawImage(bitmap, 0, 0, 64, 64)
  const { data } = context.getImageData(0, 0, 64, 64)
  for (let i = 3; i < data.length; i += 4) if (data[i] < 250) return true
  return false
}

async function decode(file) {
  const bitmap = await createImageBitmap(file, { imageOrientation: 'from-image' })
  let transparent = null
  const encode = async (width, height, quality) => {
    const canvas = document.createElement('canvas')
    canvas.width = width
    canvas.height = height
    const context = canvas.getContext('2d')
    context.imageSmoothingQuality = 'high'
    context.drawImage(bitmap, 0, 0, width, height)
    const webp = await toBlob(canvas, 'image/webp', quality)
    if (webp && webp.type === 'image/webp') return webp
    if (transparent === null) transparent = hasTransparency(bitmap)
    return toBlob(canvas, transparent ? 'image/png' : 'image/jpeg', quality)
  }
  return { width: bitmap.width, height: bitmap.height, encode, close: () => bitmap.close?.() }
}

// the first part of the file is enough to know what it is; a GIF is read whole to know if it moves (only up to the size we keep)
const read = async (file) => new Uint8Array(await file.slice(0, file.type === 'image/gif' ? 3 * 1024 * 1024 : 64).arrayBuffer())

export const prepareImage = (file, { slot = 'card' } = {}) => prepare(file, slot, { read, decode })
