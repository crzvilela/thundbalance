// Sends an image to the server with a progress bar that can be cancelled (XMLHttpRequest: fetch has no upload progress). If the free server
// is asleep or busy (network failure, 502, 503, 504) it is tried ONCE more. Errors carry a code the panel translates, never a server text.

export class UploadError extends Error {
  constructor(code) {             // 'format' | 'gif' | 'shrink' | 'session' | 'network' | 'cancelled'
    super(code)
    this.name = 'UploadError'
    this.code = code
  }
}

const VIDEO_STATUS = { 413: 'video_large', 415: 'video_format' }
const SERVER_CODES = { unsupported_format: 'format', animated_gif: 'gif', too_large: 'shrink', too_many_pixels: 'shrink', broken_image: 'shrink' }
const WAKING = new Set([0, 502, 503, 504])
const RETRY_WAIT_MS = 5000

function once(url, { body, token, onProgress, signal, createRequest }) {
  return new Promise((resolve, reject) => {
    if (signal?.aborted) { reject(new UploadError('cancelled')); return }
    const request = createRequest()
    const abort = () => request.abort()
    const finish = (value, failed) => {
      signal?.removeEventListener('abort', abort)
      if (failed) reject(value)
      else resolve(value)
    }
    request.open('POST', url)
    request.setRequestHeader('Authorization', `Bearer ${token}`)
    if (request.upload) request.upload.onprogress = (event) => { if (event.lengthComputable) onProgress?.(Math.round((event.loaded / event.total) * 100)) }
    request.onload = () => {
      let data = null
      try { data = JSON.parse(request.responseText) } catch { /* not JSON: a proxy page while the host wakes up */ }
      finish({ status: request.status, data })
    }
    request.onerror = () => finish({ status: 0, data: null })
    request.ontimeout = () => finish({ status: 0, data: null })
    request.onabort = () => finish(new UploadError('cancelled'), true)
    signal?.addEventListener('abort', abort)
    request.send(body)
  })
}

/**
 * Uploads `blob` and returns the server's answer ({ url, width, height, bytes, original_bytes }).
 * `getToken(renew)` gives the login token; the file name sent says nothing about the photo.
 */
export async function sendImage(url, blob, { slot, video = false, getToken, onProgress, onWaking, signal, createRequest = () => new XMLHttpRequest(), wait = (ms) => new Promise(resolve => setTimeout(resolve, ms)) }) {
  let renewed = false
  let retried = false
  for (;;) {
    const body = new FormData()
    if (video) body.append('file', blob, `video${(blob.name || '').match(/\.[a-z0-9]{2,4}$/i)?.[0]?.toLowerCase() || '.mp4'}`)    // the server checks the extension
    else body.append('file', blob, `image.${(blob.type || 'image/jpeg').split('/')[1]}`)
    if (slot) body.append('slot', slot)
    const { status, data } = await once(url, { body, token: await getToken(renewed), onProgress, signal, createRequest })
    if (status === 200 && typeof data?.url === 'string') return data
    if (WAKING.has(status) && !retried) {
      retried = true
      onWaking?.()
      await wait(RETRY_WAIT_MS)
      if (signal?.aborted) throw new UploadError('cancelled')
      continue
    }
    if ((status === 401 || status === 404) && !renewed) { renewed = true; continue }      // an expired login: once with a new token
    if (status === 401 || status === 403 || status === 404) throw new UploadError('session')
    if (video && VIDEO_STATUS[status]) throw new UploadError(VIDEO_STATUS[status])
    const code = SERVER_CODES[data?.detail?.code]
    if (code) throw new UploadError(code)
    if (status === 413) throw new UploadError('shrink')
    throw new UploadError('network')
  }
}
