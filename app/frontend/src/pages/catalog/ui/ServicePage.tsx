import { useEffect, useState } from 'react'
import { Link, useParams } from 'react-router'
import { Star } from 'lucide-react'
import { errorText } from '@/shared/api/client.ts'
import { addFavorite, removeFavorite, service } from '@/shared/api/portal.ts'
import type { ServiceDetail } from '@/shared/api/types.ts'
import { routes } from '@/shared/config/routes.ts'
import { RequestForm } from '@/pages/tickets/ui/RequestForm.tsx'

export function ServicePage() {
  const { serviceId = '' } = useParams()
  const [detail, setDetail] = useState<ServiceDetail | null>(null)
  const [error, setError] = useState<string | null>(null)

  useEffect(() => {
    let cancelled = false
    service(Number(serviceId))
      .then((next) => {
        if (!cancelled) setDetail(next)
      })
      .catch((reason: unknown) => {
        if (!cancelled) setError(errorText(reason))
      })
    return () => {
      cancelled = true
    }
  }, [serviceId])

  async function toggleFavorite() {
    if (!detail) return
    const list = detail.is_favorite ? await removeFavorite(detail.id) : await addFavorite(detail.id)
    const mine = list.some((item) => item.id === detail.id)
    setDetail({ ...detail, is_favorite: mine })
  }

  if (error) return <p className="mx-auto max-w-[1200px] px-5 py-10 text-sm text-danger">{error}</p>
  if (!detail) return <p className="mx-auto max-w-[1200px] px-5 py-10 text-sm text-muted">Загружаем услугу…</p>

  return (
    <div className="mx-auto flex w-full max-w-3xl flex-col gap-4 px-5 py-5">
      <Link to={routes.category(String(detail.category.id))} className="text-sm text-muted">
        {detail.category.name}
      </Link>
      <div className="flex items-start justify-between gap-3">
        <div>
          <h1 className="text-2xl font-bold">{detail.name}</h1>
          <p className="mt-1 text-sm text-muted">{detail.sla_label}</p>
        </div>
        <button type="button" aria-pressed={detail.is_favorite} onClick={() => void toggleFavorite()} className="grid size-10 place-items-center rounded-full bg-white text-star shadow-card">
          <Star className={detail.is_favorite ? 'size-5 fill-star' : 'size-5'} aria-hidden="true" />
          <span className="sr-only">{detail.is_favorite ? 'Убрать из избранного' : 'В избранное'}</span>
        </button>
      </div>
      {detail.description ? <p className="text-sm leading-relaxed text-ink">{detail.description}</p> : null}
      <RequestForm detail={detail} />
    </div>
  )
}
