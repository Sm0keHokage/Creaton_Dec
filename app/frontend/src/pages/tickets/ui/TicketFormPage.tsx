import { useEffect, useState, type FormEvent } from 'react'
import { Link, useLocation, useParams, useSearchParams } from 'react-router'
import { errorText } from '@/shared/api/client.ts'
import { createFreeForm, repeatTicket, service } from '@/shared/api/portal.ts'
import type { ServiceDetail, TicketCreated } from '@/shared/api/types.ts'
import { routes } from '@/shared/config/routes.ts'
import { RequestForm } from './RequestForm.tsx'
import { useSession } from '@/features/session/model.ts'

export function TicketFormPage({ kind }: { kind: 'free' | 'service' }) {
  if (kind === 'free') return <FreeForm />
  return <ServiceForm />
}

function ServiceForm() {
  const { serviceId = '' } = useParams()
  const location = useLocation()
  const chatFields = (location.state as { fields?: Record<string, unknown> } | null)?.fields
  const [params] = useSearchParams()
  const repeatId = params.get('repeat')
  const searchId = params.get('search')
  const [detail, setDetail] = useState<ServiceDetail | null>(null)
  const [prefill, setPrefill] = useState<Record<string, unknown> | undefined>()
  const [repeatOfId, setRepeatOfId] = useState<number | undefined>()
  const [error, setError] = useState<string | null>(null)

  useEffect(() => {
    let cancelled = false
    const load = repeatId
      ? repeatTicket(Number(repeatId)).then((next) => {
          if (cancelled) return
          setDetail(next.service)
          setPrefill(next.fields)
          setRepeatOfId(next.repeat_of_id)
        })
      : service(Number(serviceId)).then((next) => {
          if (!cancelled) setDetail(next)
        })
    load.catch((reason: unknown) => {
      if (!cancelled) setError(errorText(reason))
    })
    return () => {
      cancelled = true
    }
  }, [serviceId, repeatId])

  if (error) return <p className="mx-auto max-w-3xl px-5 py-10 text-sm text-danger">{error}</p>
  if (!detail) return <p className="mx-auto max-w-3xl px-5 py-10 text-sm text-muted">Загружаем форму…</p>

  return (
    <div className="mx-auto flex w-full max-w-3xl flex-col gap-4 px-5 py-5">
      <h1 className="text-2xl font-bold">{detail.name}</h1>
      {detail.description ? <p className="text-sm text-muted">{detail.description}</p> : null}
      <RequestForm detail={detail} prefill={prefill ?? chatFields} repeatOfId={repeatOfId} searchId={searchId ? Number(searchId) : undefined} />
    </div>
  )
}

function FreeForm() {
  const [params] = useSearchParams()
  const refreshCounts = useSession((state) => state.refreshCounts)
  const [text, setText] = useState(params.get('text') ?? '')
  const [error, setError] = useState<string | null>(null)
  const [pending, setPending] = useState(false)
  const [created, setCreated] = useState<TicketCreated | null>(null)

  async function submit(event: FormEvent) {
    event.preventDefault()
    setPending(true)
    setError(null)
    try {
      const next = await createFreeForm({ text })
      setCreated(next)
      void refreshCounts()
    } catch (reason) {
      setError(errorText(reason))
    } finally {
      setPending(false)
    }
  }

  if (created) {
    return (
      <div className="mx-auto max-w-3xl px-5 py-10">
        <p className="text-base font-medium">{created.message}</p>
        <Link to={routes.ticket(String(created.ticket.id))} className="mt-4 inline-flex text-sm font-medium text-brand">
          Открыть заявку № {created.ticket.number ?? created.ticket.id}
        </Link>
      </div>
    )
  }

  return (
    <form onSubmit={(event) => void submit(event)} className="mx-auto flex w-full max-w-3xl flex-col gap-4 px-5 py-5">
      <h1 className="text-2xl font-bold">Заявка своими словами</h1>
      <p className="text-sm text-muted">Опишите, что нужно. Заявка уйдёт на первую линию, если в каталоге нет подходящей услуги.</p>
      <textarea value={text} onChange={(event) => setText(event.target.value)} required minLength={3} rows={6} className="rounded-panel border border-line bg-white p-4 text-sm outline-none focus:border-brand" />
      {error ? <p className="text-sm text-danger">{error}</p> : null}
      <button type="submit" disabled={pending} className="h-11 self-start rounded-control bg-brand px-5 text-sm font-medium text-white hover:bg-brand-hover disabled:opacity-60">
        {pending ? 'Отправляем…' : 'Отправить'}
      </button>
    </form>
  )
}
