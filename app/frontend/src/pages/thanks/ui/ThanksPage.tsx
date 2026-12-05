import { grainsAccount } from '@/shared/mocks/index.ts'
import { PageStub } from '@/shared/ui/page-stub/PageStub.tsx'

export function ThanksPage() {
  return (
    <PageStub
      eyebrow={grainsAccount.programName}
      title="Признание"
      note={`Благодарность коллеге, очередь HR, лента и магазин. Валюта программы — ${grainsAccount.currency}.`}
    />
  )
}
