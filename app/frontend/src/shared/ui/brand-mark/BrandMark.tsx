import { Link } from 'react-router'
import { routes } from '@/shared/config/routes.ts'

export function BrandMark() {
  return (
    <Link to={routes.home} className="flex shrink-0 flex-col">
      <span className="text-[15px] leading-none font-bold tracking-[0.06em]">
        <span className="text-[#0C8C5C]">УРАЛ</span>
        <span className="text-[#1F3679]">ХИМ</span>
      </span>
      <span className="mt-1 text-[10px] leading-none text-muted">Сервисный портал</span>
    </Link>
  )
}
