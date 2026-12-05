import {
  AlertTriangle,
  Calculator,
  Coffee,
  FileText,
  KeyRound,
  Laptop,
  Mail,
  Settings,
  Sun,
  User,
  type LucideIcon,
} from 'lucide-react'

const categoryIcons: Record<string, LucideIcon> = {
  access: KeyRound,
  finance: Calculator,
  tech: Laptop,
  hr: FileText,
  account: User,
  broken: AlertTriangle,
  systems: Settings,
  vacation: Sun,
  mail: Mail,
  office: Coffee,
}

export function CategoryGlyph({ id, className }: { id: string; className?: string }) {
  const Icon = categoryIcons[id] ?? KeyRound
  return <Icon className={className} strokeWidth={1.75} aria-hidden="true" />
}
