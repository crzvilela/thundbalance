import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { act, cleanup, render, screen, waitFor } from '@testing-library/react'
import axe from 'axe-core'

// The "modo sitio" (docs/SITE_MODE.md): while the site is landing only, the public page has no Login / Register / client links, the client and trainer
// routes answer the public 404, "Start now" opens the booking page in a new tab, and visitors never download the sign-in code. Back to the full
// mode everything is as before. Every value here is fake.
const store = vi.hoisted(() => ({ user: null, listeners: [] }))
// a listener in `store.listeners` means that somebody loaded the SDK and asked who is signed in
vi.mock('./firebase/authModule.js', () => ({
  auth: { get currentUser() { return store.user } },
  onAuthStateChanged: (auth, callback) => { store.listeners.push(callback); setTimeout(() => callback(store.user), 0); return () => {} },
  signOut: vi.fn(async () => { store.user = null }),
}))
vi.mock('firebase/auth', () => ({
  signInWithPopup: vi.fn(), signInWithEmailAndPassword: vi.fn(), createUserWithEmailAndPassword: vi.fn(), updateProfile: vi.fn(), sendEmailVerification: vi.fn(),
  signOut: vi.fn(), onAuthStateChanged: (auth, callback) => { setTimeout(() => callback(store.user), 0); return () => {} },
}))
vi.mock('./firebase/auth', () => ({ auth: { get currentUser() { return store.user } }, googleProvider: {} }))

vi.setConfig({ testTimeout: 20000 })                           // the whole site is imported fresh in each test

const BOOKING = 'https://calendar.google.com/calendar/appointments/schedules/AcZssZ0fZf37iHnQ8qmAdNs5b-_XDnwyMQyGbwTdnQgWMYp9abaGccnlOas4IFVeIUBsM2_BxKi2TMNn'
const CLIENT_PAGES = ['/login', '/register', '/dashboard', '/my-sessions', '/messages', '/profile', '/training-tips', '/trial-session', '/training-request', '/trainer', '/admin', '/wp-admin']

beforeEach(() => {
  store.user = null
  store.listeners = []
  localStorage.clear()
  // the landing content answers at once with "nothing saved" (the defaults show); every other request is offline
  vi.stubGlobal('fetch', vi.fn(async (url) => {
    if (String(url).includes('/landing-page/content')) return { ok: true, status: 200, json: async () => ({ content: {} }), clone() { return this } }
    throw new TypeError('offline')
  }))
  vi.stubGlobal('IntersectionObserver', class { observe() {} unobserve() {} disconnect() {} })      // jsdom has none
})
afterEach(() => { cleanup(); vi.unstubAllGlobals(); vi.useRealTimers(); vi.resetModules() })

const at = (path) => window.history.pushState({}, '', path)

async function openSite(path, mode) {
  at(path)
  const { setSiteMode } = await import('./siteMode/siteMode.js')
  if (mode) setSiteMode(mode)
  const { default: App } = await import('./App.jsx')
  const view = render(<App />)
  await act(async () => { await new Promise(resolve => setTimeout(resolve, 80)) })
  return view
}

async function structural(container) {
  const result = await axe.run(container, { iframes: false, rules: { 'color-contrast': { enabled: false }, region: { enabled: false } } })
  return result.violations.filter(v => v.impact === 'serious' || v.impact === 'critical').map(v => `${v.id}: ${v.nodes.map(n => n.target).join(' | ')}`)
}

describe('the landing mode', () => {
  it('the public page has no Login, no Register and no link to the client area', async () => {
    const { container } = await openSite('/', 'landing')
    await waitFor(() => expect(container.querySelector('nav')).toBeTruthy(), { timeout: 8000 })
    const hrefs = [...container.querySelectorAll('a[href]')].map(link => link.getAttribute('href'))
    for (const forbidden of ['/login', '/register', '/dashboard', '/my-sessions', '/messages', '/profile', '/trainer', '/trial-session', '/training-tips', '/training-request']) {
      expect(hrefs, forbidden).not.toContain(forbidden)
    }
    expect(screen.queryByText(/^login$/i)).toBeNull()
    expect(container.querySelector('nav[aria-label="Navegación del área de clientes"], nav[aria-label="Client area navigation"]')).toBeNull()
  })

  it('"Start now" opens the booking page in a new tab, without access to this page', async () => {
    const { container } = await openSite('/', 'landing')
    const buttons = await screen.findAllByRole('link', { name: /start now|empieza ahora|comença ara/i })
    expect(buttons.length).toBeGreaterThanOrEqual(1)
    for (const button of buttons) {
      expect(button.getAttribute('href')).toBe(BOOKING)
      expect(button.getAttribute('target')).toBe('_blank')
      expect(button.getAttribute('rel')).toBe('noopener noreferrer')
    }
    expect(container.textContent).not.toMatch(/book a trial session/i)
  })

  it('an empty booking link means no "Start now" button anywhere', async () => {
    vi.stubGlobal('fetch', vi.fn(async (url) => {
      if (String(url).includes('/landing-page/content')) return { ok: true, status: 200, json: async () => ({ content: { booking: { url: '' } } }), clone() { return this } }
      throw new TypeError('offline')
    }))
    const { container } = await openSite('/', 'landing')
    await act(async () => { await new Promise(resolve => setTimeout(resolve, 200)) })
    expect(screen.queryAllByRole('link', { name: /start now|empieza ahora|comença ara/i })).toEqual([])
    expect(container.querySelector(`a[href="${BOOKING}"]`)).toBeNull()
  })

  it('an address that is not https is never used', async () => {
    vi.stubGlobal('fetch', vi.fn(async (url) => {
      if (String(url).includes('/landing-page/content')) return { ok: true, status: 200, json: async () => ({ content: { booking: { url: 'javascript:alert(1)' } } }), clone() { return this } }
      throw new TypeError('offline')
    }))
    const { container } = await openSite('/', 'landing')
    await act(async () => { await new Promise(resolve => setTimeout(resolve, 200)) })
    expect(container.querySelector('a[href^="javascript"]')).toBeNull()
    expect(screen.queryAllByRole('link', { name: /start now|empieza ahora|comença ara/i })).toEqual([])
  })

  it.each(CLIENT_PAGES)('%s is the public 404', async (path) => {
    const { container } = await openSite(path, 'landing')
    await waitFor(() => expect(container.textContent).toMatch(/404/))
    expect(container.querySelector('form')).toBeNull()
    expect(container.querySelector('meta[name=robots][content=noindex], head meta[name=robots]') || document.head.querySelector('meta[name=robots]')).toBeTruthy()
  })

  it('a visitor does not download the sign-in code', async () => {
    await openSite('/dashboard', 'landing')
    expect(store.listeners.length).toBe(0)
  })

  it('the landing has no serious accessibility problems', async () => {
    const { container } = await openSite('/', 'landing')
    await screen.findAllByRole('link', { name: /start now|empieza ahora|comença ara/i })
    expect(await structural(container)).toEqual([])
  })

  it('the sign-in code starts when the panel entry asks for it, or when the site goes back to the full mode', async () => {
    at('/')
    const { setSiteMode } = await import('./siteMode/siteMode.js')
    setSiteMode('landing')
    const { onUserChange, enableAuth } = await import('./firebase/session.js')
    const seen = []
    onUserChange(user => seen.push(user?.uid ?? null))
    expect(seen).toEqual([null])                                 // nobody is signed in, at once
    expect(store.listeners.length).toBe(0)
    store.user = { uid: 'uid-admin-fake' }
    enableAuth()
    await waitFor(() => expect(seen).toEqual([null, 'uid-admin-fake']))
    expect(store.listeners.length).toBe(1)
  })

  it('somebody who signed in before keeps their session in the landing mode', async () => {
    localStorage.setItem('tb_auth_hint', '1')
    store.user = { uid: 'uid-admin-fake' }
    at('/')
    const { setSiteMode } = await import('./siteMode/siteMode.js')
    setSiteMode('landing')
    const { onUserChange } = await import('./firebase/session.js')
    const seen = []
    onUserChange(user => seen.push(user?.uid ?? null))
    await waitFor(() => expect(seen).toEqual(['uid-admin-fake']))
  })
})

describe('the full mode', () => {
  it('brings back Login, Register and the client routes', async () => {
    const { container } = await openSite('/login', 'full')
    await waitFor(() => expect(container.querySelector('form')).toBeTruthy())
    expect(container.textContent).not.toMatch(/404/)
    await waitFor(() => expect(store.listeners.length).toBeGreaterThan(0))
  })

  it('the menu has Login and Register again', async () => {
    const { container } = await openSite('/', 'full')
    await waitFor(() => expect(container.querySelector('a[href="/login"]')).toBeTruthy(), { timeout: 8000 })
    expect(container.querySelector('a[href="/register"]')).toBeTruthy()
  })

  it('without the mode started (the editor, the other tests) everything is as in the full mode', async () => {
    const { container } = await openSite('/login')
    await waitFor(() => expect(container.querySelector('form')).toBeTruthy())
  })
})

describe('the answer of the server', () => {
  it('starts as landing when nothing is known, follows the server and remembers the answer', async () => {
    vi.stubGlobal('fetch', vi.fn(async () => ({ ok: true, status: 200, json: async () => ({ mode: 'full' }) })))
    const { initSiteMode, getSiteMode } = await import('./siteMode/siteMode.js')
    const asked = initSiteMode()
    expect(getSiteMode()).toBe('landing')
    await asked
    expect(getSiteMode()).toBe('full')
    expect(localStorage.getItem('tb_site_mode')).toBe('full')
  })

  it('keeps the last known mode when the server does not answer', async () => {
    localStorage.setItem('tb_site_mode', 'full')
    const { initSiteMode, getSiteMode } = await import('./siteMode/siteMode.js')
    await initSiteMode()
    expect(getSiteMode()).toBe('full')
  })

  it('ignores an answer that is not a mode', async () => {
    vi.stubGlobal('fetch', vi.fn(async () => ({ ok: true, status: 200, json: async () => ({ mode: 'whatever' }) })))
    const { initSiteMode, getSiteMode } = await import('./siteMode/siteMode.js')
    await initSiteMode()
    expect(getSiteMode()).toBe('landing')
  })
})
