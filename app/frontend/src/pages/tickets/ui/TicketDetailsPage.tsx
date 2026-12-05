import { useEffect, useState, type FormEvent } from 'react'
import { Link, useParams } from 'react-router'
import { Star } from 'lucide-react'
import { errorText } from '@/shared/api/client.ts'
import { rateTicket, replyTicket, ticket } from '@/shared/api/portal.ts'
import type { Ticket } from '@/shared/api/types.ts'
import { routes } from '@/shared/config/routes.ts'
import { useSession } from '@/features/session/model.ts'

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

  return (
    <div className="mx-auto flex w-full max-w-3xl flex-col gap-4 px-5 py-5">
      <p className="text-sm text-muted">
        № {item.number ?? item.id} · {item.status_label}
      </p>
      <h1 className="text-2xl font-bold">{item.title}</h1>
      <p className="text-sm text-muted">{item.stage.label}</p>
      {item.description ? <p className="text-sm leading-relaxed">{item.description}</p> : null}
      {item.query_text ? <p className="text-sm leading-relaxed">{item.query_text}</p> : null}
      <ul className="flex flex-col gap-2">
        {item.history.map((entry, index) => (
          <li key={`${entry.created_at}-${index}`} className="rounded-card bg-white px-4 py-3 text-sm shadow-card">
            <span className="font-medium">{entry.status_label}</span>
            {entry.comment ? <span className="mt-1 block text-muted">{entry.comment}</span> : null}
            <span className="mt-1 block text-xs text-muted">{new Date(entry.created_at).toLocaleString('ru-RU')}</span>
          </li>
        ))}
      </ul>
      {item.waiting_for_user ? (
        <form onSubmit={(event) => void sendReply(event)} className="flex flex-col gap-3 rounded-panel bg-white p-4 shadow-card">
          <label className="text-sm font-medium" htmlFor="reply">
            Ответ
          </label>
          <textarea id="reply" value={reply} onChange={(event) => setReply(event.target.value)} required rows={4} className="rounded-control border border-line px-3 py-2 text-sm outline-none focus:border-brand" />
          {error ? <p className="text-sm text-danger">{error}</p> : null}
          <button type="submit" disabled={pending} className="h-10 self-start rounded-control bg-brand px-4 text-sm font-medium text-white hover:bg-brand-hover disabled:opacity-60">
            {pending ? 'Отправляем…' : 'Ответить'}
          </button>
        </form>
      ) : null}
      {item.status === 'done' || item.status === 'closed' ? (
        <section className="rounded-panel bg-white p-4 shadow-card">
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
                  className="rounded p-1 text-star transition hover:scale-110 disabled:opacity-60"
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
      {item.can_thank_executor ? (
        <Link to={`${routes.thanksNew}?ticket_id=${item.id}`} className="text-sm font-medium text-brand">
          Поблагодарить исполнителя
        </Link>
      ) : null}
      {item.can_repeat && item.service_id ? (
        <Link to={`${routes.newTicket(String(item.service_id))}?repeat=${item.id}`} className="text-sm font-medium text-brand">
          Повторить
        </Link>
      ) : null}
    </div>
  )
}
