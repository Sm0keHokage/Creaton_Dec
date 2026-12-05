import { useEffect, useState } from 'react'
import { Link } from 'react-router'
import { errorText } from '@/shared/api/client.ts'
import { tickets } from '@/shared/api/portal.ts'
import type { TicketShort } from '@/shared/api/types.ts'
import { routes } from '@/shared/config/routes.ts'

export function TicketsPage() {
  const [items, setItems] = useState<TicketShort[] | null>(null)
  const [error, setError] = useState<string | null>(null)

  useEffect(() => {
    let cancelled = false
    tickets(undefined, 50)
      .then((page) => {
        if (!cancelled) setItems(page.items)
      })
      .catch((reason: unknown) => {
        if (!cancelled) setError(errorText(reason))
      })
    return () => {
      cancelled = true
    }
  }, [])

  return (
    <div className="mx-auto w-full max-w-[1200px] px-5 py-5 xl:pr-[var(--dock,12rem)]">
      <h1 className="text-2xl font-bold">Мои заявки</h1>
      {error ? <p className="mt-4 text-sm text-danger">{error}</p> : null}
      {items === null && !error ? <p className="mt-4 text-sm text-muted">Загружаем заявки…</p> : null}
      {items && items.length === 0 ? <p className="mt-4 text-sm text-muted">Заявок пока нет.</p> : null}
      <ul className="mt-4 overflow-hidden rounded-panel bg-white shadow-card">
        {(items ?? []).map((ticket) => (
          <li key={ticket.id} className="border-b border-line last:border-b-0">
            <Link to={routes.ticket(String(ticket.id))} className="flex items-center justify-between gap-3 px-4 py-3 hover:bg-canvas">
              <span>
                <span className="block text-sm font-medium">{ticket.title}</span>
                <span className="mt-0.5 block text-xs text-muted">
                  № {ticket.number ?? ticket.id} · {ticket.stage.label}
                </span>
              </span>
              <span className={['text-xs font-medium', ticket.waiting_for_user ? 'text-[#C2410C]' : 'text-brand'].join(' ')}>{ticket.status_label}</span>
            </Link>
          </li>
        ))}
      </ul>
    </div>
  )
}
