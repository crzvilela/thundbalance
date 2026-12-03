// The strength indicator of the panel password (docs/ADMIN_ACCESS.md). Only a guide for the person typing: the server has the final word
// (backend/admin_entry.py: at least 16 characters, not a common password, not containing the administrator's e-mail).
//
//   passwordStrength('...')  -> { score: 0..4, key: 'pw_too_short' | 'pw_weak' | 'pw_fair' | 'pw_good' | 'pw_strong' }

export const MIN_LENGTH = 16
const COMMON = ['password', 'passw0rd', 'contraseña', 'contrasena', 'qwerty', 'admin', 'thundbalance', 'letmein', 'welcome', '123456', 'abcdef', 'iloveyou']

export function passwordStrength(password, minLength = MIN_LENGTH) {
  const value = String(password || '')
  if (value.length < minLength) return { score: 0, key: 'pw_too_short' }
  const lower = value.toLowerCase()
  const kinds = [/[a-z]/, /[A-Z]/, /\d/, /[^A-Za-z0-9]/].filter(kind => kind.test(value)).length
  const distinct = new Set(value).size
  if (distinct < 6 || COMMON.some(word => lower.includes(word))) return { score: 1, key: 'pw_weak' }
  // roughly the bits of a random choice of these characters
  const pool = (/[a-z]/.test(value) ? 26 : 0) + (/[A-Z]/.test(value) ? 26 : 0) + (/\d/.test(value) ? 10 : 0) + (/[^A-Za-z0-9]/.test(value) ? 32 : 0)
  const bits = Math.min(value.length, distinct * 2) * Math.log2(Math.max(pool, 2))
  if (bits >= 100 && kinds >= 3) return { score: 4, key: 'pw_strong' }
  if (bits >= 80) return { score: 3, key: 'pw_good' }
  return { score: 2, key: 'pw_fair' }
}
