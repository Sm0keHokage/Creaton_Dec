import { useState, type FormEvent } from 'react'
import { Link } from 'react-router'
import { ApiError, errorText } from '@/shared/api/client.ts'
import { createTicket, uploadAttachment } from '@/shared/api/portal.ts'
import type { FormField, ServiceDetail, TicketCreated } from '@/shared/api/types.ts'
import { routes } from '@/shared/config/routes.ts'
import { useSession } from '@/features/session/model.ts'

export function RequestForm({
  detail,
  prefill,
  repeatOfId,
  searchId,
}: {
  detail: ServiceDetail
  prefill?: Record<string, unknown>
  repeatOfId?: number
  searchId?: number
}) {
  const refreshCounts = useSession((state) => state.refreshCounts)
  const fields = detail.form.filter((field) => !field.hidden && field.type !== 'file')
  const files = detail.form.filter((field) => !field.hidden && field.type === 'file')
  const [values, setValues] = useState<Record<string, unknown>>(() => initialValues(fields, prefill))
  const [filesState, setFilesState] = useState<Record<string, { id: string; name: string } | null>>({})
  const [fieldErrors, setFieldErrors] = useState<Record<string, string>>({})
  const [error, setError] = useState<string | null>(null)
  const [pending, setPending] = useState(false)
  const [created, setCreated] = useState<TicketCreated | null>(null)

  if (detail.external_url) {
    return (
      <a href={detail.external_url} className="inline-flex h-11 items-center rounded-control bg-brand px-5 text-sm font-medium text-white hover:bg-brand-hover">
        Перейти
      </a>
    )
  }

  if (created) {
    return (
      <div className="rounded-panel bg-white p-5 shadow-card">
        <p className="text-base font-medium">{created.message}</p>
        <Link to={routes.ticket(String(created.ticket.id))} className="mt-4 inline-flex text-sm font-medium text-brand">
          Открыть заявку № {created.ticket.number ?? created.ticket.id}
        </Link>
      </div>
    )
  }

  async function submit(event: FormEvent) {
    event.preventDefault()
    setPending(true)
    setError(null)
    setFieldErrors({})
    try {
      const attachmentIds = Object.values(filesState)
        .map((file) => file?.id)
        .filter((id): id is string => Boolean(id))
      const ticket = await createTicket({
        service_id: detail.id,
        fields: values,
        attachment_ids: attachmentIds,
        search_id: searchId,
        repeat_of_id: repeatOfId,
      })
      setCreated(ticket)
      void refreshCounts()
    } catch (reason) {
      if (reason instanceof ApiError && reason.fieldErrors) setFieldErrors(reason.fieldErrors)
      setError(errorText(reason))
    } finally {
      setPending(false)
    }
  }

  return (
    <form onSubmit={(event) => void submit(event)} className="flex flex-col gap-4 rounded-panel bg-white p-5 shadow-card">
      {fields.map((field) => (
        <label key={field.name} className="flex flex-col gap-1.5 text-sm">
          <span className="font-medium">
            {field.label}
            {field.required ? <span className="text-danger"> *</span> : null}
          </span>
          <FieldControl
            field={field}
            value={values[field.name]}
            onChange={(value) => setValues((current) => ({ ...current, [field.name]: value }))}
          />
          {fieldErrors[field.name] ? <span className="text-xs text-danger">{fieldErrors[field.name]}</span> : null}
        </label>
      ))}
      {files.map((field) => (
        <label key={field.name} className="flex flex-col gap-1.5 text-sm">
          <span className="font-medium">{field.label}</span>
          <input
            type="file"
            onChange={(event) => {
              const picked = event.target.files?.[0]
              event.target.value = ''
              if (!picked) return
              void uploadAttachment(picked)
                .then((uploaded) => setFilesState((current) => ({ ...current, [field.name]: { id: uploaded.id, name: uploaded.filename } })))
                .catch((reason: unknown) => setError(errorText(reason)))
            }}
          />
          {filesState[field.name] ? <span className="text-xs text-muted">{filesState[field.name]?.name}</span> : null}
        </label>
      ))}
      {error ? <p className="text-sm text-danger">{error}</p> : null}
      <button type="submit" disabled={pending} className="h-11 self-start rounded-control bg-brand px-5 text-sm font-medium text-white hover:bg-brand-hover disabled:opacity-60">
        {pending ? 'Отправляем…' : 'Отправить заявку'}
      </button>
    </form>
  )
}

function initialValues(fields: FormField[], prefill?: Record<string, unknown>) {
  const values: Record<string, unknown> = {}
  for (const field of fields) {
    const raw = prefill?.[field.name] ?? field.value ?? field.default ?? ''
    values[field.name] = field.type === 'checkbox' ? Boolean(raw) : raw == null ? '' : String(raw)
  }
  return values
}

function FieldControl({ field, value, onChange }: { field: FormField; value: unknown; onChange: (value: unknown) => void }) {
  const common = 'rounded-control border border-line bg-white px-3 py-2 text-sm outline-none focus:border-brand'
  if (field.type === 'textarea') {
    return <textarea value={String(value ?? '')} required={field.required} placeholder={field.placeholder ?? undefined} onChange={(event) => onChange(event.target.value)} rows={4} className={common} />
  }
  if (field.type === 'select' && field.options) {
    return (
      <select value={String(value ?? '')} required={field.required} onChange={(event) => onChange(event.target.value)} className={common}>
        <option value="">Выберите</option>
        {field.options.map((option) => (
          <option key={option} value={option}>
            {option}
          </option>
        ))}
      </select>
    )
  }
  if (field.type === 'checkbox') {
    return (
      <input
        type="checkbox"
        checked={Boolean(value)}
        onChange={(event) => onChange(event.target.checked)}
        className="size-4"
      />
    )
  }
  const inputType = field.type === 'date' ? 'date' : field.type === 'number' ? 'number' : 'text'
  return (
    <input
      type={inputType}
      value={String(value ?? '')}
      required={field.required}
      placeholder={field.placeholder ?? undefined}
      onChange={(event) => onChange(event.target.value)}
      className={common}
    />
  )
}
