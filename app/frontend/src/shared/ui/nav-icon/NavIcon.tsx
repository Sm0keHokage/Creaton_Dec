import {
  Award,
  House,
  LayoutGrid,
  ListChecks,
  Search,
  Sparkles,
  UserRound,
  type LucideIcon,
} from 'lucide-react'
import type { NavIconName } from '@/shared/config/navigation.ts'

const icons: Record<NavIconName, LucideIcon> = {
  home: House,
  search: Search,
  tickets: ListChecks,
  assistant: Sparkles,
  profile: UserRound,
  catalog: LayoutGrid,
  thanks: Award,
}

export function NavIcon({ name, className }: { name: NavIconName; className?: string }) {
  const Icon = icons[name]
  return <Icon className={className} aria-hidden="true" strokeWidth={1.75} />
}
