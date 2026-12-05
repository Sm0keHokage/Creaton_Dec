import { useEffect, useState } from 'react'
import { Link, useNavigate, useParams, useSearchParams } from 'react-router'
import { Check, ChevronRight, Search, SlidersHorizontal } from 'lucide-react'
import { errorText } from '@/shared/api/client.ts'
import { categories, categoryServices } from '@/shared/api/portal.ts'
import type { Category, ServiceCard } from '@/shared/api/types.ts'
import { routes } from '@/shared/config/routes.ts'
import { CategoryGlyph } from '@/pages/home/ui/glyphs.tsx'

const serviceTypes = [
  { id: 'access', label: 'Нужен доступ' },
  { id: 'new', label: 'Нужно новое' },
  { id: 'broken', label: 'Что-то сломалось' },
  { id: 'info', label: 'Справка' },
] as const

const slaFilters = [
  { id: '1', label: 'До 1 дня' },
  { id: '3', label: 'До 3 дней' },
  { id: 'more', label: 'Дольше 3 дней' },
] as const

const quickTones = ['bg-[#E7F6EF]', 'bg-[#EEF3FB]', 'bg-[#F3F6F4]']

export function CatalogPage() {
  const { categoryId } = useParams()
  const [params, setParams] = useSearchParams()
  const navigate = useNavigate()
  const [list, setList] = useState<Category[] | null>(null)
  const [services, setServices] = useState<ServiceCard[]>([])
  const [hint, setHint] = useState('Не нашли услугу — опишите своими словами')
  const [error, setError] = useState<string | null>(null)
  const [query, setQuery] = useState('')
  const [filtersOpen, setFiltersOpen] = useState(false)

  const type = serviceTypes.some((item) => item.id === params.get('type')) ? params.get('type') : null
  const sla = slaFilters.some((item) => item.id === params.get('sla')) ? params.get('sla') : null
  const myBu = params.get('bu') === '1'

  useEffect(() => {
    let cancelled = false
    categories()
      .then((next) => Promise.all([Promise.resolve(next), Promise.all(next.map((category) => categoryServices(category.id)))] as const))
      .then(([next, groups]) => {
        if (cancelled) return
        setList(next)
        setServices(groups.flatMap((group) => group.items))
        setHint(groups.find((group) => group.free_form_hint)?.free_form_hint || 'Не нашли услугу — опишите своими словами')
        setError(null)
      })
      .catch((reason: unknown) => {
        if (!cancelled) setError(errorText(reason))
      })
    return () => {
      cancelled = true
    }
  }, [])

  function setFilter(key: 'type' | 'sla' | 'bu', value: string | null) {
    const next = new URLSearchParams(params)
    if (value) next.set(key, value)
    else next.delete(key)
    setParams(next)
  }

  const selected = list?.find((category) => String(category.id) === categoryId) ?? null
  const unknownCategory = Boolean(categoryId && list && !selected)
  const visible = services
    .filter((service) => {
      if (selected && service.category.id !== selected.id) return false
      if (type && service.type !== type) return false
      if (sla === '1' && service.sla_days > 1) return false
      if (sla === '3' && service.sla_days > 3) return false
      if (sla === 'more' && service.sla_days < 4) return false
      if (myBu && service.available === false) return false
      return true
    })
    .sort((left, right) => right.popularity - left.popularity || left.name.localeCompare(right.name, 'ru'))
  const quick = [...services]
    .filter((service) => service.available !== false)
    .sort((left, right) => right.popularity - left.popularity || left.name.localeCompare(right.name, 'ru'))
    .slice(0, 3)
  const popularIds = new Set(quick.map((service) => service.id))
  const filtersActive = Boolean(type || sla || myBu)

  function catalogPath(id?: number) {
    const path = id ? routes.category(String(id)) : routes.catalog
    const search = params.toString()
    return search ? `${path}?${search}` : path
  }

  return (
    <div className="mx-auto w-full max-w-[1200px] px-5 py-5 xl:pr-[var(--dock,12rem)]">
      <nav className="mb-4 flex items-center gap-2 text-sm text-muted">
        <Link to={routes.home} className="hover:text-ink">Главная</Link>
        <ChevronRight className="size-3.5" aria-hidden="true" />
        {selected ? (
          <Link to={catalogPath()} className="hover:text-ink">Каталог услуг</Link>
        ) : (
          <span className="text-ink">Каталог услуг</span>
        )}
        {selected ? (
          <>
            <ChevronRight className="size-3.5" aria-hidden="true" />
            <span className="text-ink">{selected.name}</span>
          </>
        ) : null}
      </nav>

      <section className="rounded-hero bg-hero px-6 py-6 text-white sm:px-8 sm:py-7">
        <h1 className="text-3xl font-bold tracking-tight">Каталог услуг</h1>
        <p className="mt-2 max-w-2xl text-sm text-white/80">Найдите услугу по названию или опишите задачу своими словами.</p>
        <form
          className="mt-5 flex items-center gap-2 rounded-control bg-white p-1.5 pl-4"
          onSubmit={(event) => {
            event.preventDefault()
            const next = query.trim()
            if (next) navigate(`${routes.search}?q=${encodeURIComponent(next)}`)
          }}
        >
          <Search className="size-4 shrink-0 text-muted" aria-hidden="true" />
          <label className="sr-only" htmlFor="catalog-search">Поиск услуг</label>
          <input
            id="catalog-search"
            value={query}
            onChange={(event) => setQuery(event.target.value)}
            placeholder="Например: не печатает принтер"
            className="h-10 min-w-0 flex-1 rounded-control bg-transparent text-sm text-ink outline-none placeholder:text-muted"
          />
          <button type="submit" className="h-10 shrink-0 rounded-control bg-brand px-5 text-sm font-medium text-white hover:bg-brand-hover">
            Найти
          </button>
        </form>
      </section>

      {error ? <p className="mt-6 text-sm text-danger">{error}</p> : null}
      {list === null && !error ? <p className="mt-6 text-sm text-muted">Загружаем каталог…</p> : null}

      {list && quick.length > 0 ? (
        <section className="mt-6">
          <h2 className="text-lg font-bold">Быстрый доступ</h2>
          <div className="mt-3 grid gap-3 lg:grid-cols-3">
            {quick.map((service, index) => (
              <Link
                key={service.id}
                to={service.external_url ? service.external_url : routes.newTicket(String(service.id))}
                target={service.external_url ? '_blank' : undefined}
                rel={service.external_url ? 'noreferrer' : undefined}
                className={['flex items-center gap-4 rounded-panel px-4 py-4', quickTones[index] ?? quickTones[0]].join(' ')}
              >
                <span className="min-w-0 flex-1">
                  <span className="block font-bold">{service.name}</span>
                  <span className="mt-1 block text-sm text-muted">{service.category.name} · {service.sla_label}</span>
                </span>
                <span className="grid size-14 shrink-0 place-items-center rounded-2xl bg-white/80 text-brand">
                  <CategoryGlyph id={service.category.code} className="size-7" />
                </span>
              </Link>
            ))}
          </div>
        </section>
      ) : null}

      {list ? (
        <section className="mt-6">
          <h2 className="text-lg font-bold">Категории</h2>
          <div className="mt-3 flex flex-wrap gap-2">
            <Link to={catalogPath()} className={chipClass(!selected)} aria-current={!selected ? 'page' : undefined}>
              {!selected ? <Check className="size-3.5" aria-hidden="true" /> : null}
              Все категории
            </Link>
            {list.map((category) => {
              const active = selected?.id === category.id
              return (
                <Link key={category.id} to={catalogPath(category.id)} className={chipClass(active)} aria-current={active ? 'page' : undefined}>
                  {active ? <Check className="size-3.5" aria-hidden="true" /> : null}
                  {category.name}
                </Link>
              )
            })}
          </div>
        </section>
      ) : null}

      {list ? (
        <section className="mt-6">
          <div className="flex flex-wrap items-center justify-between gap-3">
            <h2 className="text-lg font-bold">{selected ? selected.name : 'Все услуги'}</h2>
            <div className="flex items-center gap-3">
              <span className="text-sm text-muted">По популярности</span>
              <button
                type="button"
                aria-expanded={filtersOpen}
                onClick={() => setFiltersOpen((open) => !open)}
                className={['inline-flex h-9 items-center gap-2 rounded-full border px-3 text-sm', filtersActive ? 'border-brand bg-brand-soft text-brand' : 'border-line bg-white'].join(' ')}
              >
                <SlidersHorizontal className="size-4" aria-hidden="true" />
                Фильтры
              </button>
            </div>
          </div>
          {filtersOpen ? (
            <div className="mt-3 rounded-panel bg-white p-4 shadow-card">
              <p className="text-xs font-medium tracking-wide text-muted uppercase">Тип</p>
              <div className="mt-2 flex flex-wrap gap-2">
                {serviceTypes.map((item) => (
                  <button key={item.id} type="button" aria-pressed={type === item.id} onClick={() => setFilter('type', type === item.id ? null : item.id)} className={chipClass(type === item.id)}>
                    {item.label}
                  </button>
                ))}
              </div>
              <p className="mt-4 text-xs font-medium tracking-wide text-muted uppercase">Срок</p>
              <div className="mt-2 flex flex-wrap gap-2">
                {slaFilters.map((item) => (
                  <button key={item.id} type="button" aria-pressed={sla === item.id} onClick={() => setFilter('sla', sla === item.id ? null : item.id)} className={chipClass(sla === item.id)}>
                    {item.label}
                  </button>
                ))}
              </div>
              <label className="mt-4 flex items-center gap-2 text-sm">
                <input type="checkbox" checked={myBu} onChange={(event) => setFilter('bu', event.target.checked ? '1' : null)} className="size-4 accent-brand" />
                Только моя бизнес-единица
              </label>
              {filtersActive ? (
                <button
                  type="button"
                  className="mt-3 text-sm font-medium text-brand"
                  onClick={() => setParams(new URLSearchParams())}
                >
                  Сбросить фильтры
                </button>
              ) : null}
            </div>
          ) : null}

          {unknownCategory ? <p className="mt-4 text-sm text-muted">Такой категории нет.</p> : null}
          {visible.length === 0 && !unknownCategory ? (
            <p className="mt-4 text-sm text-muted">С этими условиями услуг нет.</p>
          ) : (
            <ul className="mt-3 flex flex-col gap-2">
              {visible.map((service) => (
                <ServiceRow key={service.id} service={service} popular={popularIds.has(service.id)} />
              ))}
            </ul>
          )}
          <Link to={`${routes.freeTicket}?text=`} className="mt-4 inline-flex text-sm font-medium text-brand">
            {hint}
          </Link>
        </section>
      ) : null}
    </div>
  )
}

function ServiceRow({ service, popular }: { service: ServiceCard; popular: boolean }) {
  const unavailable = service.available === false
  const action = unavailable ? null : service.external_url ? 'Перейти' : 'Оформить'
  const href = service.external_url ?? routes.newTicket(String(service.id))
  return (
    <li className="flex items-center gap-4 rounded-card border border-line bg-white px-4 py-3">
      <Link to={routes.service(String(service.id))} className="min-w-0 flex-1">
        <span className="block font-medium">{service.name}</span>
        <span className="mt-0.5 block text-sm text-muted">{service.sla_label}</span>
      </Link>
      {popular ? <span className="hidden shrink-0 rounded-full bg-brand-soft px-2.5 py-1 text-xs font-medium text-brand sm:inline">Часто заказывают</span> : null}
      {unavailable ? <span className="shrink-0 rounded-full bg-waiting px-2.5 py-1 text-xs font-medium text-[#9A3412]">Недоступна</span> : null}
      {action ? (
        <Link
          to={href}
          target={service.external_url ? '_blank' : undefined}
          rel={service.external_url ? 'noreferrer' : undefined}
          className="inline-flex shrink-0 items-center gap-1 text-sm font-medium text-brand"
        >
          {action}
          <ChevronRight className="size-4" aria-hidden="true" />
        </Link>
      ) : null}
    </li>
  )
}

function chipClass(active: boolean) {
  return [
    'inline-flex h-9 shrink-0 items-center gap-1.5 rounded-full border px-3 text-sm',
    active ? 'border-brand bg-[#E7F6EF] font-medium text-brand' : 'border-line bg-white text-ink hover:border-brand/40',
  ].join(' ')
}
