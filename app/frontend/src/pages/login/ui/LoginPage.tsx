import { useEffect, useState } from 'react'
import { errorText } from '@/shared/api/client.ts'
import { personas } from '@/shared/api/portal.ts'
import type { DemoPersona } from '@/shared/api/types.ts'
import { BrandMark } from '@/shared/ui/brand-mark/BrandMark.tsx'
import { useSession } from '@/features/session/model.ts'

export function LoginPage() {
  const login = useSession((state) => state.login)
  const [items, setItems] = useState<DemoPersona[] | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [pending, setPending] = useState<string | null>(null)

  useEffect(() => {
    let cancelled = false
    personas()
      .then((list) => {
        if (!cancelled) setItems(list)
      })
      .catch((reason: unknown) => {
        if (!cancelled) setError(errorText(reason))
      })
    return () => {
      cancelled = true
    }
  }, [])

  async function enter(adLogin: string) {
    setPending(adLogin)
    setError(null)
    try {
      await login(adLogin)
    } catch (reason) {
      setError(errorText(reason))
      setPending(null)
    }
  }

  return (
    <div className="min-h-dvh bg-canvas px-5 py-10">
      <div className="mx-auto w-full max-w-3xl">
        <BrandMark />
        <h1 className="mt-8 text-3xl font-bold tracking-tight">Вход в сервисный портал</h1>
        <p className="mt-2 max-w-xl text-sm leading-relaxed text-muted">
          На демо-стенде вход — выбор тестового сотрудника. На пилоте здесь будет корпоративная учётная запись.
        </p>
        {error ? <p className="mt-4 text-sm text-danger">{error}</p> : null}
        {items === null && !error ? <p className="mt-8 text-sm text-muted">Загружаем сотрудников…</p> : null}
        <ul className="mt-6 grid gap-3">
          {(items ?? []).map((persona) => (
            <li key={persona.ad_login}>
              <button
                type="button"
                disabled={pending !== null}
                onClick={() => void enter(persona.ad_login)}
                className="flex w-full items-start gap-4 rounded-panel bg-white p-4 text-left shadow-card hover:ring-2 hover:ring-brand/30 disabled:opacity-60"
              >
                <span className="grid size-11 shrink-0 place-items-center rounded-full bg-brand-soft text-sm font-medium text-brand">
                  {persona.fio
                    .split(' ')
                    .slice(0, 2)
                    .map((part) => part[0])
                    .join('')}
                </span>
                <span className="min-w-0">
                  <span className="block text-base font-medium">{persona.fio}</span>
                  <span className="mt-0.5 block text-sm text-brand">{persona.title}</span>
                  <span className="mt-1 block text-sm text-muted">{persona.description}</span>
                  {persona.department ? <span className="mt-1 block text-xs text-muted">{persona.department}</span> : null}
                </span>
                {pending === persona.ad_login ? <span className="ml-auto text-sm text-muted">Входим…</span> : null}
              </button>
            </li>
          ))}
        </ul>
      </div>
    </div>
  )
}
