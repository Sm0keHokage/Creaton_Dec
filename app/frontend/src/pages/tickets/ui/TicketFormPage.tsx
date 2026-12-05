import { useEffect, useState, type FormEvent } from 'react'
import { Link, useLocation, useNavigate, useParams, useSearchParams } from 'react-router'
import { Check, Upload } from 'lucide-react'
import { errorText } from '@/shared/api/client.ts'
import { categories, createFreeForm, repeatTicket, service, uploadAttachment } from '@/shared/api/portal.ts'
import type { Category, ServiceDetail, TicketCreated } from '@/shared/api/types.ts'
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
      <section className="rounded-hero bg-hero px-6 py-6 text-white">
        <p className="text-[11px] font-medium tracking-[0.08em] text-[#8FC7B4] uppercase">Заявка в поддержку</p>
        <h1 className="mt-2 text-2xl font-bold tracking-tight">{detail.name}</h1>
        {detail.description ? <p className="mt-2 max-w-2xl text-sm text-white/75">{detail.description}</p> : null}
      </section>
      <RequestForm detail={detail} prefill={prefill ?? chatFields} repeatOfId={repeatOfId} searchId={searchId ? Number(searchId) : undefined} />
    </div>
  )
}

function FreeForm() {
  const [params] = useSearchParams()
  const navigate = useNavigate()
  const me = useSession((state) => state.me)
  const refreshCounts = useSession((state) => state.refreshCounts)
  const prefilled = params.get('text') ?? ''
  const searchId = params.get('search')
  const [text, setText] = useState(prefilled)
  const [description, setDescription] = useState('')
  const [urgency, setUrgency] = useState<'normal' | 'high'>('normal')
  const [categoryId, setCategoryId] = useState<number | null>(params.get('category') ? Number(params.get('category')) : null)
  const [categoryName, setCategoryName] = useState(params.get('categoryName') ?? '')
  const [picking, setPicking] = useState(false)
  const [catalog, setCatalog] = useState<Category[] | null>(null)
  const [fileName, setFileName] = useState<string | null>(null)
  const [attachmentId, setAttachmentId] = useState<string | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [pending, setPending] = useState(false)
  const [created, setCreated] = useState<TicketCreated | null>(null)

  async function submit(event: FormEvent) {
    event.preventDefault()
    setPending(true)
    setError(null)
    try {
      const next = await createFreeForm({
        text,
        description: description.trim() || undefined,
        urgency,
        category_id: categoryId,
        attachment_ids: attachmentId ? [attachmentId] : [],
        search_id: searchId ? Number(searchId) : undefined,
      })
      setCreated(next)
      void refreshCounts()
    } catch (reason) {
      setError(errorText(reason))
    } finally {
      setPending(false)
    }
  }

  async function showCategories() {
    setPicking(true)
    if (catalog) return
    try {
      setCatalog(await categories())
    } catch (reason) {
      setError(errorText(reason))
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

  const profile = [me?.fio, me?.site ? `площадка «${me.site}»` : null].filter(Boolean).join(' · ')

  return (
    <form onSubmit={(event) => void submit(event)} className="mx-auto grid w-full max-w-[1200px] items-start gap-4 px-5 py-5 xl:grid-cols-[minmax(0,1fr)_280px] xl:pr-[var(--dock,12rem)]">
      <div>
        <p className="text-sm text-muted">
          <Link to={routes.home} className="hover:text-ink">Главная</Link>
          <span> / </span>
          <Link to={prefilled ? `${routes.search}?q=${encodeURIComponent(prefilled)}` : routes.search} className="hover:text-ink">Поиск</Link>
          <span> / Заявка своими словами</span>
        </p>
        <section className="mt-3 rounded-hero bg-hero px-6 py-6 text-white">
          <p className="text-[11px] font-medium tracking-[0.08em] text-[#8FC7B4] uppercase">Первая линия поддержки</p>
          <h1 className="mt-2 text-2xl font-bold tracking-tight">Заявка своими словами</h1>
          <p className="mt-2 max-w-2xl text-sm text-white/75">
            Опишите задачу — заявка уйдёт на первую линию, её направят нужной службе.
          </p>
        </section>
        <div className="mt-4 rounded-panel bg-white p-5 shadow-card">
          {prefilled ? (
            <p className="mb-4 flex items-start gap-2 rounded-card bg-brand-soft px-3 py-2 text-sm text-brand">
              <Check className="mt-0.5 size-4 shrink-0" aria-hidden="true" />
              Текст из поиска уже подставлен — проверьте и добавьте подробности.
            </p>
          ) : null}
          <label className="block text-sm">
            <span className="font-medium">Что нужно</span>
            <input value={text} onChange={(event) => setText(event.target.value)} required minLength={3} className="mt-1.5 h-11 w-full rounded-control border border-line px-3 outline-none focus:border-brand" />
            {prefilled ? <span className="mt-1 block text-xs text-muted">Из вашего поискового запроса</span> : null}
          </label>
          <label className="mt-4 block text-sm">
            <span className="font-medium">Подробнее</span>
            <textarea value={description} onChange={(event) => setDescription(event.target.value)} rows={4} className="mt-1.5 w-full rounded-control border border-line px-3 py-2 outline-none focus:border-brand" />
          </label>
          <label className="mt-4 flex cursor-pointer flex-col items-center justify-center gap-2 rounded-card border border-dashed border-line px-4 py-6 text-sm text-muted">
            <Upload className="size-4" aria-hidden="true" />
            {fileName ?? 'Перетащите файл или выберите — до 10 МБ'}
            <input
              type="file"
              className="sr-only"
              onChange={(event) => {
                const picked = event.target.files?.[0]
                event.target.value = ''
                if (!picked) return
                void uploadAttachment(picked)
                  .then((uploaded) => {
                    setFileName(uploaded.filename)
                    setAttachmentId(uploaded.id)
                  })
                  .catch((reason: unknown) => setError(errorText(reason)))
              }}
            />
          </label>
          <div className="mt-4 grid gap-4 sm:grid-cols-2">
            <fieldset>
              <legend className="text-sm font-medium">Срочность</legend>
              <div className="mt-2 flex rounded-control bg-canvas p-1">
                <button type="button" onClick={() => setUrgency('normal')} className={['h-9 flex-1 rounded-[10px] text-sm', urgency === 'normal' ? 'bg-white font-medium shadow-card' : 'text-muted'].join(' ')}>
                  Обычная
                </button>
                <button type="button" onClick={() => setUrgency('high')} className={['h-9 flex-1 rounded-[10px] text-sm', urgency === 'high' ? 'bg-white font-medium shadow-card' : 'text-muted'].join(' ')}>
                  Срочно
                </button>
              </div>
              <p className="mt-1 text-xs text-muted">«Срочно» — если остановлена работа</p>
            </fieldset>
            <div>
              <p className="text-sm font-medium">Категория</p>
              <div className="mt-2 flex items-center gap-2">
                <span className="inline-flex h-9 items-center gap-1 rounded-full bg-brand px-3 text-sm text-white">
                  <Check className="size-3.5" aria-hidden="true" />
                  {categoryName || 'Не выбрана'}
                </span>
                <button type="button" onClick={() => void showCategories()} className="text-sm font-medium text-brand">
                  Изменить
                </button>
              </div>
              <p className="mt-1 text-xs text-muted">Предложили по смыслу запроса — можно выбрать другую</p>
              {picking && catalog ? (
                <ul className="mt-2 max-h-48 overflow-auto rounded-card border border-line">
                  {catalog.map((category) => (
                    <li key={category.id}>
                      <button
                        type="button"
                        onClick={() => {
                          setCategoryId(category.id)
                          setCategoryName(category.name)
                          setPicking(false)
                        }}
                        className="block w-full px-3 py-2 text-left text-sm hover:bg-canvas"
                      >
                        {category.name}
                      </button>
                    </li>
                  ))}
                </ul>
              ) : null}
            </div>
          </div>
          {profile ? <p className="mt-4 text-sm">От кого <span className="text-muted">{profile} · из профиля, вводить не нужно</span></p> : null}
          {error ? <p className="mt-3 text-sm text-danger">{error}</p> : null}
          <div className="mt-4 flex flex-wrap items-center justify-between gap-3">
            <p className="max-w-xl text-xs text-muted">Заявка уйдёт на первую линию поддержки — её направят нужной службе.</p>
            <div className="flex gap-2">
              <button type="button" onClick={() => navigate(-1)} className="h-10 rounded-control px-4 text-sm font-medium text-muted hover:bg-canvas">
                Отмена
              </button>
              <button type="submit" disabled={pending} className="h-10 rounded-control bg-brand px-5 text-sm font-medium text-white hover:bg-brand-hover disabled:opacity-60">
                {pending ? 'Отправляем…' : 'Отправить'}
              </button>
            </div>
          </div>
        </div>
      </div>
      <aside className="flex flex-col gap-3">
        <section className="rounded-panel bg-white p-4 shadow-card">
          <h2 className="text-sm font-bold">Что будет дальше</h2>
          <ol className="mt-3 flex flex-col gap-3 text-sm">
            <li><span className="font-medium text-brand">1</span> Первая линия проверит категорию и направит заявку нужной службе</li>
            <li><span className="font-medium text-brand">2</span> Исполнитель возьмёт заявку в работу</li>
            <li><span className="font-medium text-brand">3</span> Этап и следующий шаг — в «Моих заявках» на главной</li>
          </ol>
        </section>
        <section className="rounded-panel bg-waiting p-4 text-sm">
          <h2 className="text-[11px] font-medium tracking-wide text-[#9A3412] uppercase">Как работает</h2>
          <p className="mt-3 font-medium">Текст запроса</p>
          <p className="text-muted">Подставлен из поиска, его можно поправить.</p>
          <p className="mt-3 font-medium">Категория</p>
          <p className="text-muted">Предложение по смыслу запроса. Первая линия может направить заявку иначе.</p>
          <p className="mt-3 font-medium">Профиль</p>
          <p className="text-muted">ФИО, площадка и подразделение берутся из профиля.</p>
        </section>
      </aside>
    </form>
  )
}
