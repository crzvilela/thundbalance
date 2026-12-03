import { useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { signOut } from 'firebase/auth'
import { auth } from '../firebase/auth'
import { adminRequest } from './api'
import { useAdminText } from './useAdminText'
import { useAdminResource } from './useAdminResource'
import { useToast } from './toastContext'
import { useRoles } from '../roles/rolesContext'
import { Badge, Button, Card, ConfirmDialog, Field, TextInput } from './ui'
import { MIN_LENGTH, passwordStrength } from './passwordStrength'

// "Acceso al panel" (docs/ADMIN_ACCESS.md), in Estado del sistema: the address of the panel (Copy, Regenerate), the panel password (change it) and the
// last 20 accesses with the password (date, result, a short hash of the address: never a password, never an address). Only the administrator sees this.
const TONE = { ok: 'emerald', fail: 'amber', locked: 'red' }
const BARS = ['bg-red-400', 'bg-red-400', 'bg-amber-400', 'bg-emerald-400', 'bg-emerald-300']

function PasswordForm({ hasPassword, minLength, onChanged }) {
  const { t } = useAdminText()
  const toast = useToast()
  const [current, setCurrent] = useState('')
  const [next, setNext] = useState('')
  const [repeat, setRepeat] = useState('')
  const [busy, setBusy] = useState(false)
  const [problem, setProblem] = useState('')
  const strength = passwordStrength(next, minLength)

  const submit = async (event) => {
    event.preventDefault()
    setProblem('')
    if (next !== repeat) { setProblem(t('pw_err_mismatch')); return }
    if (next.length < minLength) { setProblem(t('pw_err_too_short').replace('{n}', minLength)); return }
    setBusy(true)
    try {
      await adminRequest('POST', '/admin/settings/admin-password', { current, new: next, repeat })
      setCurrent(''); setNext(''); setRepeat('')
      toast.push(t('pw_changed'))
      onChanged()
    } catch (error) {
      const key = `pw_err_${error.code}`
      const known = t(key)
      setProblem(known && known !== key ? known.replace('{n}', minLength) : error.message)
    } finally {
      setBusy(false)
    }
  }

  return (
    <form onSubmit={submit} className="mt-6 border-t border-white/10 pt-5" aria-labelledby="pw-title" noValidate>
      <h3 id="pw-title" className="font-semibold">{hasPassword ? t('pw_change') : t('pw_set')}</h3>
      <p className="mt-1 text-sm text-gray-400">{t('pw_rules').replace('{n}', minLength)}</p>
      <div className="mt-4 grid gap-x-4 sm:grid-cols-3">
        {hasPassword && (
          <Field label={t('pw_current')}>
            <TextInput type="password" autoComplete="current-password" value={current} onChange={(event) => setCurrent(event.target.value)} maxLength={128} />
          </Field>
        )}
        <Field label={t('pw_new')}>
          <TextInput type="password" autoComplete="new-password" value={next} onChange={(event) => setNext(event.target.value)} maxLength={128} aria-describedby="pw-strength" />
        </Field>
        <Field label={t('pw_repeat')}>
          <TextInput type="password" autoComplete="new-password" value={repeat} onChange={(event) => setRepeat(event.target.value)} maxLength={128} />
        </Field>
      </div>
      <div id="pw-strength" aria-live="polite">
        <div className="flex gap-1" aria-hidden="true">
          {[1, 2, 3, 4].map(step => <span key={step} className={`h-1.5 flex-1 rounded-full ${next && strength.score >= step ? BARS[strength.score] : 'bg-white/10'}`} />)}
        </div>
        {next && <p className="mt-1 text-xs text-gray-400">{t('pw_strength')}: {t(strength.key).replace('{n}', minLength)}</p>}
      </div>
      {problem && <p role="alert" className="mt-3 text-sm text-red-300">{problem}</p>}
      <div className="mt-4">
        <Button type="submit" variant="primary" loading={busy} disabled={busy || !next || !repeat || (hasPassword && !current)}>{t('pw_save')}</Button>
      </div>
    </form>
  )
}

export default function AccessPath() {
  const { t, language } = useAdminText()
  const toast = useToast()
  const navigate = useNavigate()
  const roles = useRoles()
  const entry = useAdminResource('/admin/admin-entry')
  const path = roles.roles?.admin_path || ''
  const [confirming, setConfirming] = useState(false)
  const [busy, setBusy] = useState(false)
  const full = path ? `${window.location.origin}/${path}` : ''
  const info = entry.data
  const fromEnv = Boolean(info?.path_from_env)
  const accesses = info?.accesses || []
  const when = (value) => (value ? new Date(value).toLocaleString(language === 'es' ? 'es-ES' : 'en-GB') : '—')
  const logins = accesses.filter(item => item.action === 'admin_entry_login')
  const lastOk = logins.find(item => item.outcome === 'ok')
  const failures24h = info?.failures_24h ?? 0

  const copy = async () => {
    try {
      await navigator.clipboard.writeText(full)
      toast.push(t('ap_copied'))
    } catch {
      toast.push(t('ap_copy_failed'), 'warning')            // the address is on the screen: it can be selected by hand
    }
  }

  const rotate = async () => {
    setBusy(true)
    try {
      const result = await adminRequest('POST', '/admin/settings/admin-path/rotate')
      setConfirming(false)
      // the panel now lives at the new address: go there (the page of settings) and ask for the roles again so the whole site knows it
      navigate(`/${result.admin_path}/system`, { replace: true })
      roles.reload()
      toast.push(t('ap_rotated'))
    } catch (error) {
      toast.push(error.message || t('ap_error'), 'error')
    } finally {
      setBusy(false)
    }
  }

  // the password changed: the server closed every session of the administrator; this one ends now (sign in again with the new password)
  const changed = () => {
    window.setTimeout(() => { signOut(auth).catch(() => {}) }, 2500)
  }

  if (!path) return null
  return (
    <section className="mb-6" aria-labelledby="ap-title">
      <Card className="p-5">
        <h2 id="ap-title" className="text-lg font-semibold">{t('ap_title')}</h2>
        <p className="mt-1 text-sm text-gray-400">{t('ap_intro')}</p>

        {info && (
          <p className="mt-3 flex flex-wrap items-center gap-2 text-sm text-gray-300" data-testid="entry-summary">
            {info.locked && <Badge tone="red">{t('ae_locked')}</Badge>}
            <Badge tone={info.has_password ? 'emerald' : 'neutral'}>{info.has_password ? t('ae_password_on') : t('ae_password_off')}</Badge>
            <span>{t('ae_last_ok')}: {lastOk ? when(lastOk.at) : '—'}</span>
            <span>· {t('ae_fails_24h').replace('{n}', failures24h)}</span>
          </p>
        )}

        <p className="mt-4 select-all break-all rounded-xl border border-white/10 bg-black/30 px-4 py-3 font-mono text-sm text-gray-100" data-testid="access-path">{full}</p>
        <div className="mt-4 flex flex-wrap items-center gap-3">
          <Button variant="secondary" onClick={copy}>{t('ap_copy')}</Button>
          <Button variant="danger" onClick={() => setConfirming(true)} disabled={fromEnv}>{t('ap_rotate')}</Button>
          {fromEnv && <span className="text-xs text-gray-400">{t('ap_from_env')}</span>}
        </div>

        {info && <PasswordForm hasPassword={info.has_password} minLength={info.min_length || MIN_LENGTH} onChanged={changed} />}

        {info && (
          <div className="mt-6 border-t border-white/10 pt-5">
            <h3 className="font-semibold">{t('ae_recent')}</h3>
            {accesses.length === 0 ? (
              <p className="mt-2 text-sm text-gray-400">{t('ae_none')}</p>
            ) : (
              <div className="overflow-x-auto">
                <table className="mt-3 w-full text-left text-sm">
                  <thead className="text-xs text-gray-400">
                    <tr>
                      <th scope="col" className="py-1 pr-3 font-medium">{t('ae_when')}</th>
                      <th scope="col" className="py-1 pr-3 font-medium">{t('ae_result')}</th>
                      <th scope="col" className="py-1 font-medium">{t('ae_origin')}</th>
                    </tr>
                  </thead>
                  <tbody>
                    {accesses.map((item, index) => (
                      <tr key={`${item.at}-${index}`} className="border-t border-white/5">
                        <td className="py-1.5 pr-3 tabular-nums text-gray-300">{when(item.at)}</td>
                        <td className="py-1.5 pr-3"><Badge tone={TONE[item.outcome] || 'neutral'}>{t(`ae_${item.action}_${item.outcome}`)}</Badge></td>
                        <td className="py-1.5 font-mono text-xs text-gray-400">{item.ip || '—'}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </div>
        )}
      </Card>
      <ConfirmDialog
        open={confirming} title={t('ap_confirm_title')} text={t('ap_confirm_text')} busy={busy}
        confirmLabel={t('ap_confirm_yes')} cancelLabel={t('ap_confirm_no')} onConfirm={rotate} onCancel={() => setConfirming(false)}
      />
    </section>
  )
}
