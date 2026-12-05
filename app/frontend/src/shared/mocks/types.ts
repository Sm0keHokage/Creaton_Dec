export type PersonaRole = 'finance' | 'employee' | 'newcomer' | 'manager' | 'hr'

export type Persona = {
  id: string
  firstName: string
  lastName: string
  fullName: string
  role: PersonaRole
  roleLabel: string
  department: string
  businessUnit: string
  site: string
  phone: string
  tenureMonths: number
  isNewcomer: boolean
  grains: number
  favoriteServiceIds: string[]
  frequentServiceIds: string[]
}

export type FieldKind =
  | 'text'
  | 'textarea'
  | 'select'
  | 'date'
  | 'number'
  | 'phone'
  | 'file'

export type FormField = {
  id: string
  label: string
  kind: FieldKind
  required: boolean
  source?: 'profile'
  placeholder?: string
  options?: string[]
  defaultValue?: string
  hint?: string
}

export type ServiceKind = 'broken' | 'new' | 'access' | 'certificate'

export type ServiceCategory = {
  id: string
  title: string
  summary: string
  requests2025: number
}

export type Service = {
  id: string
  title: string
  categoryId: string
  summary: string
  aliases: string[]
  examples: string[]
  sla: string
  slaDays: number
  popularity: number
  kind: ServiceKind
  oftenOrdered?: boolean
  highlightFor?: 'finance'
  fromNewBusinessUnit?: boolean
  externalSystem?: string
  fields: FormField[]
}

export type TicketStatus =
  | 'waiting_data'
  | 'assigned'
  | 'in_progress'
  | 'approval'
  | 'done'

export type TicketStepState = 'done' | 'current' | 'upcoming'

export type Ticket = {
  id: string
  personaId: string
  number: string
  serviceId: string
  title: string
  status: TicketStatus
  updatedAt: string
  sla: string
  assignee?: string
  summary: string
  detail: string
  stageLabel: string
  stageIndex: number
  stageTotal: number
  fields: Record<string, string>
  steps?: { label: string; state: TicketStepState }[]
}

export type Clarification = {
  query: string
  prompt: string
  options: { id: string; label: string; serviceId: string }[]
}
