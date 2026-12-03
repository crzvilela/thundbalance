import { useEffect, useRef } from 'react'

// A session opened with the panel PASSWORD (a Firebase custom token: docs/ADMIN_ACCESS.md) ends after 60 minutes without any activity in the
// panel. The usual login (e-mail / Google) is not touched. The last activity is kept per tab (sessionStorage), so a reload does not reset it.

export const IDLE_LIMIT_MS = 60 * 60 * 1000
const KEY = 'tb_admin_last_activity'
const EVENTS = ['pointerdown', 'keydown', 'wheel', 'touchstart', 'scroll']

export const isIdle = (last, now, limit = IDLE_LIMIT_MS) => now - last >= limit

function readLast() {
  try { return Number(window.sessionStorage.getItem(KEY)) || 0 } catch { return 0 }
}

function writeLast(value) {
  try { window.sessionStorage.setItem(KEY, String(value)) } catch { /* storage unavailable: the time is kept in memory */ }
}

/** `user`: the Firebase user (or null); `onIdle`: signs out. Does nothing for a login that is not a custom token. */
export function useIdleLogout(user, onIdle) {
  const last = useRef(0)
  const idle = useRef(onIdle)
  useEffect(() => { idle.current = onIdle }, [onIdle])

  useEffect(() => {
    if (!user || typeof user.getIdTokenResult !== 'function') return undefined
    let stopped = false
    let timer = null
    let throttled = 0
    const mark = () => {
      const now = Date.now()
      if (now - throttled < 5000) return
      throttled = now
      last.current = now
      writeLast(now)
    }
    const check = () => {
      if (!stopped && isIdle(last.current, Date.now())) { stopped = true; idle.current() }
    }
    user.getIdTokenResult().then((result) => {
      if (stopped || result?.signInProvider !== 'custom') return
      const saved = readLast()
      last.current = saved || Date.now()
      if (!saved) writeLast(last.current)
      check()
      EVENTS.forEach(name => window.addEventListener(name, mark, { passive: true }))
      document.addEventListener('visibilitychange', check)
      timer = window.setInterval(check, 30 * 1000)
    }).catch(() => {})
    return () => {
      stopped = true
      window.clearInterval(timer)
      EVENTS.forEach(name => window.removeEventListener(name, mark))
      document.removeEventListener('visibilitychange', check)
    }
  }, [user])
}

export function forgetActivity() {
  try { window.sessionStorage.removeItem(KEY) } catch { /* nothing to forget */ }
}
