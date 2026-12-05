import { create } from 'zustand'
import { ApiError, setToken, setUnauthorizedHandler } from '@/shared/api/client.ts'
import { login as loginRequest, logout as logoutRequest, me as meRequest, notifications, tickets } from '@/shared/api/portal.ts'
import type { Me } from '@/shared/api/types.ts'

type SessionState = {
  status: 'loading' | 'anonymous' | 'ready'
  me: Me | null
  activeTickets: number
  unread: number
  onboardingStep: number | null
  setOnboardingStep: (step: number | null) => void
  setMe: (me: Me) => void
  bootstrap: () => Promise<void>
  login: (adLogin: string) => Promise<void>
  logout: () => Promise<void>
  refreshCounts: () => Promise<void>
}

export const useSession = create<SessionState>((set, get) => ({
  status: 'loading',
  me: null,
  activeTickets: 0,
  unread: 0,
  onboardingStep: null,
  setOnboardingStep: (onboardingStep) => set({ onboardingStep }),
  setMe: (me) => set({ me }),
  bootstrap: async () => {
    try {
      const me = await meRequest()
      set({ status: 'ready', me })
      void get().refreshCounts()
    } catch (error) {
      if (error instanceof ApiError && error.status === 401) return
      set({ status: 'anonymous', me: null })
    }
  },
  login: async (adLogin) => {
    const result = await loginRequest(adLogin)
    setToken(result.token)
    const me = await meRequest()
    set({ status: 'ready', me, onboardingStep: null })
    void get().refreshCounts()
  },
  logout: async () => {
    try {
      await logoutRequest()
    } catch {
      // Cookie may already be gone. The local session still has to close.
    }
    setToken(null)
    set({ status: 'anonymous', me: null, activeTickets: 0, unread: 0, onboardingStep: null })
  },
  refreshCounts: async () => {
    if (get().status !== 'ready') return
    try {
      const [active, notes] = await Promise.all([tickets('active', 1), notifications(1)])
      set({ activeTickets: active.total, unread: notes.unread })
    } catch {
      // The badge can stay stale for one poll. The next request will refresh it.
    }
  },
}))

setUnauthorizedHandler(() => {
  useSession.setState({ status: 'anonymous', me: null, activeTickets: 0, unread: 0, onboardingStep: null })
})

export function givenName(fio: string) {
  const parts = fio.split(' ').filter(Boolean)
  return parts[1] ?? parts[0] ?? fio
}
