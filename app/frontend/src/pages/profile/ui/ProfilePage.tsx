import { useSession } from '@/features/session/model.ts'

export function ProfilePage() {
  const me = useSession((state) => state.me)
  const logout = useSession((state) => state.logout)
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
      <button type="button" onClick={() => void logout()} className="mt-4 h-10 rounded-control border border-line px-4 text-sm font-medium hover:bg-white">
        Выйти
      </button>
    </div>
  )
}
