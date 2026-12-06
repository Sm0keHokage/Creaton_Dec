import { useEffect, useLayoutEffect, useRef, useState, type ReactNode } from 'react'
import { Link, useNavigate } from 'react-router'
import {
  Check,
  ChevronDown,
  ChevronRight,
  ChevronUp,
  Coffee,
  FileText,
  Heart,
  Plus,
  RotateCcw,
  Search,
  Star,
  Users,
  X,
} from 'lucide-react'
import ruta from '@/shared/assets/ruta.png'
import accessArt from '@/shared/assets/categories/access.png'
import financeArt from '@/shared/assets/categories/finance.png'
import hrArt from '@/shared/assets/categories/hr.png'
import officeArt from '@/shared/assets/categories/office.png'
import programsArt from '@/shared/assets/categories/programs.png'
import techArt from '@/shared/assets/categories/tech.png'
import { errorText } from '@/shared/api/client.ts'
import { addFavorite, home, patchSettings, removeFavorite, reorderFavorites, suggest } from '@/shared/api/portal.ts'
import type {
  Category,
  HomeBanner,
  HomeResponse,
  SecondaryCard,
  ServiceCard,
  SuggestResponse,
  TicketShort,
} from '@/shared/api/types.ts'
import { routes } from '@/shared/config/routes.ts'
import { useAssistant } from '@/features/assistant/model.ts'
import { givenName, useSession } from '@/features/session/model.ts'
import { CategoryGlyph } from './glyphs.tsx'

// Карточки второй колонки, которые сотрудник может скрыть крестиком и вернуть обратно
const HIDEABLE_CARDS: Record<string, string> = { recognition: 'Благодарности', coffee: 'Кофе с коллегой' }

const favoriteLimit = 8
const categoriesOnHome = ['finance', 'access', 'systems', 'tech', 'hr', 'office']

const chipNames: Record<string, string> = {
  'Запуск роботов УУО МСФО': 'Робот УУО МСФО',
  'ЭДО Диадок: дружба и маршрут для входящих': 'ЭДО Диадок',
  'Продлить учётную запись подрядчику': 'Продлить учётку',
  'Доступ к программе (информационной системе, 1С)': 'Доступ к 1С',
}

function chipLabel(name: string) {
  return chipNames[name] ?? name.split(':')[0].split('(')[0].trim()
}

const categoryLabel: Record<string, string> = {
  finance: 'Финансы и ЭДО',
  access: 'Доступы и учётные записи',
  systems: 'Программы',
  tech: 'Техника и принтеры',
  hr: 'Кадровые услуги',
  office: 'Офис и транспорт',
}

const categoryArt: Record<string, string> = {
  finance: financeArt,
  access: accessArt,
  account: accessArt,
  systems: programsArt,
  tech: techArt,
  broken: techArt,
  hr: hrArt,
  vacation: hrArt,
  office: officeArt,
  mail: officeArt,
}

function activeLabel(count: number) {
  if (count === 1) return '1 активная'
  if (count > 1 && count < 5) return `${count} активные`
  return `${count} активных`
}

function timesLabel(count: number) {
  const mod10 = count % 10
  const mod100 = count % 100
  if (mod10 === 1 && mod100 !== 11) return `${count} раз`
  if (mod10 >= 2 && mod10 <= 4 && (mod100 < 12 || mod100 > 14)) return `${count} раза`
  return `${count} раз`
}


function shortDate(value: string) {
  return new Date(value).toLocaleDateString('ru-RU', { day: '2-digit', month: '2-digit' })
}

function greetingForHour(hour: number) {
  if (hour >= 5 && hour < 12) return 'Доброе утро'
  if (hour >= 12 && hour < 18) return 'Добрый день'
  if (hour >= 18 && hour < 23) return 'Добрый вечер'
  return 'Доброй ночи'
}

function useGreeting() {
  const [hour, setHour] = useState(() => new Date().getHours())
  useEffect(() => {
    const timer = window.setInterval(() => setHour(new Date().getHours()), 60_000)
    return () => window.clearInterval(timer)
  }, [])
  return greetingForHour(hour)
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
  const [toast, setToast] = useState<string | null>(null)
  const greeting = useGreeting()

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
    if (!toast) return
    const timer = window.setTimeout(() => setToast(null), 3200)
    return () => window.clearTimeout(timer)
  }, [toast])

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
  const hiddenSide = Object.keys(HIDEABLE_CARDS).filter((key) => me?.settings.hidden_cards.includes(key))
  const showSide = (data?.secondary?.length ?? 0) > 0 || (data?.news?.length ?? 0) > 0 || hiddenSide.length > 0
  const chips = (
    data
      ? data.frequent.items.length > 0
        ? data.frequent.items
        : data.favorites.map((service) => ({ service }))
      : []
  )
    .slice(0, 3)
    .map((item) => item.service.name)

  function openSearch(value: string) {
    const next = value.trim()
    navigate(next ? `${routes.search}?q=${encodeURIComponent(next)}` : routes.search)
  }

  async function dropFavorite(serviceId: number) {
    const list = await removeFavorite(serviceId)
    setData((current) => (current ? { ...current, favorites: list } : current))
  }

  async function pinFavorite(service: { id: number; name: string }) {
    try {
      const list = await addFavorite(service.id)
      setHighlightId(service.id)
      setFavoriteNote(null)
      setData((current) => (current ? { ...current, favorites: list } : current))
      setToast(`«${service.name}» добавлена в Избранное`)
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

  async function hideCard(key: string) {
    if (!me) return
    const next = await patchSettings({ hidden_cards: [...me.settings.hidden_cards, key] })
    setMe(next)
    setData((current) => (current ? { ...current, secondary: (current.secondary ?? []).filter((item) => item.key !== key) } : current))
  }

  async function showHiddenCards() {
    if (!me) return
    const next = await patchSettings({ hidden_cards: me.settings.hidden_cards.filter((key) => !(key in HIDEABLE_CARDS)) })
    setMe(next)
    const fresh = await home()
    setData(fresh)
  }

  async function finishOnboarding() {
    const next = await patchSettings({ onboarding_done: true })
    setMe(next)
    setOnboardingStep(null)
    setData((current) => (current ? { ...current, onboarding: { ...current.onboarding, show: false } } : current))
  }

  if (error) {
    return <p className="mx-auto max-w-[1344px] px-6 py-10 text-sm text-danger">{error}</p>
  }
  if (!data || !me) {
    return <p className="mx-auto max-w-[1344px] px-6 py-10 text-sm text-muted">Загружаем главную…</p>
  }

  const waiting = data.tickets.find((ticket) => ticket.waiting_for_user)

  return (
    <div className="mx-auto flex w-full max-w-[1344px] flex-col gap-4 px-6 pt-6 pb-28">
      <p className="text-[28px] font-bold tracking-tight sm:text-[36px]">{greeting}, {givenName(me.fio)}</p>

      <div className={showSide ? 'grid items-start gap-6 xl:grid-cols-[minmax(0,1fr)_420px]' : ''}>
        <div className="flex min-w-0 flex-col gap-5">
          <Hero
            hint={data.search_hint}
            query={query}
            suggestions={suggestions}
            chips={chips}
            onQuery={setQuery}
            onSubmit={() => openSearch(query)}
            onChip={openSearch}
            onAsk={() => {
              setAssistantOpen(true)
              void ask(query)
              setQuery('')
            }}
            spotlight={currentStep?.target === 'search'}
          />

          {data.banners.filter((banner) => banner.kind !== 'waiting').map((banner) => (
            <Banner
              key={banner.key}
              banner={banner}
              onAction={() => {
                const action = banner.action
                if (!action) return
                if (action.kind === 'add_favorite' && action.service_id) {
                  const service =
                    data.favorites.find((item) => item.id === action.service_id) ?? {
                      id: action.service_id,
                      name: banner.title.replace(/^.*«(.+)»$/, '$1'),
                    }
                  void pinFavorite(service).then(() => hideBanner(banner.key))
                  return
                }
                if (action.kind === 'onboarding') {
                  setOnboardingStep(0)
                  return
                }
                if (action.url?.startsWith('/')) navigate(action.url)
                else if (banner.ticket_id) navigate(routes.ticket(String(banner.ticket_id)))
              }}
            />
          ))}

          <div className="grid items-start gap-5 lg:grid-cols-2">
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

          <div className="grid items-start gap-5 lg:grid-cols-2">
            <Categories categories={data.categories} />
            <Tickets tickets={data.tickets} activeCount={activeTickets} waiting={waiting} />
          </div>
        </div>

        {showSide ? (
          <SideColumn
            cards={data.secondary ?? []}
            news={data.news}
            site={me.site}
            onHide={hideCard}
            hidden={hiddenSide.map((key) => HIDEABLE_CARDS[key])}
            onShowHidden={() => void showHiddenCards()}
          />
        ) : null}
      </div>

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

      {toast ? (
        <div className="fixed top-24 left-1/2 z-[60] flex -translate-x-1/2 items-center gap-2 rounded-full bg-[#064F3C] px-4 py-2.5 text-sm font-medium text-white shadow-[0_12px_30px_rgb(4_30_24/25%)]">
          <Check className="size-4" aria-hidden="true" />
          {toast}
        </div>
      ) : null}
    </div>
  )
}

function Hero({
  hint,
  query,
  suggestions,
  chips,
  onQuery,
  onSubmit,
  onChip,
  onAsk,
  spotlight,
}: {
  hint: string
  query: string
  suggestions: SuggestResponse | null
  chips: string[]
  onQuery: (value: string) => void
  onSubmit: () => void
  onChip: (value: string) => void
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
    <section
      id="onboarding-search"
      className={[
        'relative rounded-hero bg-gradient-to-br from-[#075741] via-[#06523F] to-[#043A2D] px-6 py-6 text-white xl:px-8 xl:py-7',
        spotlight ? 'z-50 ring-4 ring-white' : '',
      ].join(' ')}
    >
      <div className="pointer-events-none absolute inset-0 overflow-hidden rounded-hero" aria-hidden="true">
        <svg viewBox="0 0 120 120" className="absolute -top-10 right-[-20px] h-[330px] w-[330px] opacity-[0.09]">
          {[10, 50, 90].map((cy) =>
            [10, 50, 90].map((cx) => <circle key={`${cx}-${cy}`} cx={cx} cy={cy} r="14" fill="#FFFFFF" />),
          )}
        </svg>
      </div>
      <div className="relative">
        <h1 className="text-[32px] font-bold tracking-tight xl:text-[38px]">Чем помочь?</h1>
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
              <button
                type="button"
                aria-label="Очистить запрос"
                onClick={() => onQuery('')}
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
                      <span className="line-clamp-2 text-sm font-medium">{item.service.name}</span>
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
        {chips.length > 0 ? (
          <div className="mt-4 flex flex-wrap items-center gap-2">
            <span className="text-sm text-white/55">Часто ищут:</span>
            {chips.map((chip) => (
              <button
                key={chip}
                type="button"
                onClick={() => onChip(chip)}
                className="h-8 max-w-[220px] truncate rounded-full bg-white/10 px-3 text-sm text-white/90 transition hover:bg-white/20"
              >
                {chipLabel(chip)}
              </button>
            ))}
          </div>
        ) : null}
      </div>
    </section>
  )
}

function SideColumn({
  cards,
  news,
  site,
  onHide,
  hidden,
  onShowHidden,
}: {
  cards: SecondaryCard[]
  news: HomeResponse['news']
  site: string | null
  onHide: (key: string) => void
  hidden: string[]
  onShowHidden: () => void
}) {
  const order: Record<string, number> = { team: 0, recognition: 1, coffee: 2 }
  const sorted = [...cards].sort((a, b) => (order[a.kind] ?? 9) - (order[b.kind] ?? 9))
  return (
    <div className="flex flex-col gap-5">
      {sorted.map((card) => {
        if (card.kind === 'recognition') return <RecognitionCard key={card.key} card={card} onHide={onHide} />
        if (card.kind === 'coffee') return <CoffeeCard key={card.key} card={card} onHide={onHide} />
        if (card.kind === 'team') return <TeamCard key={card.key} card={card} />
        return <FoldCard key={card.key} title={card.title} text={card.text ?? ''} icon={<Heart className="size-4 text-brand" />} />
      })}
      <NewsCard items={news} site={site} />
      {hidden.length > 0 ? (
        <button
          type="button"
          onClick={onShowHidden}
          className="flex items-start gap-2 self-start rounded-card px-3 py-1.5 text-left text-[14px] text-muted hover:bg-canvas hover:text-brand"
          title="Вернуть скрытые блоки на главную"
        >
          <RotateCcw className="mt-0.5 size-4 shrink-0" aria-hidden="true" />
          Показать скрытые: {hidden.map((title) => `«${title}»`).join(', ')}
        </button>
      ) : null}
    </div>
  )
}

function CardHeader({
  icon,
  title,
  tone = 'brand',
  onHide,
}: {
  icon: ReactNode
  title: string
  tone?: 'brand' | 'orange' | 'blue'
  onHide?: () => void
}) {
  const tones = {
    brand: 'bg-brand-soft text-brand',
    orange: 'bg-[#FFF3E8] text-[#C2410C]',
    blue: 'bg-[#E9F0FF] text-[#1E3A8A]',
  }
  return (
    <div className="flex items-center gap-3">
      <span className={['grid size-9 place-items-center rounded-full', tones[tone]].join(' ')}>{icon}</span>
      <h2 className="text-[18px] font-bold">{title}</h2>
      {onHide ? (
        <button
          type="button"
          onClick={onHide}
          className="ml-auto grid size-8 place-items-center rounded-full text-muted hover:bg-canvas hover:text-ink"
          aria-label={`Скрыть блок «${title}» с главной`}
          title="Скрыть с главной"
        >
          <X className="size-4" aria-hidden="true" />
        </button>
      ) : null}
    </div>
  )
}

function RecognitionCard({ card, onHide }: { card: SecondaryCard; onHide: (key: string) => void }) {
  const count = card.count ?? 0
  return (
    <section className="rounded-panel bg-white p-4 shadow-card">
      <CardHeader icon={<Heart className="size-4" />} title={card.title} onHide={card.hideable ? () => onHide(card.key) : undefined} />
      <Link to={routes.thanks} className="mt-3 flex items-center justify-between gap-3 rounded-card bg-brand-soft px-3 py-3">
        <span>
          <span className="block text-sm font-semibold text-brand">
            {count > 0 ? `Вас поблагодарили ${timesLabel(count)}` : 'Пока нет благодарностей'}
          </span>
          {card.caption ? <span className="mt-0.5 block text-xs text-brand/70">{card.caption}</span> : null}
        </span>
        <ChevronRight className="size-4 shrink-0 text-brand" aria-hidden="true" />
      </Link>
      {card.text ? <p className="mt-3 text-xs leading-relaxed text-muted">{card.text}</p> : null}
      {card.action?.url ? (
        <Link
          to={card.action.url}
          className="mt-3 flex h-11 items-center justify-center rounded-control bg-brand text-sm font-medium text-white hover:bg-brand-hover"
        >
          {card.action.label}
        </Link>
      ) : null}
    </section>
  )
}

function CoffeeCard({ card, onHide }: { card: SecondaryCard; onHide: (key: string) => void }) {
  return (
    <section className="rounded-panel bg-white p-4 shadow-card">
      <CardHeader
        icon={<Coffee className="size-4" />}
        title={card.title}
        tone="orange"
        onHide={card.hideable ? () => onHide(card.key) : undefined}
      />
      <Link to={card.action?.url ?? routes.coffee} className="mt-3 flex items-center justify-between gap-3 rounded-card bg-[#FFF3E8] px-3 py-3">
        <span className="min-w-0">
          <span className="block text-sm font-semibold text-[#8A3B12]">
            {card.text ?? 'Подбор по вашей частоте'}
          </span>
          {card.caption ? <span className="mt-0.5 block text-xs text-[#A16207]">{card.caption}</span> : null}
        </span>
        <ChevronRight className="size-4 shrink-0 text-[#B45309]" aria-hidden="true" />
      </Link>
    </section>
  )
}

function TeamCard({ card }: { card: SecondaryCard }) {
  return (
    <section className="rounded-panel bg-white p-4 shadow-card">
      <CardHeader icon={<Users className="size-4" />} title={card.title} />
      <p className="mt-0.5 text-xs text-muted">Видно руководителю</p>
      <div className="mt-3 rounded-card bg-[#EEF2FA] px-3 py-3">
        <p className="text-sm font-semibold text-[#1F3A8A]">{card.count ?? 0} благодарностей за квартал</p>
      </div>
      {card.action?.url ? (
        <Link to={card.action.url} className="mt-3 inline-flex text-sm font-medium text-brand">
          {card.action.label}
        </Link>
      ) : null}
    </section>
  )
}

function FoldCard({ title, text, icon }: { title: string; text: string; icon: ReactNode }) {
  return (
    <section className="rounded-panel bg-white p-4 shadow-card">
      <CardHeader icon={icon} title={title} />
      {text ? <p className="mt-2 text-sm text-muted">{text}</p> : null}
    </section>
  )
}

function NewsCard({ items, site }: { items: HomeResponse['news']; site: string | null }) {
  if (items.length === 0) return null
  return (
    <section className="rounded-panel bg-white p-4 shadow-card">
      <h2 className="text-[22px] font-bold leading-tight">Новости</h2>
      <p className="mt-0.5 text-xs text-muted">Новости компании и площадки «{site ?? 'Азот'}»</p>
      <ul className="mt-3 flex flex-col gap-2.5">
        {items.slice(0, 3).map((item, index) => (
          <li
            key={item.id}
            className={[
              'rounded-card px-3 py-3',
              index === 0 ? 'bg-[#EAF6F0]' : index === 1 ? 'bg-[#EEF2FA]' : 'bg-[#FFF8EE]',
            ].join(' ')}
          >
            <div className="flex items-center gap-2 text-[11px]">
              <span className={['font-medium', item.site ? 'text-[#9A3412]' : 'text-brand'].join(' ')}>
                {item.site ? `Площадка «${item.site}»` : 'Все площадки'}
              </span>
              <span className="text-muted">{shortDate(item.published_at)}</span>
            </div>
            <p className="mt-1.5 text-sm leading-snug font-medium">{item.title}</p>
          </li>
        ))}
      </ul>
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
  const visible = shown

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
    <section
      id="onboarding-favorites"
      className={['rounded-panel bg-white p-5 shadow-card', spotlight ? 'relative z-50 ring-4 ring-white' : ''].join(' ')}
    >
      <div className="mb-4 flex items-center justify-between gap-3">
        <h2 className="flex items-center gap-2 text-[22px] font-bold leading-tight">
          Избранное
          <span className="rounded-full bg-brand-soft px-2 py-0.5 text-xs font-medium text-brand">
            {items.length} из {favoriteLimit}
          </span>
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
        <div className="flex items-center gap-4">
          <Link
            to={routes.catalog}
            className="flex h-[116px] w-[122px] shrink-0 flex-col items-center justify-center gap-1 rounded-card border border-dashed border-[#C5D2CD] text-sm text-muted"
          >
            <span className="grid size-8 place-items-center rounded-full bg-canvas">
              <Plus className="size-4" aria-hidden="true" />
            </span>
            Добавить
          </Link>
          <p className="text-sm leading-relaxed text-muted">Нажмите на звезду у любой услуги в поиске или каталоге — она появится здесь.</p>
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
        <div className="grid grid-cols-3 gap-3">
          {visible.map((service) => (
            <Link
              key={service.id}
              to={routes.service(String(service.id))}
              className={[
                'relative flex h-[116px] flex-col overflow-hidden rounded-card border p-3 hover:border-brand/40',
                service.id === highlightId ? 'border-brand ring-2 ring-brand' : 'border-[#E6EEEB]',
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
              <span className="mt-3 line-clamp-3 text-left text-sm leading-tight font-medium" title={service.name}>
                {service.name}
              </span>
            </Link>
          ))}
          {items.length < favoriteLimit ? (
            <Link
              to={routes.catalog}
              className="flex h-[116px] flex-col items-center justify-center gap-1 rounded-card border border-dashed border-[#C5D2CD] text-sm text-muted"
            >
              <span className="grid size-8 place-items-center rounded-full bg-canvas">
                <Plus className="size-4" aria-hidden="true" />
              </span>
              Добавить
            </Link>
          ) : null}
        </div>
      )}
      {!editing && shown.length > 0 ? <p className="mt-3 text-xs text-muted">Меняйте порядок перетаскиванием.</p> : null}
    </section>
  )
}

function Frequent({ data }: { data: HomeResponse }) {
  const history = data.frequent.basis === 'history'
  return (
    <section className="rounded-panel bg-white p-5 shadow-card">
      <h2 className="text-[22px] font-bold leading-tight">{history ? 'Частые запросы' : 'Популярное в подразделении'}</h2>
      <p className="mt-0.5 text-xs text-muted">{data.frequent.caption}</p>
      {data.frequent.items.length === 0 ? (
        <p className="mt-4 text-sm text-muted">Пока нет данных — покажем, что чаще заказывают коллеги.</p>
      ) : (
        <ul className="mt-1">
          {data.frequent.items.map((item) => (
            <li key={item.service.id} className="flex items-center gap-3 border-b border-line/70 py-3 last:border-b-0">
              <span className="grid size-9 shrink-0 place-items-center rounded-xl bg-brand-soft text-brand">
                <CategoryGlyph id={item.service.category.code} className="size-4" />
              </span>
              <span className="min-w-0 flex-1">
                <span className="line-clamp-2 text-sm font-medium">{item.service.name}</span>
                <span className="block text-xs text-muted">
                  {item.count > 0
                    ? `${timesLabel(item.count)}${item.last_at ? ` · последняя ${shortDate(item.last_at)}` : ''}`
                    : item.service.sla_label}
                </span>
              </span>
              <Link
                to={
                  item.last_ticket_id
                    ? `${routes.newTicket(String(item.service.id))}?repeat=${item.last_ticket_id}`
                    : routes.newTicket(String(item.service.id))
                }
                className="inline-flex shrink-0 items-center gap-1 text-sm font-medium text-brand"
              >
                {item.last_ticket_id ? <RotateCcw className="size-4" aria-hidden="true" /> : null}
                {item.last_ticket_id ? 'Повторить' : 'Подать'}
              </Link>
            </li>
          ))}
        </ul>
      )}
    </section>
  )
}

function Tickets({ tickets, activeCount, waiting }: { tickets: TicketShort[]; activeCount: number; waiting?: TicketShort }) {
  return (
    <section className="rounded-panel bg-white p-5 shadow-card">
      <div className="mb-3 flex items-baseline justify-between gap-3">
        <h2 className="flex items-center gap-2 text-[22px] font-bold leading-tight">
          Мои заявки
          {activeCount > 0 ? (
            <span className="rounded-full bg-brand-soft px-2 py-0.5 text-xs font-medium text-brand">{activeLabel(activeCount)}</span>
          ) : null}
        </h2>
      </div>

      {waiting ? (
        <div className="mb-3 rounded-card bg-[#FFF4EC] p-4">
          <span className="inline-flex rounded-md bg-[#FDE3CE] px-2 py-1 text-[11px] font-medium text-[#9A3412]">Требуется действие</span>
          <p className="mt-2 text-sm font-semibold">Заявка № {waiting.number ?? waiting.id} ждёт ответа</p>
          <p className="mt-1 text-xs leading-relaxed text-[#7C4A2A]">
            Исполнитель ждёт вашего ответа по заявке «{waiting.title}», чтобы продолжить работу.
          </p>
          <Link
            to={routes.ticket(String(waiting.id))}
            className="mt-3 inline-flex h-9 items-center gap-1 rounded-control bg-[#B45309] px-4 text-sm font-medium text-white hover:bg-[#92400E]"
          >
            Ответить
            <ChevronRight className="size-4" aria-hidden="true" />
          </Link>
        </div>
      ) : null}

      {tickets.length === 0 ? (
        <div className="flex flex-col items-center gap-2 px-3 py-6 text-center">
          <span className="grid size-11 place-items-center rounded-full bg-brand-soft text-brand">
            <FileText className="size-5" aria-hidden="true" />
          </span>
          <p className="text-base font-bold">У вас пока нет заявок</p>
          <p className="max-w-[280px] text-sm leading-relaxed text-muted">
            Когда оформите первую, здесь будет видно этап и следующий шаг.
          </p>
          <Link to={routes.catalog} className="mt-2 inline-flex h-10 items-center rounded-control border border-line px-4 text-sm font-medium hover:bg-canvas">
            Открыть каталог
          </Link>
        </div>
      ) : (
        <ul>
          {tickets.map((ticket) => (
            <li key={ticket.id} className="flex items-center gap-3 border-b border-line/70 py-3 last:border-b-0">
              <span className="grid size-9 shrink-0 place-items-center rounded-xl bg-canvas text-muted">
                <FileText className="size-4" aria-hidden="true" />
              </span>
              <Link to={routes.ticket(String(ticket.id))} className="min-w-0 flex-1">
                <span className="line-clamp-2 text-sm font-medium">{ticket.title}</span>
                <span className="mt-0.5 block text-xs text-muted">
                  № {ticket.number ?? ticket.id} · Этап {ticket.stage.index} из {ticket.stage.total} · {ticket.stage.label}
                </span>
              </Link>
              <span
                className={[
                  'shrink-0 rounded-full px-2 py-1 text-[11px] font-medium',
                  ticket.waiting_for_user
                    ? 'bg-[#FDE3CE] text-[#9A3412]'
                    : 'bg-brand-soft text-brand',
                ].join(' ')}
              >
                {ticket.status_label}
              </span>
            </li>
          ))}
        </ul>
      )}

      <Link
        to={routes.tickets}
        className="mt-3 flex h-11 items-center justify-center gap-1 rounded-control bg-brand-soft text-sm font-medium text-brand hover:bg-[#d9efe7]"
      >
        Все заявки
        <ChevronRight className="size-4" aria-hidden="true" />
      </Link>
    </section>
  )
}

function Categories({ categories }: { categories: Category[] }) {
  const ordered = categoriesOnHome
    .map((code) => categories.find((category) => category.code === code))
    .filter((category): category is Category => Boolean(category))
  const shown = ordered.length > 0 ? ordered : categories.slice(0, 6)
  return (
    <section className="rounded-panel bg-white p-5 shadow-card">
      <div className="mb-3 flex items-center justify-between gap-3">
        <h2 className="text-[22px] font-bold leading-tight">Категории услуг</h2>
        <Link to={routes.catalog} className="inline-flex items-center gap-1 text-sm font-medium text-brand">
          Все услуги
          <ChevronRight className="size-4" aria-hidden="true" />
        </Link>
      </div>
      <div className="grid grid-cols-2 gap-3">
        {shown.map((category) => (
          <Link
            key={category.id}
            to={routes.category(String(category.id))}
            className="relative flex h-[92px] overflow-hidden rounded-card bg-canvas p-3 transition hover:bg-brand-soft/60"
          >
            <span className="relative z-10 max-w-[105px] text-sm leading-snug font-medium">
              {categoryLabel[category.code] ?? category.name}
            </span>
            <img
              src={categoryArt[category.code] ?? financeArt}
              alt=""
              className="absolute right-1 bottom-[-8px] size-[76px] object-contain"
            />
          </Link>
        ))}
      </div>
    </section>
  )
}

function Banner({ banner, onAction }: { banner: HomeBanner; onAction: () => void }) {
  const eyebrow = banner.kind === 'waiting' ? 'Заявка' : banner.kind === 'howto' ? 'Новичкам' : 'Подсказка'
  return (
    <section className="flex flex-col gap-3 rounded-panel bg-[#E7F6F1] px-5 py-4 sm:flex-row sm:items-center sm:gap-4">
      {banner.kind === 'howto' ? (
        <img src={ruta} alt="" className="size-12 shrink-0 object-contain" />
      ) : (
        <span className="grid size-11 shrink-0 place-items-center rounded-full bg-white text-brand">
          <Star className="size-5 fill-brand" aria-hidden="true" />
        </span>
      )}
      <div className="min-w-0 flex-1">
        <p className="text-[11px] font-medium tracking-wide text-brand uppercase">{eyebrow}</p>
        <p className="text-base font-bold">{banner.title}</p>
        {banner.text ? <p className="mt-0.5 text-sm text-muted">{banner.text}</p> : null}
      </div>
      {banner.action ? (
        <button
          type="button"
          onClick={onAction}
          className="inline-flex h-10 w-full shrink-0 items-center justify-center gap-2 rounded-control bg-brand px-4 text-sm font-medium text-white hover:bg-brand-hover sm:w-auto"
        >
          {banner.action.kind === 'add_favorite' ? <Star className="size-4 fill-white" aria-hidden="true" /> : null}
          {banner.action.label}
        </button>
      ) : null}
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
  const card = useRef<HTMLDivElement>(null)
  const [place, setPlace] = useState<{ top: number; left: number } | null>(null)

  useLayoutEffect(() => {
    const anchor = document.getElementById(`onboarding-${target}`)
    if (!anchor) return
    const position = () => {
      const rect = anchor.getBoundingClientRect()
      const width = 320
      let left = rect.left
      if (target === 'assistant') left = Math.max(16, rect.right - width)
      left = Math.min(left, window.innerWidth - width - 16)
      const top = Math.min(rect.bottom + 12, window.innerHeight - 220)
      setPlace({ top, left })
    }
    position()
    window.addEventListener('resize', position)
    window.addEventListener('scroll', position, true)
    return () => {
      window.removeEventListener('resize', position)
      window.removeEventListener('scroll', position, true)
    }
  }, [target])

  return (
    <>
      <div className="fixed inset-0 z-40 bg-[#1A2420]/45" />
      <div
        ref={card}
        className="fixed z-50 w-[320px] rounded-panel bg-white p-5 shadow-card"
        style={place ?? { top: 240, left: 24 }}
      >
        <span
          className={[
            'absolute -top-1.5 size-3 rotate-45 rounded-[2px] bg-white',
            target === 'assistant' ? 'right-10' : 'left-10',
          ].join(' ')}
          aria-hidden="true"
        />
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
            {step >= total - 1 ? 'Готово' : 'Далее'}
          </button>
        </div>
      </div>
    </>
  )
}
