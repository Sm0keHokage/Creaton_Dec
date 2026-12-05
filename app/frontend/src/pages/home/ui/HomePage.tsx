import { useEffect, useState, type ReactNode } from 'react'
import { Link, useNavigate } from 'react-router'
import { ChevronDown, ChevronRight, ChevronUp, Coffee, Plus, Search, Sprout, Star, Users, X } from 'lucide-react'
import ruta from '@/shared/assets/ruta.png'
import { errorText } from '@/shared/api/client.ts'
import { addFavorite, home, patchSettings, removeFavorite, reorderFavorites, suggest } from '@/shared/api/portal.ts'
import type { HomeBanner, HomeResponse, SecondaryCard, ServiceCard, SuggestResponse, TicketShort } from '@/shared/api/types.ts'
import { routes } from '@/shared/config/routes.ts'
import { useAssistant } from '@/features/assistant/model.ts'
import { givenName, useSession } from '@/features/session/model.ts'
import { CategoryGlyph } from './glyphs.tsx'

const favoriteLimit = 8

function activeLabel(count: number) {
  if (count === 1) return '1 активная'
  if (count > 1 && count < 5) return `${count} активные`
  return `${count} активных`
}

export function HomePage() {
  const navigate = useNavigate()
  const me = useSession((state) => state.me)
  const setMe = useSession((state) => state.setMe)
  const activeTickets = useSession((state) => state.activeTickets)
  const step = useSession((state) => state.onboardingStep)
  const setOnboardingStep = useSession((state) => state.setOnboardingStep)
  const setAssistantOpen = useAssistant((state) => state.setOpen)
  const ask = useAssistant((state) => state.send)
  const [data, setData] = useState<HomeResponse | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [query, setQuery] = useState('')
  const [hints, setHints] = useState<SuggestResponse | null>(null)
  const [highlightId, setHighlightId] = useState<number | null>(null)
  const [favoriteNote, setFavoriteNote] = useState<string | null>(null)

  useEffect(() => {
    let cancelled = false
    home()
      .then((next) => {
        if (cancelled) return
        setData(next)
        const current = useSession.getState().onboardingStep
        if (next.onboarding.show && current === null) setOnboardingStep(0)
        if (!next.onboarding.show) setOnboardingStep(null)
      })
      .catch((reason: unknown) => {
        if (!cancelled) setError(errorText(reason))
      })
    return () => {
      cancelled = true
    }
  }, [setOnboardingStep])

  useEffect(() => {
    const text = query.trim()
    if (text.length < 2) return
    let cancelled = false
    const timer = window.setTimeout(() => {
      suggest(text)
        .then((next) => {
          if (!cancelled) setHints(next)
        })
        .catch(() => {
          if (!cancelled) setHints(null)
        })
    }, 180)
    return () => {
      cancelled = true
      window.clearTimeout(timer)
    }
  }, [query])

  const suggestions = query.trim().length >= 2 ? hints : null
  const currentStep = data?.onboarding.steps[step ?? -1]
  const showSide = (data?.secondary?.length ?? 0) > 0

  function openSearch(value: string) {
    const next = value.trim()
    navigate(next ? `${routes.search}?q=${encodeURIComponent(next)}` : routes.search)
  }

  async function dropFavorite(serviceId: number) {
    const list = await removeFavorite(serviceId)
    setData((current) => (current ? { ...current, favorites: list } : current))
  }

  async function pinFavorite(serviceId: number) {
    try {
      const list = await addFavorite(serviceId)
      setHighlightId(serviceId)
      setFavoriteNote(null)
      setData((current) => (current ? { ...current, favorites: list } : current))
    } catch (reason) {
      setFavoriteNote(errorText(reason))
    }
  }

  async function saveFavoriteOrder(serviceIds: number[]) {
    const list = await reorderFavorites(serviceIds)
    setData((current) => (current ? { ...current, favorites: list } : current))
  }

  async function hideBanner(key: string) {
    if (!me) return
    const next = await patchSettings({ hidden_cards: [...me.settings.hidden_cards, key] })
    setMe(next)
    setData((current) => (current ? { ...current, banners: current.banners.filter((item) => item.key !== key) } : current))
  }

  async function finishOnboarding() {
    const next = await patchSettings({ onboarding_done: true })
    setMe(next)
    setOnboardingStep(null)
    setData((current) => (current ? { ...current, onboarding: { ...current.onboarding, show: false } } : current))
  }

  if (error) {
    return <p className="mx-auto max-w-[1200px] px-5 py-10 text-sm text-danger">{error}</p>
  }
  if (!data || !me) {
    return <p className="mx-auto max-w-[1200px] px-5 py-10 text-sm text-muted">Загружаем главную…</p>
  }

  return (
    <div className="mx-auto flex w-full max-w-[1200px] flex-col gap-4 px-5 py-5 xl:pr-[var(--dock,12rem)]">
      <p className="text-[24px] font-bold tracking-tight sm:text-[28px]">Добрый день, {givenName(me.fio)}</p>
      <div className={showSide ? 'grid items-start gap-4 xl:grid-cols-[minmax(0,1fr)_280px]' : ''}>
        <Hero
          hint={data.search_hint}
          query={query}
          suggestions={suggestions}
          onQuery={setQuery}
          onSubmit={() => openSearch(query)}
          onAsk={() => {
            setAssistantOpen(true)
            void ask(query)
            setQuery('')
          }}
          spotlight={currentStep?.target === 'search'}
        />
        {showSide ? <SideColumn cards={data.secondary ?? []} /> : null}
      </div>

      {data.banners.map((banner) => (
        <Banner
          key={banner.key}
          banner={banner}
          onAction={() => {
            const action = banner.action
            if (!action) return
            if (action.kind === 'add_favorite' && action.service_id) {
              void pinFavorite(action.service_id).then(() => hideBanner(banner.key))
              return
            }
            if (action.kind === 'onboarding') {
              setOnboardingStep(0)
              return
            }
            if (action.url?.startsWith('/')) navigate(action.url)
            else if (banner.ticket_id) navigate(routes.ticket(String(banner.ticket_id)))
          }}
          onClose={() => void hideBanner(banner.key)}
        />
      ))}

      <div className="grid items-start gap-4 xl:grid-cols-2">
        <Favorites
          items={data.favorites}
          spotlight={currentStep?.target === 'favorites'}
          highlightId={highlightId}
          note={favoriteNote}
          onRemove={(id) => void dropFavorite(id)}
          onSaveOrder={(ids) => saveFavoriteOrder(ids)}
        />
        <Frequent data={data} />
      </div>

      <Tickets tickets={data.tickets} activeCount={activeTickets} />

      <section>
        <div className="mb-3 flex items-center justify-between">
          <h2 className="text-lg font-bold">Каталог услуг</h2>
          <Link to={routes.catalog} className="text-sm font-medium text-brand">
            Весь каталог
          </Link>
        </div>
        <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-4">
          {data.categories.map((category) => (
            <Link key={category.id} to={routes.category(String(category.id))} className="flex gap-3 rounded-panel bg-white p-4 shadow-card">
              <span className="grid size-10 shrink-0 place-items-center rounded-xl bg-brand-soft text-brand">
                <CategoryGlyph id={category.code} className="size-5" />
              </span>
              <span>
                <span className="block text-sm font-medium">{category.name}</span>
                {category.description ? <span className="mt-0.5 block text-xs leading-snug text-muted">{category.description}</span> : null}
              </span>
            </Link>
          ))}
        </div>
      </section>

      <News items={data.news} site={me.site} />

      {currentStep && step !== null ? (
        <Onboarding
          step={step}
          total={data.onboarding.steps.length}
          title={currentStep.title}
          text={currentStep.text}
          target={currentStep.target}
          onSkip={() => void finishOnboarding()}
          onNext={() => {
            if (step >= data.onboarding.steps.length - 1) void finishOnboarding()
            else setOnboardingStep(step + 1)
          }}
        />
      ) : null}
    </div>
  )
}

function Hero({
  hint,
  query,
  suggestions,
  onQuery,
  onSubmit,
  onAsk,
  spotlight,
}: {
  hint: string
  query: string
  suggestions: SuggestResponse | null
  onQuery: (value: string) => void
  onSubmit: () => void
  onAsk: () => void
  spotlight: boolean
}) {
  const [stars, setStars] = useState<Record<number, boolean>>({})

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

  return (
    <section className={['relative rounded-hero bg-hero px-6 py-6 text-white xl:px-8 xl:py-7', spotlight ? 'z-50' : ''].join(' ')}>
      <h1 className="text-[28px] font-bold tracking-tight xl:text-[34px]">Чем помочь?</h1>
      <form
        role="search"
        className="relative mt-5"
        onSubmit={(event) => {
          event.preventDefault()
          onSubmit()
        }}
      >
        <label className="relative block">
          <span className="sr-only">Поиск услуг</span>
          <Search className="pointer-events-none absolute top-1/2 left-4 size-4 -translate-y-1/2 text-muted" aria-hidden="true" />
          <input
            value={query}
            onChange={(event) => onQuery(event.target.value)}
            placeholder={hint}
            className="h-12 w-full rounded-control bg-white pr-36 pl-11 text-sm text-ink outline-none placeholder:text-muted"
          />
          {query ? (
            <button type="button" aria-label="Очистить запрос" onClick={() => onQuery('')} className="absolute top-1/2 right-24 grid size-8 -translate-y-1/2 place-items-center text-muted">
              <X className="size-4" aria-hidden="true" />
            </button>
          ) : null}
          <button type="submit" className="absolute top-1/2 right-1.5 h-9 -translate-y-1/2 rounded-[10px] bg-brand px-4 text-sm font-medium text-white hover:bg-brand-hover">
            Найти
          </button>
        </label>
        {suggestions && (suggestions.items.length > 0 || suggestions.ask_assistant) ? (
          <ul className="absolute top-[calc(100%+0.5rem)] right-0 left-0 z-30 overflow-hidden rounded-panel bg-white text-ink shadow-card">
            {suggestions.items.map((item) => (
              <li key={item.service.id} className="flex items-center gap-2 border-b border-line/80 pr-2">
                <Link to={routes.service(String(item.service.id))} className="flex min-w-0 flex-1 items-center gap-3 px-3 py-2.5 hover:bg-canvas">
                  <span className="grid size-9 shrink-0 place-items-center rounded-xl bg-brand-soft text-brand">
                    <CategoryGlyph id={item.service.category.code} className="size-4" />
                  </span>
                  <span className="min-w-0">
                    <span className="block truncate text-sm font-medium">{item.service.name}</span>
                    <span className="block truncate text-xs text-muted">
                      {item.service.category.name}
                      {item.matched_term ? <span className="text-brand"> · найдено по слову «{item.matched_term}»</span> : null}
                    </span>
                  </span>
                </Link>
                <button
                  type="button"
                  aria-label={starred(item.service) ? 'Убрать из избранного' : 'В избранное'}
                  aria-pressed={starred(item.service)}
                  onClick={() => void toggleStar(item.service)}
                  className="grid size-9 shrink-0 place-items-center text-star"
                >
                  <Star className={starred(item.service) ? 'size-4 fill-star' : 'size-4'} aria-hidden="true" />
                </button>
              </li>
            ))}
            {suggestions.ask_assistant ? (
              <li>
                <button type="button" onClick={onAsk} className="flex w-full items-center gap-3 bg-[var(--color-brand-soft)] px-4 py-3 text-left text-sm text-assistant">
                  <img src={ruta} alt="" className="size-6 object-contain" />
                  Спросить помощника: «{suggestions.query}»
                </button>
              </li>
            ) : null}
          </ul>
        ) : null}
      </form>
    </section>
  )
}

function SideColumn({ cards }: { cards: SecondaryCard[] }) {
  return (
    <div className="flex flex-col gap-3">
      {cards.map((card) => (
        <FoldCard
          key={card.key}
          title={card.kind === 'recognition' ? 'Признание' : card.kind === 'team' ? 'Команда' : card.title}
          text={card.kind === 'team' ? card.title.replace(/^Команда:\s*/, '') : (card.text ?? '')}
          icon={
            card.kind === 'coffee' ? (
              <Coffee className="size-4 text-[#C2410C]" aria-hidden="true" />
            ) : card.kind === 'team' ? (
              <Users className="size-4 text-brand" aria-hidden="true" />
            ) : (
              <Sprout className="size-4 text-brand" aria-hidden="true" />
            )
          }
        >
          {card.action?.url ? (
            <Link to={card.action.url} className="text-sm font-medium text-brand">
              {card.action.label}
            </Link>
          ) : null}
        </FoldCard>
      ))}
    </div>
  )
}

function FoldCard({ title, text, icon, children }: { title: string; text: string; icon: ReactNode; children: ReactNode }) {
  const [open, setOpen] = useState(false)
  return (
    <section className="rounded-panel bg-white p-4 shadow-card">
      <button type="button" className="flex w-full items-start gap-3 text-left" onClick={() => setOpen((value) => !value)} aria-expanded={open}>
        <span className="grid size-9 shrink-0 place-items-center rounded-xl bg-brand-soft">{icon}</span>
        <span className="min-w-0 flex-1">
          <span className="block text-sm font-medium">{title}</span>
          <span className="mt-0.5 block text-xs leading-snug text-muted">{text}</span>
        </span>
        <ChevronDown className={['size-4 shrink-0 text-muted transition', open ? 'rotate-180' : ''].join(' ')} aria-hidden="true" />
      </button>
      {open ? <div className="mt-3 pl-12">{children}</div> : null}
    </section>
  )
}

function Favorites({
  items,
  spotlight,
  highlightId,
  note,
  onRemove,
  onSaveOrder,
}: {
  items: ServiceCard[]
  spotlight: boolean
  highlightId: number | null
  note: string | null
  onRemove: (serviceId: number) => void
  onSaveOrder: (serviceIds: number[]) => Promise<void>
}) {
  const [editing, setEditing] = useState(false)
  const [order, setOrder] = useState<ServiceCard[]>(items)
  const [saving, setSaving] = useState(false)
  const shown = editing ? order.filter((service) => items.some((item) => item.id === service.id)) : items

  function startEdit() {
    setOrder(items)
    setEditing(true)
  }

  function move(index: number, direction: -1 | 1) {
    const next = [...shown]
    const target = index + direction
    if (target < 0 || target >= next.length) return
    const [item] = next.splice(index, 1)
    next.splice(target, 0, item)
    setOrder(next)
  }

  async function finish() {
    setSaving(true)
    try {
      await onSaveOrder(shown.map((service) => service.id))
      setEditing(false)
    } catch {
      setSaving(false)
      return
    }
    setSaving(false)
  }

  return (
    <section className={['rounded-panel bg-white p-4 shadow-card xl:p-5', spotlight ? 'relative z-50' : ''].join(' ')}>
      <div className="mb-4 flex items-baseline justify-between gap-3">
        <h2 className="text-base font-bold">
          Избранное <span className="font-normal text-muted">{items.length} из {favoriteLimit}</span>
        </h2>
        {editing ? (
          <button type="button" onClick={() => void finish()} disabled={saving} className="text-sm font-medium text-brand">
            {saving ? 'Сохраняем…' : 'Готово'}
          </button>
        ) : items.length > 0 ? (
          <button type="button" onClick={startEdit} className="text-sm font-medium text-brand">
            Настроить
          </button>
        ) : null}
      </div>
      {note ? <p className="mb-3 rounded-card bg-waiting px-3 py-2 text-sm text-[#9A3412]">{note}</p> : null}
      {shown.length === 0 ? (
        <div className="flex gap-4">
          <Link to={routes.catalog} className="flex h-[108px] w-[108px] shrink-0 flex-col items-center justify-center gap-1 rounded-card border border-dashed border-[#C5D2CD] text-sm text-muted">
            <Plus className="size-4" aria-hidden="true" />
            Добавить
          </Link>
          <p className="self-center text-sm leading-relaxed text-muted">Нажмите на звезду у любой услуги в поиске или каталоге — она появится здесь.</p>
        </div>
      ) : editing ? (
        <div>
          <ul className="flex flex-col gap-2">
            {shown.map((service, index) => (
              <li key={service.id} className="flex items-center gap-2 rounded-card border border-line px-2 py-2">
                <span className="grid size-8 shrink-0 place-items-center rounded-lg bg-brand-soft text-brand">
                  <CategoryGlyph id={service.category.code} className="size-4" />
                </span>
                <span className="min-w-0 flex-1 truncate text-sm font-medium">{service.name}</span>
                <button type="button" aria-label="Выше" disabled={index === 0} onClick={() => move(index, -1)} className="grid size-8 place-items-center text-muted disabled:opacity-30">
                  <ChevronUp className="size-4" aria-hidden="true" />
                </button>
                <button type="button" aria-label="Ниже" disabled={index === shown.length - 1} onClick={() => move(index, 1)} className="grid size-8 place-items-center text-muted disabled:opacity-30">
                  <ChevronDown className="size-4" aria-hidden="true" />
                </button>
                <button type="button" onClick={() => onRemove(service.id)} className="text-sm font-medium text-[#C2410C]">
                  Убрать
                </button>
              </li>
            ))}
          </ul>
          {items.length >= favoriteLimit ? (
            <p className="mt-3 text-sm text-[#9A3412]">Освободите одно место, чтобы сохранить новую услугу. Сейчас {favoriteLimit} из {favoriteLimit}.</p>
          ) : (
            <Link to={routes.catalog} className="mt-3 inline-flex h-10 items-center rounded-control bg-brand px-4 text-sm font-medium text-white hover:bg-brand-hover">
              Добавить услугу
            </Link>
          )}
        </div>
      ) : (
        <div className="grid grid-cols-2 gap-3 sm:grid-cols-4">
          {shown.map((service) => (
            <Link
              key={service.id}
              to={routes.service(String(service.id))}
              className={[
                'relative flex h-[132px] flex-col overflow-hidden rounded-card border p-3 hover:border-brand/40',
                service.id === highlightId ? 'border-brand ring-2 ring-brand' : 'border-[#E6EEEb]',
              ].join(' ')}
            >
              <button
                type="button"
                aria-label={`Убрать «${service.name}» из избранного`}
                className="absolute top-2 right-2 grid size-7 place-items-center text-star"
                onClick={(event) => {
                  event.preventDefault()
                  event.stopPropagation()
                  onRemove(service.id)
                }}
              >
                <Star className="size-4 fill-star" aria-hidden="true" />
              </button>
              <span className="grid size-8 place-items-center rounded-lg bg-brand-soft text-brand">
                <CategoryGlyph id={service.category.code} className="size-4" />
              </span>
              <span className="mt-3 line-clamp-3 text-sm leading-tight font-medium" title={service.name}>
                {service.name}
              </span>
            </Link>
          ))}
          {items.length < favoriteLimit ? (
            <Link to={routes.catalog} className="flex h-[132px] flex-col items-center justify-center gap-1 rounded-card border border-dashed border-[#C5D2CD] text-sm text-muted">
              <Plus className="size-4" aria-hidden="true" />
              Добавить
            </Link>
          ) : null}
        </div>
      )}
    </section>
  )
}

function timesLabel(count: number) {
  const mod10 = count % 10
  const mod100 = count % 100
  if (mod10 === 1 && mod100 !== 11) return `${count} раз`
  if (mod10 >= 2 && mod10 <= 4 && (mod100 < 12 || mod100 > 14)) return `${count} раза`
  return `${count} раз`
}

function Frequent({ data }: { data: HomeResponse }) {
  return (
    <section className="rounded-panel bg-white p-4 shadow-card xl:p-5">
      <h2 className="text-base font-bold">Частые запросы</h2>
      <p className="mt-0.5 text-xs text-muted">{data.frequent.caption}</p>
      {data.frequent.items.length === 0 ? (
        <p className="mt-4 text-sm text-muted">Ваших заявок пока нет — показываем то, что чаще заказывают коллеги, когда такие услуги появятся.</p>
      ) : (
        <ul className="mt-2">
          {data.frequent.items.map((item) => (
            <li key={item.service.id} className="flex items-center gap-3 border-b border-line/80 py-3 last:border-b-0">
              <span className="grid size-9 shrink-0 place-items-center rounded-xl bg-brand-soft text-brand">
                <CategoryGlyph id={item.service.category.code} className="size-4" />
              </span>
              <span className="min-w-0 flex-1">
                <span className="block text-sm font-medium">{item.service.name}</span>
                <span className="block text-xs text-muted">{item.count > 0 ? timesLabel(item.count) : item.service.sla_label}</span>
              </span>
              <Link
                to={item.last_ticket_id ? `${routes.newTicket(String(item.service.id))}?repeat=${item.last_ticket_id}` : routes.newTicket(String(item.service.id))}
                className="inline-flex shrink-0 items-center gap-1 text-sm font-medium text-brand"
              >
                {item.last_ticket_id ? 'Повторить' : 'Подать'}
              </Link>
            </li>
          ))}
        </ul>
      )}
    </section>
  )
}

function Tickets({ tickets, activeCount }: { tickets: TicketShort[]; activeCount: number }) {
  return (
    <section className="rounded-panel bg-white p-4 shadow-card xl:p-5">
      <div className="mb-2 flex items-baseline justify-between gap-3">
        <h2 className="text-base font-bold">
          Мои заявки {activeCount > 0 ? <span className="font-normal text-muted">{activeLabel(activeCount)}</span> : null}
        </h2>
        <Link to={routes.tickets} className="inline-flex items-center gap-1 text-sm font-medium text-brand">
          Все заявки
          <ChevronRight className="size-4" aria-hidden="true" />
        </Link>
      </div>
      {tickets.length === 0 ? (
        <div className="flex flex-col items-start justify-between gap-3 py-6 sm:flex-row sm:items-center">
          <p className="max-w-xl text-sm text-muted">У вас пока нет заявок. Когда оформите первую, здесь будет видно этап и следующий шаг.</p>
          <Link to={routes.catalog} className="inline-flex h-10 items-center rounded-control border border-line px-4 text-sm font-medium hover:bg-canvas">
            Открыть каталог
          </Link>
        </div>
      ) : (
        <ul>
          {tickets.map((ticket) => (
            <li
              key={ticket.id}
              className={[
                'grid gap-3 border-b border-line/80 py-3 last:border-b-0 xl:grid-cols-[minmax(0,1.3fr)_auto_auto] xl:items-center',
                ticket.waiting_for_user ? '-mx-2 rounded-card bg-waiting px-2' : '',
              ].join(' ')}
            >
              <div className="min-w-0">
                <div className="text-sm font-medium">{ticket.title}</div>
                <div className="mt-0.5 text-xs text-muted">
                  № {ticket.number ?? ticket.id} · {new Date(ticket.created_at).toLocaleDateString('ru-RU')}
                </div>
              </div>
              <div className="flex items-center gap-3">
                <div className="flex gap-1" aria-hidden="true">
                  {Array.from({ length: ticket.stage.total }, (_, index) => (
                    <span key={index} className={['h-1.5 w-5 rounded-full', index < ticket.stage.index ? 'bg-brand' : 'bg-line'].join(' ')} />
                  ))}
                </div>
                <span className="text-xs whitespace-nowrap text-muted">
                  Этап {ticket.stage.index} из {ticket.stage.total} · {ticket.stage.label}
                </span>
              </div>
              <div className="flex items-center justify-between gap-3 xl:justify-end">
                <span className={['text-xs font-medium', ticket.waiting_for_user ? 'text-[#C2410C]' : 'text-brand'].join(' ')}>{ticket.status_label}</span>
                {ticket.waiting_for_user ? (
                  <Link to={routes.ticket(String(ticket.id))} className="inline-flex h-9 items-center rounded-control bg-brand px-4 text-sm font-medium text-white hover:bg-brand-hover">
                    Ответить
                  </Link>
                ) : null}
                {ticket.can_repeat && ticket.service_id ? (
                  <Link to={`${routes.newTicket(String(ticket.service_id))}?repeat=${ticket.id}`} className="inline-flex h-9 items-center rounded-control border border-line px-3 text-sm font-medium hover:bg-canvas">
                    Повторить
                  </Link>
                ) : null}
                {!ticket.waiting_for_user && !ticket.can_repeat ? (
                  <Link to={routes.ticket(String(ticket.id))} aria-label={`Открыть заявку ${ticket.number ?? ticket.id}`} className="grid size-9 place-items-center rounded-full hover:bg-canvas">
                    <ChevronRight className="size-4" aria-hidden="true" />
                  </Link>
                ) : null}
              </div>
            </li>
          ))}
        </ul>
      )}
    </section>
  )
}

function Banner({ banner, onAction, onClose }: { banner: HomeBanner; onAction: () => void; onClose: () => void }) {
  return (
    <section className="flex items-center gap-4 rounded-panel bg-[#E7F6F1] px-4 py-4 xl:px-5">
      {banner.kind === 'howto' ? (
        <img src={ruta} alt="" className="size-12 shrink-0 object-contain" />
      ) : (
        <span className="grid size-11 shrink-0 place-items-center rounded-full bg-white text-brand">
          <Star className="size-5 fill-brand" aria-hidden="true" />
        </span>
      )}
      <div className="min-w-0 flex-1">
        <p className="text-[11px] font-medium tracking-wide text-brand uppercase">
          {banner.kind === 'waiting' ? 'Заявка' : banner.kind === 'howto' ? 'Как подать' : 'Подсказка'}
        </p>
        <p className="text-base font-bold">{banner.title}</p>
        {banner.text ? <p className="mt-0.5 text-sm text-muted">{banner.text}</p> : null}
      </div>
      <div className="flex shrink-0 items-center gap-2">
        {banner.action ? (
          <button type="button" onClick={onAction} className="inline-flex h-10 items-center gap-2 rounded-control bg-brand px-4 text-sm font-medium text-white hover:bg-brand-hover">
            {banner.action.kind === 'add_favorite' ? <Star className="size-4 fill-white" aria-hidden="true" /> : null}
            {banner.action.label}
          </button>
        ) : null}
        <button type="button" aria-label="Скрыть подсказку" onClick={onClose} className="grid size-9 place-items-center rounded-full text-muted hover:bg-white">
          <X className="size-4" aria-hidden="true" />
        </button>
      </div>
    </section>
  )
}

function News({ items, site }: { items: HomeResponse['news']; site: string | null }) {
  return (
    <section id="news">
      <div className="mb-3 flex items-baseline justify-between gap-3">
        <h2 className="text-lg font-bold">
          Новости <span className="text-sm font-normal text-muted">{site ?? 'Все площадки'}</span>
        </h2>
        <a href="#news" className="text-sm font-medium text-brand">
          Все новости
        </a>
      </div>
      <div className="grid gap-3 xl:grid-cols-3">
        {items.map((item) => (
          <article key={item.id} className="rounded-panel bg-white p-4 shadow-card">
            <p className="text-xs text-muted">
              <span className="rounded-full bg-canvas px-2 py-1">{item.site ?? 'Все площадки'}</span>
              <span className="ml-2">{new Date(item.published_at).toLocaleDateString('ru-RU')}</span>
            </p>
            <h3 className="mt-3 text-sm leading-snug font-medium">{item.title}</h3>
          </article>
        ))}
      </div>
    </section>
  )
}

function Onboarding({
  step,
  total,
  title,
  text,
  target,
  onSkip,
  onNext,
}: {
  step: number
  total: number
  title: string
  text: string
  target: string
  onSkip: () => void
  onNext: () => void
}) {
  const place =
    target === 'favorites'
      ? 'top-[430px] left-[max(1.25rem,calc(50%-580px))]'
      : target === 'assistant'
        ? 'top-[4.5rem] right-[max(1.25rem,calc(50%-580px))]'
        : 'top-[250px] left-[max(1.25rem,calc(50%-580px))]'

  return (
    <>
      <div className="fixed inset-0 z-40 bg-[#1A2420]/45" />
      <div className={['fixed z-50 w-[320px] rounded-panel bg-white p-5 shadow-card', place].join(' ')}>
        <p className="text-xs font-medium text-muted">
          {step + 1} из {total}
        </p>
        <h2 className="mt-1 text-base font-bold">{title}</h2>
        <p className="mt-2 text-sm leading-relaxed text-muted">{text}</p>
        <div className="mt-4 flex items-center justify-between">
          <button type="button" onClick={onSkip} className="text-sm font-medium text-brand">
            Пропустить
          </button>
          <button type="button" onClick={onNext} className="h-9 rounded-control bg-brand px-4 text-sm font-medium text-white hover:bg-brand-hover">
            {step >= total - 1 ? 'Готово' : 'Дальше'}
          </button>
        </div>
      </div>
    </>
  )
}
