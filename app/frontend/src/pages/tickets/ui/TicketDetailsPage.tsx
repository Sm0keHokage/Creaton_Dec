import { useEffect, useState, type FormEvent } from 'react'
import { Link, useParams } from 'react-router'
import { errorText } from '@/shared/api/client.ts'
import { replyTicket, ticket } from '@/shared/api/portal.ts'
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
      {item.can_repeat && item.service_id ? (
        <Link to={`${routes.newTicket(String(item.service_id))}?repeat=${item.id}`} className="text-sm font-medium text-brand">
          Повторить
        </Link>
      ) : null}
    </div>
  )
}
