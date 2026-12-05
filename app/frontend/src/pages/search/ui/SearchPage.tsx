import { useEffect, useState } from 'react'
import { Link, useNavigate, useSearchParams } from 'react-router'
import { ArrowRight, Check, Clock3, Info, Search, Star } from 'lucide-react'
import ruta from '@/shared/assets/ruta.png'
import { errorText } from '@/shared/api/client.ts'
import { addFavorite, removeFavorite, search, searchClick } from '@/shared/api/portal.ts'
import type { SearchResponse, ServiceCard } from '@/shared/api/types.ts'
import { routes } from '@/shared/config/routes.ts'
import { useAssistant } from '@/features/assistant/model.ts'
import { CategoryGlyph } from '@/pages/home/ui/glyphs.tsx'

type SortMode = 'relevance' | 'popular'

function servicesLabel(count: number) {
  const mod10 = count % 10
  const mod100 = count % 100
  if (mod10 === 1 && mod100 !== 11) return `${count} услугу`
  if (mod10 >= 2 && mod10 <= 4 && (mod100 < 12 || mod100 > 14)) return `${count} услуги`
  return `${count} услуг`
}

export function SearchPage() {
  const [params] = useSearchParams()
  const navigate = useNavigate()
  const query = params.get('q')?.trim() ?? ''
  const sort: SortMode = params.get('sort') === 'popular' ? 'popular' : 'relevance'
  const [draft, setDraft] = useState(query)
  const [draftFor, setDraftFor] = useState(query)
  if (query !== draftFor) {
    setDraftFor(query)
    setDraft(query)
  }
  const setOpen = useAssistant((state) => state.setOpen)
  const send = useAssistant((state) => state.send)
  const [data, setData] = useState<SearchResponse | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [stars, setStars] = useState<Record<number, boolean>>({})
  const shown = data && data.query === query && data.sort === sort ? data : null

  useEffect(() => {
    if (!query) return
    let cancelled = false
    search(query, sort)
      .then((next) => {
        if (cancelled) return
        setError(null)
        setStars({})
        setData(next)
      })
      .catch((reason: unknown) => {
        if (!cancelled) setError(errorText(reason))
      })
    return () => {
      cancelled = true
    }
  }, [query, sort])

  function openQuery(next: string, nextSort: SortMode = sort) {
    const nextParams = new URLSearchParams({ q: next })
    if (nextSort === 'popular') nextParams.set('sort', 'popular')
    navigate(`${routes.search}?${nextParams.toString()}`)
  }

  function ask(text: string) {
    setOpen(true)
    void send(text)
  }

  function starred(service: ServiceCard) {
    return service.id in stars ? stars[service.id] : service.is_favorite
  }

  async function toggleStar(service: ServiceCard) {
    const next = !starred(service)
    setStars((current) => ({ ...current, [service.id]: next }))
    try {
      if (next) await addFavorite(service.id)
      else await removeFavorite(service.id)
    } catch {
      setStars((current) => ({ ...current, [service.id]: !next }))
    }
  }

  async function choose(serviceId: number) {
    if (!shown) return
    try {
      await searchClick(shown.search_id, serviceId)
    } catch {
      // The service still opens if the click metric is not recorded.
    }
  }

  function freeFormHref(text: string) {
    const searchParams = new URLSearchParams({ text })
    if (shown?.free_form?.suggested_category) {
      searchParams.set('category', String(shown.free_form.suggested_category.id))
      searchParams.set('categoryName', shown.free_form.suggested_category.name)
    }
    if (shown) searchParams.set('search', String(shown.search_id))
    return `${routes.freeTicket}?${searchParams.toString()}`
  }

  return (
    <div className="mx-auto w-full max-w-[1200px] px-5 py-5 xl:pr-[var(--dock,12rem)]">
      <p className="text-sm text-muted">
        <Link to={routes.home} className="hover:text-ink">Главная</Link>
        <span> / Поиск</span>
      </p>
      <section className="mt-4 rounded-hero bg-hero px-6 py-6 text-white sm:px-8 sm:py-7">
        <h1 className="text-3xl font-bold tracking-tight">Поиск услуг</h1>
        <p className="mt-2 max-w-2xl text-sm text-white/75">
          Напишите своими словами — портал найдёт услугу, уточнит смысл и предложит заявку.
        </p>
        <form
          className="mt-5"
          onSubmit={(event) => {
            event.preventDefault()
            const next = draft.trim()
            if (next) openQuery(next, 'relevance')
          }}
        >
          <label className="relative block">
            <span className="sr-only">Поиск услуг</span>
            <Search className="pointer-events-none absolute top-1/2 left-4 size-4 -translate-y-1/2 text-muted" />
            <input
              value={draft}
              onChange={(event) => setDraft(event.target.value)}
              placeholder="Например: не печатает принтер"
              className="h-12 w-full rounded-control bg-white pr-28 pl-11 text-sm text-ink outline-none placeholder:text-muted"
            />
            <button type="submit" className="absolute top-1/2 right-1.5 h-9 -translate-y-1/2 rounded-[10px] bg-brand px-4 text-sm font-medium text-white hover:bg-brand-hover">
              Найти
            </button>
          </label>
        </form>
      </section>

      {error ? <p className="mt-4 text-sm text-danger">{error}</p> : null}
      {!query ? <p className="mt-6 text-sm text-muted">Введите запрос. Подсказки на главной появляются после двух символов.</p> : null}
      {query && !shown && !error ? <p className="mt-6 text-sm text-muted">Ищем…</p> : null}

      {shown ? (
        <div className="mt-4 grid items-start gap-4 xl:grid-cols-[minmax(0,1fr)_280px]">
          <div className="flex flex-col gap-4">
            {shown.clarifications.length > 0 ? (
              <section className="rounded-panel bg-white p-4 shadow-card">
                <p className="text-sm font-medium">«{shown.clarification_term ?? query}» — это:</p>
                <div className="mt-3 flex flex-wrap gap-2">
                  {shown.clarifications.map((item) => {
                    const selected = item.query.toLowerCase() === query.toLowerCase()
                    return (
                      <button
                        key={`${item.label}-${item.query}`}
                        type="button"
                        onClick={() => openQuery(item.query, 'relevance')}
                        className={[
                          'inline-flex h-9 items-center gap-2 rounded-full px-3 text-sm',
                          selected ? 'bg-brand text-white' : 'border border-line bg-white hover:border-brand',
                        ].join(' ')}
                      >
                        {selected ? <Check className="size-4" aria-hidden="true" /> : null}
                        {item.label}
                      </button>
                    )
                  })}
                </div>
              </section>
            ) : null}

            {shown.is_empty ? (
              <section className="rounded-panel bg-white px-5 py-8 text-center shadow-card">
                <img src={ruta} alt="" className="mx-auto size-16 object-contain" />
                <h1 className="mt-3 text-lg font-bold">Ничего не нашли по запросу «{query}»</h1>
                <p className="mx-auto mt-2 max-w-xl text-sm leading-relaxed text-muted">
                  Опишите задачу своими словами — заявка уйдёт на первую линию поддержки, её направят нужной службе. Или спросите помощника.
                </p>
                <div className="mt-4 flex flex-wrap items-center justify-center gap-2">
                  {shown.free_form ? (
                    <Link to={freeFormHref(shown.free_form.prefill_text)} className="inline-flex h-10 items-center rounded-control bg-brand px-4 text-sm font-medium text-white hover:bg-brand-hover">
                      Подать заявку своими словами
                    </Link>
                  ) : null}
                  {shown.ask_assistant ? (
                    <button type="button" onClick={() => ask(query)} className="inline-flex h-10 items-center gap-2 rounded-control bg-[var(--color-brand-soft)] px-4 text-sm font-medium text-assistant">
                      <img src={ruta} alt="" className="size-5 object-contain" />
                      Спросить помощника
                    </button>
                  ) : null}
                </div>
              </section>
            ) : (
              <>
                <div className="flex flex-wrap items-center justify-between gap-3">
                  <h1 className="text-sm font-medium">Нашли {servicesLabel(shown.results.length)} по запросу «{query}»</h1>
                  <div className="flex rounded-full bg-[#E7EEEB] p-1">
                    <SortButton active={sort === 'relevance'} onClick={() => openQuery(query, 'relevance')}>По релевантности</SortButton>
                    <SortButton active={sort === 'popular'} onClick={() => openQuery(query, 'popular')}>Популярные</SortButton>
                  </div>
                </div>
                <ul className="flex flex-col gap-3">
                  {shown.results.map((item) => (
                    <li key={item.service.id}>
                      <ResultCard
                        service={item.service}
                        detail={item.matched_term ? `найдено по слову «${item.matched_term}»` : null}
                        starred={starred(item.service)}
                        onStar={() => void toggleStar(item.service)}
                        actionLabel={item.service.external_url ? 'Перейти' : 'Оформить'}
                        onAction={() => {
                          void choose(item.service.id)
                          if (item.service.external_url) window.open(item.service.external_url, '_blank', 'noopener')
                          else navigate(`${routes.newTicket(String(item.service.id))}?search=${shown.search_id}`)
                        }}
                      />
                    </li>
                  ))}
                </ul>
                <div className="flex flex-wrap items-center justify-between gap-3 rounded-panel bg-white px-4 py-3 text-sm shadow-card">
                  <span className="inline-flex items-center gap-2 text-muted">
                    <Search className="size-4" aria-hidden="true" />
                    Не нашли нужное? Опишите задачу своими словами — заявку направят нужной службе.
                  </span>
                  <Link to={freeFormHref(query)} className="inline-flex items-center gap-1 font-medium text-brand">
                    Описать своими словами
                    <ArrowRight className="size-4" aria-hidden="true" />
                  </Link>
                </div>
              </>
            )}

            {shown.is_empty && shown.popular.length > 0 ? (
              <section>
                <h2 className="text-base font-bold">
                  Популярные услуги <span className="text-sm font-normal text-muted">Чаще всего заказывают коллеги</span>
                </h2>
                <ul className="mt-3 flex flex-col gap-3">
                  {shown.popular.map((service) => (
                    <li key={service.id}>
                      <ResultCard
                        service={service}
                        detail="чаще всего заказывают"
                        starred={starred(service)}
                        onStar={() => void toggleStar(service)}
                        actionLabel={service.external_url ? 'Перейти' : 'Оформить'}
                        onAction={() => {
                          if (service.external_url) window.open(service.external_url, '_blank', 'noopener')
                          else navigate(routes.newTicket(String(service.id)))
                        }}
                      />
                    </li>
                  ))}
                </ul>
              </section>
            ) : null}
          </div>

          <aside className="flex flex-col gap-3">
            <HowSearched data={shown} />
            <section className="rounded-panel bg-white p-4 shadow-card">
              <h2 className="text-sm font-bold">Не нашли нужное?</h2>
              <p className="mt-1 text-sm leading-relaxed text-muted">Опишите задачу своими словами — заявку направят нужной службе.</p>
              <Link to={freeFormHref(shown.free_form?.prefill_text ?? query)} className="mt-3 flex h-10 items-center justify-center rounded-control border border-line text-sm font-medium hover:bg-canvas">
                Описать своими словами
              </Link>
              {shown.ask_assistant ? (
                <button type="button" onClick={() => ask(query)} className="mt-2 flex h-10 w-full items-center justify-center gap-2 rounded-control bg-[var(--color-brand-soft)] text-sm font-medium text-assistant">
                  <img src={ruta} alt="" className="size-5 object-contain" />
                  Спросить помощника
                </button>
              ) : null}
            </section>
          </aside>
        </div>
      ) : null}
    </div>
  )
}

function SortButton({ active, onClick, children }: { active: boolean; onClick: () => void; children: string }) {
  return (
    <button type="button" onClick={onClick} className={['h-8 rounded-full px-3 text-sm', active ? 'bg-white font-medium shadow-card' : 'text-muted'].join(' ')}>
      {children}
    </button>
  )
}

function ResultCard({
  service,
  detail,
  starred,
  onStar,
  actionLabel,
  onAction,
}: {
  service: ServiceCard
  detail: string | null
  starred: boolean
  onStar: () => void
  actionLabel: string
  onAction: () => void
}) {
  return (
    <article className="rounded-panel bg-white p-3 shadow-card">
      <div className="flex items-start gap-3">
        <Link to={routes.service(String(service.id))} className="flex min-w-0 flex-1 items-start gap-3">
          <span className="grid size-11 shrink-0 place-items-center rounded-xl bg-brand-soft text-brand">
            <CategoryGlyph id={service.category.code} className="size-5" />
          </span>
          <span className="min-w-0">
            <span className="block text-sm font-medium break-words">{service.name}</span>
            <span className="mt-1 flex flex-wrap items-center gap-2 text-xs">
              <span className="rounded-full bg-canvas px-2 py-0.5 text-muted">{service.category.name}</span>
              {detail ? <span className="text-brand">{detail}</span> : null}
            </span>
          </span>
        </Link>
        <button
          type="button"
          aria-pressed={starred}
          aria-label={starred ? 'Убрать из избранного' : 'В избранное'}
          onClick={onStar}
          className="grid size-9 shrink-0 place-items-center text-star"
        >
          <Star className={starred ? 'size-4 fill-star' : 'size-4'} aria-hidden="true" />
        </button>
      </div>
      <div className="mt-2 flex items-center justify-between gap-2 pl-14">
        <span className="inline-flex items-center gap-1 text-xs whitespace-nowrap text-muted">
          <Clock3 className="size-3.5" aria-hidden="true" />
          {service.sla_label}
        </span>
        <button
          type="button"
          onClick={onAction}
          className="inline-flex h-9 shrink-0 items-center rounded-control bg-brand px-4 text-sm font-medium text-white hover:bg-brand-hover"
        >
          {actionLabel}
        </button>
      </div>
    </article>
  )
}

function HowSearched({ data }: { data: SearchResponse }) {
  const terms = [...new Set(data.results.map((item) => item.matched_term).filter((term): term is string => Boolean(term)))]
  return (
    <section className="rounded-panel bg-waiting p-4 text-sm">
      <h2 className="text-[11px] font-medium tracking-wide text-[#9A3412] uppercase">Как искали</h2>
      <dl className="mt-3 flex flex-col gap-3">
        <div>
          <dt className="font-medium">Запрос</dt>
          <dd className="text-muted">«{data.query}»</dd>
        </div>
        {data.clarifications.length > 0 ? (
          <div>
            <dt className="font-medium">Неоднозначное слово</dt>
            <dd className="text-muted">
              «{data.clarification_term ?? data.query}»: {data.clarifications.map((item) => item.label).join(', ')}
            </dd>
          </div>
        ) : null}
        {terms.length > 0 ? (
          <div>
            <dt className="font-medium">Совпадения</dt>
            <dd className="text-muted">{terms.map((term) => `«${term}»`).join(', ')}</dd>
          </div>
        ) : null}
        <div>
          <dt className="font-medium">Сортировка</dt>
          <dd className="text-muted">{data.sort === 'popular' ? 'По числу обращений за год' : 'По релевантности, затем по популярности'}</dd>
        </div>
        {data.is_empty ? (
          <div>
            <dt className="font-medium">Порог</dt>
            <dd className="text-muted">Ни одна услуга не набрала порог — пустая выдача и заявка своими словами.</dd>
          </div>
        ) : null}
      </dl>
      <p className="mt-3 flex items-start gap-2 text-xs text-muted">
        <Info className="mt-0.5 size-3.5 shrink-0" aria-hidden="true" />
        Поиск идёт по словам и синонимам, затем сравнивает смысл через векторный слой. Языковая модель подключается в Помощнике.
      </p>
    </section>
  )
}
