import { useEffect, useState } from 'react'
import { Bell, Sprout } from 'lucide-react'
import { useSession } from '@/features/session/model.ts'
import { myGrains } from '@/shared/api/portal.ts'
import type { GrainsPage } from '@/shared/api/types.ts'
import { enablePush, pushAvailability, type PushResult } from '@/shared/lib/push.ts'

export function ProfilePage() {
  const me = useSession((state) => state.me)
  const logout = useSession((state) => state.logout)
  const [pushState, setPushState] = useState<'checking' | 'ready' | 'disabled' | 'unsupported' | 'on'>('checking')
  const [pushNote, setPushNote] = useState<string | null>(null)
  const [grains, setGrains] = useState<GrainsPage | null>(null)
  const [grainsError, setGrainsError] = useState<string | null>(null)

  useEffect(() => {
    let cancelled = false
    myGrains()
      .then((page) => {
        if (!cancelled) setGrains(page)
      })
      .catch(() => {
        if (!cancelled) setGrainsError('Не получилось загрузить историю гранул.')
      })
    return () => {
      cancelled = true
    }
  }, [])

  useEffect(() => {
    let cancelled = false
    pushAvailability().then(async (availability) => {
      if (cancelled) return
      if (availability !== 'ready') {
        setPushState(availability)
        return
      }
      const registration = await navigator.serviceWorker.getRegistration()
      const subscription = await registration?.pushManager.getSubscription().catch(() => null)
      if (!cancelled) setPushState(subscription && Notification.permission === 'granted' ? 'on' : 'ready')
    })
    return () => {
      cancelled = true
    }
  }, [])

  async function turnOnPush() {
    setPushNote(null)
    const result: PushResult = await enablePush()
    if (result === 'ok') {
      setPushState('on')
      setPushNote('Уведомления включены на этом устройстве.')
      return
    }
    const messages: Record<Exclude<PushResult, 'ok'>, string> = {
      denied: 'Браузер не разрешил уведомления. Разрешите их в настройках сайта.',
      unsupported: 'Этот браузер не поддерживает push-уведомления.',
      disabled: 'Push-уведомления не настроены на сервере.',
      error: 'Не получилось включить уведомления. Попробуйте ещё раз.',
    }
    setPushNote(messages[result])
  }

  if (!me) return null

  return (
    <div className="mx-auto w-full max-w-3xl px-5 py-5">
      <h1 className="text-2xl font-bold">{me.fio}</h1>
      <dl className="mt-4 grid gap-3 rounded-panel bg-white p-5 text-sm shadow-card">
        <div>
          <dt className="text-xs text-muted">Должность</dt>
          <dd>{me.position ?? '—'}</dd>
        </div>
        <div>
          <dt className="text-xs text-muted">Подразделение</dt>
          <dd>{me.department?.name ?? '—'}</dd>
        </div>
        <div>
          <dt className="text-xs text-muted">Площадка</dt>
          <dd>{me.site ?? '—'}</dd>
        </div>
        <div>
          <dt className="text-xs text-muted">Почта</dt>
          <dd>{me.email ?? '—'}</dd>
        </div>
      </dl>

      <section className="mt-3 rounded-panel bg-white p-5 text-sm shadow-card">
        <h2 className="flex items-center gap-2 font-semibold">
          <Sprout className="size-4 text-brand" /> Гранулы
        </h2>
        {grainsError ? <p className="mt-2 text-xs text-danger">{grainsError}</p> : null}
        {grains ? (
          <>
            <div className="mt-3 flex items-end justify-between gap-3">
              <div>
                <p className="text-xs text-muted">Баланс</p>
                <p className="text-3xl font-bold text-brand">{grains.balance}</p>
              </div>
              <p className="text-xs text-muted">Начисляются за вклад и итоги квартала</p>
            </div>
            <ul className="mt-4 flex flex-col gap-2">
              {grains.history.items.slice(0, 10).map((entry) => (
                <li key={entry.id} className="flex items-start justify-between gap-3 border-t border-line pt-2 first:border-t-0 first:pt-0">
                  <div className="min-w-0">
                    <p className="font-medium">{entry.reason}</p>
                    {entry.comment ? <p className="mt-0.5 text-xs text-muted">{entry.comment}</p> : null}
                    <p className="mt-0.5 text-[11px] text-muted">
                      {new Date(entry.created_at).toLocaleDateString('ru-RU')}
                      {entry.author ? ` · ${entry.author}` : ''}
                    </p>
                  </div>
                  <span className={entry.amount >= 0 ? 'shrink-0 font-semibold text-brand' : 'shrink-0 font-semibold text-danger'}>
                    {entry.amount > 0 ? '+' : ''}
                    {entry.amount}
                  </span>
                </li>
              ))}
            </ul>
            {grains.history.items.length === 0 ? <p className="mt-3 text-xs text-muted">Начислений пока нет.</p> : null}
          </>
        ) : !grainsError ? (
          <p className="mt-2 text-xs text-muted">Загружаем историю…</p>
        ) : null}
      </section>

      <section className="mt-3 rounded-panel bg-white p-5 text-sm shadow-card">
        <h2 className="flex items-center gap-2 font-semibold">
          <Bell className="size-4 text-brand" /> Уведомления
        </h2>
        <p className="mt-1 text-xs text-muted">
          Push о статусе заявки, ответе исполнителя и итогах квартала. Работает в установленном PWA и в браузере.
        </p>
        {pushState === 'checking' ? <p className="mt-2 text-xs text-muted">Проверяем поддержку…</p> : null}
        {pushState === 'on' ? <p className="mt-2 text-xs text-brand">Уведомления включены на этом устройстве.</p> : null}
        {pushState === 'ready' ? (
          <button
            type="button"
            onClick={() => void turnOnPush()}
            className="mt-3 h-9 rounded-control bg-brand px-3 text-xs font-medium text-white"
          >
            Включить уведомления
          </button>
        ) : null}
        {pushState === 'disabled' || pushState === 'unsupported' ? (
          <p className="mt-2 text-xs text-muted">
            {pushState === 'unsupported' ? 'Браузер не поддерживает push.' : 'Push пока не настроен на стенде.'}
          </p>
        ) : null}
        {pushNote ? <p className="mt-2 text-xs text-muted">{pushNote}</p> : null}
      </section>
      <button type="button" onClick={() => void logout()} className="mt-4 h-10 rounded-control border border-line px-4 text-sm font-medium hover:bg-white">
        Выйти
      </button>
    </div>
  )
}
