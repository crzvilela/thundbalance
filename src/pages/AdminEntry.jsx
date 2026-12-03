import { useEffect, useRef, useState } from 'react'
import { API_URL } from '../config'
import { useChallenge } from '../challenge/useChallenge'
import { sendWithChallenge } from '../challenge/challenge'
import { useI18n } from '../i18n/I18nContext'
import { Button, FormField, Input } from '../components/ui'

// "Acceso": the entry to the admin panel with the panel PASSWORD only (docs/ADMIN_ACCESS.md). It is shown only at the secret address, after the server
// has said that the address is the right one (POST /route-check, routes/UnknownOrAdmin.jsx); the address itself is never in this code. On success the
// server gives a Firebase custom token and the browser signs in with it: the panel then opens at this same address.
// The Firebase SDK is loaded only here, when the password is right. The usual login (e-mail / Google) stays one click away.
const TEXT = {
  es: {
    title: 'Acceso', label: 'Contraseña', submit: 'Entrar', busy: 'Comprobando…', email: 'Entrar con correo electrónico',
    wrong: 'Acceso no válido.', limited: 'Demasiados intentos. Vuelve a intentarlo dentro de {n} minutos.', unavailable: 'El acceso no está disponible ahora. Inténtalo más tarde o entra con tu correo.',
    offline: 'No hay conexión con el servidor.', empty: 'Escribe la contraseña.', challenge: 'No se ha podido completar la comprobación anti-robots. Inténtalo de nuevo.',
    show: 'Mostrar', hide: 'Ocultar',
  },
  en: {
    title: 'Access', label: 'Password', submit: 'Sign in', busy: 'Checking…', email: 'Sign in with e-mail',
    wrong: 'Access denied.', limited: 'Too many attempts. Try again in {n} minutes.', unavailable: 'Access is not available right now. Try later or sign in with your e-mail.',
    offline: 'The server can not be reached.', empty: 'Type the password.', challenge: 'The anti-robot check could not be completed. Please try again.',
    show: 'Show', hide: 'Hide',
  },
}

async function signInWithToken(token) {
  const [{ signInWithCustomToken, setPersistence, browserSessionPersistence }, { auth }] = await Promise.all([import('firebase/auth'), import('../firebase/auth')])
  await setPersistence(auth, browserSessionPersistence)            // this session ends with the tab (and after 60 idle minutes: admin/idleLogout.js)
  await signInWithCustomToken(auth, token)
}

export default function AdminEntry({ segment, onUseEmail }) {
  const { language } = useI18n()
  const text = TEXT[language === 'es' ? 'es' : 'en']
  const guard = useChallenge()
  const field = useRef(null)
  const [password, setPassword] = useState('')
  const [visible, setVisible] = useState(false)
  const [busy, setBusy] = useState(false)
  const [problem, setProblem] = useState('')
  const [needsChallenge, setNeedsChallenge] = useState(false)

  useEffect(() => {
    const previous = document.title
    document.title = `${text.title} · ThundBalance`
    const robots = document.createElement('meta')
    robots.name = 'robots'
    robots.content = 'noindex, nofollow'
    document.head.appendChild(robots)
    return () => { robots.remove(); document.title = previous }
  }, [text.title])

  const send = (challenge) => fetch(`${API_URL}/admin-entry/login`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ segment, password, ...(challenge ? { challenge } : {}) }),
  })

  const submit = async (event) => {
    event.preventDefault()
    if (busy) return
    if (!password) { setProblem(text.empty); field.current?.focus(); return }
    setBusy(true)
    setProblem('')
    try {
      const response = needsChallenge ? await sendWithChallenge(guard, send) : await send()
      const body = await response.json().catch(() => ({}))
      if (response.ok && body.token) {
        await signInWithToken(body.token)
        setPassword('')
        return                                                    // the roles come back and the panel opens here (routes/UnknownOrAdmin.jsx)
      }
      if (response.status === 429) {
        const seconds = Number(response.headers.get('Retry-After')) || 900
        setProblem(text.limited.replace('{n}', String(Math.max(1, Math.ceil(seconds / 60)))))
      } else if (response.status === 503) {
        setProblem(text.unavailable)
      } else {
        setProblem(text.wrong)
      }
      if (body?.detail?.challenge) {
        if (needsChallenge) guard.spent()                          // that solution was used: the next attempt gets a new one
        setNeedsChallenge(true)
        guard.start()
      }
      setPassword('')
      field.current?.focus()
    } catch (error) {
      setProblem(error?.message === 'ch_failed' ? text.challenge : error instanceof TypeError ? text.offline : text.unavailable)
    } finally {
      setBusy(false)
    }
  }

  return (
    <main id="main" className="flex min-h-dvh items-center justify-center bg-black px-4 text-white sm:px-6">
      <div className="w-full max-w-sm border border-line p-6 sm:p-10">
        <h1 style={{ fontFamily: 'Bebas Neue' }} className="mb-8 text-center text-5xl">{text.title}</h1>
        <form onSubmit={submit} className="flex flex-col gap-5" noValidate>
          <FormField label={text.label} id="entry-password">
            {({ id }) => (
              <div className="flex gap-2">
                <Input
                  id={id} ref={field} name="password" type={visible ? 'text' : 'password'} autoComplete="current-password" autoFocus
                  value={password} onChange={(event) => setPassword(event.target.value)} maxLength={128}
                  invalid={Boolean(problem)} aria-describedby={problem ? 'entry-error' : undefined}
                />
                <button type="button" onClick={() => setVisible(value => !value)} aria-pressed={visible} aria-controls={id}
                  className="min-h-[44px] shrink-0 rounded border border-white/25 px-3 text-sm hover:bg-white hover:text-black focus-visible:outline focus-visible:outline-2 focus-visible:outline-emerald-400">
                  {visible ? text.hide : text.show}
                </button>
              </div>
            )}
          </FormField>
          <p id="entry-error" role="alert" aria-live="assertive" className="min-h-[1.25rem] text-sm text-red-300">{problem}</p>
          <Button type="submit" variant="primary" size="lg" disabled={busy} aria-busy={busy || undefined}>{busy ? text.busy : text.submit}</Button>
        </form>
        <button type="button" onClick={onUseEmail}
          className="mt-6 min-h-[44px] w-full text-sm text-gray-400 underline underline-offset-4 hover:text-white focus-visible:outline focus-visible:outline-2 focus-visible:outline-emerald-400">
          {text.email}
        </button>
      </div>
    </main>
  )
}
