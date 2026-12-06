import { useSyncExternalStore } from 'react'
import { getSiteMode, subscribeSiteMode } from './siteMode'

/** 'landing' | 'full' | null (not started: everything works as in full). */
export function useSiteMode() {
  return useSyncExternalStore(subscribeSiteMode, getSiteMode, () => null)
}

/** True while the site is only the public landing page. */
export function useLandingMode() {
  return useSiteMode() === 'landing'
}
