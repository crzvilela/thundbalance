import { useState } from 'react'
import { adminRequest } from './api'
import { useAdminText } from './useAdminText'
import { useAdminResource } from './useAdminResource'
import { useToast } from './toastContext'
import { setSiteMode } from '../siteMode/siteMode'
import { Badge, Button, Card, ConfirmDialog } from './ui'

// "Modo del sitio" (docs/SITE_MODE.md), in Estado del sistema: whether visitors get only the public landing page or the whole application, with a
// button to switch (always asks first). The server writes who changed it and when in the audit log. Only the administrator sees this.
export default function SiteModeBlock() {
  const { t } = useAdminText()
  const toast = useToast()
  const state = useAdminResource('/admin/settings/site-mode')
  const [confirming, setConfirming] = useState(false)
  const [busy, setBusy] = useState(false)
  const info = state.data
  if (!info) return null
  const landing = info.mode === 'landing'
  const target = landing ? 'full' : 'landing'

  const change = async () => {
    setBusy(true)
    try {
      const answer = await adminRequest('POST', '/admin/settings/site-mode', { mode: target })
      setSiteMode(answer.mode)                                    // this browser follows at once; the others get it in a few seconds
      setConfirming(false)
      toast.push(t(answer.mode === 'landing' ? 'sm_changed_landing' : 'sm_changed_full'))
      state.reload()
    } catch (error) {
      toast.push(error.message || t('sm_error'), 'error')
    } finally {
      setBusy(false)
    }
  }

  return (
    <section className="mb-6" aria-labelledby="sm-title">
      <Card className="p-5">
        <h2 id="sm-title" className="text-lg font-semibold">{t('sm_title')}</h2>
        <p className="mt-1 text-sm text-gray-400">{t('sm_intro')}</p>
        <p className="mt-4 flex flex-wrap items-center gap-2 text-sm text-gray-300" data-testid="site-mode-state">
          <span>{t('sm_state')}:</span>
          <Badge tone={landing ? 'amber' : 'emerald'}>{landing ? t('sm_landing') : t('sm_full')}</Badge>
        </p>
        <p className="mt-2 text-sm text-gray-400">{landing ? t('sm_landing_text') : t('sm_full_text')}</p>
        <div className="mt-4 flex flex-wrap items-center gap-3">
          <Button variant={landing ? 'primary' : 'danger'} onClick={() => setConfirming(true)} disabled={info.from_environment}>
            {landing ? t('sm_to_full') : t('sm_to_landing')}
          </Button>
          {info.from_environment && <span className="text-xs text-gray-400">{t('sm_from_env')}</span>}
        </div>
      </Card>
      <ConfirmDialog
        open={confirming} busy={busy} tone={landing ? 'neutral' : 'danger'}
        title={t(landing ? 'sm_confirm_full_title' : 'sm_confirm_landing_title')}
        text={t(landing ? 'sm_confirm_full_text' : 'sm_confirm_landing_text')}
        confirmLabel={t('sm_confirm_yes')} cancelLabel={t('sm_confirm_no')} onConfirm={change} onCancel={() => setConfirming(false)}
      />
    </section>
  )
}
