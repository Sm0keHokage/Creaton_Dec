import { Link } from 'react-router'
import { routes } from '@/shared/config/routes.ts'

export function BrandMark() {
  return (
    <Link to={routes.home} className="flex shrink-0 items-center gap-2.5">
      <svg width="30" height="30" viewBox="0 0 30 30" aria-hidden="true" className="shrink-0">
        <circle cx="5" cy="5" r="3" fill="#1F3679" />
        <circle cx="15" cy="5" r="3" fill="#1F3679" />
        <circle cx="25" cy="5" r="3" fill="#A3ACB9" />
        <circle cx="5" cy="15" r="3" fill="#0C8C5C" />
        <circle cx="15" cy="15" r="3" fill="#A3ACB9" />
        <circle cx="25" cy="15" r="3" fill="#1F3679" />
        <circle cx="5" cy="25" r="3" fill="#1F3679" />
        <circle cx="15" cy="25" r="3" fill="#0C8C5C" />
        <circle cx="25" cy="25" r="3" fill="#0C8C5C" />
      </svg>
      <span className="flex flex-col">
        <span className="text-[15px] leading-none font-bold tracking-[0.06em]">
          <span className="text-[#0C8C5C]">УРАЛ</span>
          <span className="text-[#1F3679]">ХИМ</span>
        </span>
        <span className="mt-1 text-[10px] leading-none text-muted">Сервисный портал</span>
      </span>
    </Link>
  )
}
