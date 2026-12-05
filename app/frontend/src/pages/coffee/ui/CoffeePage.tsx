import { coffeeOffer } from '@/shared/mocks/index.ts'
import { PageStub } from '@/shared/ui/page-stub/PageStub.tsx'

export function CoffeePage() {
  return (
    <PageStub
      eyebrow="По желанию"
      title={coffeeOffer.title}
      note="Карточка на главной свёрнута, пока сотрудник сам не включит встречи. Пара, время и вопрос «встреча состоялась?» — отдельный шаг."
    />
  )
}
