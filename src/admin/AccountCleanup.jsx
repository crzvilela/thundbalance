import { useCallback, useEffect, useState } from 'react'
import { API_URL } from '../config'
import { adminFetch } from '../api/admin'
import { filenameFrom, problemOf, saveBlob } from '../utils/downloadFile'
import { adminRequest } from './api'
import { useAdminText } from './useAdminText'
import { useToast } from './toastContext'
import { Badge, Button, Card, Field, TextInput } from './ui'

// "Limpiar cuentas de prueba" (docs/SITE_MODE.md), in Estado del sistema. Three steps, all enforced by the server:
//   1. backup: a zip with the export of every client that could be deleted, and "He descargado la copia";
//   2. review: the accounts that would go (name and e-mail shortened, counts), what stays, and a tick box per account;
//   3. delete: type BORRAR; the server deletes in the background and this screen follows the progress and shows the final report.
// The administrator's account never appears here (the server leaves it out of every list and refuses it in every call).
const WORD = 'BORRAR'

const fill = (text, values) => Object.entries(values).reduce((out, [key, value]) => out.replace(`{${key}}`, value), text)

function Steps({ step, t }) {
  return (
    <ol className="mt-4 flex flex-wrap gap-2 text-sm" aria-label={t('tc_title')}>
      {[1, 2, 3].map(number => (
        <li key={number} aria-current={step === number ? 'step' : undefined}>
          <Badge tone={step === number ? 'emerald' : 'neutral'}>{t(`tc_step${number}`)}</Badge>
        </li>
      ))}
    </ol>
  )
}

export default function AccountCleanup() {
  const { t, language } = useAdminText()
  const toast = useToast()
  const [open, setOpen] = useState(false)
  const [step, setStep] = useState(1)
  const [busy, setBusy] = useState(false)
  const [problem, setProblem] = useState('')
  const [downloaded, setDownloaded] = useState(false)
  const [confirmed, setConfirmed] = useState(false)
  const [preview, setPreview] = useState(null)
  const [chosen, setChosen] = useState(() => new Set())
  const [word, setWord] = useState('')
  const [run, setRun] = useState(null)
  const [note, setNote] = useState('')

  const fail = useCallback((error) => {
    const key = `tc_err_${error?.code || ''}`
    const known = t(key)
    setProblem(known && known !== key ? known : (error?.message || t('tc_error')))
  }, [t])

  const readStatus = useCallback(async () => {
    const answer = await adminRequest('GET', '/admin/account-cleanup/status')
    setRun(answer.run)
    return answer
  }, [])

  // opening the tool: if a run is going (or stopped half way), show it straight away
  const openTool = async () => {
    setOpen(true)
    try {
      const answer = await readStatus()
      if (answer.run && answer.run.status !== 'done') setStep(3)
    } catch { /* the first step still works */ }
  }

  // progress while the server deletes
  useEffect(() => {
    if (!open || run?.status !== 'running') return undefined
    const timer = window.setInterval(() => { readStatus().catch(() => {}) }, 2000)
    return () => window.clearInterval(timer)
  }, [open, run?.status, readStatus])

  const download = async () => {
    setBusy(true); setProblem('')
    try {
      const response = await adminFetch(`${API_URL}/admin/account-cleanup/backup`)
      if (!response.ok) {
        const reason = await problemOf(response)
        const error = new Error(reason.message || `HTTP ${response.status}`)
        error.code = reason.code
        throw error
      }
      saveBlob(await response.blob(), filenameFrom(response.headers.get('Content-Disposition'), 'thundbalance-copia-clientes.zip'))
      setDownloaded(true); setConfirmed(false)
    } catch (error) {
      fail(error)
    } finally {
      setBusy(false)
    }
  }

  const goReview = async () => {
    setBusy(true); setProblem('')
    try {
      await adminRequest('POST', '/admin/account-cleanup/confirm-backup', { confirm: true })
      const answer = await adminRequest('GET', '/admin/account-cleanup/preview')
      setPreview(answer)
      setChosen(new Set(answer.accounts.map(item => item.id)))
      setStep(2)
    } catch (error) {
      fail(error)
    } finally {
      setBusy(false)
    }
  }

  const toggle = (id) => setChosen(current => {
    const next = new Set(current)
    if (next.has(id)) next.delete(id); else next.add(id)
    return next
  })

  const execute = async (ids) => {
    setBusy(true); setProblem(''); setNote('')
    try {
      const answer = await adminRequest('POST', '/admin/account-cleanup/execute', { ids, confirm_word: word, confirm_backup: true })
      if (answer.message === 'nothing_to_delete') setNote(t('tc_nothing'))
      if (answer.excluded) setNote(fill(t('tc_excluded'), { n: answer.excluded }))
      setWord('')
      setStep(3)
      await readStatus()
      toast.push(t('tc_title'))
    } catch (error) {
      fail(error)
    } finally {
      setBusy(false)
    }
  }

  const when = (value) => (value ? new Date(`${value}T00:00:00`).toLocaleDateString(language === 'es' ? 'es-ES' : 'en-GB') : '—')
  const dates = (item) => (item.first_date ? `${when(item.first_date)}${item.last_date && item.last_date !== item.first_date ? ` – ${when(item.last_date)}` : ''}` : '—')

  const reason = (code) => {
    const key = `tc_reason_${code}`
    const known = t(key)
    return known && known !== key ? known : t('tc_reason_error')
  }

  return (
    <section className="mb-6" aria-labelledby="ac-title">
      <Card className="p-5">
        <h2 id="ac-title" className="text-lg font-semibold">{t('tc_title')}</h2>
        <p className="mt-1 text-sm text-gray-400">{t('tc_intro')}</p>
        {!open ? (
          <div className="mt-4"><Button variant="secondary" onClick={openTool}>{t('tc_start')}</Button></div>
        ) : (
          <div>
            <Steps step={step} t={t} />
            {problem && <p role="alert" className="mt-4 text-sm text-red-300">{problem}</p>}
            {note && <p role="status" className="mt-4 text-sm text-gray-300">{note}</p>}

            {step === 1 && (
              <div className="mt-5">
                <p className="text-sm text-gray-300">{t('tc_backup_text')}</p>
                <div className="mt-4 flex flex-wrap items-center gap-3">
                  <Button variant="primary" onClick={download} loading={busy} disabled={busy}>{busy ? t('tc_backup_busy') : t('tc_backup_download')}</Button>
                  {downloaded && <span className="text-sm text-emerald-300">{t('tc_backup_done')}</span>}
                </div>
                <label className="mt-5 flex items-start gap-3 text-sm text-gray-200">
                  <input type="checkbox" className="mt-1 h-5 w-5" checked={confirmed} disabled={!downloaded} onChange={(event) => setConfirmed(event.target.checked)} />
                  <span>{t('tc_backup_confirm')}</span>
                </label>
                <div className="mt-5 flex gap-3">
                  <Button variant="primary" onClick={goReview} disabled={!confirmed || busy}>{t('tc_next')}</Button>
                  <Button variant="secondary" onClick={() => setOpen(false)}>{t('tc_close')}</Button>
                </div>
              </div>
            )}

            {step === 2 && preview && (
              <div className="mt-5">
                <p className="text-sm text-gray-300">{t('tc_review_text')}</p>
                {preview.accounts.length === 0 ? <p className="mt-3 text-sm text-gray-400">{t('tc_none')}</p> : (
                  <div className="overflow-x-auto">
                    <table className="mt-3 w-full text-left text-sm">
                      <thead className="text-xs text-gray-400">
                        <tr>
                          <th scope="col" className="py-1 pr-3 font-medium">
                            <input type="checkbox" aria-label={t('tc_select_all')} checked={chosen.size === preview.accounts.length}
                              onChange={(event) => setChosen(new Set(event.target.checked ? preview.accounts.map(item => item.id) : []))} />
                          </th>
                          <th scope="col" className="py-1 pr-3 font-medium">{t('tc_col_account')}</th>
                          <th scope="col" className="py-1 pr-3 font-medium">{t('tc_col_packs')}</th>
                          <th scope="col" className="py-1 pr-3 font-medium">{t('tc_col_sessions')}</th>
                          <th scope="col" className="py-1 pr-3 font-medium">{t('tc_col_events')}</th>
                          <th scope="col" className="py-1 font-medium">{t('tc_col_dates')}</th>
                        </tr>
                      </thead>
                      <tbody>
                        {preview.accounts.map(item => (
                          <tr key={item.id} className="border-t border-white/5">
                            <td className="py-1.5 pr-3"><input type="checkbox" aria-label={`${item.name} ${item.email}`} checked={chosen.has(item.id)} onChange={() => toggle(item.id)} /></td>
                            <td className="py-1.5 pr-3">{item.name} <span className="font-mono text-xs text-gray-400">{item.email}</span></td>
                            <td className="py-1.5 pr-3 tabular-nums">{item.packs}</td>
                            <td className="py-1.5 pr-3 tabular-nums">{item.sessions}</td>
                            <td className="py-1.5 pr-3 tabular-nums">{item.calendar_events}</td>
                            <td className="py-1.5 tabular-nums text-gray-300">{dates(item)}</td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                )}
                <p className="mt-3 text-sm text-gray-300">{fill(t('tc_selected'), { n: chosen.size, total: preview.accounts.length })}</p>
                <div className="mt-4 rounded-xl border border-white/10 bg-black/30 p-4 text-sm text-gray-300">
                  <h3 className="font-semibold">{t('tc_stays_title')}</h3>
                  <ul className="mt-2 list-disc space-y-1 pl-5">
                    <li>{t('tc_stays_admin')}</li>
                    <li>{fill(t('tc_stays_contact'), { n: preview.kept.contact_messages })}</li>
                    <li>{t('tc_stays_other')}</li>
                    <li>{t('tc_stays_packs')}</li>
                  </ul>
                </div>
                <div className="mt-5 flex gap-3">
                  <Button variant="primary" onClick={() => { setProblem(''); if (run?.status === 'done') setRun(null); setStep(3) }} disabled={chosen.size === 0}>{t('tc_next')}</Button>
                  <Button variant="secondary" onClick={() => setStep(1)}>{t('tc_back')}</Button>
                </div>
              </div>
            )}

            {step === 3 && (
              <div className="mt-5">
                {run && (
                  <div data-testid="cleanup-report" aria-live="polite">
                    <h3 className="font-semibold">{t('tc_report')}</h3>
                    {run.status === 'running' && <p className="mt-1 text-sm text-gray-300">{fill(t('tc_running'), { done: run.done + run.failed, total: run.total })}</p>}
                    {run.status !== 'running' && (
                      <p className="mt-1 text-sm text-gray-300">{run.status === 'done' ? t('tc_report_ok') : t('tc_report_partial')}</p>
                    )}
                    <p className="mt-2 flex flex-wrap gap-2 text-sm">
                      <Badge tone="neutral">{t('tc_report_total')}: {run.total}</Badge>
                      <Badge tone="emerald">{t('tc_report_done')}: {run.done}</Badge>
                      <Badge tone={run.failed ? 'red' : 'neutral'}>{t('tc_report_failed')}: {run.failed}</Badge>
                    </p>
                    {run.failures.length > 0 && (
                      <ul className="mt-2 list-disc pl-5 text-sm text-gray-300">
                        {run.failures.map(item => <li key={item.id}>{fill(t('tc_account_n'), { n: item.id })}: {reason(item.reason)}</li>)}
                      </ul>
                    )}
                  </div>
                )}
                {(!run || run.resumable) && (
                  <div className="mt-5">
                    <p className="text-sm text-gray-300">{fill(t('tc_delete_text'), { word: WORD, n: run ? run.pending + run.failed : chosen.size })}</p>
                    <Field label={t('tc_word')}>
                      <TextInput value={word} onChange={(event) => setWord(event.target.value)} autoComplete="off" spellCheck={false} maxLength={20} />
                    </Field>
                    <Button variant="danger" loading={busy} disabled={busy || word !== WORD || (!run && chosen.size === 0)} onClick={() => execute(run ? [] : [...chosen])}>
                      {run ? t('tc_retry') : t('tc_delete')}
                    </Button>
                  </div>
                )}
                <div className="mt-5 flex gap-3">
                  {!run && <Button variant="secondary" onClick={() => setStep(2)}>{t('tc_back')}</Button>}
                  <Button variant="secondary" onClick={() => setOpen(false)}>{t('tc_close')}</Button>
                </div>
              </div>
            )}
          </div>
        )}
      </Card>
    </section>
  )
}
