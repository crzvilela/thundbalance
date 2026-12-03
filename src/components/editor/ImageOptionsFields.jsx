import { useAdminText } from '../../admin/useAdminText'
import { AA_TEXT, focalFromClick, focalPosition, textContrastOver } from '../../utils/responsiveImage'
import { SliderField, ToggleField } from './fields'

// Framing and style of one image of the landing (saved in the draft like any other change): the point that must always stay visible
// (focal point, clicked on the picture or moved with the arrow keys) with a phone and a computer preview, black and white (a CSS filter: the
// file is never changed), the text alternative and, for a section background, "Oscurecer imagen" with a warning when the text over it
// would be hard to read. `onChange(key, value)` writes `<options>.<key>`.
const STEP = 5

export default function ImageOptionsFields({ imageUrl, meta, options = {}, onChange, background = false, overlayColor = '#000000', textColor = '#ffffff' }) {
  const { t } = useAdminText()
  if (!imageUrl) return null
  const focal = options.focal || { x: 50, y: 50 }
  const position = focalPosition(options, background ? (options.position || 'center') : 'center')
  const filter = options.grayscale ? 'grayscale(1)' : undefined
  const darken = Math.min(0.8, options.overlayOpacity ?? 0)
  const shade = background ? { background: `${overlayColor}${Math.round(darken * 0.75 * 255).toString(16).padStart(2, '0')}` } : null
  const decorative = background ? options.decorative !== false : Boolean(options.decorative)
  const contrast = background ? textContrastOver({ imageColor: meta?.c, overlayColor, overlayOpacity: options.overlayOpacity ?? 0, textColor }) : null

  const move = (event) => {
    const keys = { ArrowLeft: [-STEP, 0], ArrowRight: [STEP, 0], ArrowUp: [0, -STEP], ArrowDown: [0, STEP] }
    if (!keys[event.key]) return
    event.preventDefault()
    const [dx, dy] = keys[event.key]
    onChange('focal', { x: Math.min(100, Math.max(0, focal.x + dx)), y: Math.min(100, Math.max(0, focal.y + dy)) })
  }

  const preview = (className, label) => (
    <figure className="m-0">
      <div className={`relative overflow-hidden rounded border border-white/15 bg-black ${className}`}>
        <img src={imageUrl} alt="" className="absolute inset-0 h-full w-full object-cover" style={{ objectPosition: position, filter }} />
        {shade && <div className="absolute inset-0" style={shade} />}
      </div>
      <figcaption className="mt-1 text-center text-[11px] text-gray-400">{label}</figcaption>
    </figure>
  )

  return (
    <div className="mt-5 border-t border-white/10 pt-4">
      <p className="mb-3 text-xs uppercase tracking-wider text-emerald-400">{t('io_title')}</p>

      <p id="focal-help" className="mb-2 text-[11px] leading-relaxed text-gray-400">{t('io_focal')}</p>
      <div
        role="slider" tabIndex={0} aria-label={t('io_focal_aria')} aria-describedby="focal-help"
        aria-valuetext={`${focal.x}% ${focal.y}%`} aria-valuenow={focal.x} aria-valuemin={0} aria-valuemax={100}
        onKeyDown={move}
        onClick={(event) => {
          const box = event.currentTarget.getBoundingClientRect()
          onChange('focal', focalFromClick(event.clientX - box.left, event.clientY - box.top, box.width, box.height))
        }}
        className="relative mb-2 cursor-crosshair overflow-hidden rounded-lg border border-white/15 focus-visible:outline focus-visible:outline-2 focus-visible:outline-emerald-400"
      >
        <img src={imageUrl} alt="" draggable={false} className="block h-auto w-full select-none" style={{ filter }} />
        <span aria-hidden="true" className="pointer-events-none absolute h-5 w-5 -translate-x-1/2 -translate-y-1/2 rounded-full border-2 border-white bg-emerald-400/70 shadow"
          style={{ left: `${focal.x}%`, top: `${focal.y}%` }} />
      </div>
      <button type="button" onClick={() => onChange('focal', null)} className="mb-3 min-h-[32px] rounded border border-white/15 px-3 text-[11px] text-gray-300 hover:border-white/40">{t('io_center')}</button>

      <div className="mb-4 flex items-end gap-3">
        {preview('aspect-[9/19.5] w-14', t('io_phone'))}
        {preview('aspect-video w-40', t('io_desktop'))}
      </div>

      {background && (
        <>
          <SliderField label={t('io_darken')} min={0} max={0.8} value={darken} onChange={(value) => onChange('overlayOpacity', value)} />
          {contrast !== null && contrast < AA_TEXT && (
            <p role="status" className="-mt-3 mb-4 rounded border border-amber-400/30 bg-amber-400/10 px-3 py-2 text-[11px] leading-relaxed text-amber-200">
              {t('io_contrast').replace('{n}', contrast.toFixed(1))}
            </p>
          )}
        </>
      )}

      <ToggleField label={t('io_bw')} value={Boolean(options.grayscale)} onChange={(value) => onChange('grayscale', value)} />
      <ToggleField label={t('io_decorative')} value={decorative} onChange={(value) => onChange('decorative', value)} />
      {!decorative && (
        <label className="mb-5 block">
          <span className="mb-1.5 block text-xs uppercase tracking-wider text-gray-400">{t('io_alt')}</span>
          <input type="text" maxLength={200} value={options.alt || ''} onChange={(event) => onChange('alt', event.target.value)}
            className="w-full rounded-lg border border-white/10 bg-[#111] px-3 py-2 text-sm text-white outline-none transition focus:border-emerald-500" />
          <span className="mt-1 block text-[11px] text-gray-500">{t('io_alt_hint')}</span>
        </label>
      )}
    </div>
  )
}
