// Sends the client's profile photo (already made small by prepareImage in Profile.jsx; the server checks and optimises it again).
// While the free server wakes up (no connection, 502, 503, 504) it is tried ONCE more, after `onWaking()`.
// Errors are text keys of the profile page (ES / EN / CA): the server's own sentence is never shown.
const WAKING = new Set([502, 503, 504])

export async function uploadProfilePhoto({ apiUrl, userId, token, file, fetchImpl = fetch, onWaking, wait = (ms) => new Promise(resolve => setTimeout(resolve, ms)) }) {
  let response
  for (let attempt = 0; ; attempt += 1) {
    const body = new FormData()
    body.append('file', file)
    let failed = false
    try {
      response = await fetchImpl(`${apiUrl}/profile/${userId}/photo`, {
        method: 'POST', headers: { Authorization: `Bearer ${token}` }, body,
      })
    } catch {
      failed = true
    }
    if (attempt === 0 && (failed || WAKING.has(response.status))) {
      onWaking?.()
      await wait(5000)
      continue
    }
    if (failed) throw new Error('pf_up_connection')
    break
  }
  if (response.status === 404 || response.status === 405) {
    throw new Error('pf_up_unavailable')
  }
  if (response.status === 401) throw new Error('pf_err_signin')
  if (response.status === 413) throw new Error('pf_err_shrink')
  if (response.status === 415) throw new Error('pf_err_format')
  let result
  try { result = await response.json() } catch {
    throw new Error('pf_up_server')
  }
  if (!response.ok) {
    const code = result?.detail?.code
    if (code === 'animated_gif') throw new Error('pf_err_format')
    if (code === 'too_many_pixels' || code === 'broken_image' || code === 'too_large') throw new Error('pf_err_shrink')
    throw new Error(response.status === 400 ? 'pf_err_image' : 'pf_up_failed')
  }
  if (typeof result.url !== 'string' || !result.url.startsWith('/uploads/')) {
    throw new Error('pf_up_unconfirmed')
  }
  return result.url
}
