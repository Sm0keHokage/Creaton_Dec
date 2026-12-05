import { useLocation } from 'react-router'
import ruta from '@/shared/assets/ruta.png'
import { routes } from '@/shared/config/routes.ts'
import { useAssistant } from '@/features/assistant/model.ts'

export function AssistantLauncher() {
  const location = useLocation()
  const open = useAssistant((state) => state.open)
  const setOpen = useAssistant((state) => state.setOpen)
  const visible = open || location.pathname === routes.assistant

  // На главной помощник уже есть в шапке: плавающая кнопка перекрывает карточку новостей.
  if (visible || location.pathname === routes.home) return null

  return (
    <button
      type="button"
      onClick={() => setOpen(true)}
      className="fixed right-5 bottom-8 z-30 hidden max-w-[220px] items-center gap-2 rounded-full bg-white py-2 pr-4 pl-2 text-left shadow-card xl:flex"
    >
      <img src={ruta} alt="" className="size-11 object-contain" />
      <span>
        <span className="block text-sm font-medium text-ink">Помощник</span>
        <span className="block text-xs text-muted">Спросите своими словами</span>
      </span>
    </button>
  )
}
