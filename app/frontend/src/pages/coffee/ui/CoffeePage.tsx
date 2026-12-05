import { useEffect, useState, type ReactNode } from 'react'
import { Link } from 'react-router'
import { Coffee } from 'lucide-react'
import coffeeCups from '@/shared/assets/coffee-cups.png'
import { givenName, useSession } from '@/features/session/model.ts'
import { errorText } from '@/shared/api/client.ts'
import {
  coffeeCurrent,
  coffeeMessages,
  coffeeProfile,
  complainCoffee,
  markCoffeeMet,
  patchNotificationSettings,
  proposeCoffeeTime,
  sendCoffeeMessage,
  skipCoffee,
  updateCoffeeProfile,
} from '@/shared/api/portal.ts'
import type { CoffeeCurrent, CoffeeMessage, CoffeePair, CoffeeProfile } from '@/shared/api/types.ts'
import { routes } from '@/shared/config/routes.ts'

type Mode = 'auto' | 'pair' | 'settings' | 'rules'

const primaryButton = 'inline-flex h-11 items-center justify-center rounded-control bg-brand px-5 text-sm font-medium text-white hover:bg-brand-hover disabled:opacity-60'
const quietButton = 'inline-flex h-11 items-center justify-center rounded-control border border-line bg-white px-5 text-sm font-medium text-brand hover:bg-canvas disabled:opacity-60'
const textButton = 'text-sm font-medium text-brand hover:underline'

export function CoffeePage() {
  const me = useSession((state) => state.me)
  const setMe = useSession((state) => state.setMe)
  const [current, setCurrent] = useState<CoffeeCurrent | null>(null)
  const [profile, setProfile] = useState<CoffeeProfile | null>(null)
  const [mode, setMode] = useState<Mode>('auto')
  const [outcome, setOutcome] = useState<CoffeePair | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [pending, setPending] = useState(false)
  const [reload, setReload] = useState(0)

  useEffect(() => {
    let cancelled = false
    Promise.all([coffeeCurrent(), coffeeProfile()])
      .then(([nextCurrent, nextProfile]) => {
        if (cancelled) return
        setCurrent(nextCurrent)
        setProfile(nextProfile)
        setError(null)
      })
      .catch((reason: unknown) => {
        if (!cancelled) setError(errorText(reason))
      })
    return () => {
      cancelled = true
    }
  }, [reload])

  async function saveProfile(patch: Partial<CoffeeProfile>) {
    if (!profile) return
    setPending(true)
    setError(null)
    try {
      const next = await updateCoffeeProfile({
        enabled: patch.enabled ?? profile.enabled,
        frequency: patch.frequency ?? profile.frequency,
        format: patch.format ?? profile.format,
        interests: patch.interests ?? profile.interests,
        paused_until: patch.paused_until === undefined ? profile.paused_until : patch.paused_until,
        visibility: patch.visibility ?? profile.visibility,
        channel: patch.channel ?? profile.channel,
      })
      setProfile(next)
      setReload((value) => value + 1)
      return next
    } catch (reason) {
      setError(errorText(reason))
      return null
    } finally {
      setPending(false)
    }
  }

  async function join() {
    const next = await saveProfile({ enabled: true, paused_until: null })
    if (next) setMode('auto')
  }

  async function pause() {
    const until = new Date()
    until.setDate(until.getDate() + 365)
    const next = await saveProfile({ enabled: true, paused_until: until.toISOString().slice(0, 10) })
    if (next) setMode('auto')
  }

  async function resume() {
    const next = await saveProfile({ enabled: true, paused_until: null })
    if (next) setMode('auto')
  }

  async function togglePairNotes() {
    if (!me) return
    const enabled = me.notification_types.find((item) => item.type === 'coffee_pair')?.enabled ?? true
    setPending(true)
    setError(null)
    try {
      setMe(await patchNotificationSettings({ coffee_pair: !enabled }))
    } catch (reason) {
      setError(errorText(reason))
    } finally {
      setPending(false)
    }
  }

  function remember(pair: CoffeePair) {
    setOutcome(pair)
    setCurrent((state) => (state ? { ...state, pair: pair.status === 'skipped' ? null : pair } : state))
    setMode('auto')
  }

  if (error && !current) {
    return (
      <Frame>
        <h1 className="text-2xl font-bold text-navy">Кофе с коллегой</h1>
        <p className="mt-3 text-sm text-danger">{error}</p>
      </Frame>
    )
  }

  if (!current || !profile) {
    return (
      <Frame>
        <p className="text-sm text-muted">Загружаем встречу…</p>
      </Frame>
    )
  }

  const notesOn = me?.notification_types.find((item) => item.type === 'coffee_pair')?.enabled ?? true
  const pair = outcome?.status === 'skipped' ? outcome : current.pair

  const wide = mode !== 'rules' && mode !== 'settings' && Boolean(current.pair || outcome)

  return (
    <Frame wide={wide}>
      {error ? <p className="mb-4 text-sm text-danger">{error}</p> : null}
      {mode === 'rules' ? <Rules onBack={() => setMode('auto')} /> : null}
      {mode === 'settings' ? (
        <Settings
          profile={profile}
          notesOn={notesOn}
          pending={pending}
          onToggleNotes={() => void togglePairNotes()}
          onSave={(patch) => void saveProfile(patch).then((next) => next && setMode('auto'))}
          onPause={() => void pause()}
          onResume={() => void resume()}
        />
      ) : null}
      {mode !== 'rules' && mode !== 'settings' && outcome?.status === 'skipped' ? (
        <Skipped profile={profile} partner={outcome.partner.fio} onSettings={() => setMode('settings')} />
      ) : null}
      {mode !== 'rules' && mode !== 'settings' && outcome?.status !== 'skipped' && !current.enabled ? (
        <Invite pending={pending} onJoin={() => void join()} onRules={() => setMode('rules')} />
      ) : null}
      {mode !== 'rules' && mode !== 'settings' && outcome?.status !== 'skipped' && current.enabled && current.paused ? (
        <Paused until={profile.paused_until} pending={pending} onResume={() => void resume()} />
      ) : null}
      {mode !== 'rules' && mode !== 'settings' && outcome?.status !== 'skipped' && current.enabled && !current.paused && !current.pair ? (
        <Waiting current={current} profile={profile} onSettings={() => setMode('settings')} onRules={() => setMode('rules')} />
      ) : null}
      {mode !== 'rules' && mode !== 'settings' && outcome?.status !== 'skipped' && current.enabled && !current.paused && current.pair && mode !== 'pair' && current.pair.status === 'proposed' && !current.pair.meeting_at ? (
        <Found pair={current.pair} onOpen={() => setMode('pair')} onSettings={() => setMode('settings')} />
      ) : null}
      {mode !== 'rules' && mode !== 'settings' && outcome?.status !== 'skipped' && pair && (pair.status !== 'skipped' || pair.ask_met) && (mode === 'pair' || pair.meeting_at || pair.ask_met || pair.status === 'done' || pair.status === 'scheduled') ? (
        <PairView
          pair={pair}
          hint={current.hint}
          onDone={remember}
          onSettings={() => setMode('settings')}
        />
      ) : null}
    </Frame>
  )
}

function Frame({ children, wide = false }: { children: ReactNode; wide?: boolean }) {
  if (wide) {
    return (
      <div className="min-h-[calc(100dvh-5rem)] bg-[radial-gradient(120%_90%_at_15%_0%,#FFF6E8_0%,#F8F7F1_42%,#E8F6EF_100%)] px-4 py-10 sm:px-6 sm:py-14">
        <div className="mx-auto grid w-full max-w-[1160px] items-start gap-8 lg:grid-cols-[minmax(0,640px)_minmax(0,1fr)]">
          <section className="rounded-[28px] bg-white p-6 shadow-[0_24px_70px_rgb(8_26_62/10%)] sm:p-9">{children}</section>
          <img
            src={coffeeCups}
            alt=""
            className="hidden aspect-square w-full max-w-[410px] rounded-[24px] object-cover lg:block"
          />
        </div>
      </div>
    )
  }
  return (
    <div className="min-h-[calc(100dvh-4rem)] bg-[radial-gradient(120%_90%_at_15%_0%,#FFF6E8_0%,#F8F7F1_42%,#E8F6EF_100%)] px-4 py-10 sm:py-14">
      <section className="mx-auto w-full max-w-[720px] rounded-[28px] bg-white p-6 shadow-[0_24px_70px_rgb(8_26_62/10%)] sm:p-9">
        {children}
      </section>
    </div>
  )
}

function Invite({ pending, onJoin, onRules }: { pending: boolean; onJoin: () => void; onRules: () => void }) {
  return (
    <>
      <span className="grid size-11 place-items-center rounded-2xl bg-waiting text-[#C2410C]">
        <Coffee className="size-5" aria-hidden="true" />
      </span>
      <h1 className="mt-5 text-3xl font-bold tracking-tight text-navy">Кофе с коллегой</h1>
      <p className="mt-3 text-sm leading-relaxed text-muted">
        Портал подбирает коллегу из другого подразделения для короткой встречи. Частота — раз в две недели или раз в месяц, как выберете в настройках.
      </p>
      <div className="mt-5 rounded-card bg-waiting px-4 py-4">
        <p className="font-bold">15 минут на знакомство</p>
        <p className="mt-1 text-sm leading-relaxed text-muted">
          Встреча появляется после того, как вы предложите время. Любой период можно пропустить.
        </p>
      </div>
      <p className="mt-5 text-sm leading-relaxed text-muted">
        После подключения коллеге будут видны ваше имя и подразделение, когда портал предложит пару.
      </p>
      <div className="mt-6 flex flex-wrap items-center justify-between gap-3">
        <button type="button" className={primaryButton} disabled={pending} onClick={onJoin}>
          {pending ? 'Подключаем…' : 'Участвовать'}
        </button>
        <Link to={routes.home} className={textButton}>
          Не сейчас
        </Link>
      </div>
      <button type="button" className="mt-4 text-sm text-muted underline" onClick={onRules}>
        Правила механики
      </button>
    </>
  )
}

function Waiting({
  current,
  profile,
  onSettings,
  onRules,
}: {
  current: CoffeeCurrent
  profile: CoffeeProfile
  onSettings: () => void
  onRules: () => void
}) {
  return (
    <>
      <h1 className="text-3xl font-bold tracking-tight text-navy">Вы участвуете</h1>
      <p className="mt-3 text-sm leading-relaxed text-muted">{current.hint}</p>
      <div className="mt-5 rounded-card bg-brand-soft px-4 py-4">
        <p className="text-sm font-medium text-brand">Ожидаем пару</p>
        <p className="mt-1 font-bold">До одной встречи {frequencyShort(profile.frequency)}</p>
        <p className="mt-1 text-sm leading-relaxed text-muted">
          Если пару пропустить, следующий подбор придёт по той же частоте. Участие можно приостановить в настройках.
        </p>
        {current.new_acquaintances > 0 ? (
          <p className="mt-2 text-sm text-ink">Новых знакомств: {current.new_acquaintances}</p>
        ) : null}
      </div>
      <div className="mt-6 flex flex-wrap items-center justify-between gap-3">
        <button type="button" className={quietButton} onClick={onSettings}>
          Настройки
        </button>
        <Link to={routes.home} className={textButton}>
          На главную
        </Link>
      </div>
      <button type="button" className="mt-4 text-sm text-muted underline" onClick={onRules}>
        Правила механики
      </button>
    </>
  )
}

function Found({ pair, onOpen, onSettings }: { pair: CoffeePair; onOpen: () => void; onSettings: () => void }) {
  return (
    <>
      <h1 className="text-3xl font-bold tracking-tight text-navy">Пара на эту неделю найдена</h1>
      <p className="mt-3 text-sm leading-relaxed text-muted">
        Посмотрите, с кем можно встретиться, и решите, удобно ли вам предложенное время.
      </p>
      <PartnerCard pair={pair} />
      <p className="mt-3 text-xs text-muted">
        Пара — из другого подразделения. Участие и видимость можно изменить в настройках.
      </p>
      <div className="mt-6 flex flex-wrap items-center justify-between gap-3">
        <button type="button" className={primaryButton} onClick={onOpen}>
          Посмотреть пару
        </button>
        <button type="button" className={textButton} onClick={onSettings}>
          Настройки
        </button>
      </div>
    </>
  )
}

function PairView({
  pair,
  hint,
  onDone,
  onSettings,
}: {
  pair: CoffeePair
  hint: string
  onDone: (pair: CoffeePair) => void
  onSettings: () => void
}) {
  const [when, setWhen] = useState('')
  const [text, setText] = useState('')
  const [complaint, setComplaint] = useState('')
  const [showComplaint, setShowComplaint] = useState(false)
  const [messages, setMessages] = useState<CoffeeMessage[]>([])
  const [error, setError] = useState<string | null>(null)
  const [pending, setPending] = useState(false)
  const [sentComplaint, setSentComplaint] = useState(false)

  useEffect(() => {
    if (!pair.can_message) return
    let cancelled = false
    const load = () => {
      coffeeMessages(pair.id)
        .then((rows) => {
          if (!cancelled) setMessages(rows)
        })
        .catch(() => undefined)
    }
    load()
    const timer = window.setInterval(load, 20000)
    return () => {
      cancelled = true
      window.clearInterval(timer)
    }
  }, [pair.id, pair.can_message])

  async function run(action: () => Promise<CoffeePair>) {
    setPending(true)
    setError(null)
    try {
      onDone(await action())
    } catch (reason) {
      setError(errorText(reason))
    } finally {
      setPending(false)
    }
  }

  async function send() {
    const value = text.trim()
    if (!value) return
    setPending(true)
    setError(null)
    try {
      const message = await sendCoffeeMessage(pair.id, value)
      setMessages((items) => [...items, message])
      setText('')
    } catch (reason) {
      setError(errorText(reason))
    } finally {
      setPending(false)
    }
  }

  const subtitle = pair.ask_met
    ? 'Время встречи прошло. Отметьте, состоялась ли она.'
    : pair.status === 'done'
      ? hint
      : pair.meeting_at
        ? pair.proposed_by_me
          ? 'Вы предложили это время. Коллега получит уведомление.'
          : `${givenName(pair.partner.fio)} предложил это время.`
        : 'Предложите время встречи.'

  return (
    <>
      <h1 className="text-3xl font-bold tracking-tight text-navy">
        {pair.status === 'done' ? 'Встреча состоялась' : pair.meeting_at ? 'Ваша пара на эту неделю' : 'Пара на эту неделю найдена'}
      </h1>
      <p className="mt-3 text-sm leading-relaxed text-muted">{subtitle}</p>
      <PartnerCard pair={pair} />
      {pair.meeting_at ? (
        <div className="mt-3 rounded-card bg-brand-soft px-4 py-4">
          <p className="font-bold">{formatMeeting(pair.meeting_at)}</p>
          <p className="mt-1 text-sm text-muted">{formatLabel(pair.format)}</p>
        </div>
      ) : null}
      {pair.status === 'proposed' && !pair.meeting_at ? (
        <label className="mt-4 block text-sm">
          <span className="text-muted">Время встречи</span>
          <input
            type="datetime-local"
            value={when}
            onChange={(event) => setWhen(event.target.value)}
            className="mt-1 h-11 w-full rounded-control border border-line px-3"
          />
        </label>
      ) : null}
      {error ? <p className="mt-3 text-sm text-danger">{error}</p> : null}
      <div className="mt-6 flex flex-wrap items-center gap-3">
        {pair.status === 'proposed' && !pair.meeting_at ? (
          <button
            type="button"
            className={primaryButton}
            disabled={pending || !when}
            onClick={() => void run(() => proposeCoffeeTime(pair.id, new Date(when).toISOString()))}
          >
            Предложить время
          </button>
        ) : null}
        {pair.ask_met ? (
          <>
            <button type="button" className={primaryButton} disabled={pending} onClick={() => void run(() => markCoffeeMet(pair.id, true))}>
              Встреча состоялась
            </button>
            <button type="button" className={quietButton} disabled={pending} onClick={() => void run(() => markCoffeeMet(pair.id, false))}>
              Не состоялась
            </button>
          </>
        ) : null}
        {pair.can_thank ? (
          <Link to={`${routes.thanksNew}?coffee_pair_id=${pair.id}`} className={primaryButton}>
            Поблагодарить коллегу
          </Link>
        ) : null}
        {pair.can_message && !pair.ask_met && pair.status !== 'done' ? (
          <button type="button" className={quietButton} disabled={pending} onClick={() => void run(() => skipCoffee(pair.id))}>
            Пропустить период
          </button>
        ) : null}
        <button type="button" className={textButton} onClick={onSettings}>
          Настройки
        </button>
      </div>
      {pair.status === 'done' ? (
        <p className="mt-4 text-sm text-muted">Новый подбор придёт по вашей частоте.</p>
      ) : null}
      {pair.can_message ? (
        <div className="mt-6 border-t border-line pt-4">
          <h2 className="text-sm font-bold">Сообщения</h2>
          <ul className="mt-3 flex flex-col gap-2">
            {messages.length === 0 ? <li className="text-sm text-muted">Напишите коллеге, если нужно согласовать детали.</li> : null}
            {messages.map((message) => (
              <li key={message.id} className={message.mine ? 'self-end rounded-card bg-brand-soft px-3 py-2 text-sm' : 'self-start rounded-card bg-canvas px-3 py-2 text-sm'}>
                {message.text}
              </li>
            ))}
          </ul>
          <form
            className="mt-3 flex gap-2"
            onSubmit={(event) => {
              event.preventDefault()
              void send()
            }}
          >
            <input
              value={text}
              onChange={(event) => setText(event.target.value)}
              placeholder="Сообщение"
              className="h-11 min-w-0 flex-1 rounded-control border border-line px-3 text-sm"
            />
            <button type="submit" className={primaryButton} disabled={pending || !text.trim()}>
              Отправить
            </button>
          </form>
        </div>
      ) : null}
      {pair.can_message || pair.status === 'done' ? (
        sentComplaint ? (
          <p className="mt-4 text-sm text-muted">Жалоба отправлена.</p>
        ) : showComplaint ? (
          <form
            className="mt-4"
            onSubmit={(event) => {
              event.preventDefault()
              const value = complaint.trim()
              if (value.length < 3) {
                setError('Опишите, что случилось, хотя бы в нескольких словах.')
                return
              }
              setPending(true)
              setError(null)
              complainCoffee(pair.id, value)
                .then(() => {
                  setSentComplaint(true)
                  setComplaint('')
                  if (pair.status !== 'done') onDone({ ...pair, status: 'skipped', status_label: 'Пропущена', can_message: false })
                })
                .catch((reason: unknown) => setError(errorText(reason)))
                .finally(() => setPending(false))
            }}
          >
            <label className="block text-sm">
              <span className="text-muted">Что случилось</span>
              <textarea
                value={complaint}
                onChange={(event) => setComplaint(event.target.value)}
                rows={3}
                className="mt-1 w-full rounded-control border border-line px-3 py-2"
              />
            </label>
            <button type="submit" className="mt-2 text-sm font-medium text-[#C2410C]" disabled={pending}>
              Отправить жалобу
            </button>
          </form>
        ) : (
          <button type="button" className="mt-4 text-sm text-muted underline" onClick={() => setShowComplaint(true)}>
            Пожаловаться
          </button>
        )
      ) : null}
      {pair.status === 'done' ? (
        <Link to={routes.home} className={`${textButton} mt-4 inline-block`}>
          На главную
        </Link>
      ) : null}
    </>
  )
}

function Skipped({ profile, partner, onSettings }: { profile: CoffeeProfile; partner: string; onSettings: () => void }) {
  return (
    <>
      <h1 className="text-3xl font-bold tracking-tight text-navy">Вы пропустили этот период</h1>
      <p className="mt-3 text-sm leading-relaxed text-muted">
        {givenName(partner)} получит уведомление, что встреча не состоится.
      </p>
      <div className="mt-5 rounded-card bg-brand-soft px-4 py-4">
        <p className="font-bold">Следующий подбор — {frequencyShort(profile.frequency)}</p>
        <p className="mt-1 text-sm leading-relaxed text-muted">
          Участие продолжится автоматически. Его можно приостановить в настройках.
        </p>
      </div>
      <div className="mt-6 flex flex-wrap items-center justify-between gap-3">
        <button type="button" className={quietButton} onClick={onSettings}>
          Настройки
        </button>
        <Link to={routes.home} className={textButton}>
          На главную
        </Link>
      </div>
    </>
  )
}

function Paused({ until, pending, onResume }: { until: string | null; pending: boolean; onResume: () => void }) {
  const untilLabel = until ? new Date(until).toLocaleDateString('ru-RU') : null
  return (
    <>
      <h1 className="text-3xl font-bold tracking-tight text-navy">Участие приостановлено</h1>
      <p className="mt-3 text-sm leading-relaxed text-muted">
        Портал больше не будет предлагать новые пары. Вернуться к подбору можно в любой момент.
        {untilLabel ? ` Пауза стоит до ${untilLabel}.` : ''}
      </p>
      <div className="mt-5 rounded-card bg-brand-soft px-4 py-4">
        <span className="inline-flex rounded-full bg-waiting px-2 py-0.5 text-xs font-medium text-[#9A3412]">На паузе</span>
        <p className="mt-2 text-sm text-muted">Подбор возобновится после вашего подтверждения.</p>
      </div>
      <div className="mt-6 flex flex-wrap items-center justify-between gap-3">
        <button type="button" className={primaryButton} disabled={pending} onClick={onResume}>
          {pending ? 'Возобновляем…' : 'Возобновить участие'}
        </button>
        <Link to={routes.home} className={textButton}>
          На главную
        </Link>
      </div>
    </>
  )
}

function Settings({
  profile,
  notesOn,
  pending,
  onToggleNotes,
  onSave,
  onPause,
  onResume,
}: {
  profile: CoffeeProfile
  notesOn: boolean
  pending: boolean
  onToggleNotes: () => void
  onSave: (patch: Partial<CoffeeProfile>) => void
  onPause: () => void
  onResume: () => void
}) {
  const [frequency, setFrequency] = useState(profile.frequency)
  const [format, setFormat] = useState(profile.format)
  const [interests, setInterests] = useState(profile.interests.join(', '))
  const paused = Boolean(profile.paused_until && profile.paused_until >= new Date().toISOString().slice(0, 10))

  function collect(): Partial<CoffeeProfile> {
    return {
      frequency,
      format,
      interests: interests.split(',').map((item) => item.trim()).filter(Boolean).slice(0, 20),
    }
  }

  return (
    <>
      <h1 className="text-3xl font-bold tracking-tight text-navy">Настройки участия</h1>
      <p className="mt-3 text-sm leading-relaxed text-muted">Вы можете изменить уведомления или приостановить подбор.</p>
      <div className="mt-5 rounded-card bg-brand-soft px-4 py-4">
        <p className="font-bold">Новые пары</p>
        <p className="mt-1 text-sm leading-relaxed text-muted">
          {notesOn
            ? 'Уведомления включены. Сообщаем о новой паре, не чаще выбранного периода.'
            : 'Уведомления выключены. Новые пары будут видны в разделе «Кофе с коллегой».'}
        </p>
        <button type="button" className={`${quietButton} mt-3`} disabled={pending} onClick={onToggleNotes}>
          {notesOn ? 'Выключить' : 'Включить'}
        </button>
      </div>
      <div className="mt-3 rounded-card bg-waiting px-4 py-4">
        <p className="font-bold">{paused ? 'Подбор на паузе' : 'Подбор включён'}</p>
        <p className="mt-1 text-sm leading-relaxed text-muted">
          {paused ? 'Новые пары не предлагаются, пока вы не возобновите участие.' : 'Одна пара за период. При паузе новых предложений не будет.'}
        </p>
        <div className="mt-3 flex flex-wrap gap-2">
          <Choice pressed={frequency === 'biweekly'} onClick={() => setFrequency('biweekly')}>Раз в две недели</Choice>
          <Choice pressed={frequency === 'monthly'} onClick={() => setFrequency('monthly')}>Раз в месяц</Choice>
        </div>
        <div className="mt-2 flex flex-wrap gap-2">
          <Choice pressed={format === 'online'} onClick={() => setFormat('online')}>Онлайн</Choice>
          <Choice pressed={format === 'onsite'} onClick={() => setFormat('onsite')}>На площадке</Choice>
        </div>
        <label className="mt-3 block text-sm">
          <span className="text-muted">Интересы через запятую</span>
          <input value={interests} onChange={(event) => setInterests(event.target.value)} className="mt-1 h-11 w-full rounded-control border border-line bg-white px-3" />
        </label>
      </div>
      <div className="mt-6 flex flex-wrap items-center gap-3">
        <button type="button" className={primaryButton} disabled={pending} onClick={() => onSave(collect())}>
          {pending ? 'Сохраняем…' : 'Готово'}
        </button>
        {paused ? (
          <button type="button" className={quietButton} disabled={pending} onClick={onResume}>
            Возобновить участие
          </button>
        ) : (
          <button type="button" className={quietButton} disabled={pending} onClick={onPause}>
            Приостановить участие
          </button>
        )}
      </div>
    </>
  )
}

function Rules({ onBack }: { onBack: () => void }) {
  return (
    <>
      <h1 className="text-3xl font-bold tracking-tight text-navy">Правила механики</h1>
      <p className="mt-3 text-sm leading-relaxed text-muted">
        Подбор идёт среди коллег из разных подразделений с одним форматом встречи.
      </p>
      <div className="mt-5 rounded-card bg-brand-soft px-4 py-4 text-sm leading-relaxed">
        Подбор включается только по кнопке «Участвовать». Имя и подразделение видны только предложенному коллеге.
      </div>
      <div className="mt-3 rounded-card bg-waiting px-4 py-4 text-sm leading-relaxed">
        Одна активная пара. Время предлагает кто-то один, встреча отмечается после этого времени. Период можно пропустить или поставить участие на паузу.
      </div>
      <button type="button" className={`${textButton} mt-6`} onClick={onBack}>
        Назад
      </button>
    </>
  )
}

function PartnerCard({ pair }: { pair: CoffeePair }) {
  return (
    <div className="mt-5 flex items-center gap-3 rounded-card bg-waiting px-4 py-4">
      <span className="grid size-11 shrink-0 place-items-center rounded-full bg-[#F3E6D4] text-sm font-medium text-[#8A5A2A]">
        {initials(pair.partner.fio)}
      </span>
      <span>
        <span className="block font-bold">{pair.partner.fio}</span>
        {pair.partner.department ? <span className="mt-0.5 block text-sm text-muted">{pair.partner.department}</span> : null}
        {pair.partner.interests.length > 0 ? (
          <span className="mt-1 block text-xs text-muted">{pair.partner.interests.join(', ')}</span>
        ) : null}
      </span>
    </div>
  )
}

function Choice({ pressed, onClick, children }: { pressed: boolean; onClick: () => void; children: string }) {
  return (
    <button
      type="button"
      aria-pressed={pressed}
      onClick={onClick}
      className={['h-9 rounded-full px-3 text-sm', pressed ? 'bg-brand text-white' : 'bg-white text-ink'].join(' ')}
    >
      {children}
    </button>
  )
}

function initials(fio: string) {
  return fio
    .split(' ')
    .filter(Boolean)
    .slice(0, 2)
    .map((part) => part[0])
    .join('')
    .toUpperCase()
}

function frequencyShort(frequency: string) {
  return frequency === 'biweekly' ? 'в две недели' : 'в месяц'
}

function formatLabel(format: string) {
  return format === 'onsite' ? 'На площадке' : 'Онлайн'
}

function formatMeeting(value: string) {
  const date = new Date(value)
  const day = date.toLocaleDateString('ru-RU', { weekday: 'long', day: 'numeric', month: 'long' })
  const time = date.toLocaleTimeString('ru-RU', { hour: '2-digit', minute: '2-digit' })
  return `${day.charAt(0).toUpperCase()}${day.slice(1)}, ${time}`
}
