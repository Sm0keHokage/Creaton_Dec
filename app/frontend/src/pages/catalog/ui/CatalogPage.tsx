import { useEffect, useState } from 'react'
import { Link, useParams } from 'react-router'
import { Star } from 'lucide-react'
import { errorText } from '@/shared/api/client.ts'
import { categories, categoryServices } from '@/shared/api/portal.ts'
import type { Category, CategoryServices } from '@/shared/api/types.ts'
import { routes } from '@/shared/config/routes.ts'
import { CategoryGlyph } from '@/pages/home/ui/glyphs.tsx'

export function CatalogPage() {
  const { categoryId } = useParams()
  const [list, setList] = useState<Category[] | null>(null)
  const [group, setGroup] = useState<CategoryServices | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [type, setType] = useState('')
  const [sla, setSla] = useState('')
  const [myBu, setMyBu] = useState(false)

  useEffect(() => {
    let cancelled = false
    const request = categoryId
      ? categoryServices(Number(categoryId), {
          type: type || undefined,
          sla: sla || undefined,
          my_bu: myBu || undefined,
        })
      : categories()
    request
      .then((next) => {
        if (cancelled) return
        setError(null)
        if (categoryId) setGroup(next as CategoryServices)
        else setList(next as Category[])
      })
      .catch((reason: unknown) => {
        if (!cancelled) setError(errorText(reason))
      })
    return () => {
      cancelled = true
    }
  }, [categoryId, type, sla, myBu])

  return (
    <div className="mx-auto w-full max-w-[1200px] px-5 py-5 xl:pr-[var(--dock,12rem)]">
      <p className="text-sm text-muted">{categoryId ? 'Категория' : 'Каталог'}</p>
      <h1 className="mt-1 text-2xl font-bold">{group?.category.name ?? 'Каталог услуг'}</h1>
      {group?.category.description ? <p className="mt-2 max-w-2xl text-sm text-muted">{group.category.description}</p> : null}
      {error ? <p className="mt-6 text-sm text-danger">{error}</p> : null}
      {!categoryId && list ? (
        <div className="mt-6 grid gap-3 sm:grid-cols-2 xl:grid-cols-4">
          {list.map((category) => (
            <Link key={category.id} to={routes.category(String(category.id))} className="flex gap-3 rounded-panel bg-white p-4 shadow-card">
              <span className="grid size-10 shrink-0 place-items-center rounded-xl bg-brand-soft text-brand">
                <CategoryGlyph id={category.code} className="size-5" />
              </span>
              <span>
                <span className="block text-sm font-medium">{category.name}</span>
                <span className="mt-0.5 block text-xs text-muted">{category.services_count} услуг</span>
              </span>
            </Link>
          ))}
        </div>
      ) : null}
      {categoryId ? (
        <div className="mt-5 flex flex-wrap items-center gap-2 rounded-panel bg-white p-3 shadow-card">
          <select
            value={type}
            onChange={(event) => setType(event.target.value)}
            className="h-9 rounded-control border border-line bg-white px-3 text-sm outline-none focus:border-brand"
            aria-label="Тип услуги"
          >
            <option value="">Все типы</option>
            <option value="access">Доступ</option>
            <option value="broken">Не работает</option>
            <option value="new">Новая услуга</option>
            <option value="info">Консультация</option>
          </select>
          <select
            value={sla}
            onChange={(event) => setSla(event.target.value)}
            className="h-9 rounded-control border border-line bg-white px-3 text-sm outline-none focus:border-brand"
            aria-label="Срок выполнения"
          >
            <option value="">Любой срок</option>
            <option value="1">До 1 дня</option>
            <option value="3">До 3 дней</option>
            <option value="more">Дольше 3 дней</option>
          </select>
          <label className="flex h-9 items-center gap-2 rounded-control border border-line px-3 text-sm">
            <input type="checkbox" checked={myBu} onChange={(event) => setMyBu(event.target.checked)} />
            Только моя бизнес-единица
          </label>
          {group ? <span className="ml-auto text-xs text-muted">Найдено: {group.total}</span> : null}
        </div>
      ) : null}
      {categoryId && group && String(group.category.id) === categoryId ? (
        group.items.length ? (
          <ul className="mt-4 flex flex-col gap-3">
            {group.items.map((service) => (
              <li key={service.id}>
                <Link to={routes.service(String(service.id))} className="flex items-center gap-3 rounded-panel bg-white p-4 shadow-card">
                  <span className="min-w-0 flex-1">
                    <span className="block text-sm font-medium">{service.name}</span>
                    <span className="mt-0.5 block text-xs text-muted">
                      {service.sla_label}
                      {!service.available ? ' · временно недоступна' : ''}
                    </span>
                  </span>
                  {service.is_favorite ? <Star className="size-4 fill-star text-star" aria-label="В избранном" /> : null}
                </Link>
              </li>
            ))}
          </ul>
        ) : (
          <p className="mt-4 rounded-panel bg-white p-4 text-sm text-muted shadow-card">
            По выбранным фильтрам услуг нет. Сбросьте фильтры или опишите задачу своими словами.
          </p>
        )
      ) : null}
      {categoryId ? (
        <Link to={`${routes.freeTicket}?text=`} className="mt-6 inline-flex text-sm font-medium text-brand">
          {group?.free_form_hint || 'Не нашли услугу — опишите своими словами'}
        </Link>
      ) : null}
    </div>
  )
}
