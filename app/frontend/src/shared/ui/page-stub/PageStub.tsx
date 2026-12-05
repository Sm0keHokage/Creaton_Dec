export function PageStub({
  eyebrow,
  title,
  note,
}: {
  eyebrow?: string
  title: string
  note: string
}) {
  return (
    <div className="mx-auto w-full max-w-[1200px] px-4 py-6 xl:px-8 xl:py-8">
      <section className="rounded-card bg-white p-6 shadow-card xl:p-8">
        {eyebrow ? <p className="text-sm font-medium text-brand">{eyebrow}</p> : null}
        <h1 className="text-2xl font-bold tracking-tight text-ink xl:text-[32px]">{title}</h1>
        <p className="mt-3 max-w-2xl text-base leading-relaxed text-muted">{note}</p>
      </section>
    </div>
  )
}
