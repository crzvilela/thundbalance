import { hasAuthHint, loadAuthModule } from '../firebase/session'

// fetch() for the PUBLIC routes that the admin panel also uses (free hours, available trainers): a visitor sends nothing extra; somebody who has signed in
// before sends their token too. In the "modo sitio" landing the server answers those routes only to the administrator (docs/SITE_MODE.md), and
// in the full mode it ignores the token. If anything about the token fails the request goes without it (the same as a visitor).
export async function optionalAuthFetch(url, options = {}) {
  if (!hasAuthHint()) return fetch(url, options)
  try {
    const { auth } = await loadAuthModule()
    const token = auth.currentUser ? await auth.currentUser.getIdToken() : ''
    if (token) {
      const headers = new Headers(options.headers || {})
      headers.set('Authorization', `Bearer ${token}`)
      return fetch(url, { ...options, headers })
    }
  } catch { /* no token: as a visitor */ }
  return fetch(url, options)
}
