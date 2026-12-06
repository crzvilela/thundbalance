import { useLandingContent } from '../content/LandingContentContext'
import { useI18n } from '../i18n/I18nContext'
import { resolveText } from '../utils/multilingual'
import { useLandingMode } from './useSiteMode'

// The "Start now" button of the landing (docs/SITE_MODE.md). The address comes from the content (`booking.url`, editable in the landing editor as
// "Enlace de reserva"); only an https address of up to 300 characters is ever used, the same rule the server applies when it saves it.
export const BOOKING_URL_MAX = 300

export function bookingUrlOk(value) {
  const url = typeof value === 'string' ? value.trim() : ''
  if (!url || url.length > BOOKING_URL_MAX || /[\s<>"'\\]/.test(url) || [...url].some(ch => ch.charCodeAt(0) < 32)) return false
  try {
    const parsed = new URL(url)
    return parsed.protocol === 'https:' && Boolean(parsed.hostname)
  } catch { return false }
}

/** { landing, url, label }: `url` is '' when there is no valid link (then the landing shows no "Start now" button). */
export function useBooking() {
  const landing = useLandingMode()
  const { content } = useLandingContent()
  const { language } = useI18n()
  const raw = content?.booking?.url
  return {
    landing,
    url: bookingUrlOk(raw) ? raw.trim() : '',
    label: resolveText(content?.booking?.label, language) || 'Start now',
  }
}

// attributes of the link that opens the booking page: a new tab, with no access to this page
export const BOOKING_LINK = { target: '_blank', rel: 'noopener noreferrer' }
