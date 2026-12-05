import { useEffect, useRef, useState } from 'react'
import { useLocation, useNavigate } from 'react-router'
import { ArrowUp, Headphones, History, Lightbulb, MoreHorizontal, Paperclip, RotateCcw, Volume2, VolumeX, X } from 'lucide-react'
import ruta from '@/shared/assets/ruta.png'
import { routes } from '@/shared/config/routes.ts'
import { useAssistant } from '@/features/assistant/model.ts'
import { useSession } from '@/features/session/model.ts'
import { ChatTranscript } from './ChatTranscript.tsx'

function useDesktop() {
  const query = '(min-width: 1280px)'
  const [desktop, setDesktop] = useState(() => window.matchMedia(query).matches)
  useEffect(() => {
    const media = window.matchMedia(query)
    const onChange = () => setDesktop(media.matches)
    media.addEventListener('change', onChange)
    return () => media.removeEventListener('change', onChange)
  }, [])
  return desktop
}

export function AssistantPanel() {
  const location = useLocation()
  const navigate = useNavigate()
  const desktop = useDesktop()
  const userId = useSession((state) => state.me?.id ?? null)
  const ensure = useAssistant((state) => state.ensure)
  const open = useAssistant((state) => state.open)
  const busy = useAssistant((state) => state.busy)
  const messages = useAssistant((state) => state.messages)
  const menuOpen = useAssistant((state) => state.menuOpen)
  const sound = useAssistant((state) => state.sound)
  const setOpen = useAssistant((state) => state.setOpen)
  const setMenuOpen = useAssistant((state) => state.setMenuOpen)
  const toggleSound = useAssistant((state) => state.toggleSound)
  const send = useAssistant((state) => state.send)
  const note = useAssistant((state) => state.note)
  const restart = useAssistant((state) => state.restart)
  const showHistory = useAssistant((state) => state.showHistory)
  const attach = useAssistant((state) => state.attach)
  const [draft, setDraft] = useState('')
  const scroller = useRef<HTMLDivElement>(null)
  const input = useRef<HTMLInputElement>(null)
  const file = useRef<HTMLInputElement>(null)
  const routeOpen = location.pathname === routes.assistant
  const visible = open || routeOpen

  useEffect(() => {
    if (userId) void ensure(userId)
  }, [userId, ensure])

  function close() {
    setOpen(false)
    if (location.pathname === routes.assistant) navigate(routes.home)
  }

  function keepOrLeave() {
    if (window.matchMedia('(min-width: 1280px)').matches) setOpen(true)
    else setOpen(false)
  }

  function onSend(value: string, label?: string) {
    if (value.startsWith('open:')) {
      const url = value.slice('open:'.length)
      if (url.startsWith('/')) {
        keepOrLeave()
        navigate(url, { state: { fields: useAssistant.getState().draft?.values } })
      }
      return
    }
    if (value === 'action:edit') {
      const serviceId = useAssistant.getState().draft?.service.id
      if (serviceId) {
        keepOrLeave()
        navigate(`/services/${serviceId}`)
      }
      return
    }
    void send(value, label)
  }

  useEffect(() => {
    if (!visible || desktop) return
    const previous = document.body.style.overflow
    document.body.style.overflow = 'hidden'
    return () => {
      document.body.style.overflow = previous
    }
  }, [visible, desktop])

  useEffect(() => {
    if (!visible) return
    input.current?.focus()
  }, [visible])

  useEffect(() => {
    const node = scroller.current
    if (!node) return
    const hasUser = messages.some((item) => item.type === 'user')
    node.scrollTop = hasUser ? node.scrollHeight : 0
  }, [messages, visible])

  useEffect(() => {
    if (!visible) return
    function onKey(event: KeyboardEvent) {
      if (event.key !== 'Escape') return
      if (useAssistant.getState().menuOpen) {
        setMenuOpen(false)
        return
      }
      setOpen(false)
      if (location.pathname === routes.assistant) navigate(routes.home)
    }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [visible, location.pathname, navigate, setMenuOpen, setOpen])

  if (!visible) return null

  return (
    <section
      role="dialog"
      aria-modal={desktop ? undefined : true}
      aria-labelledby="ruta-title"
      className="fixed inset-0 z-[70] flex flex-col bg-[#F3F5FB] xl:inset-auto xl:right-5 xl:bottom-5 xl:h-[min(40rem,calc(100dvh-6rem))] xl:w-[400px] xl:overflow-hidden xl:rounded-[28px] xl:border xl:border-[#E3E8F2] xl:shadow-[0_24px_64px_rgb(15_35_80/28%)]"
    >
      <header className="relative flex shrink-0 items-center gap-2 border-b border-[#E6EAF2] bg-white px-3 py-2.5 pt-[max(0.625rem,env(safe-area-inset-top))]">
        <img src={ruta} alt="" className="size-10 object-contain" />
        <div className="min-w-0">
          <h2 id="ruta-title" className="text-sm font-medium text-ink">Рута</h2>
          <p className="text-xs text-muted">ИИ-помощник</p>
        </div>
        <button
          type="button"
          onClick={() => onSend('action:operator', 'Позвать специалиста')}
          className="ml-auto inline-flex h-8 items-center gap-1.5 rounded-full border border-brand/25 px-2.5 text-xs font-medium text-assistant hover:bg-[var(--color-brand-soft)]"
        >
          <Headphones className="size-3.5" aria-hidden="true" />
          Специалист
        </button>
        <button
          type="button"
          aria-label="Меню диалога"
          aria-expanded={menuOpen}
          onClick={() => setMenuOpen(!menuOpen)}
          className="grid size-10 place-items-center rounded-full text-ink hover:bg-[#F3F5FB]"
        >
          <MoreHorizontal className="size-5" aria-hidden="true" />
        </button>
        <button type="button" aria-label="Закрыть помощника" onClick={close} className="grid size-10 place-items-center rounded-full text-ink hover:bg-[#F3F5FB]">
          <X className="size-5" aria-hidden="true" />
        </button>
        {menuOpen ? (
          <div className="absolute top-full right-3 z-10 mt-1 w-60 rounded-2xl border border-[#E6EAF2] bg-white p-1 shadow-[0_16px_40px_rgb(15_35_80/16%)]">
            <button type="button" role="switch" aria-checked={sound} onClick={toggleSound} className="flex w-full items-center gap-2 rounded-xl px-3 py-2.5 text-left text-sm hover:bg-[var(--color-brand-soft)]">
              {sound ? <Volume2 className="size-4 text-assistant" /> : <VolumeX className="size-4 text-muted" />}
              Звук уведомлений
              <span className={['ml-auto h-5 w-9 rounded-full p-0.5', sound ? 'bg-assistant' : 'bg-[#D5DBE8]'].join(' ')}>
                <span className={['block size-4 rounded-full bg-white transition-transform', sound ? 'translate-x-4' : ''].join(' ')} />
              </span>
            </button>
            <button type="button" onClick={showHistory} className="flex w-full items-center gap-2 rounded-xl px-3 py-2.5 text-left text-sm hover:bg-[var(--color-brand-soft)]">
              <History className="size-4 text-assistant" aria-hidden="true" />
              История диалогов
            </button>
            <button type="button" onClick={() => onSend('Хочу предложить идею', 'Предложить идею')} className="flex w-full items-center gap-2 rounded-xl px-3 py-2.5 text-left text-sm hover:bg-[var(--color-brand-soft)]">
              <Lightbulb className="size-4 text-assistant" aria-hidden="true" />
              Предложить идею
            </button>
            <button type="button" onClick={restart} className="flex w-full items-center gap-2 rounded-xl px-3 py-2.5 text-left text-sm hover:bg-[var(--color-brand-soft)]">
              <RotateCcw className="size-4 text-assistant" aria-hidden="true" />
              Начать заново
            </button>
          </div>
        ) : null}
      </header>
      <div ref={scroller} className="min-h-0 flex-1 overflow-y-auto" aria-live="polite">
        <ChatTranscript messages={messages} onSend={onSend} onRate={() => undefined} onNote={note} onOpenPage={keepOrLeave} />
        {busy ? <p className="px-4 pb-3 text-sm text-muted">Рута печатает…</p> : null}
      </div>
      <form
        className="flex shrink-0 items-center gap-1 border-t border-[#E6EAF2] bg-white px-2 py-2 pb-[max(0.5rem,env(safe-area-inset-bottom))]"
        onSubmit={(event) => {
          event.preventDefault()
          if (busy) return
          onSend(draft)
          setDraft('')
        }}
      >
        <input
          ref={file}
          type="file"
          tabIndex={-1}
          aria-hidden="true"
          className="sr-only"
          onChange={(event) => {
            const picked = event.target.files?.[0]
            event.target.value = ''
            if (!picked) return
            void attach({ name: picked.name, size: picked.size, file: picked })
          }}
        />
        <button type="button" aria-label="Прикрепить файл" onClick={() => file.current?.click()} className="grid size-10 shrink-0 place-items-center rounded-full text-muted hover:bg-[#F3F5FB] hover:text-ink">
          <Paperclip className="size-5" aria-hidden="true" />
        </button>
        <input
          ref={input}
          value={draft}
          onChange={(event) => setDraft(event.target.value)}
          placeholder="Опишите вопрос своими словами"
          aria-label="Сообщение Руте"
          className="h-10 min-w-0 flex-1 rounded-control bg-transparent text-base outline-none placeholder:text-muted xl:text-sm"
        />
        <button
          type="submit"
          aria-label="Отправить"
          disabled={busy || draft.trim().length === 0}
          className="grid size-10 shrink-0 place-items-center rounded-full bg-assistant text-white disabled:bg-brand/30"
        >
          <ArrowUp className="size-5" aria-hidden="true" />
        </button>
      </form>
    </section>
  )
}
