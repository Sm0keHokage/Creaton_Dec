import { useEffect, useMemo, useState, type FormEvent } from 'react'
import { Link, useLocation, useSearchParams } from 'react-router'
import { Award, ChevronRight, Coffee, Gift, Heart, Sprout } from 'lucide-react'
import { errorText } from '@/shared/api/client.ts'
import {
  checkThanks,
  closeQuarter,
  createThanks,
  decideThanks,
  feed,
  hrThanks,
  manualGrant,
  manualGrantReasons,
  merch,
  merchAdminOrders,
  myMerchOrders,
  myThanks,
  orderMerch,
  searchEmployees,
  setMerchOrderStatus,
  thanksReasons,
  thanksRecipients,
} from '@/shared/api/portal.ts'
import type {
  EmployeeShort,
  HrThanks,
  MerchItem,
  MerchOrder,
  MerchPage,
  Thanks,
  ThanksCheck,
  ThanksRecipient,
  ThanksReasons,
} from '@/shared/api/types.ts'
import { routes } from '@/shared/config/routes.ts'
import { useSession } from '@/features/session/model.ts'

type Tab = 'feed' | 'new' | 'mine' | 'hr' | 'hrAdmin' | 'merch' | 'merchAdmin'

const statusTone: Record<string, string> = {
  pending: 'bg-[#FFF4E5] text-[#B45309]',
  approved: 'bg-brand-soft text-brand',
  released: 'bg-brand-soft text-brand',
  returned: 'bg-[#FEF2F2] text-[#B91C1C]',
  rejected: 'bg-[#FEF2F2] text-[#B91C1C]',
}

function Avatar({ name }: { name: string }) {
  const initials = name
    .split(' ')
    .filter(Boolean)
    .slice(0, 2)
    .map((part) => part[0])
    .join('')
    .toUpperCase()
  return (
    <span className="grid size-9 shrink-0 place-items-center rounded-full bg-brand-soft text-xs font-semibold text-brand">
      {initials}
    </span>
  )
}

function ThanksCard({ item }: { item: Thanks }) {
  return (
    <article className="rounded-panel bg-white p-4 shadow-card">
      <div className="flex items-start gap-3">
        <Avatar name={item.sender.fio} />
        <div className="min-w-0 flex-1">
          <p className="text-sm">
            <span className="font-semibold">{item.sender.fio}</span>
            <span className="text-muted"> → </span>
            <span className="font-semibold">{item.recipient.fio}</span>
          </p>
          <p className="mt-0.5 text-xs text-muted">
            {item.sender.department ?? item.sender.business_unit} · {item.reason_label} · {item.quarter}
          </p>
          <p className="mt-2 whitespace-pre-line text-sm leading-relaxed">{item.text}</p>
          <div className="mt-2 flex flex-wrap items-center gap-2">
            <span className={`rounded-full px-2 py-0.5 text-[11px] font-medium ${statusTone[item.status] ?? 'bg-canvas text-muted'}`}>
              {item.status_label}
            </span>
            {item.contribution_missing ? (
              <span className="rounded-full bg-[#FFF4E5] px-2 py-0.5 text-[11px] font-medium text-[#B45309]">Вклад не описан</span>
            ) : null}
            {item.coffee_pair_id ? (
              <span className="inline-flex items-center gap-1 text-[11px] text-muted">
                <Coffee className="size-3" /> после кофе
              </span>
            ) : null}
            {item.ticket_id ? <span className="text-[11px] text-muted">заявка № {item.ticket_id}</span> : null}
          </div>
        </div>
      </div>
    </article>
  )
}

function NewThanks({
  reasons,
  ticketId,
  coffeePairId,
  onCreated,
}: {
  reasons: ThanksReasons | null
  ticketId: number | null
  coffeePairId: number | null
  onCreated: () => void
}) {
  const [recipients, setRecipients] = useState<ThanksRecipient[] | null>(null)
  const [selected, setSelected] = useState<ThanksRecipient | null>(null)
  const [reason, setReason] = useState('')
  const [text, setText] = useState('')
  const [check, setCheck] = useState<ThanksCheck | null>(null)
  const [message, setMessage] = useState<string | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [pending, setPending] = useState(false)

  const currentReason = reason || reasons?.reasons[0]?.code || reasons?.manager_reason.code || ''

  useEffect(() => {
    let cancelled = false
    thanksRecipients()
      .then((rows) => {
        if (!cancelled) setRecipients(rows)
      })
      .catch((reasonValue: unknown) => {
        if (!cancelled) setError(errorText(reasonValue))
      })
    return () => {
      cancelled = true
    }
  }, [])

  const effective =
    selected ?? recipients?.find((row) => row.ticket_id === ticketId) ?? null

  const minChars = check?.min_chars ?? reasons?.min_chars ?? 100
  const remaining = Math.max(minChars - text.trim().length, 0)

  async function submit(event: FormEvent) {
    event.preventDefault()
    setPending(true)
    setError(null)
    setMessage(null)
    const body = {
      recipient_id: effective?.employee.id ?? null,
      reason: currentReason,
      text,
      ticket_id: effective?.ticket_id ?? ticketId,
      coffee_pair_id: coffeePairId,
    }
    try {
      const result = await checkThanks(body)
      setCheck(result)
      if (!result.ok || result.blocked_message) {
        setError(result.blocked_message ?? Object.values(result.errors)[0] ?? 'Проверьте основание и описание вклада.')
        return
      }
      const created = await createThanks(body)
      setMessage(`Благодарность отправлена: ${created.recipient.fio}. Статус — ${created.status_label}.`)
      setText('')
      setSelected(null)
      setCheck(null)
      onCreated()
    } catch (reasonValue) {
      setError(errorText(reasonValue))
    } finally {
      setPending(false)
    }
  }

  return (
    <form onSubmit={(event) => void submit(event)} className="flex flex-col gap-4 rounded-panel bg-white p-5 shadow-card">
      {ticketId ? (
        <p className="rounded-control bg-brand-soft px-3 py-2 text-sm text-brand">
          Благодарность из закрытой заявки № {ticketId}: получатель подставится автоматически.
        </p>
      ) : null}
      {coffeePairId ? (
        <p className="rounded-control bg-[#FFF4E5] px-3 py-2 text-sm text-[#B45309]">
          Благодарность после кофе-встречи: получатель — ваш партнёр по паре.
        </p>
      ) : null}

      {!coffeePairId ? (
        <div>
          <label className="text-sm font-medium">Кого благодарим</label>
          <p className="mt-1 text-xs text-muted">Выберите коллегу, который выполнил вашу заявку.</p>
          {effective ? (
            <div className="mt-2 flex items-center justify-between gap-2 rounded-control border border-brand bg-brand-soft px-3 py-2">
              <span className="flex min-w-0 items-center gap-2 text-sm">
                <Avatar name={effective.employee.fio} />
                <span className="min-w-0">
                  <span className="block font-medium">{effective.employee.fio}</span>
                  <span className="block truncate text-xs text-muted">
                    {effective.employee.position ?? effective.employee.department} · заявка № {effective.ticket_number ?? effective.ticket_id}
                  </span>
                  <span className="block truncate text-xs text-muted">{effective.ticket_title}</span>
                </span>
              </span>
              {!ticketId ? (
                <button type="button" className="shrink-0 text-xs text-brand" onClick={() => setSelected(null)}>
                  Изменить
                </button>
              ) : null}
            </div>
          ) : recipients === null ? (
            <p className="mt-2 text-sm text-muted">Загружаем выполненные заявки…</p>
          ) : recipients.length === 0 ? (
            <p className="mt-2 rounded-control bg-canvas px-3 py-2 text-sm text-muted">
              Пока нет выполненных заявок. Поблагодарить можно после того, как исполнитель закроет заявку.
            </p>
          ) : (
            <ul className="mt-2 flex flex-col gap-2">
              {recipients.map((row) => {
                const active = selected?.employee.id === row.employee.id
                return (
                  <li key={row.employee.id}>
                    <button
                      type="button"
                      disabled={!row.can_thank}
                      onClick={() => setSelected(row)}
                      className={`flex w-full items-center gap-2 rounded-control border px-3 py-2 text-left text-sm disabled:cursor-not-allowed disabled:opacity-60 ${
                        active ? 'border-brand bg-brand-soft' : 'border-line hover:bg-canvas'
                      }`}
                    >
                      <Avatar name={row.employee.fio} />
                      <span className="min-w-0 flex-1">
                        <span className="block font-medium">{row.employee.fio}</span>
                        <span className="block truncate text-xs text-muted">
                          {row.employee.position ?? row.employee.department} · заявка № {row.ticket_number ?? row.ticket_id}
                        </span>
                        <span className="block truncate text-xs text-muted">{row.ticket_title}</span>
                        {!row.can_thank && row.blocked_message ? (
                          <span className="mt-0.5 block text-[11px] text-[#B45309]">{row.blocked_message}</span>
                        ) : null}
                      </span>
                      {active ? <span className="shrink-0 text-xs font-medium text-brand">выбран</span> : null}
                    </button>
                  </li>
                )
              })}
            </ul>
          )}
        </div>
      ) : null}

      <div>
        <p className="text-sm font-medium">Основание</p>
        <div className="mt-2 grid gap-2 sm:grid-cols-2">
          {(check?.allowed_reasons ?? reasons?.reasons ?? []).map((item) => {
            const active = currentReason === item.code
            return (
              <button
                key={item.code}
                type="button"
                onClick={() => setReason(item.code)}
                className={`flex items-start gap-2.5 rounded-control border px-3 py-2.5 text-left text-sm ${
                  active ? 'border-brand bg-brand-soft font-medium text-brand' : 'border-line text-ink hover:bg-canvas'
                }`}
              >
                <span
                  className={`mt-0.5 grid size-4 shrink-0 place-items-center rounded-full border ${
                    active ? 'border-brand bg-brand' : 'border-[#AAB8B3]'
                  }`}
                >
                  {active ? <span className="size-1.5 rounded-full bg-white" /> : null}
                </span>
                {item.label}
              </button>
            )
          })}
        </div>
        {check && !check.ok && check.blocked_message ? <p className="mt-1 text-xs text-danger">{check.blocked_message}</p> : null}
      </div>

      <div>
        <label className="text-sm font-medium" htmlFor="text">
          Что сделал коллега и какой результат
        </label>
        <textarea
          id="text"
          value={text}
          onChange={(event) => setText(event.target.value)}
          rows={5}
          placeholder={check?.hint ?? 'Опишите вклад: что было сделано, для кого и какой результат получился'}
          className="mt-2 w-full rounded-control border border-line px-3 py-2 text-sm outline-none focus:border-brand"
        />
        <p className={`mt-1 text-xs ${remaining ? 'text-muted' : 'text-brand'}`}>
          {remaining ? `Ещё ${remaining} символов до минимума` : 'Длина описания достаточная'}
        </p>
      </div>

      {error ? <p className="text-sm text-danger">{error}</p> : null}
      {message ? <p className="rounded-control bg-brand-soft px-3 py-2 text-sm text-brand">{message}</p> : null}

      <button
        type="submit"
        disabled={pending || !currentReason || text.trim().length < minChars || (!effective && !coffeePairId)}
        className="h-10 self-start rounded-control bg-brand px-4 text-sm font-medium text-white hover:bg-brand-hover disabled:opacity-60"
      >
        {pending ? 'Отправляем…' : 'Отправить благодарность'}
      </button>
    </form>
  )
}

function HrQueue({ onChanged }: { onChanged: () => void }) {
  const [rows, setRows] = useState<HrThanks[] | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [pending, setPending] = useState<number | null>(null)

  function load() {
    hrThanks()
      .then((page) => setRows(page.items))
      .catch((reason: unknown) => setError(errorText(reason)))
  }

  useEffect(load, [])

  async function decide(item: HrThanks, action: 'approve' | 'return' | 'reject') {
    const comment = action === 'approve' ? null : window.prompt(action === 'return' ? 'Что уточнить у отправителя?' : 'Причина отклонения')
    if (action !== 'approve' && !comment) return
    setPending(item.id)
    setError(null)
    try {
      await decideThanks(item.id, action, { comment, contribution_missing: false })
      setRows((current) => (current ?? []).filter((row) => row.id !== item.id))
      onChanged()
    } catch (reason) {
      setError(errorText(reason))
    } finally {
      setPending(null)
    }
  }

  if (error) return <p className="text-sm text-danger">{error}</p>
  if (rows === null) return <p className="text-sm text-muted">Загружаем очередь HR…</p>
  if (!rows.length) return <p className="rounded-panel bg-white p-4 text-sm text-muted shadow-card">Очередь пуста.</p>

  return (
    <div className="flex flex-col gap-3">
      {rows.map((item) => (
        <article key={item.id} className="rounded-panel bg-white p-4 shadow-card">
          <div className="flex items-start gap-3">
            <Avatar name={item.sender.fio} />
            <div className="min-w-0 flex-1">
              <p className="text-sm">
                <span className="font-semibold">{item.sender.fio}</span> → <span className="font-semibold">{item.recipient.fio}</span>
              </p>
              <p className="mt-0.5 text-xs text-muted">
                {item.reason_label} · {item.quarter} · {item.sender.department ?? item.sender.business_unit}
              </p>
              <p className="mt-2 whitespace-pre-line text-sm leading-relaxed">{item.text}</p>
              <div className="mt-2 flex flex-wrap gap-1.5">
                {item.sender_is_manager ? <span className="rounded-full bg-canvas px-2 py-0.5 text-[11px] text-muted">руководитель</span> : null}
                {item.same_department ? <span className="rounded-full bg-[#FFF4E5] px-2 py-0.5 text-[11px] text-[#B45309]">один департамент</span> : null}
                {item.flags.map((flag) => (
                  <span key={flag.code} className="rounded-full bg-[#FEF2F2] px-2 py-0.5 text-[11px] text-[#B91C1C]">
                    {flag.label}
                  </span>
                ))}
              </div>
              <div className="mt-3 flex flex-wrap gap-2">
                <button
                  type="button"
                  disabled={pending === item.id}
                  onClick={() => void decide(item, 'approve')}
                  className="h-9 rounded-control bg-brand px-3 text-xs font-medium text-white disabled:opacity-60"
                >
                  Согласовать
                </button>
                <button
                  type="button"
                  disabled={pending === item.id}
                  onClick={() => void decide(item, 'return')}
                  className="h-9 rounded-control border border-line px-3 text-xs font-medium disabled:opacity-60"
                >
                  Вернуть
                </button>
                <button
                  type="button"
                  disabled={pending === item.id}
                  onClick={() => void decide(item, 'reject')}
                  className="h-9 rounded-control border border-line px-3 text-xs font-medium text-danger disabled:opacity-60"
                >
                  Отклонить
                </button>
              </div>
            </div>
          </div>
        </article>
      ))}
    </div>
  )
}

function MerchShop() {
  const [page, setPage] = useState<MerchPage | null>(null)
  const [orders, setOrders] = useState<MerchOrder[]>([])
  const [sizes, setSizes] = useState<Record<number, string>>({})
  const [sites, setSites] = useState<Record<number, string>>({})
  const [message, setMessage] = useState<string | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [pending, setPending] = useState<number | null>(null)

  useEffect(() => {
    Promise.all([merch(), myMerchOrders()])
      .then(([shop, mine]) => {
        setPage(shop)
        setOrders(mine)
      })
      .catch((reason: unknown) => setError(errorText(reason)))
  }, [])

  async function buy(item: MerchItem) {
    if (!page) return
    const site = sites[item.id] ?? page.sites[0] ?? ''
    setPending(item.id)
    setError(null)
    try {
      const result = await orderMerch({ item_id: item.id, size: sizes[item.id] ?? item.sizes[0] ?? null, site })
      setMessage(result.message)
      setPage({ ...page, balance: result.balance })
      setOrders((current) => [result.order, ...current])
    } catch (reason) {
      setError(errorText(reason))
    } finally {
      setPending(null)
    }
  }

  if (error && !page) return <p className="text-sm text-danger">{error}</p>
  if (!page) return <p className="text-sm text-muted">Загружаем магазин…</p>

  return (
    <div className="flex flex-col gap-4">
      <div className="flex flex-wrap items-center justify-between gap-2 rounded-panel bg-white p-4 shadow-card">
        <p className="flex items-center gap-2 text-sm">
          <Sprout className="size-4 text-brand" /> Баланс: <span className="font-semibold">{page.balance} гранул</span>
        </p>
        <p className="text-xs text-muted">Заказы: {orders.length}</p>
      </div>
      {message ? <p className="rounded-control bg-brand-soft px-3 py-2 text-sm text-brand">{message}</p> : null}
      {error ? <p className="text-sm text-danger">{error}</p> : null}
      <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-3">
        {page.items.map((item) => (
          <article key={item.id} className="flex flex-col gap-3 rounded-panel bg-white p-4 shadow-card">
            <div className="flex items-start justify-between gap-2">
              <span className="grid size-10 place-items-center rounded-xl bg-brand-soft text-brand">
                <Gift className="size-5" />
              </span>
              <span className="text-sm font-semibold">{item.price} гранул</span>
            </div>
            <div>
              <h3 className="text-sm font-semibold">{item.name}</h3>
              {item.description ? <p className="mt-1 text-xs leading-snug text-muted">{item.description}</p> : null}
            </div>
            <div className="mt-auto flex flex-col gap-2">
              {item.sizes.length ? (
                <select
                  value={sizes[item.id] ?? item.sizes[0]}
                  onChange={(event) => setSizes((current) => ({ ...current, [item.id]: event.target.value }))}
                  className="h-9 rounded-control border border-line bg-white px-2 text-xs"
                >
                  {item.sizes.map((size) => (
                    <option key={size} value={size}>
                      {size}
                    </option>
                  ))}
                </select>
              ) : null}
              <select
                value={sites[item.id] ?? page.sites[0] ?? ''}
                onChange={(event) => setSites((current) => ({ ...current, [item.id]: event.target.value }))}
                className="h-9 rounded-control border border-line bg-white px-2 text-xs"
              >
                {page.sites.map((site) => (
                  <option key={site} value={site}>
                    {site}
                  </option>
                ))}
              </select>
              <button
                type="button"
                disabled={!item.in_stock || !item.affordable || pending === item.id}
                onClick={() => void buy(item)}
                className="h-9 rounded-control bg-brand px-3 text-xs font-medium text-white disabled:opacity-50"
              >
                {!item.in_stock ? 'Нет в наличии' : !item.affordable ? 'Не хватает гранул' : pending === item.id ? 'Заказываем…' : 'Заказать'}
              </button>
            </div>
          </article>
        ))}
      </div>
      {orders.length ? (
        <section>
          <h3 className="mb-2 text-sm font-semibold">Мои заказы</h3>
          <ul className="overflow-hidden rounded-panel bg-white shadow-card">
            {orders.map((order) => (
              <li key={order.id} className="flex items-center justify-between gap-3 border-b border-line px-4 py-3 text-sm last:border-b-0">
                <span>
                  <span className="block font-medium">{order.item_name}</span>
                  <span className="text-xs text-muted">
                    № {order.number} · {order.site}
                    {order.size ? ` · ${order.size}` : ''}
                  </span>
                </span>
                <span className="text-xs text-brand">{order.status_label}</span>
              </li>
            ))}
          </ul>
        </section>
      ) : null}
    </div>
  )
}

function currentQuarter() {
  const now = new Date()
  return `${now.getFullYear()}-Q${Math.floor(now.getMonth() / 3) + 1}`
}

function HrAdminPanel() {
  const [reasons, setReasons] = useState<string[]>([])
  const [query, setQuery] = useState('')
  const [people, setPeople] = useState<EmployeeShort[]>([])
  const [employee, setEmployee] = useState<EmployeeShort | null>(null)
  const [amount, setAmount] = useState(50)
  const [reason, setReason] = useState('')
  const [comment, setComment] = useState('')
  const [message, setMessage] = useState<string | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [pending, setPending] = useState(false)
  const quarter = currentQuarter()

  useEffect(() => {
    manualGrantReasons()
      .then((rows) => {
        setReasons(rows)
        if (rows[0]) setReason(rows[0])
      })
      .catch((reasonValue: unknown) => setError(errorText(reasonValue)))
  }, [])

  useEffect(() => {
    const value = query.trim()
    if (value.length < 2) return
    let cancelled = false
    const timer = window.setTimeout(() => {
      searchEmployees(value)
        .then((rows) => {
          if (!cancelled) setPeople(rows)
        })
        .catch(() => {
          if (!cancelled) setPeople([])
        })
    }, 220)
    return () => {
      cancelled = true
      window.clearTimeout(timer)
    }
  }, [query])

  async function submit(event: FormEvent) {
    event.preventDefault()
    if (!employee) return
    setPending(true)
    setError(null)
    setMessage(null)
    try {
      const row = await manualGrant({ employee_id: employee.id, amount, reason, comment })
      setMessage(`Начислено ${row.amount} гранул: ${row.employee.fio}`)
      setEmployee(null)
      setQuery('')
      setComment('')
    } catch (reasonValue) {
      setError(errorText(reasonValue))
    } finally {
      setPending(false)
    }
  }

  async function close() {
    if (!window.confirm(`Закрыть ${quarter} и начислить гранулы по итогам?`)) return
    setPending(true)
    setError(null)
    try {
      const result = await closeQuarter(quarter)
      setMessage(`Квартал ${result.quarter ?? quarter}: выдано ${result.released}, начислено ${result.credited}`)
    } catch (reasonValue) {
      setError(errorText(reasonValue))
    } finally {
      setPending(false)
    }
  }

  const visiblePeople = query.trim().length >= 2 ? people : []

  return (
    <div className="grid gap-4 xl:grid-cols-[minmax(0,1fr)_320px]">
      <form onSubmit={(event) => void submit(event)} className="flex flex-col gap-3 rounded-panel bg-white p-5 shadow-card">
        <h2 className="text-sm font-semibold">Ручное начисление гранул</h2>
        <div>
          <label className="text-sm font-medium" htmlFor="grant-person">
            Сотрудник
          </label>
          {employee ? (
            <div className="mt-2 flex items-center justify-between rounded-control border border-brand bg-brand-soft px-3 py-2">
              <span className="text-sm font-medium">{employee.fio}</span>
              <button type="button" className="text-xs text-brand" onClick={() => setEmployee(null)}>
                Изменить
              </button>
            </div>
          ) : (
            <>
              <input
                id="grant-person"
                value={query}
                onChange={(event) => setQuery(event.target.value)}
                placeholder="Фамилия или имя"
                className="mt-2 h-10 w-full rounded-control border border-line px-3 text-sm outline-none focus:border-brand"
              />
              {visiblePeople.length ? (
                <ul className="mt-2 overflow-hidden rounded-control border border-line">
                  {visiblePeople.map((person) => (
                    <li key={person.id}>
                      <button
                        type="button"
                        onClick={() => {
                          setEmployee(person)
                          setPeople([])
                          setQuery('')
                        }}
                        className="flex w-full items-center justify-between px-3 py-2 text-left text-sm hover:bg-canvas"
                      >
                        <span>{person.fio}</span>
                        <span className="text-xs text-muted">{person.department ?? person.business_unit}</span>
                      </button>
                    </li>
                  ))}
                </ul>
              ) : null}
            </>
          )}
        </div>
        <div className="grid gap-3 sm:grid-cols-2">
          <label className="text-sm">
            <span className="font-medium">Сколько гранул</span>
            <input
              type="number"
              min={1}
              value={amount}
              onChange={(event) => setAmount(Number(event.target.value))}
              className="mt-1 h-10 w-full rounded-control border border-line px-3 text-sm"
            />
          </label>
          <label className="text-sm">
            <span className="font-medium">Основание</span>
            <select
              value={reason}
              onChange={(event) => setReason(event.target.value)}
              className="mt-1 h-10 w-full rounded-control border border-line bg-white px-3 text-sm"
            >
              {reasons.map((item) => (
                <option key={item} value={item}>
                  {item}
                </option>
              ))}
            </select>
          </label>
        </div>
        <label className="text-sm">
          <span className="font-medium">Комментарий</span>
          <textarea
            value={comment}
            onChange={(event) => setComment(event.target.value)}
            rows={2}
            className="mt-1 w-full rounded-control border border-line px-3 py-2 text-sm"
          />
        </label>
        {error ? <p className="text-sm text-danger">{error}</p> : null}
        {message ? <p className="rounded-control bg-brand-soft px-3 py-2 text-sm text-brand">{message}</p> : null}
        <button
          type="submit"
          disabled={!employee || !reason || amount < 1 || pending}
          className="h-10 self-start rounded-control bg-brand px-4 text-sm font-medium text-white disabled:opacity-60"
        >
          {pending ? 'Начисляем…' : 'Начислить'}
        </button>
      </form>
      <div className="rounded-panel bg-white p-5 shadow-card">
        <h2 className="text-sm font-semibold">Итоги квартала</h2>
        <p className="mt-1 text-xs text-muted">
          Закрытие {quarter}: благодарности получают статус «выдана», гранулы начисляются получателям.
        </p>
        <button
          type="button"
          onClick={() => void close()}
          disabled={pending}
          className="mt-4 h-10 rounded-control border border-line px-4 text-sm font-medium disabled:opacity-60"
        >
          Закрыть квартал
        </button>
      </div>
    </div>
  )
}

function MerchAdminPanel() {
  const [orders, setOrders] = useState<MerchOrder[] | null>(null)
  const [status, setStatus] = useState('placed')
  const [error, setError] = useState<string | null>(null)
  const [pending, setPending] = useState<number | null>(null)

  function load() {
    merchAdminOrders(status)
      .then((page) => setOrders(page.items))
      .catch((reason: unknown) => setError(errorText(reason)))
  }

  useEffect(load, [status])

  async function change(order: MerchOrder, next: 'ready' | 'issued' | 'cancelled') {
    setPending(order.id)
    setError(null)
    try {
      await setMerchOrderStatus(order.id, next)
      load()
    } catch (reason) {
      setError(errorText(reason))
    } finally {
      setPending(null)
    }
  }

  return (
    <div className="flex flex-col gap-3">
      <div className="flex items-center gap-2">
        <select
          value={status}
          onChange={(event) => setStatus(event.target.value)}
          className="h-9 rounded-control border border-line bg-white px-3 text-sm"
        >
          <option value="placed">Новые</option>
          <option value="ready">Готовы к выдаче</option>
          <option value="issued">Выданы</option>
          <option value="cancelled">Отменены</option>
        </select>
        <span className="text-xs text-muted">{orders ? `${orders.length} заказов` : 'Загружаем…'}</span>
      </div>
      {error ? <p className="text-sm text-danger">{error}</p> : null}
      {orders && !orders.length ? <p className="rounded-panel bg-white p-4 text-sm text-muted shadow-card">Заказов нет.</p> : null}
      <ul className="flex flex-col gap-2">
        {(orders ?? []).map((order) => (
          <li key={order.id} className="rounded-panel bg-white p-4 shadow-card">
            <div className="flex flex-wrap items-start justify-between gap-2">
              <div>
                <p className="text-sm font-semibold">
                  {order.item_name} {order.size ? `· ${order.size}` : ''}
                </p>
                <p className="text-xs text-muted">
                  № {order.number} · {order.site} · {order.employee?.fio ?? 'сотрудник'} · {order.price} гранул
                </p>
              </div>
              <span className="rounded-full bg-canvas px-2 py-0.5 text-[11px] text-muted">{order.status_label}</span>
            </div>
            <div className="mt-3 flex flex-wrap gap-2">
              {order.status === 'placed' ? (
                <button
                  type="button"
                  disabled={pending === order.id}
                  onClick={() => void change(order, 'ready')}
                  className="h-8 rounded-control bg-brand px-3 text-xs font-medium text-white disabled:opacity-60"
                >
                  Готов к выдаче
                </button>
              ) : null}
              {order.status !== 'issued' && order.status !== 'cancelled' ? (
                <button
                  type="button"
                  disabled={pending === order.id}
                  onClick={() => void change(order, 'issued')}
                  className="h-8 rounded-control border border-line px-3 text-xs font-medium disabled:opacity-60"
                >
                  Выдан
                </button>
              ) : null}
              {order.status !== 'cancelled' && order.status !== 'issued' ? (
                <button
                  type="button"
                  disabled={pending === order.id}
                  onClick={() => void change(order, 'cancelled')}
                  className="h-8 rounded-control border border-line px-3 text-xs font-medium text-danger disabled:opacity-60"
                >
                  Отменить
                </button>
              ) : null}
            </div>
          </li>
        ))}
      </ul>
    </div>
  )
}

export function ThanksPage() {
  const me = useSession((state) => state.me)
  const location = useLocation()
  const [params] = useSearchParams()
  const ticketId = params.get('ticket_id') ? Number(params.get('ticket_id')) : null
  const coffeePairId = params.get('coffee_pair_id') ? Number(params.get('coffee_pair_id')) : null
  const initialTab: Tab =
    ticketId || coffeePairId || location.pathname.endsWith('/new')
      ? 'new'
      : location.pathname.endsWith('/mine')
        ? 'mine'
        : location.pathname === routes.merch
          ? 'merch'
          : 'feed'
  const [tab, setTab] = useState<Tab>(initialTab)
  const [reasons, setReasons] = useState<ThanksReasons | null>(null)
  const [feedItems, setFeedItems] = useState<Thanks[] | null>(null)
  const [mine, setMine] = useState<Thanks[] | null>(null)
  const [feedFilter, setFeedFilter] = useState<'all' | 'department' | 'toMe' | 'fromMe'>('all')
  const [mineDirection, setMineDirection] = useState<'sent' | 'received'>('sent')
  const [error, setError] = useState<string | null>(null)
  const [refreshKey, setRefreshKey] = useState(0)

  const isHr = Boolean(me?.roles.includes('hr_admin'))
  const isMerchAdmin = Boolean(me?.roles.includes('merch_admin'))
  const tabs = useMemo(() => {
    const base: { id: Tab; label: string }[] = [
      { id: 'feed', label: 'Лента' },
      { id: 'new', label: 'Поблагодарить' },
      { id: 'mine', label: 'Мои' },
      { id: 'merch', label: 'Магазин' },
    ]
    if (isHr) base.push({ id: 'hr', label: 'Очередь HR' }, { id: 'hrAdmin', label: 'Начисления' })
    if (isMerchAdmin) base.push({ id: 'merchAdmin', label: 'Заказы мерча' })
    return base
  }, [isHr, isMerchAdmin])

  useEffect(() => {
    let cancelled = false
    Promise.all([thanksReasons(), feed(20), myThanks('sent')])
      .then(([reasonList, feedPage, minePage]) => {
        if (cancelled) return
        setReasons(reasonList)
        setFeedItems(feedPage.items)
        setMine(minePage.items)
      })
      .catch((reason: unknown) => {
        if (!cancelled) setError(errorText(reason))
      })
    return () => {
      cancelled = true
    }
  }, [refreshKey])

  useEffect(() => {
    if (!isHr || tab !== 'hr') return
    // очередь загружается внутри HrQueue
  }, [isHr, tab])

  const visibleFeed = (feedItems ?? []).filter((item) => {
    if (feedFilter === 'toMe') return item.recipient.id === me?.id
    if (feedFilter === 'fromMe') return item.sender.id === me?.id
    if (feedFilter === 'department') {
      const department = me?.department?.name
      return Boolean(department && (item.sender.department === department || item.recipient.department === department))
    }
    return true
  })

  async function switchMine(direction: 'sent' | 'received') {
    setMineDirection(direction)
    setMine(null)
    setError(null)
    try {
      const page = await myThanks(direction)
      setMine(page.items)
    } catch (reason: unknown) {
      setError(errorText(reason))
    }
  }

  if (error && !feedItems) return <p className="mx-auto max-w-4xl px-5 py-10 text-sm text-danger">{error}</p>

  return (
    <div className="mx-auto flex w-full max-w-[1100px] flex-col gap-4 px-5 py-5 xl:pr-[var(--dock,12rem)]">
      <div className="flex flex-wrap items-end justify-between gap-3">
        <div>
          <p className="text-sm text-muted">Программа признания</p>
          <h1 className="mt-1 flex items-center gap-2 text-2xl font-bold">
            <Award className="size-6 text-brand" /> Урожай вклада
          </h1>
          <p className="mt-2 max-w-2xl text-sm text-muted">
            Благодарите коллег из других подразделений за конкретный вклад. Гранулы обмениваются на мерч, лидеров квартала выбирают по описаниям.
          </p>
        </div>
        <div className="flex items-center gap-3">
          <Link to={routes.profile} className="inline-flex items-center gap-1 text-sm font-medium text-brand">
            Мой баланс <ChevronRight className="size-4" />
          </Link>
        </div>
      </div>

      <div className="flex flex-wrap gap-2">
        {tabs.map((item) => (
          <button
            key={item.id}
            type="button"
            onClick={() => setTab(item.id)}
            className={`h-9 rounded-control px-3 text-sm font-medium ${tab === item.id ? 'bg-brand text-white' : 'bg-white text-muted shadow-card'}`}
          >
            {item.label}
          </button>
        ))}
        <Link to={routes.team} className="inline-flex h-9 items-center rounded-control bg-white px-3 text-sm font-medium text-muted shadow-card">
          Команда
        </Link>
      </div>

      {tab === 'new' ? (
        <NewThanks
          reasons={reasons}
          ticketId={ticketId}
          coffeePairId={coffeePairId}
          onCreated={() => setRefreshKey((value) => value + 1)}
        />
      ) : null}

      {tab === 'feed' ? (
        <div className="flex flex-col gap-3">
          <div className="flex flex-wrap gap-2">
            {[
              { id: 'all', label: 'Все' },
              { id: 'department', label: 'Мой департамент' },
              { id: 'toMe', label: 'Мне' },
              { id: 'fromMe', label: 'От меня' },
            ].map((item) => (
              <button
                key={item.id}
                type="button"
                onClick={() => setFeedFilter(item.id as typeof feedFilter)}
                className={`h-9 rounded-full px-3 text-sm font-medium ${
                  feedFilter === item.id ? 'bg-brand text-white' : 'bg-white text-muted shadow-card'
                }`}
              >
                {item.label}
              </button>
            ))}
          </div>
          {feedItems === null ? (
            <p className="text-sm text-muted">Загружаем ленту…</p>
          ) : visibleFeed.length ? (
            <div className="flex flex-col gap-3">
              {visibleFeed.map((item) => (
                <ThanksCard key={item.id} item={item} />
              ))}
            </div>
          ) : (
            <p className="rounded-panel bg-white p-4 text-sm text-muted shadow-card">
              {feedItems.length ? 'По этому фильтру пока нет благодарностей.' : 'Пока нет благодарностей. Начните первым.'}
            </p>
          )}
        </div>
      ) : null}

      {tab === 'mine' ? (
        <div className="flex flex-col gap-3">
          <div className="flex flex-wrap gap-2">
            {[
              { id: 'sent', label: 'Отправленные' },
              { id: 'received', label: 'Полученные' },
            ].map((item) => (
              <button
                key={item.id}
                type="button"
                onClick={() => void switchMine(item.id as 'sent' | 'received')}
                className={`h-9 rounded-full px-3 text-sm font-medium ${
                  mineDirection === item.id ? 'bg-brand text-white' : 'bg-white text-muted shadow-card'
                }`}
              >
                {item.label}
              </button>
            ))}
          </div>
          {mine === null ? (
            <p className="text-sm text-muted">Загружаем…</p>
          ) : mine.length ? (
            <div className="flex flex-col gap-3">
              {mine.map((item) => (
                <ThanksCard key={item.id} item={item} />
              ))}
            </div>
          ) : (
            <p className="rounded-panel bg-white p-4 text-sm text-muted shadow-card">
              {mineDirection === 'sent' ? 'Вы ещё не отправляли благодарности.' : 'Вам пока не приходило благодарностей.'}
            </p>
          )}
        </div>
      ) : null}

      {tab === 'hr' && isHr ? <HrQueue onChanged={() => setRefreshKey((value) => value + 1)} /> : null}
      {tab === 'hrAdmin' && isHr ? <HrAdminPanel /> : null}
      {tab === 'merch' ? <MerchShop /> : null}
      {tab === 'merchAdmin' && isMerchAdmin ? <MerchAdminPanel /> : null}

      <p className="flex items-center gap-2 text-xs text-muted">
        <Heart className="size-3" /> Благодарность — только за вклад, а не за количество. Один департамент не может благодарить сам себя.
      </p>
    </div>
  )
}
