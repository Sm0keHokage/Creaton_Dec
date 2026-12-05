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

  useEffect(() => {
    let cancelled = false
    const request = categoryId ? categoryServices(Number(categoryId)) : categories()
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
  }, [categoryId])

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
      {categoryId && group && String(group.category.id) === categoryId ? (
        <ul className="mt-6 flex flex-col gap-3">
          {group.items.map((service) => (
            <li key={service.id}>
              <Link to={routes.service(String(service.id))} className="flex items-center gap-3 rounded-panel bg-white p-4 shadow-card">
                <span className="min-w-0 flex-1">
                  <span className="block text-sm font-medium">{service.name}</span>
                  <span className="mt-0.5 block text-xs text-muted">{service.sla_label}</span>
                </span>
                {service.is_favorite ? <Star className="size-4 fill-star text-star" aria-label="В избранном" /> : null}
              </Link>
            </li>
          ))}
        </ul>
      ) : null}
      {categoryId ? (
        <Link to={`${routes.freeTicket}?text=`} className="mt-6 inline-flex text-sm font-medium text-brand">
          {group?.free_form_hint || 'Не нашли услугу — опишите своими словами'}
        </Link>
      ) : null}
    </div>
  )
}
