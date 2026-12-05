import { routes } from './routes.ts'

export type NavIconName =
  | 'home'
  | 'search'
  | 'tickets'
  | 'assistant'
  | 'profile'
  | 'catalog'
  | 'thanks'

export type NavItem = {
  to: string
  label: string
  icon: NavIconName
}

export const desktopNav: NavItem[] = [
  { to: routes.home, label: 'Главная', icon: 'home' },
  { to: routes.catalog, label: 'Каталог услуг', icon: 'catalog' },
  { to: routes.tickets, label: 'Мои заявки', icon: 'tickets' },
  { to: routes.thanks, label: 'Признание', icon: 'thanks' },
]

export const mobileTabs: NavItem[] = [
  { to: routes.home, label: 'Главная', icon: 'home' },
  { to: routes.search, label: 'Поиск', icon: 'search' },
  { to: routes.tickets, label: 'Заявки', icon: 'tickets' },
  { to: routes.assistant, label: 'Помощник', icon: 'assistant' },
  { to: routes.profile, label: 'Профиль', icon: 'profile' },
]

export function isNavActive(pathname: string, item: NavItem) {
  if (item.to === routes.home) return pathname === routes.home
  if (item.to === routes.catalog) {
    return pathname.startsWith('/catalog') || pathname.startsWith('/services')
  }
  if (item.to === routes.thanks) {
    return (
      pathname.startsWith('/thanks') ||
      pathname.startsWith('/feed') ||
      pathname === routes.merch
    )
  }
  if (item.to === routes.tickets) return pathname.startsWith('/tickets')
  if (item.to === routes.profile) {
    return pathname === routes.profile || pathname.startsWith('/me/')
  }
  return pathname === item.to || pathname.startsWith(`${item.to}/`)
}
