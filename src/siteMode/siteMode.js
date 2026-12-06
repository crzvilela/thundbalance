// The "modo sitio" (docs/SITE_MODE.md): while it is 'landing' the site is only the public landing page; 'full' is the whole application.
// The server decides (GET /site-mode, only {"mode": ...}); the browser keeps the last answer so the first paint is right, and 'landing' is the answer
// when it knows nothing (the safe one: a visitor never sees a client area that is switched off).
//
// Not started (the unit tests, the editor preview of the admin): the mode is `null`, which every reader treats as 'full', so nothing changes there.
import { API_URL } from '../config'

const KEY = 'tb_site_mode'
const listeners = new Set()
let current = null

function cached() {
  try {
    const value = window.localStorage.getItem(KEY)
    return value === 'full' || value === 'landing' ? value : null
  } catch { return null }
}

function remember(value) {
  try { window.localStorage.setItem(KEY, value) } catch { /* storage unavailable: the answer of the server is asked again at the next visit */ }
}

export function getSiteMode() {
  return current
}

export function isLandingMode() {
  return current === 'landing'
}

export function subscribeSiteMode(listener) {
  listeners.add(listener)
  return () => { listeners.delete(listener) }
}

/** Sets the mode (the answer of the server, or the admin who has just switched it). */
export function setSiteMode(value) {
  if (value !== 'landing' && value !== 'full') return
  remember(value)
  if (value === current) return
  current = value
  listeners.forEach(listener => listener(value))
}

let asked = null

/** Starts the mode: the last known answer (or 'landing') at once, the server's answer as soon as it comes. Safe to call twice. */
export function initSiteMode() {
  if (asked) return asked
  current = cached() || 'landing'
  asked = fetch(`${API_URL}/site-mode`, { headers: { Accept: 'application/json' } })
    .then(response => (response.ok ? response.json() : null))
    .then(body => { if (body && (body.mode === 'landing' || body.mode === 'full')) setSiteMode(body.mode) })
    .catch(() => { /* no answer: the last known one stays */ })
  return asked
}

/** For tests only: back to "not started". */
export function resetSiteModeForTests() {
  current = null
  asked = null
  listeners.clear()
}
