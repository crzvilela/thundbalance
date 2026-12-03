import { useAdminText } from '../../admin/useAdminText'
import { formatBytes } from '../../utils/prepareImageCore'

// What happens to the photo that was just chosen: preview, "8,2 MB → 640 KB", progress with a Cancel button, or why it failed.
export default function ImageUploadStatus({ upload }) {
  const { t, language } = useAdminText()
  const { stage, percent, preview, from, to, code } = upload
  if (stage === 'idle') return null
  const sizes = from && to ? `${formatBytes(from, language)} → ${formatBytes(to, language)}` : ''
  const sent = stage === 'sending' && percent >= 100
  const message = stage === 'error' ? t(`up_err_${code}`)
    : stage === 'done' && upload.video ? t('up_video_done')
    : stage === 'done' ? (to < from ? t('up_done').replace('{from}', formatBytes(from, language)).replace('{to}', formatBytes(to, language)) : t('up_done_same').replace('{to}', formatBytes(to, language)))
      : stage === 'preparing' ? t('up_preparing')
        : stage === 'waking' ? t('up_waking')
          : sent ? t('up_optimizing') : t('up_sending').replace('{n}', percent)
  return (
    <div className="my-3 rounded-lg border border-white/10 bg-white/5 p-3">
      {preview && stage !== 'done' && <img src={preview} alt="" className="mb-2 h-24 w-full rounded object-cover" />}
      <p role={stage === 'error' ? 'alert' : 'status'} className={`text-xs leading-relaxed ${stage === 'error' ? 'text-red-300' : stage === 'done' ? 'text-emerald-300' : 'text-gray-300'}`}>{message}</p>
      {sizes && upload.busy && <p className="mt-1 text-xs tabular-nums text-gray-400">{sizes}</p>}
      {upload.busy && (
        <>
          <div role="progressbar" aria-label={t('up_progress')} aria-valuemin={0} aria-valuemax={100} aria-valuenow={stage === 'sending' ? percent : undefined}
            className="mt-2 h-1.5 overflow-hidden rounded-full bg-white/10">
            <div className={`h-full bg-emerald-400 transition-all ${stage === 'sending' ? '' : 'w-1/3 animate-pulse'}`} style={stage === 'sending' ? { width: `${percent}%` } : undefined} />
          </div>
          <button type="button" onClick={upload.cancel} className="mt-2 min-h-[36px] rounded-lg border border-white/20 px-3 text-xs text-gray-200 hover:border-white/50">{t('up_cancel')}</button>
        </>
      )}
    </div>
  )
}
