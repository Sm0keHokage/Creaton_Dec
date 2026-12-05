import { useEffect, useState } from 'react'
import { Link, useNavigate, useSearchParams } from 'react-router'
import { errorText } from '@/shared/api/client.ts'
import { search, searchClick } from '@/shared/api/portal.ts'
import type { SearchResponse } from '@/shared/api/types.ts'
import { routes } from '@/shared/config/routes.ts'
import { useAssistant } from '@/features/assistant/model.ts'

export function SearchPage() {
  const [params] = useSearchParams()
  const navigate = useNavigate()
  const query = params.get('q')?.trim() ?? ''
  const setOpen = useAssistant((state) => state.setOpen)
  const send = useAssistant((state) => state.send)
  const [data, setData] = useState<SearchResponse | null>(null)
  const [error, setError] = useState<string | null>(null)
  const shown = data?.query === query ? data : null

  useEffect(() => {
    if (!query) return
    let cancelled = false
    search(query)
      .then((next) => {
        if (!cancelled) setData(next)
      })
      .catch((reason: unknown) => {
        if (!cancelled) setError(errorText(reason))
      })
    return () => {
      cancelled = true
    }
  }, [query])

  async function openResult(serviceId: number) {
    if (shown) {
      try {
        await searchClick(shown.search_id, serviceId)
      } catch {
        // Opening the service still works if the click metric is not recorded.
      }
    }
    navigate(`${routes.service(String(serviceId))}?search=${shown?.search_id ?? ''}`)
  }

  return (
    <div className="mx-auto w-full max-w-[1200px] px-5 py-5 xl:pr-[var(--dock,12rem)]">
      <h1 className="text-2xl font-bold">{query ? `«${query}»` : 'Поиск услуг'}</h1>
      {!query ? <p className="mt-3 text-sm text-muted">Введите запрос на главной. Подсказки появляются после двух символов.</p> : null}
      {error ? <p className="mt-4 text-sm text-danger">{error}</p> : null}
      {query && !shown && !error ? <p className="mt-4 text-sm text-muted">Ищем…</p> : null}
      {shown?.clarifications.length ? (
        <div className="mt-4 flex flex-wrap gap-2">
          {shown.clarifications.map((item) => (
            <button
              key={item.query}
              type="button"
              onClick={() => navigate(`${routes.search}?q=${encodeURIComponent(item.query)}`)}
              className="h-9 rounded-full border border-line bg-white px-3 text-sm hover:border-brand"
            >
              {item.label}
            </button>
          ))}
        </div>
      ) : null}
      {shown && !shown.is_empty ? (
        <ul className="mt-4 flex flex-col gap-2">
          {shown.results.map((item) => (
            <li key={item.service.id}>
              <button type="button" onClick={() => void openResult(item.service.id)} className="flex w-full items-center justify-between rounded-panel bg-white p-4 text-left shadow-card hover:ring-2 hover:ring-brand/30">
                <span>
                  <span className="block text-sm font-medium">{item.service.name}</span>
                  <span className="mt-0.5 block text-xs text-muted">{item.service.category.name} · {item.service.sla_label}</span>
                </span>
              </button>
            </li>
          ))}
        </ul>
      ) : null}
      {shown?.is_empty ? (
        <div className="mt-6">
          <p className="text-sm text-muted">По этому запросу услуг нет.</p>
          {shown.popular.length > 0 ? (
            <ul className="mt-4 flex flex-col gap-2">
              {shown.popular.map((service) => (
                <li key={service.id}>
                  <Link to={routes.service(String(service.id))} className="block rounded-panel bg-white p-4 text-sm font-medium shadow-card">
                    {service.name}
                  </Link>
                </li>
              ))}
            </ul>
          ) : null}
          {shown.free_form ? (
            <Link to={`${routes.freeTicket}?text=${encodeURIComponent(shown.free_form.prefill_text)}`} className="mt-4 inline-flex text-sm font-medium text-brand">
              Описать своими словами
            </Link>
          ) : null}
        </div>
      ) : null}
      {shown?.ask_assistant ? (
        <button
          type="button"
          onClick={() => {
            setOpen(true)
            void send(query)
          }}
          className="mt-4 text-sm font-medium text-assistant"
        >
          Спросить помощника
        </button>
      ) : null}
    </div>
  )
}
