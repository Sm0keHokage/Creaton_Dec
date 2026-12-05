import { useEffect, useMemo, useState } from 'react'
import { Link } from 'react-router'
import {
  Check,
  ChevronRight,
  Clock,
  FileText,
  Inbox,
  Lock,
  Mail,
  Package,
  Printer,
  RotateCcw,
  Search,
  X,
} from 'lucide-react'
import { errorText } from '@/shared/api/client.ts'
import { tickets } from '@/shared/api/portal.ts'
import type { TicketShort } from '@/shared/api/types.ts'
import { routes } from '@/shared/config/routes.ts'

type Filter = 'all' | 'waiting' | 'active' | 'closed'

const groupFilters: { id: Filter; label: string }[] = [
  { id: 'all', label: 'Все заявки' },
  { id: 'waiting', label: 'Требуют действия' },
  { id: 'active', label: 'Активные' },
  { id: 'closed', label: 'Завершённые' },
]

const statusOrder = ['queued', 'assigned', 'in_progress', 'approval', 'data_request', 'review', 'done', 'closed', 'cancelled']

const statusTitles: Record<string, string> = {
  queued: 'Принята',
  assigned: 'Назначено',
  in_progress: 'В работе',
  approval: 'Согласование',
  data_request: 'Запрос данных',
  review: 'На проверке',
  done: 'Выполнено',
  closed: 'Закрыто',
  cancelled: 'Аннулировано',
}


function formatShort(value: string | null) {
  if (!value) return null
  return new Date(value).toLocaleDateString('ru-RU', { day: '2-digit', month: '2-digit' })
}

function statusTone(status: string) {
  if (status === 'data_request' || status === 'review') return 'bg-[#FDE3CE] text-[#9A3412]'
  if (status === 'cancelled') return 'bg-[#F1F5F9] text-[#64748B]'
  if (status === 'approval') return 'bg-[#E9F0FF] text-[#2450C8]'
  if (status === 'done' || status === 'closed') return 'bg-brand-soft text-brand'
  return 'bg-brand-soft text-brand'
}

function TicketIcon({ ticket }: { ticket: TicketShort }) {
  const title = ticket.title.toLowerCase()
  const className = 'size-5'
  if (title.includes('доступ') || title.includes('учёт') || title.includes('пароль')) return <Lock className={className} aria-hidden="true" />
  if (title.includes('принтер') || title.includes('картридж')) return <Printer className={className} aria-hidden="true" />
  if (title.includes('почт')) return <Mail className={className} aria-hidden="true" />
  if (title.includes('справк') || title.includes('ндфл') || title.includes('доход')) return <FileText className={className} aria-hidden="true" />
  if (title.includes('оборудован')) return <Package className={className} aria-hidden="true" />
  return <FileText className={className} aria-hidden="true" />
}

function actionLabel(ticket: TicketShort) {
  if (ticket.waiting_for_user) return 'Ответить'
  if (ticket.status === 'review') return 'Проверить'
  if (ticket.can_repeat) return 'Повторить'
  return 'Открыть'
}

export function TicketsPage() {
  const [filter, setFilter] = useState<Filter>('all')
  const [status, setStatus] = useState<string>('all')
  const [search, setSearch] = useState('')
  const [applied, setApplied] = useState('')
  const [items, setItems] = useState<TicketShort[] | null>(null)
  const [error, setError] = useState<string | null>(null)

  useEffect(() => {
    let cancelled = false
    tickets(filter === 'all' ? undefined : filter, 50)
      .then((page) => {
        if (cancelled) return
        setItems(page.items)
      })
      .catch((reason: unknown) => {
        if (!cancelled) setError(errorText(reason))
      })
    return () => {
      cancelled = true
    }
  }, [filter])

  const shown = useMemo(() => {
    const query = applied.trim().toLowerCase()
    return (items ?? []).filter((ticket) => {
      if (status !== 'all' && ticket.status !== status) return false
      if (!query) return true
      const haystack = [ticket.title, ticket.number, String(ticket.id)].filter(Boolean).join(' ').toLowerCase()
      return haystack.includes(query)
    })
  }, [items, status, applied])

  const waiting = (items ?? []).find((ticket) => ticket.waiting_for_user)

  const chips = statusOrder

  return (
    <div className="mx-auto flex w-full max-w-[1344px] flex-col gap-4 px-6 pt-6 pb-24">
      <nav className="text-sm text-muted" aria-label="Хлебные крошки">
        <Link to={routes.home} className="hover:text-brand">
          Главная
        </Link>
        <span className="mx-2">›</span>
        <span className="text-ink">Мои заявки</span>
      </nav>

      <div>
        <h1 className="text-[32px] font-bold tracking-tight sm:text-[36px]">Мои заявки</h1>
        <p className="mt-1 text-sm text-muted">Отслеживайте статус и сроки, отвечайте специалистам и открывайте историю обращений.</p>
      </div>

      <section className="relative overflow-hidden rounded-panel bg-gradient-to-br from-[#064F3C] to-[#043A2D] px-6 py-5 text-white">
        <div className="pointer-events-none absolute inset-0 overflow-hidden rounded-panel" aria-hidden="true">
          <svg viewBox="0 0 120 120" className="absolute -top-12 right-[-20px] h-[260px] w-[260px] opacity-[0.09]">
            {[10, 50, 90].map((cy) =>
              [10, 50, 90].map((cx) => <circle key={`${cx}-${cy}`} cx={cx} cy={cy} r="14" fill="#FFFFFF" />),
            )}
          </svg>
        </div>
        <div className="relative">
          <h2 className="text-lg font-bold">Поиск по заявкам</h2>
          <form
            className="relative mt-3 max-w-[820px]"
            onSubmit={(event) => {
              event.preventDefault()
              setApplied(search)
            }}
          >
            <Search className="pointer-events-none absolute top-1/2 left-4 size-4 -translate-y-1/2 text-muted" aria-hidden="true" />
            <input
              value={search}
              onChange={(event) => setSearch(event.target.value)}
              placeholder="Поиск по номеру или названию заявки"
              className="h-12 w-full rounded-control bg-white pr-32 pl-11 text-sm text-ink outline-none placeholder:text-muted"
            />
            {search ? (
              <button
                type="button"
                aria-label="Очистить запрос"
                onClick={() => {
                  setSearch('')
                  setApplied('')
                }}
                className="absolute top-1/2 right-24 grid size-8 -translate-y-1/2 place-items-center text-muted"
              >
                <X className="size-4" aria-hidden="true" />
              </button>
            ) : null}
            <button
              type="submit"
              className="absolute top-1/2 right-1.5 h-9 -translate-y-1/2 rounded-[10px] bg-brand px-4 text-sm font-medium text-white hover:bg-brand-hover"
            >
              Найти
            </button>
          </form>
        </div>
      </section>

      {waiting ? (
        <section className="flex flex-wrap items-center gap-4 rounded-panel bg-[#FFF4E5] px-5 py-4">
          <span className="grid size-9 shrink-0 place-items-center rounded-full bg-[#FDE3CE] text-[#9A3412]">
            <Clock className="size-4" aria-hidden="true" />
          </span>
          <div className="min-w-0 flex-1">
            <span className="inline-flex rounded-md bg-[#FDE3CE] px-2 py-0.5 text-[11px] font-medium text-[#9A3412]">Требуется действие</span>
            <p className="mt-1 text-sm font-semibold">Заявка № {waiting.number ?? waiting.id} ждёт ответа</p>
            <p className="mt-0.5 text-xs text-[#7C4A2A]">
              Уточните данные по заявке «{waiting.title}», чтобы специалист продолжил работу.
            </p>
          </div>
          <Link
            to={routes.ticket(String(waiting.id))}
            className="inline-flex h-9 items-center gap-1 rounded-control bg-[#B45309] px-4 text-sm font-medium text-white hover:bg-[#92400E]"
          >
            Ответить
            <ChevronRight className="size-4" aria-hidden="true" />
          </Link>
        </section>
      ) : null}

      <section className="rounded-panel bg-white px-5 py-4 shadow-card">
        <div className="flex flex-wrap items-center gap-2">
          {groupFilters.map((item) => (
            <button
              key={item.id}
              type="button"
              onClick={() => {
                setFilter(item.id)
                setStatus('all')
                setError(null)
              }}
              className={[
                'inline-flex h-9 items-center gap-1.5 rounded-control px-3 text-sm font-medium',
                filter === item.id ? 'bg-brand-soft text-brand' : 'border border-line bg-white hover:bg-canvas',
              ].join(' ')}
            >
              {filter === item.id ? <Check className="size-4" aria-hidden="true" /> : null}
              {item.label}
            </button>
          ))}
        </div>
        <p className="mt-4 text-xs font-medium text-muted">Статус заявки</p>
        <div className="mt-2 flex flex-wrap items-center gap-2">
          <button
            type="button"
            onClick={() => setStatus('all')}
            className={[
              'inline-flex h-8 items-center gap-1 rounded-control px-3 text-xs font-medium',
              status === 'all' ? 'bg-brand-soft text-brand' : 'border border-line bg-white hover:bg-canvas',
            ].join(' ')}
          >
            {status === 'all' ? <Check className="size-3.5" aria-hidden="true" /> : null}
            Все статусы
          </button>
          {chips.map((code) => (
            <button
              key={code}
              type="button"
              onClick={() => setStatus(code)}
              className={[
                'inline-flex h-8 items-center rounded-control px-3 text-xs font-medium',
                status === code ? 'bg-brand-soft text-brand' : 'border border-line bg-white hover:bg-canvas',
              ].join(' ')}
            >
              {statusTitles[code] ?? code}
            </button>
          ))}
        </div>
      </section>

      {error ? <p className="text-sm text-danger">{error}</p> : null}
      {items === null && !error ? <p className="text-sm text-muted">Загружаем заявки…</p> : null}

      {items ? (
        <section className="overflow-hidden rounded-panel bg-white shadow-card">
          <div className="flex items-center justify-between border-b border-line/70 px-5 py-3">
            <p className="text-sm font-medium">{shown.length} заявок</p>
            <span className="text-xs text-muted">Сначала новые</span>
          </div>

          {shown.length === 0 ? (
            <div className="px-5 py-10 text-center">
              <span className="mx-auto grid size-12 place-items-center rounded-full bg-brand-soft text-brand">
                <Inbox className="size-5" />
              </span>
              <p className="mt-3 text-sm font-medium">Здесь пока пусто</p>
              <p className="mt-1 text-sm text-muted">
                {applied || status !== 'all'
                  ? 'По этому запросу заявок нет. Измените фильтр или поиск.'
                  : 'У вас ещё нет заявок. Начните с поиска услуги.'}
              </p>
              <Link to={routes.search} className="mt-4 inline-flex text-sm font-medium text-brand">
                Найти услугу
              </Link>
            </div>
          ) : (
            <ul>
              {shown.map((ticket) => {
                const waitingRow = ticket.waiting_for_user
                const action = actionLabel(ticket)
                const actionClass = waitingRow
                  ? 'bg-[#B45309] text-white hover:bg-[#92400E]'
                  : action === 'Открыть'
                    ? 'text-brand hover:bg-brand-soft'
                    : 'border border-line text-ink hover:bg-canvas'
                return (
                  <li
                    key={ticket.id}
                    className={[
                      'flex flex-wrap items-center gap-4 border-b border-line/60 px-5 py-4 last:border-b-0',
                      waitingRow ? 'bg-[#FFF8EE]' : '',
                    ].join(' ')}
                  >
                    <span
                      className={[
                        'grid size-10 shrink-0 place-items-center rounded-xl',
                        waitingRow ? 'bg-[#FDE3CE] text-[#9A3412]' : 'bg-brand-soft text-brand',
                      ].join(' ')}
                    >
                      <TicketIcon ticket={ticket} />
                    </span>

                    <div className="min-w-[200px] flex-1">
                      <p className="text-sm font-semibold">{ticket.title}</p>
                      <p className="mt-0.5 text-xs text-muted">
                        № {ticket.number ?? ticket.id}
                        {ticket.due_at ? ` · срок до ${formatShort(ticket.due_at)}` : ticket.created_at ? ` · создана ${formatShort(ticket.created_at)}` : ''}
                        {ticket.is_free_form ? ' · Из письма' : ''}
                      </p>
                    </div>

                    <div className="flex w-[230px] shrink-0 flex-col gap-1">
                      <div className="flex gap-1" aria-hidden="true">
                        {Array.from({ length: Math.max(ticket.stage.total, 1) }, (_, index) => (
                          <span
                            key={index}
                            className={[
                              'h-1 flex-1 rounded-full',
                              index < ticket.stage.index ? 'bg-brand' : ticket.status === 'cancelled' ? 'bg-line' : 'bg-line',
                            ].join(' ')}
                          />
                        ))}
                      </div>
                      <span className="text-[11px] text-muted">
                        {ticket.status === 'done' || ticket.status === 'closed'
                          ? 'Работа выполнена'
                          : ticket.status === 'cancelled'
                            ? 'Заявка аннулирована'
                            : `Этап ${ticket.stage.index} из ${ticket.stage.total} · ${ticket.stage.label}`}
                      </span>
                    </div>

                    <span className={['shrink-0 rounded-full px-2.5 py-1 text-[11px] font-medium', statusTone(ticket.status)].join(' ')}>
                      {statusTitles[ticket.status] ?? ticket.status_label}
                    </span>

                    {action === 'Повторить' && ticket.service_id ? (
                      <Link
                        to={`${routes.newTicket(String(ticket.service_id))}?repeat=${ticket.id}`}
                        className="inline-flex h-9 shrink-0 items-center gap-1.5 rounded-control border border-line px-3 text-xs font-medium hover:bg-canvas"
                      >
                        <RotateCcw className="size-3.5" aria-hidden="true" />
                        Повторить
                      </Link>
                    ) : (
                      <Link
                        to={routes.ticket(String(ticket.id))}
                        className={[
                          'inline-flex h-9 shrink-0 items-center rounded-control px-4 text-xs font-medium',
                          actionClass,
                        ].join(' ')}
                      >
                        {action}
                      </Link>
                    )}
                  </li>
                )
              })}
            </ul>
          )}
        </section>
      ) : null}
    </div>
  )
}
