import { Link, useLocation, useNavigate } from 'react-router'
import { Bell, ChevronDown } from 'lucide-react'
import ruta from '@/shared/assets/ruta.png'
import { desktopNav, isNavActive } from '@/shared/config/navigation.ts'
import { routes } from '@/shared/config/routes.ts'
import { BrandMark } from '@/shared/ui/brand-mark/BrandMark.tsx'
import { useAssistant } from '@/features/assistant/model.ts'
import { useSession } from '@/features/session/model.ts'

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

  return (
    <header
      className={[
        'sticky top-0 border-b border-line/80 bg-white pt-[env(safe-area-inset-top)]',
        assistantHighlighted ? 'z-50' : 'z-40',
      ].join(' ')}
    >
      <div className="mx-auto flex h-16 max-w-[1200px] items-center gap-6 px-5 xl:pr-[var(--dock,12rem)]">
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
                  active ? 'text-brand' : 'text-ink hover:bg-canvas',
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
          <button
            type="button"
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
              'inline-flex h-10 items-center gap-2 rounded-full bg-[#EEF3FF] pr-4 pl-1.5 text-sm font-medium text-ink',
              assistantHighlighted ? 'ring-2 ring-brand ring-offset-2' : assistantVisible ? 'ring-2 ring-[#C9D4F5]' : '',
            ].join(' ')}
          >
            <img src={ruta} alt="" className="size-7 object-contain" />
            Помощник
          </button>
          <button
            type="button"
            aria-label="Уведомления"
            className="relative grid size-10 place-items-center rounded-full text-ink hover:bg-canvas"
          >
            <Bell className="size-[18px]" strokeWidth={1.75} />
            {unread > 0 ? (
              <span className="absolute top-2 right-2 size-2 rounded-full bg-alert" />
            ) : null}
          </button>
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
