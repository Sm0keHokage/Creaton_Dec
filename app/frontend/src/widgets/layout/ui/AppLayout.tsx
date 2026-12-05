import { useEffect, useState, type CSSProperties } from 'react'
import { Navigate, Outlet, useLocation } from 'react-router'
import { useAssistant } from '@/features/assistant/model.ts'
import { useSession } from '@/features/session/model.ts'
import { routes } from '@/shared/config/routes.ts'
import { LoginPage } from '@/pages/login/index.ts'
import { AssistantPanel } from '@/widgets/assistant-panel/index.ts'
import { AppHeader } from '@/widgets/header/ui/AppHeader.tsx'
import { TabBar } from '@/widgets/tab-bar/ui/TabBar.tsx'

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

export function AppLayout() {
  const location = useLocation()
  const desktop = useDesktop()
  const status = useSession((state) => state.status)
  const bootstrap = useSession((state) => state.bootstrap)
  const refreshCounts = useSession((state) => state.refreshCounts)
  const assistantOpen = useAssistant((state) => state.open)
  const assistantVisible = assistantOpen || location.pathname === routes.assistant
  const lockPage = assistantVisible && !desktop
  const dock = '12rem'

  useEffect(() => {
    void bootstrap()
  }, [bootstrap])

  useEffect(() => {
    if (status !== 'ready') return
    const timer = window.setInterval(() => void refreshCounts(), 45_000)
    return () => window.clearInterval(timer)
  }, [status, refreshCounts])

  if (status === 'loading') {
    return (
      <div className="grid min-h-dvh place-items-center bg-canvas text-sm text-muted">Загружаем портал…</div>
    )
  }

  if (status === 'anonymous') return <LoginPage />

  // Вход живёт вне маршрутов: после него прямой адрес /login не должен показывать 404
  if (location.pathname === '/login') return <Navigate to={routes.home} replace />

  return (
    <div className="min-h-dvh bg-canvas text-ink" style={{ '--dock': dock } as CSSProperties}>
      <div inert={lockPage ? true : undefined}>
        <a
          href="#content"
          className="sr-only focus:not-sr-only focus:absolute focus:top-3 focus:left-3 focus:z-50 focus:rounded-control focus:bg-white focus:px-3 focus:py-2"
        >
          К содержанию
        </a>
        <AppHeader />
        <main id="content" className="pb-[calc(4rem+env(safe-area-inset-bottom))] xl:pb-10">
          <Outlet />
        </main>
        <TabBar />
      </div>
      <AssistantPanel />
    </div>
  )
}
