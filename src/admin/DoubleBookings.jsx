import { useAdminText } from './useAdminText'
import { useAdminResource } from './useAdminResource'
import { Badge, Card } from './ui'

// "Estado del sistema": the trainer hours from today on with more than one booking (backend/slot_guard.py). Nothing is ever deleted
// automatically: the ones made on purpose ("Crear igualmente") are marked, and the admin decides what to move or cancel.
export default function DoubleBookings() {
  const { t, language } = useAdminText()
  const resource = useAdminResource('/admin/double-bookings')
  const items = resource.data?.items || []
  if (!items.length) return null
  const day = (value) => new Date(`${value}T12:00:00`).toLocaleDateString(language === 'es' ? 'es-ES' : 'en-GB', { weekday: 'short', day: 'numeric', month: 'short' })
  return (
    <Card className="mb-6 border-amber-400/30 p-5" id="double-bookings">
      <h2 className="text-lg font-semibold">{t('db_title').replace('{n}', items.length)}</h2>
      <p className="mb-4 mt-1 text-sm text-gray-400">{t('db_hint')}</p>
      <ul className="space-y-2">
        {items.map(item => (
          <li key={`${item.trainer_id}-${item.date}-${item.time}`} className="flex flex-wrap items-center gap-2 text-sm">
            <span className="font-semibold tabular-nums">{day(item.date)} · {item.time}</span>
            <span className="text-gray-300">{item.trainer}</span>
            {item.bookings.map(booking => (
              <Badge key={`${booking.kind}-${booking.id}`} tone={booking.double_booked ? 'sky' : booking.kind === 'trial' ? 'amber' : 'neutral'}>
                {t(booking.kind === 'trial' ? 'db_trial' : 'db_session')} #{booking.id}{booking.double_booked ? ` · ${t('db_chosen')}` : ''}
              </Badge>
            ))}
          </li>
        ))}
      </ul>
    </Card>
  )
}
