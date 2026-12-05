import { useEffect } from 'react'
import { useNavigate } from 'react-router'
import { useAssistant } from '@/features/assistant/model.ts'
import { routes } from '@/shared/config/routes.ts'

export function AssistantPage() {
  const navigate = useNavigate()
  const setOpen = useAssistant((state) => state.setOpen)

  useEffect(() => {
    const media = window.matchMedia('(min-width: 1280px)')
    function leaveRoute() {
      if (!media.matches) return
      setOpen(true)
      navigate(routes.home, { replace: true })
    }
    leaveRoute()
    media.addEventListener('change', leaveRoute)
    return () => media.removeEventListener('change', leaveRoute)
  }, [navigate, setOpen])

  return null
}
