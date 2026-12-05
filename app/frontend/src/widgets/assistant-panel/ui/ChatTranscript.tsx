import { Link } from 'react-router'
import { Check, Clock3, Sprout } from 'lucide-react'
import ruta from '@/shared/assets/ruta.png'
import { ticketStatusLabel } from '@/shared/mocks/index.ts'
import type { TicketStatus } from '@/shared/mocks/types.ts'
import type { ChatItem } from '@/features/assistant/types.ts'

const statusClass: Record<TicketStatus, string> = {
  waiting_data: 'bg-[#FFF1E6] text-[#9A3412]',
  assigned: 'bg-[var(--color-brand-soft)] text-assistant',
  in_progress: 'bg-[var(--color-brand-soft)] text-assistant',
  approval: 'bg-[#FFF6E0] text-[#92400E]',
  done: 'bg-brand-soft text-brand',
}

function TicketListBody({
  ticket,
}: {
  ticket: { title: string; number: string; detail: string; status: keyof typeof statusClass; statusLabel?: string }
}) {
  return (
    <>
      <span className="min-w-0 flex-1">
        <span className="block text-sm font-medium">{ticket.title}</span>
        <span className="mt-0.5 block text-xs text-muted">№ {ticket.number} · {ticket.detail}</span>
      </span>
      <span className={['shrink-0 rounded-full px-2 py-1 text-[11px] font-medium', statusClass[ticket.status]].join(' ')}>
        {ticket.statusLabel ?? ticketStatusLabel[ticket.status]}
      </span>
    </>
  )
}

type TranscriptProps = {
  messages: ChatItem[]
  onSend: (value: string, label?: string) => void
  onRate: (id: string, score: number) => void
  onNote: (text: string) => void
  onOpenPage: () => void
}

export function ChatTranscript({ messages, onSend, onRate, onNote, onOpenPage }: TranscriptProps) {
  return (
    <div className="flex flex-col gap-3 px-4 py-4">
      {messages.map((item, index) => {
        const previous = messages[index - 1]
        if (item.type === 'user') {
          return (
            <p key={item.id} className="ml-auto max-w-[82%] rounded-[20px] rounded-br-md bg-assistant px-4 py-2.5 text-sm leading-5 break-words text-white">
              {item.text}
            </p>
          )
        }
        if (item.type === 'ruta') {
          const grouped = previous?.type === 'ruta' || previous?.type === 'agent'
          return (
            <div key={item.id} className="flex items-end gap-2">
              {grouped ? <span className="size-8 shrink-0" /> : <img src={ruta} alt="" className="size-8 shrink-0 object-contain" />}
              <p className="max-w-[82%] rounded-[20px] rounded-bl-md bg-white px-4 py-2.5 text-sm leading-5 whitespace-pre-line text-ink shadow-[0_1px_2px_rgb(15_35_80/6%)]">
                {item.text}
              </p>
            </div>
          )
        }
        if (item.type === 'chips') {
          const stacked = item.items.some((chip) => chip.label.length > 22) || item.items.length > 3
          return (
            <div key={item.id} className={stacked ? 'grid gap-2 pl-10' : 'flex flex-wrap gap-2 pl-10'}>
              {item.items.map((chip) => (
                <button
                  key={chip.value}
                  type="button"
                  disabled={item.used}
                  onClick={() => onSend(chip.value, chip.label)}
                  className={[
                    'rounded-2xl border px-4 py-3 text-left text-sm font-medium',
                    stacked ? '' : '',
                    item.used
                      ? 'border-line bg-white text-muted'
                      : 'border-brand/25 bg-white text-assistant hover:bg-[var(--color-brand-soft)]',
                  ].join(' ')}
                >
                  {chip.label}
                </button>
              ))}
            </div>
          )
        }
        if (item.type === 'draft') {
          return (
            <article key={item.id} className="rounded-2xl bg-white p-4 shadow-[0_1px_2px_rgb(15_35_80/6%)]">
              <p className="text-[11px] font-medium tracking-wide text-muted uppercase">{item.kicker}</p>
              <h3 className="mt-1 text-base font-medium">{item.title}</h3>
              <dl className="mt-3 grid gap-2">
                {item.rows.map((row) => (
                  <div key={row.label} className="grid grid-cols-[7.5rem_minmax(0,1fr)] gap-2 text-sm">
                    <dt className="text-muted">{row.label}</dt>
                    <dd className="break-words">{row.value}</dd>
                  </div>
                ))}
              </dl>
              {item.actions && item.actions.length > 0 ? (
                <div className="mt-4 grid grid-cols-2 gap-2">
                  {item.actions.map((action) => (
                    <button
                      key={action.value}
                      type="button"
                      onClick={() => onSend(action.value, action.label)}
                      className={
                        action.value === 'action:confirm'
                          ? 'h-11 rounded-xl bg-assistant text-sm font-medium text-white hover:bg-assistant-dark'
                          : 'h-11 rounded-xl border border-brand/25 text-sm font-medium text-assistant hover:bg-[var(--color-brand-soft)]'
                      }
                    >
                      {action.label}
                    </button>
                  ))}
                </div>
              ) : null}
            </article>
          )
        }
        if (item.type === 'ticket') return <TicketCard key={item.id} item={item} onOpenPage={onOpenPage} />
        if (item.type === 'ticketList') {
          return (
            <ul key={item.id} className="overflow-hidden rounded-2xl bg-white shadow-[0_1px_2px_rgb(15_35_80/6%)]">
              {item.items.map((ticket) => (
                <li key={`${ticket.number}-${ticket.title}`} className="border-b border-line last:border-b-0">
                  {ticket.href ? (
                    <Link to={ticket.href} onClick={onOpenPage} className="flex w-full items-start gap-3 px-4 py-3 text-left hover:bg-[#F7F9FC]">
                      <TicketListBody ticket={ticket} />
                    </Link>
                  ) : (
                    <button type="button" onClick={() => onSend(`заявка ${ticket.number}`, ticket.title)} className="flex w-full items-start gap-3 px-4 py-3 text-left hover:bg-[#F7F9FC]">
                      <TicketListBody ticket={ticket} />
                    </button>
                  )}
                </li>
              ))}
            </ul>
          )
        }
        if (item.type === 'callout') {
          const peach = item.tone === 'peach'
          return (
            <article key={item.id} className={['rounded-2xl p-4', peach ? 'bg-[#FFF4EC]' : 'bg-[#E7F6EE]'].join(' ')}>
              <p className="text-sm font-medium">{item.title}</p>
              <p className="mt-1 text-sm leading-5 text-[#3E4A44]">{item.text}</p>
              {item.action ? (
                <button
                  type="button"
                  onClick={() => onSend(item.action?.value ?? '', item.action?.label)}
                  className={['mt-3 h-10 rounded-xl px-4 text-sm font-medium text-white', peach ? 'bg-[#C2410C]' : 'bg-brand'].join(' ')}
                >
                  {item.action.label}
                </button>
              ) : null}
            </article>
          )
        }
        if (item.type === 'approval') {
          return (
            <article key={item.id} className="rounded-2xl bg-white p-4 shadow-[0_1px_2px_rgb(15_35_80/6%)]">
              <p className="text-[11px] font-medium tracking-wide text-alert uppercase">Нужно ваше решение</p>
              <h3 className="mt-1 text-base font-medium">{item.title}</h3>
              <dl className="mt-3 grid gap-2">
                {item.rows.map((row) => (
                  <div key={row.label} className="grid grid-cols-[7.5rem_minmax(0,1fr)] gap-2 text-sm">
                    <dt className="text-muted">{row.label}</dt>
                    <dd>{row.value}</dd>
                  </div>
                ))}
              </dl>
              <p className="mt-3 text-xs text-[#9A3412]">{item.deadline}</p>
              <div className="mt-4 grid grid-cols-2 gap-2">
                <button type="button" onClick={() => onSend('согласовать заявку', 'Согласовать')} className="h-11 rounded-xl bg-assistant text-sm font-medium text-white">
                  Согласовать
                </button>
                <button type="button" onClick={() => onSend('отклонить заявку', 'Отклонить')} className="h-11 rounded-xl border border-line text-sm font-medium">
                  Отклонить
                </button>
              </div>
            </article>
          )
        }
        if (item.type === 'handoff') {
          return (
            <article key={item.id} className="rounded-2xl bg-[var(--color-brand-soft)] px-4 py-5 text-center">
              <img src={ruta} alt="" className="mx-auto size-16 object-contain" />
              <h3 className="mt-3 text-base font-medium">Передала вопрос специалисту Service Desk</h3>
              <p className="mt-1 text-sm leading-5 text-muted">История диалога у него — повторять не нужно. Обычно отвечают за 15 минут.</p>
              <p className="mx-auto mt-3 inline-flex items-center gap-1.5 rounded-full bg-white px-3 py-1.5 text-xs font-medium text-assistant">
                <Clock3 className="size-3.5" aria-hidden="true" />
                Вы {item.place}-й в очереди
              </p>
            </article>
          )
        }
        if (item.type === 'agent') {
          return (
            <div key={item.id} className="flex items-end gap-2">
              <span className="grid size-8 shrink-0 place-items-center rounded-full bg-[#D9F3E6] text-[11px] font-medium text-brand">ОК</span>
              <div className="max-w-[82%] rounded-[20px] rounded-bl-md bg-white px-4 py-2.5 shadow-[0_1px_2px_rgb(15_35_80/6%)]">
                <p className="text-xs text-muted">{item.name} · {item.role}</p>
                <p className="mt-1 text-sm leading-5">{item.text}</p>
              </div>
            </div>
          )
        }
        if (item.type === 'person') {
          return (
            <article key={item.id} className="rounded-2xl bg-white p-4 shadow-[0_1px_2px_rgb(15_35_80/6%)]">
              <p className="text-base font-medium">{item.name}</p>
              <p className="mt-0.5 text-sm text-muted">{item.role}</p>
              <ul className="mt-3 grid gap-1 text-sm">
                {item.lines.map((line) => (
                  <li key={line}>{line}</li>
                ))}
                <li>{item.email}</li>
              </ul>
              <div className="mt-4 grid grid-cols-2 gap-2">
                <button type="button" onClick={() => onSend('написать в trueconf', 'Написать')} className="h-10 rounded-xl bg-assistant text-sm font-medium text-white">
                  Написать
                </button>
                <button
                  type="button"
                  onClick={() => {
                    void navigator.clipboard?.writeText(item.email).then(
                      () => onNote('Почту скопировала.'),
                      () => onNote(`Почта: ${item.email}`),
                    )
                  }}
                  className="h-10 rounded-xl border border-brand/25 text-sm font-medium text-assistant"
                >
                  Копировать
                </button>
              </div>
            </article>
          )
        }
        if (item.type === 'rating') {
          return (
            <article key={item.id} className="rounded-2xl bg-white p-4 shadow-[0_1px_2px_rgb(15_35_80/6%)]">
              <p className="text-sm font-medium">Оцените работу исполнителя</p>
              <div className="mt-3 flex gap-1" role="group" aria-label="Оценка от 1 до 5">
                {[1, 2, 3, 4, 5].map((score) => {
                  const filled = item.score !== null && score <= item.score
                  return (
                    <button
                      key={score}
                      type="button"
                      aria-label={`${score} из 5`}
                      disabled={item.score !== null}
                      onClick={() => onRate(item.id, score)}
                      className={['grid size-10 place-items-center rounded-xl', filled ? 'text-brand' : 'text-[#C5D0C8] hover:text-brand'].join(' ')}
                    >
                      <Sprout className="size-5" aria-hidden="true" />
                    </button>
                  )
                })}
              </div>
              {item.score !== null ? (
                <p className="mt-1 inline-flex items-center gap-1 text-xs text-brand">
                  <Check className="size-3.5" aria-hidden="true" />
                  Оценка {item.score} из 5
                </p>
              ) : null}
            </article>
          )
        }
        return (
          <div key={item.id} className="grid gap-2 pl-10">
            {item.items.map((link) => (
              <Link
                key={link.to}
                to={link.to}
                onClick={onOpenPage}
                className="inline-flex h-11 items-center justify-center rounded-xl border border-brand/25 bg-white text-sm font-medium text-assistant hover:bg-[var(--color-brand-soft)]"
              >
                {link.label}
              </Link>
            ))}
          </div>
        )
      })}
    </div>
  )
}

function TicketCard({ item, onOpenPage }: { item: Extract<ChatItem, { type: 'ticket' }>; onOpenPage: () => void }) {
  const labels = ['Принята', 'Назначена', 'В работе', 'Готово']
  return (
    <article className="rounded-2xl bg-white p-4 shadow-[0_1px_2px_rgb(15_35_80/6%)]">
      <div className="flex items-start justify-between gap-3">
        <div>
          <p className="text-xs text-muted">№ {item.number}</p>
          <h3 className="mt-1 text-sm font-medium">{item.title}</h3>
        </div>
        <span className={['shrink-0 rounded-full px-2 py-1 text-[11px] font-medium', statusClass[item.status]].join(' ')}>
          {item.statusLabel ?? ticketStatusLabel[item.status]}
        </span>
      </div>
      <ol className="mt-3 grid grid-cols-4 gap-1">
        {Array.from({ length: item.stageTotal }, (_, index) => {
          const step = index + 1
          const done = step < item.stageIndex || item.status === 'done'
          const current = step === item.stageIndex && item.status !== 'done'
          return (
            <li key={step}>
              <span className={['block h-1 rounded-full', done ? 'bg-brand' : current ? 'bg-assistant' : 'bg-[var(--color-line)]'].join(' ')} />
              <span className="mt-1 block text-[10px] leading-3 text-muted">{labels[index] ?? step}</span>
            </li>
          )
        })}
      </ol>
      <p className="mt-3 text-xs text-muted">{item.stageLabel}</p>
      <p className="mt-1 text-xs text-muted">{item.detail}</p>
      <Link to={item.href} onClick={onOpenPage} className="mt-3 inline-flex text-sm font-medium text-assistant">
        Открыть в портале
      </Link>
    </article>
  )
}
