// Every error of the API comes as {"detail": {"code": "...", "message": "..."}} (backend/api_guard.py). This reads it in one place:
// a code the site knows is shown in the visitor's language (FORM_TEXT, ES / EN / CA); otherwise the server's own message. An old answer
// with a plain text still works.
import { FORM_TEXT, formText } from '../i18n/formText.js'

export const detailCode = (detail) => (detail && typeof detail === 'object' && !Array.isArray(detail) ? String(detail.code || '') : '')

export function detailMessage(detail, language = 'en') {
  if (typeof detail === 'string') return detail
  const code = detailCode(detail)
  if (code && FORM_TEXT.en[code]) return formText(language, code)
  return detail && typeof detail === 'object' && !Array.isArray(detail) ? String(detail.message || '') : ''
}
