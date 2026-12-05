import { useEffect, useMemo, useState, type FormEvent } from 'react'
import { Link } from 'react-router'
import { AlertTriangle, Award, CheckCircle2, ChevronRight, Users } from 'lucide-react'
import { errorText } from '@/shared/api/client.ts'
import {
  chooseYearLeaders,
  clarifyThanks,
  decideLeaderApproval,
  excludeThanks,
  leaderApprovals,
  nominateLeaders,
  teamDashboard,
  yearLeaderCandidates,
} from '@/shared/api/portal.ts'
import type { Nomination, TeamDashboard, TeamMember, TeamThanks, YearCandidate } from '@/shared/api/types.ts'
import { routes } from '@/shared/config/routes.ts'

function initials(fio: string) {
  return fio
    .split(' ')
    .filter(Boolean)
    .slice(0, 2)
    .map((part) => part[0])
    .join('')
    .toUpperCase()
}

function statusTone(status: string) {
  if (status === 'approved') return 'bg-brand-soft text-brand'
  if (status === 'returned') return 'bg-[#FEF2F2] text-[#B91C1C]'
  return 'bg-[#FFF4E5] text-[#B45309]'
}

function MemberRow({ member }: { member: TeamMember }) {
  return (
    <li className="flex items-center gap-3 border-b border-line px-4 py-3 last:border-b-0">
      <span className="grid size-9 shrink-0 place-items-center rounded-full bg-brand-soft text-xs font-semibold text-brand">
        {initials(member.employee.fio)}
      </span>
      <span className="min-w-0 flex-1">
        <span className="block text-sm font-medium">{member.employee.fio}</span>
        <span className="block text-xs text-muted">{member.employee.position ?? member.employee.department}</span>
      </span>
      <span className="text-right text-xs">
        <span className="block font-semibold">{member.counted}</span>
        <span className="block text-muted">вклад</span>
      </span>
      <span className="text-right text-xs">
        <span className="block font-semibold">{member.thanks}</span>
        <span className="block text-muted">всего</span>
      </span>
      {member.leader.length ? (
        <span className="hidden rounded-full bg-brand-soft px-2 py-0.5 text-[11px] text-brand sm:block">{member.leader[0].label}</span>
      ) : null}
    </li>
  )
}

function ThanksRow({ item, onChanged }: { item: TeamThanks; onChanged: () => void }) {
  const [pending, setPending] = useState(false)
  return (
    <li className="rounded-panel bg-white p-4 shadow-card">
      <div className="flex items-start gap-3">
        <span className="grid size-9 shrink-0 place-items-center rounded-full bg-brand-soft text-xs font-semibold text-brand">
          {initials(item.sender.fio)}
        </span>
        <div className="min-w-0 flex-1">
          <p className="text-sm">
            <span className="font-semibold">{item.sender.fio}</span> → <span className="font-semibold">{item.recipient.fio}</span>
          </p>
          <p className="mt-0.5 text-xs text-muted">
            {item.reason_label} · {item.quarter}
          </p>
          <p className="mt-2 whitespace-pre-line text-sm leading-relaxed">{item.text}</p>
          {!item.excluded_from_leaders ? (
            <div className="mt-3 flex flex-wrap gap-2">
              <button
                type="button"
                disabled={pending}
                onClick={() => {
                  setPending(true)
                  clarifyThanks(item.id)
                    .then(onChanged)
                    .finally(() => setPending(false))
                }}
                className="h-8 rounded-control border border-line px-3 text-xs font-medium disabled:opacity-60"
              >
                Запросить уточнение
              </button>
              <button
                type="button"
                disabled={pending}
                onClick={() => {
                  setPending(true)
                  excludeThanks(item.id, true)
                    .then(onChanged)
                    .finally(() => setPending(false))
                }}
                className="h-8 rounded-control border border-line px-3 text-xs font-medium text-muted disabled:opacity-60"
              >
                Не учитывать
              </button>
            </div>
          ) : (
            <p className="mt-2 text-xs text-muted">Не учитывается при выборе лидеров</p>
          )}
        </div>
      </div>
    </li>
  )
}

function NominationCard({ item }: { item: Nomination }) {
  return (
    <li className="rounded-panel bg-white p-4 shadow-card">
      <div className="flex items-start justify-between gap-3">
        <div>
          <p className="text-sm font-semibold">{item.employee.fio}</p>
          <p className="text-xs text-muted">
            {item.quarter} · выбор {item.manager.fio}
          </p>
        </div>
        <span className={`rounded-full px-2 py-0.5 text-[11px] font-medium ${statusTone(item.status)}`}>{item.status}</span>
      </div>
      <p className="mt-2 text-sm leading-relaxed">{item.justification}</p>
      {item.comment ? <p className="mt-2 text-xs text-muted">Комментарий: {item.comment}</p> : null}
    </li>
  )
}

function NominationForm({ data, onChanged }: { data: TeamDashboard; onChanged: () => void }) {
  const [selected, setSelected] = useState<number[]>([])
  const [texts, setTexts] = useState<Record<number, string>>({})
  const [error, setError] = useState<string | null>(null)
  const [message, setMessage] = useState<string | null>(null)
  const [pending, setPending] = useState(false)

  const limit = data.leaders_limit || 3
  const canSubmit = selected.length > 0 && selected.every((id) => (texts[id] ?? '').trim().length >= 10)

  function toggle(member: TeamMember) {
    setSelected((current) => {
      if (current.includes(member.employee.id)) return current.filter((id) => id !== member.employee.id)
      if (current.length >= limit) return current
      return [...current, member.employee.id]
    })
  }

  async function submit(event: FormEvent) {
    event.preventDefault()
    if (!canSubmit) return
    setPending(true)
    setError(null)
    setMessage(null)
    try {
      await nominateLeaders({
        quarter: data.quarter,
        nominations: selected.map((id) => ({ employee_id: id, justification: (texts[id] ?? '').trim() })),
      })
      setMessage('Выбор отправлен на утверждение вышестоящему руководителю.')
      setSelected([])
      setTexts({})
      onChanged()
    } catch (reason) {
      setError(errorText(reason))
    } finally {
      setPending(false)
    }
  }

  return (
    <form onSubmit={(event) => void submit(event)} className="rounded-panel bg-white p-4 shadow-card">
      <h2 className="flex items-center gap-2 text-sm font-semibold">
        <Award className="size-4 text-brand" /> Выбрать лидеров квартала
      </h2>
      <p className="mt-1 text-xs text-muted">
        До {limit} человек. Смотрите на описание вклада, а не на количество благодарностей.
      </p>
      <div className="mt-3 grid gap-2 sm:grid-cols-2">
        {data.members.map((member) => {
          const active = selected.includes(member.employee.id)
          return (
            <button
              key={member.employee.id}
              type="button"
              onClick={() => toggle(member)}
              className={`flex items-center gap-2 rounded-control border px-3 py-2 text-left text-sm ${
                active ? 'border-brand bg-brand-soft' : 'border-line'
              }`}
            >
              <span className="grid size-8 shrink-0 place-items-center rounded-full bg-white text-[11px] font-semibold text-brand">
                {initials(member.employee.fio)}
              </span>
              <span className="min-w-0 flex-1">
                <span className="block truncate font-medium">{member.employee.fio}</span>
                <span className="block text-xs text-muted">{member.counted} вклад</span>
              </span>
              {active ? <CheckCircle2 className="size-4 text-brand" /> : null}
            </button>
          )
        })}
      </div>
      {selected.map((id) => {
        const member = data.members.find((item) => item.employee.id === id)
        if (!member) return null
        return (
          <label key={id} className="mt-3 block text-sm">
            <span className="font-medium">{member.employee.fio}: обоснование</span>
            <textarea
              value={texts[id] ?? ''}
              onChange={(event) => setTexts((current) => ({ ...current, [id]: event.target.value }))}
              rows={3}
              className="mt-1 w-full rounded-control border border-line px-3 py-2 text-sm outline-none focus:border-brand"
              placeholder="Какой вклад, для кого и какой результат"
            />
          </label>
        )
      })}
      {error ? <p className="mt-2 text-sm text-danger">{error}</p> : null}
      {message ? <p className="mt-2 rounded-control bg-brand-soft px-3 py-2 text-sm text-brand">{message}</p> : null}
      <button
        type="submit"
        disabled={!canSubmit || pending}
        className="mt-3 h-10 rounded-control bg-brand px-4 text-sm font-medium text-white disabled:opacity-60"
      >
        {pending ? 'Отправляем…' : 'Отправить на утверждение'}
      </button>
    </form>
  )
}

function ApprovalsPanel() {
  const [approvals, setApprovals] = useState<Nomination[] | null>(null)
  const [candidates, setCandidates] = useState<YearCandidate[] | null>(null)
  const [selected, setSelected] = useState<number[]>([])
  const [message, setMessage] = useState<string | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [pending, setPending] = useState(false)
  const year = new Date().getFullYear()

  function load() {
    Promise.allSettled([leaderApprovals('sent'), yearLeaderCandidates(year)]).then(([queue, people]) => {
      if (queue.status === 'fulfilled') setApprovals(queue.value)
      if (people.status === 'fulfilled') setCandidates(people.value)
    })
  }

  useEffect(load, [year])

  async function decide(item: Nomination, decision: 'approve' | 'return') {
    const comment = decision === 'return' ? window.prompt('Что вернуть на доработку?') : null
    if (decision === 'return' && !comment) return
    setPending(true)
    setError(null)
    try {
      await decideLeaderApproval(item.id, decision, comment)
      setMessage(decision === 'approve' ? 'Лидер утверждён.' : 'Выбор возвращён руководителю.')
      load()
    } catch (reason) {
      setError(errorText(reason))
    } finally {
      setPending(false)
    }
  }

  async function approveYear() {
    if (!selected.length) return
    setPending(true)
    setError(null)
    try {
      await chooseYearLeaders(year, selected)
      setMessage('Лидеры года утверждены.')
      setSelected([])
      load()
    } catch (reason) {
      setError(errorText(reason))
    } finally {
      setPending(false)
    }
  }

  if ((!approvals || approvals.length === 0) && (!candidates || candidates.length === 0)) return null

  return (
    <section className="rounded-panel bg-white p-4 shadow-card">
      <h2 className="flex items-center gap-2 text-sm font-semibold">
        <Award className="size-4 text-brand" /> На утверждении
      </h2>
      {message ? <p className="mt-2 text-xs text-brand">{message}</p> : null}
      {error ? <p className="mt-2 text-xs text-danger">{error}</p> : null}
      {approvals?.length ? (
        <ul className="mt-3 flex flex-col gap-2">
          {approvals.map((item) => (
            <li key={item.id} className="rounded-control border border-line p-3">
              <p className="text-sm font-medium">
                {item.employee.fio} · {item.quarter}
              </p>
              <p className="mt-1 text-xs text-muted">
                Выбор {item.manager.fio}: {item.justification}
              </p>
              <div className="mt-2 flex gap-2">
                <button
                  type="button"
                  disabled={pending}
                  onClick={() => void decide(item, 'approve')}
                  className="h-8 rounded-control bg-brand px-3 text-xs font-medium text-white disabled:opacity-60"
                >
                  Утвердить
                </button>
                <button
                  type="button"
                  disabled={pending}
                  onClick={() => void decide(item, 'return')}
                  className="h-8 rounded-control border border-line px-3 text-xs font-medium disabled:opacity-60"
                >
                  Вернуть
                </button>
              </div>
            </li>
          ))}
        </ul>
      ) : null}
      {candidates?.length ? (
        <div className="mt-4 border-t border-line pt-3">
          <h3 className="text-xs font-semibold">Лидеры года {year}</h3>
          <div className="mt-2 flex flex-col gap-1.5">
            {candidates.map((candidate) => (
              <label key={candidate.employee.id} className="flex items-center gap-2 text-sm">
                <input
                  type="checkbox"
                  checked={candidate.is_year_leader || selected.includes(candidate.employee.id)}
                  disabled={candidate.is_year_leader}
                  onChange={(event) =>
                    setSelected((current) =>
                      event.target.checked
                        ? [...current, candidate.employee.id]
                        : current.filter((id) => id !== candidate.employee.id),
                    )
                  }
                />
                <span className="flex-1">{candidate.employee.fio}</span>
                <span className="text-xs text-muted">{candidate.quarters.join(', ')}</span>
                {candidate.is_year_leader ? <span className="text-[11px] text-brand">лидер года</span> : null}
              </label>
            ))}
          </div>
          <button
            type="button"
            disabled={!selected.length || pending}
            onClick={() => void approveYear()}
            className="mt-3 h-8 rounded-control bg-brand px-3 text-xs font-medium text-white disabled:opacity-60"
          >
            Утвердить лидеров года
          </button>
        </div>
      ) : null}
    </section>
  )
}

export function TeamPage() {
  const [data, setData] = useState<TeamDashboard | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [refreshKey, setRefreshKey] = useState(0)

  useEffect(() => {
    let cancelled = false
    teamDashboard()
      .then((next) => {
        if (!cancelled) {
          setData(next)
          setError(null)
        }
      })
      .catch((reason: unknown) => {
        if (!cancelled) setError(errorText(reason))
      })
    return () => {
      cancelled = true
    }
  }, [refreshKey])

  const topDepartments = useMemo(
    () => Object.entries(data?.by_department ?? {}).sort((a, b) => b[1] - a[1]).slice(0, 5),
    [data],
  )

  if (error && !data) {
    return (
      <div className="mx-auto max-w-3xl px-5 py-10">
        <h1 className="text-2xl font-bold">Команда</h1>
        <p className="mt-3 rounded-panel bg-white p-4 text-sm text-muted shadow-card">
          Дашборд доступен руководителю. {error}
        </p>
        <div className="mt-3">
          <ApprovalsPanel />
        </div>
        <Link to={routes.thanks} className="mt-4 inline-flex items-center gap-1 text-sm font-medium text-brand">
          В ленту признания <ChevronRight className="size-4" />
        </Link>
      </div>
    )
  }
  if (!data) return <p className="mx-auto max-w-3xl px-5 py-10 text-sm text-muted">Загружаем команду…</p>

  return (
    <div className="mx-auto flex w-full max-w-[1100px] flex-col gap-4 px-5 py-5 xl:pr-[var(--dock,12rem)]">
      <div className="flex flex-wrap items-end justify-between gap-3">
        <div>
          <p className="text-sm text-muted">Дашборд руководителя</p>
          <h1 className="mt-1 flex items-center gap-2 text-2xl font-bold">
            <Users className="size-6 text-brand" /> Команда · {data.quarter}
          </h1>
          <p className="mt-2 text-sm text-muted">{data.department ?? 'Все подразделения'} · благодарности за квартал</p>
        </div>
        <Link to={routes.thanks} className="text-sm font-medium text-brand">
          В признание
        </Link>
      </div>

      <ApprovalsPanel />

      <div className="grid gap-3 sm:grid-cols-3">
        <div className="rounded-panel bg-white p-4 shadow-card">
          <p className="text-xs text-muted">Благодарностей</p>
          <p className="mt-1 text-2xl font-bold">{data.total}</p>
        </div>
        <div className="rounded-panel bg-white p-4 shadow-card">
          <p className="text-xs text-muted">Сотрудников с вкладом</p>
          <p className="mt-1 text-2xl font-bold">{data.members.filter((m) => m.counted > 0).length}</p>
        </div>
        <div className="rounded-panel bg-white p-4 shadow-card">
          <p className="text-xs text-muted">Лимит лидеров</p>
          <p className="mt-1 text-2xl font-bold">{data.leaders_limit}</p>
        </div>
      </div>

      {topDepartments.length ? (
        <div className="rounded-panel bg-white p-4 shadow-card">
          <h2 className="text-sm font-semibold">Откуда пришёл вклад</h2>
          <div className="mt-3 flex flex-col gap-2">
            {topDepartments.map(([name, count]) => (
              <div key={name} className="flex items-center gap-2 text-sm">
                <span className="w-40 truncate text-muted">{name}</span>
                <span className="h-2 flex-1 overflow-hidden rounded-full bg-canvas">
                  <span
                    className="block h-full rounded-full bg-brand"
                    style={{ width: `${Math.max(8, (count / Math.max(data.total, 1)) * 100)}%` }}
                  />
                </span>
                <span className="w-8 text-right text-xs">{count}</span>
              </div>
            ))}
          </div>
        </div>
      ) : null}

      <div className="grid gap-4 xl:grid-cols-[minmax(0,1.4fr)_minmax(0,1fr)]">
        <section>
          <h2 className="mb-2 text-sm font-semibold">Сотрудники</h2>
          <ul className="overflow-hidden rounded-panel bg-white shadow-card">
            {data.members.map((member) => (
              <MemberRow key={member.employee.id} member={member} />
            ))}
          </ul>
        </section>
        <section>
          <h2 className="mb-2 flex items-center gap-2 text-sm font-semibold">
            <AlertTriangle className="size-4 text-[#B45309]" /> Требует внимания
          </h2>
          <ul className="flex flex-col gap-3">
            {data.items
              .filter((item) => !item.excluded_from_leaders && (!item.text || item.contribution_missing))
              .slice(0, 4)
              .map((item) => (
                <ThanksRow key={item.id} item={item} onChanged={() => setRefreshKey((value) => value + 1)} />
              ))}
            {data.items.filter((item) => !item.excluded_from_leaders && (!item.text || item.contribution_missing)).length === 0 ? (
              <li className="rounded-panel bg-white p-4 text-sm text-muted shadow-card">Все вклады описаны.</li>
            ) : null}
          </ul>
        </section>
      </div>

      <NominationForm data={data} onChanged={() => setRefreshKey((value) => value + 1)} />

      {data.nominations.length ? (
        <section>
          <h2 className="mb-2 text-sm font-semibold">Мои выборы лидеров</h2>
          <ul className="flex flex-col gap-3">
            {data.nominations.map((item) => (
              <NominationCard key={item.id} item={item} />
            ))}
          </ul>
        </section>
      ) : null}

      <section>
        <h2 className="mb-2 text-sm font-semibold">Лента команды</h2>
        <ul className="flex flex-col gap-3">
          {data.items.slice(0, 10).map((item) => (
            <ThanksRow key={item.id} item={item} onChanged={() => setRefreshKey((value) => value + 1)} />
          ))}
        </ul>
      </section>
    </div>
  )
}
