import Txt from '../Txt'
import { useMemo } from 'react'
import { Link, useOutletContext } from 'react-router-dom'
import { useAdminText } from '../useAdminText'
import { useAdminResource } from '../useAdminResource'
import DeletionRequests from '../DeletionRequests'
import { AlertsLine, TodaySessions, TodayStrip } from '../TodayBlocks'
import { fullDate, madridDateKey } from '../overviewToday'
import { useOverviewCards } from '../uiSettingsContext'
import { useEditMode } from '../editModeContext'
import Editable from '../Editable'
import CardFrame from '../EditFrame'
import { overviewLayout } from '../uiSettings'
import { dateKey, normalizeSessions, parseDateKey } from '../requests'
import BusinessPanel from '../BusinessPanel'
import { Badge, Button, Card, EmptyState, ErrorState, Icon, PageHeader, Skeleton, StatCard } from '../ui'
import { adminUrl } from '../adminUrl.js'

const INACTIVE = new Set(['cancelled', 'canceled', 'completed', 'rejected'])

function WeekChart({ days, t }) {
  const max = Math.max(1, ...days.map(day => day.count))
  return (
    <div className="flex h-40 items-end gap-2 sm:gap-3">
      {days.map(day => (
        <div key={day.key} className="flex h-full flex-1 flex-col items-center justify-end gap-2">
          <span className="text-xs tabular-nums text-gray-400">{day.count || ''}</span>
          <div className="flex w-full flex-1 items-end">
            <div
              className={`w-full rounded-t-lg transition-all duration-500 ${day.isToday ? 'bg-emerald-400' : 'bg-emerald-400/35 hover:bg-emerald-400/60'}`}
              style={{ height: `${day.count ? Math.max(8, (day.count / max) * 100) : 4}%`, opacity: day.count ? 1 : 0.25 }}
              title={`${day.label}: ${day.count}`}
            />
          </div>
          <span className={`text-[11px] uppercase ${day.isToday ? 'font-semibold text-emerald-300' : 'text-gray-500'}`}>
            {day.isToday ? t('today') : day.label}
          </span>
        </div>
      ))}
    </div>
  )
}

export default function Overview() {
  const { t, language } = useAdminText()
  const { requests, requestsResource, trials, trialsResource } = useOutletContext()
  const { cards } = useOverviewCards()      // the studio's order, names and hidden cards (the original ones when nothing is saved)
  const edit = useEditMode()
  const editing = !!edit?.isEditing         // while the panel is being edited the hidden cards stay (dimmed) and every card gets its controls
  const stats = useAdminResource('/admin/stats')
  const sessionsResource = useAdminResource('/admin/sessions')
  const today = useAdminResource('/admin/overview/today')       // the "Hoy" blocks: one light request (cached for a few seconds on the server)

  const sessions = useMemo(() => normalizeSessions(sessionsResource.data), [sessionsResource.data])
  const pending = requests.filter(request => request.status === 'pending')
  const pendingTrials = trials.filter(trial => trial.status === 'pending')
  const awaitingTrials = trials.filter(trial => trial.status === 'approved')
  // One square for everything that waits for the admin's approval: training
  // requests (/admin/client-requests) plus trial-session requests
  // (/admin/trial-sessions). They are different data, so they are summed
  // instead of one being dropped. The square opens the queue with more items
  // waiting (ties go to requests); both queues keep their sidebar badges.
  const totalPending = pending.length + pendingTrials.length
  const pendingTarget = pendingTrials.length > pending.length ? adminUrl('/trials') : adminUrl('/requests')
  const pendingLoading = (requestsResource.loading && !requestsResource.data) || (trialsResource.loading && !trialsResource.data)
  const pendingHint = totalPending
    ? `${t('stat_requests_short')}: ${pending.length} · ${t('stat_trials_short')}: ${pendingTrials.length}`
    : awaitingTrials.length ? `${awaitingTrials.length} ${t('tr_awaiting_hint')}` : t('pending_hint_none')
  const locale = language === 'es' ? 'es-ES' : 'en-GB'
  const dateText = fullDate(today.data?.date || madridDateKey(), locale)      // "martes, 17 de noviembre": the studio's day (Europe/Madrid)

  const { week, upcoming } = useMemo(() => {
    const today = new Date()
    today.setHours(0, 0, 0, 0)
    // Trial sessions count too: pending ones are shown as such, approved ones
    // wait for the client, confirmed ones are firm. Rejected, declined and
    // cancelled trials are not sessions.
    const trialSessions = trials
      .filter(trial => ['pending', 'approved', 'confirmed'].includes(trial.status) && trial.date)
      .map(trial => ({
        id: `trial-${trial.id}`, client: trial.name || '—', trainer: trial.trainer || '—',
        date: trial.date, time: String(trial.time || '').slice(0, 5), status: trial.status, isTrial: true
      }))
    const active = [...sessions.filter(session => !INACTIVE.has(session.status.toLowerCase())), ...trialSessions]
    const days = Array.from({ length: 7 }, (_, offset) => {
      const date = new Date(today)
      date.setDate(today.getDate() + offset)
      const key = dateKey(date)
      return {
        key,
        isToday: offset === 0,
        label: date.toLocaleDateString(locale, { weekday: 'short' }),
        count: active.filter(session => session.date === key).length
      }
    })
    // Nearest first, and only sessions that have not started yet: a session
    // earlier today whose time has passed is no longer "upcoming".
    const now = new Date()
    const nowStamp = `${dateKey(now)} ${String(now.getHours()).padStart(2, '0')}:${String(now.getMinutes()).padStart(2, '0')}`
    const stamp = session => `${session.date} ${session.time}`
    const next = active
      .filter(session => stamp(session) >= nowStamp)
      .sort((a, b) => stamp(a).localeCompare(stamp(b)))
      .slice(0, 6)
    return { week: days, upcoming: next }
  }, [sessions, trials, locale])

  const formatDay = (key) => parseDateKey(key).toLocaleDateString(locale, { weekday: 'short', day: 'numeric', month: 'short' })

  // The blocks in the studio's order (with no configuration: the Hoy blocks, the KPIs, the big cards in rows of 5 columns, the business panel as a full row).
  const layout = overviewLayout(cards, { showHidden: editing })
  const statNode = {
    stat_clients: <StatCard label={t('stat_clients')} editKey="overview:stat_clients" value={stats.data?.users ?? '—'} icon="clients" loading={stats.loading && !stats.data} to={adminUrl('/clients')} />,
    stat_sessions: <StatCard label={t('stat_sessions')} editKey="overview:stat_sessions" value={stats.data?.sessions ?? '—'} icon="calendar" loading={stats.loading && !stats.data} to={adminUrl('/clients')} />,
    stat_pending: (
      <StatCard
        label={t('stat_pending_total')} editKey="overview:stat_pending" value={totalPending} icon="requests" tone="amber" to={pendingTarget}
        hint={pendingHint} loading={pendingLoading}
      />
    )
  }
  const SPAN = { 2: 'lg:col-span-2', 3: 'lg:col-span-3' }
  const labelOf = (card) => card.custom || t(card.titleKey)             // the name of a card for the buttons of the edit mode
  const orderOf = (card) => cards.findIndex(candidate => candidate.key === card.key)
  const bigCard = {
    week: (span) => (
      <Card key="week" className={`p-6 ${SPAN[span]}`}>
        <Editable as="h2" keyPath="overview:week" defaultText={t('week_title')} className="text-lg font-semibold" />
        <p className="mb-6 text-sm text-gray-500">{t('week_sub')}</p>
        {sessionsResource.error
          ? <ErrorState message={t('load_error')} retryLabel={t('retry')} onRetry={sessionsResource.reload} />
          : sessionsResource.loading && !sessionsResource.data
            ? <Skeleton className="h-40 w-full" />
            : <WeekChart days={week} t={t} />}
      </Card>
    ),
    pending: (span) => (
      <Card key="pending" className={`p-6 ${SPAN[span]}`}>
        <div className="mb-4 flex items-center justify-between">
          <Editable as="h2" keyPath="overview:pending" defaultText={t('pending_title')} className="text-lg font-semibold" />
          <Link to={adminUrl('/requests')} className="inline-flex min-h-[44px] items-center whitespace-nowrap text-sm text-emerald-300 hover:text-emerald-200"><Txt id="overview.view_all" /> →</Link>
        </div>
        {requestsResource.error
          ? <ErrorState message={t('load_error')} retryLabel={t('retry')} onRetry={requestsResource.reload} />
          : requestsResource.loading && !requestsResource.data
            ? <div className="space-y-3"><Skeleton className="h-14" /><Skeleton className="h-14" /></div>
            : pending.length === 0
              ? <EmptyState icon="check" title={<Txt id="overview.pending_empty" />} />
              : <ul className="space-y-2">
                {pending.slice(0, 4).map(request => (
                  <li key={request.id}>
                    <Link to={adminUrl('/requests')} className="flex items-center justify-between gap-3 rounded-xl border border-white/[0.07] bg-white/[0.02] px-4 py-3 transition hover:border-amber-400/30 hover:bg-amber-400/5">
                      <span className="min-w-0">
                        <span className="block truncate font-medium">{request.client}</span>
                        <span className="block truncate text-xs text-gray-500">{request.plan} · {request.perWeek} {t('req_per_week')}</span>
                      </span>
                      <Badge tone="amber">{t('st_pending')}</Badge>
                    </Link>
                  </li>
                ))}
              </ul>}
      </Card>
    ),
    upcoming: (span) => (
      <Card key="upcoming" className={`p-6 ${SPAN[span]}`}>
        <Editable as="h2" keyPath="overview:upcoming" defaultText={t('upcoming_title')} className="mb-4 text-lg font-semibold" />
        {sessionsResource.error
          ? <ErrorState message={t('load_error')} retryLabel={t('retry')} onRetry={sessionsResource.reload} />
          : sessionsResource.loading && !sessionsResource.data
            ? <div className="space-y-3"><Skeleton className="h-12" /><Skeleton className="h-12" /><Skeleton className="h-12" /></div>
            : upcoming.length === 0
              ? <EmptyState icon="calendar" title={<Txt id="overview.upcoming_empty" />} />
              : <ul className="divide-y divide-white/[0.06]">
                {upcoming.map(session => (
                  <li key={session.id} className="flex items-center gap-4 py-3">
                    <span className="flex h-11 w-11 shrink-0 flex-col items-center justify-center rounded-xl bg-emerald-400/10 text-emerald-300">
                      <span className="text-[10px] uppercase leading-none">{parseDateKey(session.date).toLocaleDateString(locale, { month: 'short' })}</span>
                      <span className="text-base font-semibold leading-tight">{parseDateKey(session.date).getDate()}</span>
                    </span>
                    <span className="min-w-0 flex-1">
                      <span className="flex items-center gap-2 font-medium">
                        <span className="truncate">{session.client}</span>
                        {session.isTrial && <Badge tone={{ pending: 'amber', approved: 'sky', confirmed: 'emerald' }[session.status]}>{t(`trial_b_${session.status}`)}</Badge>}
                      </span>
                      <span className="block truncate text-xs text-gray-500">{formatDay(session.date)} · {session.trainer}</span>
                    </span>
                    <span className="flex items-center gap-1.5 text-sm tabular-nums text-gray-300"><Icon name="clock" className="h-4 w-4 text-gray-500" />{session.time}</span>
                  </li>
                ))}
              </ul>}
      </Card>
    ),
    quick: (span) => (
      <Card key="quick" className={`p-6 ${SPAN[span]}`}>
        <Editable as="h2" keyPath="overview:quick" defaultText={t('quick_title')} className="mb-4 text-lg font-semibold" />
        <div className="space-y-2">
          {[
            { to: adminUrl('/landing-editor'), icon: 'landing', title: <Txt id="overview.qa_landing" />, text: t('qa_landing_desc') },
            { to: adminUrl('/videos'), icon: 'video', title: <Txt id="overview.qa_videos" />, text: <Txt id="overview.qa_videos_desc" /> },
            { to: adminUrl('/clients'), icon: 'clients', title: <Txt id="overview.qa_clients" />, text: <Txt id="overview.qa_clients_desc" /> }
          ].map(action => (
            <Link key={action.to} to={action.to} className="group flex items-center gap-4 rounded-xl border border-white/[0.07] bg-white/[0.02] p-4 transition hover:border-emerald-400/30 hover:bg-emerald-400/5">
              <span className="flex h-10 w-10 shrink-0 items-center justify-center rounded-xl bg-emerald-400/10 text-emerald-300"><Icon name={action.icon} /></span>
              <span className="min-w-0 flex-1">
                <span className="block font-medium">{action.title}</span>
                <span className="block truncate text-xs text-gray-500">{action.text}</span>
              </span>
              <Icon name="arrow" className="h-4 w-4 text-gray-600 transition group-hover:translate-x-0.5 group-hover:text-emerald-300" />
            </Link>
          ))}
        </div>
      </Card>
    )
  }

  const frame = (card, node, className = '') => (editing
    ? <CardFrame key={card.key} card={card} label={labelOf(card)} index={orderOf(card)} count={cards.length} className={className}>{node}</CardFrame>
    : node)
  const wideNode = {
    today_strip: <TodayStrip today={today} />,
    today_sessions: <TodaySessions today={today} />,
    alerts: <AlertsLine today={today} />,
    deletions: (
      <div id="deletion-requests" className="scroll-mt-6">
        <DeletionRequests />
        {editing && <p className="text-xs text-gray-400">{t('ov_deletions_hint')}</p>}
      </div>
    )
  }

  return (
    <div className="admin-fade">
      <PageHeader
        pageKey="overview"
        title={t('ov_page_title')}
        subtitle={dateText}
        actions={<Button variant="secondary" onClick={() => { today.reload(); stats.reload(); sessionsResource.reload(); requestsResource.reload(); trialsResource.reload() }}>
          <Icon name="refresh" className="h-4 w-4" /><Txt id="overview.refresh" />
        </Button>}
      />

      <div className="flex flex-col gap-6">
        {layout.map((block, index) => {
          if (block.type === 'wide') return <div key={block.card.key} className="contents">{frame(block.card, wideNode[block.card.key])}</div>
          if (block.type === 'business') return <div key="business" className="contents">{frame(block.card, <BusinessPanel sessions={sessions} trials={trials} />)}</div>
          if (block.type === 'stats') {
            return (
              <section key="stats" className="grid grid-cols-2 gap-4 sm:grid-cols-3">
                {block.cards.map((card, position) => {
                  // with an odd number of cards the last one takes the whole row on a phone (the original third card did)
                  const last = block.cards.length % 2 === 1 && position === block.cards.length - 1
                  if (editing) {
                    return <CardFrame key={card.key} card={card} label={labelOf(card)} index={orderOf(card)} count={cards.length} className={last ? 'col-span-2 sm:col-span-1' : ''}>{statNode[card.key]}</CardFrame>
                  }
                  return last
                    ? <div key={card.key} className="col-span-2 sm:col-span-1">{statNode[card.key]}</div>
                    : <div key={card.key} className="contents">{statNode[card.key]}</div>
                })}
              </section>
            )
          }
          return (
            <section key={`row-${index}`} className="grid gap-6 lg:grid-cols-5">
              {block.cards.map(card => frame(card, bigCard[card.key](card.span), SPAN[card.span]))}
            </section>
          )
        })}
      </div>
    </div>
  )
}
