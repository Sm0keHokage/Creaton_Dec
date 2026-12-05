import { useEffect, useRef, useState } from 'react'
import { Link, useLocation, useNavigate } from 'react-router'
import { Bell, CheckCheck, ChevronDown, Sprout } from 'lucide-react'
import ruta from '@/shared/assets/ruta.png'
import { notifications, readAllNotifications, readNotification } from '@/shared/api/portal.ts'
import type { NotificationItem } from '@/shared/api/types.ts'
import { desktopNav, isNavActive } from '@/shared/config/navigation.ts'
import { routes } from '@/shared/config/routes.ts'
import { BrandMark } from '@/shared/ui/brand-mark/BrandMark.tsx'
import { useAssistant } from '@/features/assistant/model.ts'
import { useSession } from '@/features/session/model.ts'

function grainsLabel(count: number) {
  const mod10 = count % 10
  const mod100 = count % 100
  if (mod10 === 1 && mod100 !== 11) return `${count} гранула`
  if (mod10 >= 2 && mod10 <= 4 && (mod100 < 12 || mod100 > 14)) return `${count} гранулы`
  return `${count} гранул`
}

export function AppHeader() {
  const location = useLocation()
  const me = useSession((state) => state.me)
  const activeTickets = useSession((state) => state.activeTickets)
  const unread = useSession((state) => state.unread)
  const logout = useSession((state) => state.logout)
  const onboardingStep = useSession((state) => state.onboardingStep)
  const parts = (me?.fio ?? '').split(' ').filter(Boolean)
  const initials = parts.slice(0, 2).map((part) => part[0] ?? '').join('')
  const nav = desktopNav.filter((item) => item.to !== routes.thanks || me?.modules.recognition)
  const navigate = useNavigate()
  const assistantOpen = useAssistant((state) => state.open)
  const setAssistantOpen = useAssistant((state) => state.setOpen)
  const assistantVisible = assistantOpen || location.pathname === routes.assistant
  const assistantHighlighted = onboardingStep === 2
  const [notesOpen, setNotesOpen] = useState(false)
  const [notes, setNotes] = useState<NotificationItem[] | null>(null)
  const [notesError, setNotesError] = useState<string | null>(null)
  const notesRef = useRef<HTMLDivElement>(null)

  useEffect(() => {
    if (!notesOpen) return
    const close = (event: MouseEvent) => {
      if (!notesRef.current?.contains(event.target as Node)) setNotesOpen(false)
    }
    const escape = (event: KeyboardEvent) => {
      if (event.key === 'Escape') setNotesOpen(false)
    }
    document.addEventListener('mousedown', close)
    document.addEventListener('keydown', escape)
    return () => {
      document.removeEventListener('mousedown', close)
      document.removeEventListener('keydown', escape)
    }
  }, [notesOpen])

  async function loadNotes() {
    setNotesError(null)
    try {
      const page = await notifications(20)
      setNotes(page.items)
    } catch {
      setNotesError('Не получилось загрузить уведомления.')
    }
  }

  function toggleNotes() {
    const next = !notesOpen
    setNotesOpen(next)
    if (next) void loadNotes()
  }

  async function openNote(item: NotificationItem) {
    setNotes((current) =>
      current?.map((note) => (note.id === item.id ? { ...note, is_read: true } : note)) ?? current,
    )
    setNotesOpen(false)
    try {
      if (!item.is_read) await readNotification(item.id)
      void useSession.getState().refreshCounts()
    } catch {
      // Уведомление всё равно открываем: отметка прочтения не должна блокировать переход
    }
    if (item.payload?.url) navigate(item.payload.url)
    else if (item.payload?.ticket_id) navigate(routes.ticket(String(item.payload.ticket_id)))
  }

  async function markAllRead() {
    try {
      await readAllNotifications()
      setNotes((current) => current?.map((note) => ({ ...note, is_read: true })) ?? current)
      void useSession.getState().refreshCounts()
    } catch {
      setNotesError('Не получилось отметить уведомления прочитанными.')
    }
  }

  return (
    <header
      className={[
        'sticky top-0 border-b border-line/80 bg-white pt-[env(safe-area-inset-top)]',
        assistantHighlighted ? 'z-50' : 'z-40',
      ].join(' ')}
    >
      <div className="mx-auto flex h-20 max-w-[1344px] items-center gap-6 px-6 xl:pr-[var(--dock,12rem)]">
        <BrandMark />

        <nav className="hidden items-center gap-1 xl:flex" aria-label="Разделы портала">
          {nav.map((item) => {
            const active = isNavActive(location.pathname, item)
            const badge = item.to === routes.tickets ? activeTickets : 0
            return (
              <Link
                key={item.to}
                to={item.to}
                aria-current={active ? 'page' : undefined}
                className={[
                  'inline-flex h-10 items-center gap-2 rounded-control px-3 text-sm font-medium whitespace-nowrap',
                  active ? 'bg-brand-soft text-brand' : 'text-ink hover:bg-canvas',
                ].join(' ')}
              >
                {item.label}
                {badge > 0 ? (
                  <span className="grid size-5 place-items-center rounded-full bg-brand text-[11px] font-medium text-white">
                    {badge}
                  </span>
                ) : null}
              </Link>
            )
          })}
        </nav>

        <div className="ml-auto hidden items-center gap-2 xl:flex">
          {me?.balance != null ? (
            <Link
              to={routes.grains}
              className="inline-flex h-10 items-center gap-1.5 rounded-full bg-brand-soft px-3 text-sm font-medium text-brand"
            >
              <Sprout className="size-4" aria-hidden="true" />
              {grainsLabel(me.balance)}
            </Link>
          ) : null}
          <button
            type="button"
            id="onboarding-assistant"
            aria-expanded={assistantVisible}
            onClick={() => {
              if (assistantVisible) {
                setAssistantOpen(false)
                if (location.pathname === routes.assistant) navigate(routes.home)
                return
              }
              setAssistantOpen(true)
            }}
            className={[
              'inline-flex h-12 items-center gap-2 rounded-full bg-[#E9F0FF] pr-5 pl-1.5 text-sm font-medium text-[#1E3A8A]',
              assistantHighlighted ? 'ring-4 ring-white' : assistantVisible ? 'ring-2 ring-[#C9D4F5]' : '',
            ].join(' ')}
          >
            <img src={ruta} alt="" className="size-9 object-contain" />
            ИИ-помощник
          </button>
          <div className="relative" ref={notesRef}>
            <button
              type="button"
              aria-label="Уведомления"
              aria-expanded={notesOpen}
              aria-haspopup="menu"
              onClick={toggleNotes}
              className="relative grid size-10 place-items-center rounded-full text-ink hover:bg-canvas"
            >
              <Bell className="size-[18px]" strokeWidth={1.75} />
              {unread > 0 ? (
                <span className="absolute top-2 right-2 size-2 rounded-full bg-alert" />
              ) : null}
            </button>
            {notesOpen ? (
              <div
                role="menu"
                className="absolute top-full right-0 z-50 mt-2 w-[360px] overflow-hidden rounded-2xl border border-line bg-white shadow-[0_18px_50px_rgb(15_35_80/18%)]"
              >
                <div className="flex items-center justify-between border-b border-line px-4 py-3">
                  <p className="text-sm font-semibold">Уведомления</p>
                  {unread > 0 ? (
                    <button
                      type="button"
                      onClick={() => void markAllRead()}
                      className="inline-flex items-center gap-1 text-xs font-medium text-brand"
                    >
                      <CheckCheck className="size-3.5" /> Прочитать все
                    </button>
                  ) : null}
                </div>
                {notesError ? <p className="px-4 py-3 text-sm text-danger">{notesError}</p> : null}
                {notes === null && !notesError ? (
                  <p className="px-4 py-4 text-sm text-muted">Загружаем уведомления…</p>
                ) : null}
                {notes && notes.length === 0 ? (
                  <p className="px-4 py-5 text-sm text-muted">Пока нет уведомлений.</p>
                ) : null}
                {notes && notes.length > 0 ? (
                  <ul className="max-h-[420px] overflow-y-auto">
                    {notes.map((note) => (
                      <li key={note.id}>
                        <button
                          type="button"
                          role="menuitem"
                          onClick={() => void openNote(note)}
                          className="flex w-full items-start gap-3 border-b border-line/70 px-4 py-3 text-left last:border-b-0 hover:bg-canvas"
                        >
                          <span
                            className={`mt-1.5 size-2 shrink-0 rounded-full ${note.is_read ? 'bg-line' : 'bg-alert'}`}
                          />
                          <span className="min-w-0 flex-1">
                            <span className="block text-sm font-medium">{note.title}</span>
                            {note.body ? <span className="mt-0.5 block text-xs leading-snug text-muted">{note.body}</span> : null}
                            <span className="mt-1 block text-[11px] text-muted">
                              {new Date(note.created_at).toLocaleString('ru-RU', {
                                day: 'numeric',
                                month: 'short',
                                hour: '2-digit',
                                minute: '2-digit',
                              })}
                            </span>
                          </span>
                        </button>
                      </li>
                    ))}
                  </ul>
                ) : null}
              </div>
            ) : null}
          </div>
          <Link
            to={routes.profile}
            className="inline-flex h-10 items-center gap-2 rounded-full pr-1 pl-1 hover:bg-canvas"
          >
            <span className="grid size-8 place-items-center rounded-full bg-brand-soft text-xs font-medium text-brand">
              {initials}
            </span>
            <span className="text-sm font-medium whitespace-nowrap">{me?.fio}</span>
            <ChevronDown className="size-4 text-muted" aria-hidden="true" />
          </Link>
          <button type="button" onClick={() => void logout()} className="h-10 rounded-control px-3 text-sm text-muted hover:bg-canvas hover:text-ink">
            Выйти
          </button>
        </div>
      </div>
    </header>
  )
}
