import { useState } from 'react'
import { adminRequest } from '../api'
import { useAdminText } from '../useAdminText'
import { useAdminResource } from '../useAdminResource'
import { useToast } from '../toastContext'
import { Badge, Button, Card, ConfirmDialog, EmptyState, ErrorState, PageHeader, Skeleton } from '../ui'
import { formatBytes } from '../../utils/prepareImageCore'
import { resolveImageUrl } from '../../api/landingPage'

// "Optimizar imágenes": the images uploaded before the site optimised them (over 1 MB). Optimising keeps the same name, so every page that
// shows one keeps working and looks the same; the original stays saved until "Confirmar" (or comes back with "Deshacer").
export default function ImageOptimizer() {
  const { t, language } = useAdminText()
  const toast = useToast()
  const resource = useAdminResource('/admin/images')
  const [busy, setBusy] = useState(false)
  const [confirmAll, setConfirmAll] = useState(false)
  const data = resource.data
  const size = (bytes) => formatBytes(bytes, language)

  const call = async (path, names, done) => {
    setBusy(true)
    try {
      const answer = await adminRequest('POST', path, { names })
      done(answer)
      resource.reload()
    } catch (error) {
      toast.push(error.message, 'error')
    } finally {
      setBusy(false)
    }
  }
  const optimize = (names) => call('/admin/images/optimize', names, (answer) => {
    const skipped = answer.results.filter(item => item.status !== 'optimized').length
    toast.push(t('img_saved').replace('{size}', size(answer.saved_bytes)) + (skipped ? ` ${t('img_skipped').replace('{n}', skipped)}` : ''))
  })
  const undo = (names) => call('/admin/images/undo', names, () => toast.push(t('img_undone')))
  const keep = (names) => call('/admin/images/confirm', names, () => toast.push(t('img_confirmed')))

  if (resource.error) return <Card><ErrorState message={`${t('load_error')} (${resource.error})`} retryLabel={t('retry')} onRetry={resource.reload} /></Card>
  if (!data) return <Skeleton className="h-64" />
  const items = data.items.filter(item => !data.pending.some(done => done.name === item.name))

  return (
    <div className="admin-fade">
      <PageHeader pageKey="images" title={t('img_title')} subtitle={t('img_sub')} />

      <Card className={`mb-6 p-5 ${data.warning ? 'border-amber-400/40' : ''}`}>
        <p className="text-sm text-gray-400">{t('img_space')}</p>
        <p className={`mt-1 text-2xl font-semibold tabular-nums ${data.warning ? 'text-amber-300' : 'text-emerald-300'}`}>{size(data.total_bytes)} <span className="text-sm font-normal text-gray-400">/ {size(data.warn_bytes)}</span></p>
        {data.warning && <p role="status" className="mt-2 text-sm text-amber-200">{t('img_space_warning')}</p>}
      </Card>

      {data.pending.length > 0 && (
        <Card className="mb-6 p-5">
          <h2 className="text-lg font-semibold">{t('img_pending')}</h2>
          <p className="mb-4 mt-1 text-sm text-gray-400">{t('img_pending_hint')}</p>
          <ul className="space-y-2">
            {data.pending.map(item => (
              <li key={item.name} className="flex flex-wrap items-center gap-3 text-sm">
                <a href={resolveImageUrl(`/uploads/${item.name}`)} target="_blank" rel="noopener noreferrer" className="break-all underline underline-offset-2">{item.name}</a>
                <span className="tabular-nums text-gray-400">{size(item.before)} → {size(item.after)}</span>
                <Button variant="secondary" disabled={busy} onClick={() => undo([item.name])}>{t('img_undo')}</Button>
              </li>
            ))}
          </ul>
          <div className="mt-4 flex flex-wrap gap-2">
            <Button variant="primary" disabled={busy} onClick={() => keep(data.pending.map(item => item.name))}>{t('img_confirm')}</Button>
            <Button variant="secondary" disabled={busy} onClick={() => undo(data.pending.map(item => item.name))}>{t('img_undo_all')}</Button>
          </div>
        </Card>
      )}

      {items.length === 0 ? (
        <Card><EmptyState icon="check" title={t('img_empty')} /></Card>
      ) : (
        <Card className="p-5">
          <div className="mb-4 flex flex-wrap items-center gap-3">
            <h2 className="text-lg font-semibold">{t('img_heavy').replace('{n}', items.length)}</h2>
            <Button variant="primary" className="ml-auto" loading={busy} onClick={() => setConfirmAll(true)}>{t('img_optimize_all')}</Button>
          </div>
          <ul className="space-y-2">
            {items.map(item => (
              <li key={item.name} className="flex flex-wrap items-center gap-3 text-sm">
                <a href={resolveImageUrl(`/uploads/${item.name}`)} target="_blank" rel="noopener noreferrer" className="break-all underline underline-offset-2">{item.name}</a>
                <span className="tabular-nums text-gray-400">{size(item.size)}</span>
                {item.profile_photo && <Badge tone="sky">{t('img_profile')}</Badge>}
                <Button variant="secondary" className="ml-auto" disabled={busy} onClick={() => optimize([item.name])}>{t('img_optimize')}</Button>
              </li>
            ))}
          </ul>
        </Card>
      )}

      <ConfirmDialog open={confirmAll} title={t('img_all_title')} text={t('img_all_text').replace('{n}', items.length)} confirmLabel={t('img_optimize_all')} cancelLabel={t('cancel')}
        busy={busy} onCancel={() => setConfirmAll(false)} onConfirm={() => { setConfirmAll(false); optimize(items.map(item => item.name)) }} />
    </div>
  )
}
