import { useEffect, useState } from 'react'
import { Link } from 'react-router'
import { ChevronRight, Inbox, Plus, RotateCcw } from 'lucide-react'
import { errorText } from '@/shared/api/client.ts'
import { tickets } from '@/shared/api/portal.ts'
import type { TicketShort } from '@/shared/api/types.ts'
import { routes } from '@/shared/config/routes.ts'

type Filter = 'all' | 'active' | 'waiting' | 'closed'

const filters: { id: Filter; label: string }[] = [
  { id: 'all', label: 'Все' },
  { id: 'active', label: 'Активные' },
  { id: 'waiting', label: 'Ждут ответа' },
  { id: 'closed', label: 'Завершённые' },
]

function formatDate(value: string | null, withTime = false) {
  if (!value) return null
  return new Date(value).toLocaleString('ru-RU', {
    day: 'numeric',
    month: 'short',
    ...(withTime ? { hour: '2-digit', minute: '2-digit' } : {}),
  })
}

function statusTone(ticket: TicketShort) {
  if (ticket.waiting_for_user) return 'bg-[#FFF4E5] text-[#B45309]'
  if (ticket.status === 'cancelled') return 'bg-[#FEF2F2] text-[#B91C1C]'
  if (ticket.status === 'done' || ticket.status === 'closed') return 'bg-brand-soft text-brand'
  return 'bg-[#EEF3FF] text-[#2450C8]'
}

function progressTone(ticket: TicketShort) {
  if (ticket.status === 'cancelled') return 'bg-[#FCA5A5]'
  if (ticket.status === 'done' || ticket.status === 'closed') return 'bg-brand'
  return 'bg-brand'
}

function TicketCard({ ticket }: { ticket: TicketShort }) {
  const stage = ticket.stage.index
  const closed = ticket.status === 'done' || ticket.status === 'closed'
  return (
    <Link
      to={routes.ticket(String(ticket.id))}
      className="group block rounded-panel bg-white p-5 shadow-card transition hover:-translate-y-0.5 hover:shadow-[0_14px_36px_rgb(8_26_62/10%)]"
    >
      <div className="flex items-start justify-between gap-4">
        <div className="min-w-0">
          <span className={`inline-flex rounded-full px-2.5 py-1 text-[11px] font-medium ${statusTone(ticket)}`}>
            {ticket.status_label}
          </span>
          <h2 className="mt-2 truncate text-lg font-bold">{ticket.title}</h2>
          <p className="mt-1 text-xs text-muted">
            № {ticket.number ?? ticket.id} · создана {formatDate(ticket.created_at)}
          </p>
        </div>
        <ChevronRight className="mt-1 size-5 shrink-0 text-muted transition group-hover:translate-x-0.5 group-hover:text-brand" />
      </div>

      <div className="mt-4">
        <div className="flex gap-1.5">
          {[1, 2, 3].map((step) => (
            <span
              key={step}
              className={`h-1.5 flex-1 rounded-full ${step <= stage ? progressTone(ticket) : 'bg-line'}`}
            />
          ))}
        </div>
        <div className="mt-2 flex flex-wrap items-center justify-between gap-2 text-xs">
          <span className="text-muted">
            {closed ? 'Завершена' : `Этап ${Math.max(stage, 1)} из ${ticket.stage.total} · ${ticket.stage.label}`}
          </span>
          <span className={ticket.waiting_for_user ? 'font-medium text-[#B45309]' : 'text-muted'}>
            {ticket.waiting_for_user
              ? 'Нужен ваш ответ'
              : ticket.due_at
                ? `Срок до ${formatDate(ticket.due_at)}`
                : ticket.status_label}
          </span>
        </div>
      </div>

      {ticket.waiting_for_user ? (
        <p className="mt-3 rounded-control bg-[#FFF8EC] px-3 py-2 text-xs text-[#8A4B08]">
          Исполнитель ждёт данные или подтверждение результата.
        </p>
      ) : null}

      <div className="mt-3 flex items-center gap-3 text-xs">
        {ticket.can_repeat ? (
          <span className="inline-flex items-center gap-1 font-medium text-brand">
            <RotateCcw className="size-3.5" /> Повторить
          </span>
        ) : null}
        {ticket.is_free_form ? <span className="rounded-full bg-canvas px-2 py-0.5 text-muted">Своими словами</span> : null}
      </div>
    </Link>
  )
}

export function TicketsPage() {
  const [filter, setFilter] = useState<Filter>('all')
  const [items, setItems] = useState<TicketShort[] | null>(null)
  const [total, setTotal] = useState(0)
  const [error, setError] = useState<string | null>(null)

  useEffect(() => {
    let cancelled = false
    tickets(filter === 'all' ? undefined : filter, 50)
      .then((page) => {
        if (cancelled) return
        setItems(page.items)
        setTotal(page.total)
      })
      .catch((reason: unknown) => {
        if (!cancelled) setError(errorText(reason))
      })
    return () => {
      cancelled = true
    }
  }, [filter])

  return (
    <div className="mx-auto flex w-full max-w-[1100px] flex-col gap-4 px-5 py-5 xl:pr-[var(--dock,12rem)]">
      <section className="rounded-hero bg-hero px-6 py-6 text-white sm:px-8 sm:py-7">
        <p className="text-[11px] font-medium tracking-[0.08em] text-[#8FC7B4] uppercase">Сервисный портал</p>
        <div className="mt-2 flex flex-wrap items-end justify-between gap-4">
          <div>
            <h1 className="text-3xl font-bold tracking-tight">Мои заявки</h1>
            <p className="mt-2 max-w-xl text-sm text-white/75">
              Видно, на каком этапе заявка, что ждёт от вас и кому она ушла.
            </p>
          </div>
          <Link
            to={routes.freeTicket}
            className="inline-flex h-10 items-center gap-2 rounded-control bg-white px-4 text-sm font-medium text-brand hover:bg-brand-soft"
          >
            <Plus className="size-4" /> Создать заявку
          </Link>
        </div>
      </section>

      <div className="flex flex-wrap items-center gap-2">
        {filters.map((item) => (
          <button
            key={item.id}
            type="button"
            onClick={() => {
              setItems(null)
              setError(null)
              setFilter(item.id)
            }}
            className={`h-9 rounded-full px-3.5 text-sm font-medium ${
              filter === item.id ? 'bg-brand text-white' : 'bg-white text-muted shadow-card hover:text-ink'
            }`}
          >
            {item.label}
          </button>
        ))}
        <span className="ml-auto text-xs text-muted">{total ? `${total} заявок` : ''}</span>
      </div>

      {error ? <p className="text-sm text-danger">{error}</p> : null}
      {items === null && !error ? <p className="text-sm text-muted">Загружаем заявки…</p> : null}

      {items && items.length === 0 ? (
        <div className="rounded-panel bg-white p-8 text-center shadow-card">
          <span className="mx-auto grid size-12 place-items-center rounded-full bg-brand-soft text-brand">
            <Inbox className="size-5" />
          </span>
          <p className="mt-3 text-sm font-medium">Здесь пока пусто</p>
          <p className="mt-1 text-sm text-muted">
            {filter === 'all' ? 'У вас ещё нет заявок. Начните с поиска услуги.' : 'По этому фильтру заявок нет.'}
          </p>
          <Link to={routes.search} className="mt-4 inline-flex text-sm font-medium text-brand">
            Найти услугу
          </Link>
        </div>
      ) : null}

      <div className="grid gap-3 md:grid-cols-2">
        {(items ?? []).map((ticket) => (
          <TicketCard key={ticket.id} ticket={ticket} />
        ))}
      </div>
    </div>
  )
}
