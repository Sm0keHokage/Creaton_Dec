import { Link, useLocation } from 'react-router'
import { isNavActive, mobileTabs } from '@/shared/config/navigation.ts'
import { NavIcon } from '@/shared/ui/nav-icon/NavIcon.tsx'

export function TabBar() {
  const location = useLocation()

  return (
    <nav
      aria-label="Разделы"
      className="fixed inset-x-0 bottom-0 z-40 border-t border-line bg-white pb-[env(safe-area-inset-bottom)] xl:hidden"
    >
      <ul className="grid h-16 grid-cols-5">
        {mobileTabs.map((item) => {
          const active = isNavActive(location.pathname, item)
          return (
            <li key={item.to}>
              <Link
                to={item.to}
                aria-current={active ? 'page' : undefined}
                className={[
                  'flex h-16 flex-col items-center justify-center gap-1 text-xs font-medium',
                  active ? 'text-brand' : 'text-muted',
                ].join(' ')}
              >
                <NavIcon name={item.icon} className="size-5" />
                {item.label}
              </Link>
            </li>
          )
        })}
      </ul>
    </nav>
  )
}
