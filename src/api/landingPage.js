import { API_URL } from '../config'
import { adminFetch } from './admin'
import { sendImage, UploadError } from './imageUpload'
import { loadAuthModule } from '../firebase/session'
import { prepareImage } from '../utils/prepareImage'
import { metaFromUpload } from '../utils/responsiveImage'

const WAKING = new Set([502, 503, 504])
const RETRY_WAIT_MS = [2000, 4000, 8000]

// The public content is asked again (up to three more times, 2 / 4 / 8 s apart) while the free host is still waking up and answers
// 502 / 503 / 504 or drops the connection: the page shows its "waking the server" notice meanwhile instead of giving up.
export async function fetchAwake(url, wait = (ms) => new Promise(resolve => setTimeout(resolve, ms))) {
  for (let attempt = 0; ; attempt += 1) {
    try {
      const response = await fetch(url)
      if (!WAKING.has(response.status) || attempt >= RETRY_WAIT_MS.length) return response
    } catch (error) {
      if (attempt >= RETRY_WAIT_MS.length) throw error
    }
    await wait(RETRY_WAIT_MS[attempt])
  }
}

export async function fetchLandingContent(version = 'published') {
  const url = `${API_URL}/landing-page/content?version=${version}`
  const response = version === 'draft' ? await adminFetch(url) : await fetchAwake(url)

  if (!response.ok) {
    throw new Error(`Failed to load landing page content (${response.status})`)
  }

  return response.json()
}

export async function saveDraftContent(content) {
  const response = await adminFetch(`${API_URL}/landing-page/content/draft`, {
    method: 'PUT',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ content })
  })

  if (!response.ok) {
    throw new Error(`Failed to save draft (${response.status})`)
  }

  return response.json()
}

export async function publishContent(content) {
  const response = await adminFetch(`${API_URL}/landing-page/publish`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ content })
  })

  if (!response.ok) {
    throw new Error(`Failed to publish (${response.status})`)
  }

  return response.json()
}

export async function resetLandingContent(version = 'draft') {
  const response = await adminFetch(`${API_URL}/landing-page/reset?version=${version}`, {
    method: 'POST'
  })

  if (!response.ok) {
    throw new Error(`Failed to reset (${response.status})`)
  }

  return response.json()
}

// A landing image: shrunk in the browser (prepareImage.js), sent with progress and cancel (imageUpload.js), checked and optimised again by
// the server. `slot`: 'background' | 'card' | 'logo'. Returns { url, originalBytes, bytes }.
export async function uploadLandingImage(file, { slot = 'card', onPrepared, onProgress, onWaking, signal } = {}) {
  const prepared = await prepareImage(file, { slot })
  if (signal?.aborted) throw new UploadError('cancelled')
  onPrepared?.(prepared)
  const { auth } = await loadAuthModule()
  if (!auth.currentUser) throw new UploadError('session')
  const data = await sendImage(`${API_URL}/landing-page/upload-image`, prepared.blob, {
    slot, onProgress, onWaking, signal, getToken: (renew) => auth.currentUser.getIdToken(renew)
  })
  return { url: resolveImageUrl(data.url), originalBytes: prepared.originalBytes, bytes: data.bytes || prepared.bytes, meta: metaFromUpload(data) }
}

// A video (stored as it is: 300 MB at most, checked by the server) with progress, cancel and one retry while the server wakes up.
export async function uploadLandingVideo(file, { onProgress, onWaking, signal } = {}) {
  const { auth } = await loadAuthModule()
  if (!auth.currentUser) throw new UploadError('session')
  const data = await sendImage(`${API_URL}/landing-page/upload-video`, file, {
    video: true, onProgress, onWaking, signal, getToken: (renew) => auth.currentUser.getIdToken(renew)
  })
  return resolveImageUrl(data.url)
}

// the old sender (no progress): kept for nothing else to break; unused by the panel
export async function uploadLandingVideoPlain(file) {
  const formData = new FormData()
  formData.append('file', file)

  const response = await adminFetch(`${API_URL}/landing-page/upload-video`, {
    method: 'POST',
    body: formData
  })

  if (!response.ok) {
    // 415: the file is not a real MP4 / MOV / WebM video (the server checks the file itself, not only its name)
    // 413: the video is over the limit (300 MB)
    const error = new Error(
      response.status === 415 ? 'This file is not a valid MP4, MOV or WebM video.'
        : response.status === 413 ? 'El vídeo es demasiado grande (máx. 300 MB). / The video is too large (max 300 MB).'
          : `Failed to upload video (${response.status})`
    )
    error.status = response.status
    throw error
  }

  const data = await response.json()
  return resolveImageUrl(data.url)
}

// Resolves a stored image reference into something an <img> tag can use:
// - null/empty -> null (caller should fall back to the bundled default image)
// - already absolute (http/https/data) -> unchanged
// - relative ("/uploads/xxx") -> prefixed with the API base URL
export function resolveImageUrl(path) {
  if (!path) return null
  // Bundled site images belong to the frontend, uploads to the API.
  if (path.startsWith('/site-images/')) return `${import.meta.env.BASE_URL}${path.slice(1)}`
  if (/^(https?:)?\/\//.test(path) || path.startsWith('data:')) return path
  return `${API_URL}${path}`
}
