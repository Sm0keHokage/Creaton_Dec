import { useEffect, useState, type FormEvent } from 'react'
import { Link, useParams } from 'react-router'
import { ArrowLeft, CheckCircle2, Clock3, MessageSquare, RotateCcw, Star, UserRound } from 'lucide-react'
import { errorText } from '@/shared/api/client.ts'
import { rateTicket, replyTicket, ticket } from '@/shared/api/portal.ts'
import type { Ticket } from '@/shared/api/types.ts'
import { routes } from '@/shared/config/routes.ts'
import { useSession } from '@/features/session/model.ts'

function formatDate(value: string | null, withTime = false) {
  if (!value) return '—'
  return new Date(value).toLocaleString('ru-RU', {
    day: 'numeric',
    month: 'long',
    year: 'numeric',
    ...(withTime ? { hour: '2-digit', minute: '2-digit' } : {}),
  })
}

function statusTone(item: Ticket) {
  if (item.waiting_for_user) return 'bg-[#FFF4E5] text-[#B45309]'
  if (item.status === 'cancelled') return 'bg-[#FEF2F2] text-[#B91C1C]'
  if (item.status === 'done' || item.status === 'closed') return 'bg-brand-soft text-brand'
  return 'bg-[#EEF3FF] text-[#2450C8]'
}

export function TicketDetailsPage() {
  const { ticketId = '' } = useParams()
  const refreshCounts = useSession((state) => state.refreshCounts)
  const [item, setItem] = useState<Ticket | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [reply, setReply] = useState('')
  const [pending, setPending] = useState(false)
  const [ratingPending, setRatingPending] = useState(false)

  useEffect(() => {
    let cancelled = false
    ticket(Number(ticketId))
      .then((next) => {
        if (!cancelled) setItem(next)
      })
      .catch((reason: unknown) => {
        if (!cancelled) setError(errorText(reason))
      })
    return () => {
      cancelled = true
    }
  }, [ticketId])

  async function sendReply(event: FormEvent) {
    event.preventDefault()
    if (!item) return
    setPending(true)
    setError(null)
    try {
      const next = await replyTicket(item.id, reply)
      setItem(next)
      setReply('')
      void refreshCounts()
    } catch (reason) {
      setError(errorText(reason))
    } finally {
      setPending(false)
    }
  }

  async function rate(value: number) {
    if (!item) return
    setRatingPending(true)
    setError(null)
    try {
      setItem(await rateTicket(item.id, value))
    } catch (reason) {
      setError(errorText(reason))
    } finally {
      setRatingPending(false)
    }
  }

  if (error && !item) return <p className="mx-auto max-w-3xl px-5 py-10 text-sm text-danger">{error}</p>
  if (!item) return <p className="mx-auto max-w-3xl px-5 py-10 text-sm text-muted">Загружаем заявку…</p>

  const closed = item.status === 'done' || item.status === 'closed'
  const profileKeys = new Set(['fio', 'phone', 'email', 'department', 'business_unit'])
  const fieldLabels: Record<string, string> = {
    what: 'Что происходит',
    printer: 'Принтер или кабинет',
    system: 'Система',
    program: 'Программа',
    folder: 'Папка',
    reason: 'Для чего нужен доступ',
    year: 'Год',
    copies: 'Экземпляров',
    delivery: 'Доставка',
    counterparty: 'Контрагент',
    doc_number: 'Номер и дата документа',
    deputy: 'Кто замещает',
    date_from: 'С',
    date_to: 'По',
    employee: 'Сотрудник',
    comment: 'Комментарий',
  }
  const fields = Object.entries(item.fields)
    .filter(([key, value]) => !profileKeys.has(key) && value !== null && value !== undefined && String(value).trim())
    .map(([key, value]) => [fieldLabels[key] ?? key, value] as const)
  const stage = Math.max(item.stage.index, 1)

  return (
    <div className="mx-auto flex w-full max-w-[1100px] flex-col gap-4 px-5 py-5 xl:pr-[var(--dock,12rem)]">
      <Link to={routes.tickets} className="inline-flex items-center gap-1.5 text-sm text-muted hover:text-ink">
        <ArrowLeft className="size-4" /> Мои заявки
      </Link>

      <section className="rounded-panel bg-white p-5 shadow-card sm:p-6">
        <div className="flex flex-wrap items-start justify-between gap-4">
          <div className="min-w-0">
            <span className={`inline-flex rounded-full px-2.5 py-1 text-[11px] font-medium ${statusTone(item)}`}>
              {item.status_label}
            </span>
            <h1 className="mt-2 text-2xl font-bold tracking-tight">{item.title}</h1>
            <p className="mt-1 text-xs text-muted">
              № {item.number ?? item.id} · создана {formatDate(item.created_at, true)}
            </p>
          </div>
          <div className="flex flex-wrap gap-2">
            {item.can_repeat && item.service_id ? (
              <Link
                to={`${routes.newTicket(String(item.service_id))}?repeat=${item.id}`}
                className="inline-flex h-9 items-center gap-1.5 rounded-control border border-line px-3 text-sm font-medium hover:bg-canvas"
              >
                <RotateCcw className="size-4" /> Повторить
              </Link>
            ) : null}
            {item.can_thank_executor ? (
              <Link
                to={`${routes.thanksNew}?ticket_id=${item.id}`}
                className="inline-flex h-9 items-center gap-1.5 rounded-control bg-brand px-3 text-sm font-medium text-white hover:bg-brand-hover"
              >
                Поблагодарить
              </Link>
            ) : null}
          </div>
        </div>

        <div className="mt-5">
          <div className="flex gap-1.5">
            {[1, 2, 3].map((step) => (
              <span
                key={step}
                className={`h-1.5 flex-1 rounded-full ${step <= stage ? (item.status === 'cancelled' ? 'bg-[#FCA5A5]' : 'bg-brand') : 'bg-line'}`}
              />
            ))}
          </div>
          <div className="mt-2 flex flex-wrap justify-between gap-2 text-xs">
            <span className="text-muted">
              {closed ? 'Заявка завершена' : `Этап ${stage} из ${item.stage.total} · ${item.stage.label}`}
            </span>
            <span className={item.waiting_for_user ? 'font-medium text-[#B45309]' : 'text-muted'}>
              {item.waiting_for_user ? 'Нужен ваш ответ' : item.due_at ? `Срок до ${formatDate(item.due_at)}` : ''}
            </span>
          </div>
        </div>
      </section>

      <div className="grid items-start gap-4 xl:grid-cols-[minmax(0,1fr)_320px]">
        <div className="flex flex-col gap-4">
          {item.description || item.query_text ? (
            <section className="rounded-panel bg-white p-5 shadow-card">
              <h2 className="text-sm font-semibold">Что случилось</h2>
              {item.query_text ? <p className="mt-2 text-sm leading-relaxed">{item.query_text}</p> : null}
              {item.description ? <p className="mt-2 text-sm leading-relaxed text-muted">{item.description}</p> : null}
            </section>
          ) : null}

          {fields.length ? (
            <section className="rounded-panel bg-white p-5 shadow-card">
              <h2 className="text-sm font-semibold">Детали заявки</h2>
              <dl className="mt-3 grid gap-3 sm:grid-cols-2">
                {fields.map(([key, value]) => (
                  <div key={key}>
                    <dt className="text-xs text-muted">{key}</dt>
                    <dd className="mt-0.5 text-sm">{String(value)}</dd>
                  </div>
                ))}
              </dl>
            </section>
          ) : null}

          <section className="rounded-panel bg-white p-5 shadow-card">
            <h2 className="flex items-center gap-2 text-sm font-semibold">
              <Clock3 className="size-4 text-brand" /> История
            </h2>
            <ol className="mt-4 border-l border-line">
              {item.history.map((entry, index) => (
                <li key={`${entry.created_at}-${index}`} className="relative ml-4 pb-5 last:pb-0">
                  <span className="absolute top-1 -left-[1.32rem] size-2.5 rounded-full border-2 border-white bg-brand" />
                  <p className="text-sm font-medium">{entry.status_label}</p>
                  {entry.comment ? <p className="mt-1 text-sm text-muted">{entry.comment}</p> : null}
                  <p className="mt-1 text-[11px] text-muted">
                    {formatDate(entry.created_at, true)}
                    {entry.author ? ` · ${entry.author}` : ''}
                  </p>
                </li>
              ))}
            </ol>
          </section>

          {item.waiting_for_user ? (
            <form onSubmit={(event) => void sendReply(event)} className="rounded-panel bg-white p-5 shadow-card">
              <h2 className="flex items-center gap-2 text-sm font-semibold">
                <MessageSquare className="size-4 text-brand" /> Ответ исполнителю
              </h2>
              <p className="mt-1 text-xs text-muted">Заявка ждёт ваших данных или подтверждения.</p>
              <textarea
                value={reply}
                onChange={(event) => setReply(event.target.value)}
                required
                rows={4}
                className="mt-3 w-full rounded-control border border-line px-3 py-2 text-sm outline-none focus:border-brand"
              />
              {error ? <p className="mt-2 text-sm text-danger">{error}</p> : null}
              <button
                type="submit"
                disabled={pending}
                className="mt-3 h-10 rounded-control bg-brand px-4 text-sm font-medium text-white disabled:opacity-60"
              >
                {pending ? 'Отправляем…' : 'Отправить ответ'}
              </button>
            </form>
          ) : null}

          {closed ? (
            <section className="rounded-panel bg-white p-5 shadow-card">
              <h2 className="text-sm font-semibold">Оцените заявку</h2>
              <p className="mt-1 text-xs text-muted">Оценка помогает улучшать работу сервиса.</p>
              <div className="mt-3 flex items-center gap-1">
                {[1, 2, 3, 4, 5].map((value) => {
                  const active = (item.rating ?? 0) >= value
                  return (
                    <button
                      key={value}
                      type="button"
                      disabled={ratingPending}
                      onClick={() => void rate(value)}
                      className="rounded p-1 transition hover:scale-110 disabled:opacity-60"
                      aria-label={`Оценка ${value} из 5`}
                    >
                      <Star className={active ? 'size-7 fill-star text-star' : 'size-7 text-line'} />
                    </button>
                  )
                })}
              </div>
              {item.rating ? <p className="mt-2 text-xs text-muted">Ваша оценка: {item.rating} из 5</p> : null}
              {error ? <p className="mt-2 text-sm text-danger">{error}</p> : null}
            </section>
          ) : null}
        </div>

        <aside className="flex flex-col gap-4">
          <section className="rounded-panel bg-white p-5 shadow-card">
            <h2 className="text-sm font-semibold">Исполнитель</h2>
            <div className="mt-3 flex items-center gap-3">
              <span className="grid size-10 place-items-center rounded-full bg-brand-soft text-brand">
                <UserRound className="size-5" />
              </span>
              <div>
                <p className="text-sm font-medium">{item.executor_name ?? 'Пока не назначен'}</p>
                <p className="text-xs text-muted">{item.executor_name ? 'Исполнитель заявки' : '1-я линия поддержки'}</p>
              </div>
            </div>
            <dl className="mt-4 flex flex-col gap-2 text-xs">
              <div className="flex justify-between gap-2">
                <dt className="text-muted">Создана</dt>
                <dd>{formatDate(item.created_at)}</dd>
              </div>
              <div className="flex justify-between gap-2">
                <dt className="text-muted">Срок</dt>
                <dd>{formatDate(item.due_at)}</dd>
              </div>
              <div className="flex justify-between gap-2">
                <dt className="text-muted">Источник</dt>
                <dd>{item.is_free_form ? 'Своими словами' : 'Каталог'}</dd>
              </div>
            </dl>
          </section>

          {closed ? (
            <section className="rounded-panel bg-brand-soft p-5">
              <p className="flex items-center gap-2 text-sm font-semibold text-brand">
                <CheckCircle2 className="size-4" /> Заявка выполнена
              </p>
              <p className="mt-1 text-xs text-brand/80">
                Если проблема вернулась — создайте повторную заявку, поля уже будут заполнены.
              </p>
            </section>
          ) : null}
        </aside>
      </div>
    </div>
  )
}
