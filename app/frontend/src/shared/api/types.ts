export type DemoPersona = {
  ad_login: string
  fio: string
  title: string
  description: string
  department: string | null
}

export type Modules = {
  recognition: boolean
  coffee: boolean
}

export type Me = {
  id: number
  ad_login: string
  fio: string
  email: string | null
  phone: string | null
  position: string | null
  department: { id: number; name: string; is_finance_function: boolean } | null
  business_unit: string
  business_unit_name: string
  site: string | null
  hire_date: string | null
  tenure_days: number | null
  is_newbie: boolean
  is_manager: boolean
  is_finance_function: boolean
  roles: string[]
  balance: number | null
  settings: {
    hide_from_feed: boolean
    onboarding_done: boolean
    hidden_cards: string[]
    notification_prefs: Record<string, boolean>
  }
  notification_types: { type: string; label: string; enabled: boolean }[]
  modules: Modules
}

export type CategoryShort = { id: number; code: string; name: string }

export type Category = CategoryShort & {
  description: string | null
  icon: string | null
  services_count: number
  requests_year: number
}

export type ServiceCard = {
  id: number
  code: string
  name: string
  category: CategoryShort
  type: string
  type_label: string
  sla_days: number
  sla_label: string
  is_finance: boolean
  external_url: string | null
  is_favorite: boolean
  popularity: number
  is_top: boolean
  available?: boolean
}

export type FormField = {
  name: string
  label: string
  type: string
  required: boolean
  options: string[] | null
  default: unknown
  placeholder: string | null
  source: string | null
  profile_key: string | null
  value: unknown
  hidden: boolean
}

export type ServiceDetail = ServiceCard & {
  description: string | null
  business_units: string[] | null
  form: FormField[]
  breadcrumbs: { id?: number; name?: string; code?: string }[]
  free_form_hint: string
}

export type CategoryServices = {
  category: Category
  total: number
  items: ServiceCard[]
  breadcrumbs: { id?: number; name?: string }[]
  free_form_hint: string
}

export type Stage = { index: number; total: number; label: string }

export type TicketShort = {
  id: number
  number: string | null
  title: string
  status: string
  status_label: string
  stage: Stage
  waiting_for_user: boolean
  is_free_form: boolean
  service_id: number | null
  created_at: string
  due_at: string | null
  can_repeat: boolean
}

export type Ticket = TicketShort & {
  service: ServiceCard | null
  category: CategoryShort | null
  fields: Record<string, unknown>
  query_text: string | null
  description: string | null
  urgency: string
  executor_name: string | null
  executor_id: number | null
  closed_at: string | null
  updated_at: string
  source: string
  history: { status: string; status_label: string; comment: string | null; author: string | null; created_at: string }[]
  attachments: { id: string; filename: string; content_type: string; size: number }[]
  rating: number | null
  can_thank_executor?: boolean
}

export type Page<T> = { items: T[]; total: number; limit: number; offset: number }

export type NotificationItem = {
  id: number
  type: string
  title: string
  body: string
  payload: { url?: string; ticket_id?: number }
  is_read: boolean
  created_at: string
}

export type NotificationPage = Page<NotificationItem> & { unread: number }

export type GrainLedger = {
  id: number
  amount: number
  kind: string
  reason: string
  comment: string | null
  author: string | null
  created_at: string
}

export type GrainsPage = { balance: number; history: Page<GrainLedger> }

export type VapidKey = { public_key: string | null; enabled: boolean }

export type PushSubscriptionOut = { id: number; endpoint: string; created_at: string }

export type EmployeeShort = {
  id: number
  fio: string
  position: string | null
  department: string | null
  site: string | null
  business_unit: string
}

export type Thanks = {
  id: number
  sender: EmployeeShort
  recipient: EmployeeShort
  reason: string
  reason_label: string
  text: string
  source: string
  ticket_id: number | null
  coffee_pair_id: number | null
  quarter: string
  status: string
  status_label: string
  hr_comment: string | null
  contribution_missing: boolean
  clarification_requested: boolean
  can_edit: boolean
  created_at: string
  released_at: string | null
}

export type ThanksRecipient = {
  employee: EmployeeShort
  ticket_id: number
  ticket_number: string | null
  ticket_title: string
  closed_at: string | null
  can_thank: boolean
  blocked_message: string | null
}

export type ThanksReasons = {
  reasons: { code: string; label: string }[]
  manager_reason: { code: string; label: string }
  min_chars: number
}

export type ThanksCheck = {
  ok: boolean
  recipient: EmployeeShort | null
  allowed_reasons: { code: string; label: string }[]
  blocked_message: string | null
  errors: Record<string, string>
  min_chars: number
  remaining_chars: number
  hint: string
}

export type ThanksFlag = { code: string; label: string }

export type HrThanks = Thanks & {
  flags: ThanksFlag[]
  same_department: boolean
  sender_is_manager: boolean
}

export type MerchItem = {
  id: number
  code: string
  name: string
  description: string | null
  price: number
  sizes: string[]
  stock: number
  in_stock: boolean
  image_url: string | null
  affordable: boolean
}

export type MerchPage = Page<MerchItem> & { balance: number; sites: string[] }

export type MerchOrder = {
  id: number
  number: string
  item: MerchItem | null
  item_name: string
  size: string | null
  site: string
  price: number
  status: string
  status_label: string
  employee: EmployeeShort | null
  created_at: string
  updated_at: string
}

export type LeaderStatus = { kind: string; period: string; label: string }

export type TeamMember = {
  employee: EmployeeShort
  thanks: number
  counted: number
  leader: LeaderStatus[]
}

export type TeamThanks = Thanks & { excluded_from_leaders: boolean }

export type Nomination = {
  id: number
  quarter: string
  manager: EmployeeShort
  employee: EmployeeShort
  justification: string
  status: string
  approver: EmployeeShort
  comment: string | null
  created_at: string
  decided_at: string | null
}

export type TeamDashboard = {
  quarter: string
  department: string | null
  total: number
  members: TeamMember[]
  by_reason: Record<string, number>
  by_department: Record<string, number>
  items: TeamThanks[]
  nominations: Nomination[]
  leaders_limit: number
}

export type YearCandidate = {
  employee: EmployeeShort
  quarters: string[]
  is_year_leader: boolean
}

export type BannerAction = {
  label: string
  url: string | null
  kind: string
  service_id: number | null
}

export type HomeBanner = {
  key: string
  kind: string
  title: string
  text: string | null
  action: BannerAction | null
  ticket_id: number | null
  service_id: number | null
}

export type SecondaryCard = {
  key: string
  kind: string
  title: string
  text: string | null
  count?: number | null
  caption?: string | null
  collapsed: boolean
  hideable: boolean
  action: BannerAction | null
}

export type HomeResponse = {
  search_hint: string
  favorites: ServiceCard[]
  frequent: {
    basis: string
    caption: string
    items: { service: ServiceCard; count: number; last_ticket_id: number | null; last_at: string | null }[]
  }
  tickets: TicketShort[]
  categories: Category[]
  banners: HomeBanner[]
  news: { id: number; title: string; body: string; site: string | null; url: string | null; published_at: string }[]
  onboarding: { show: boolean; steps: { target: string; title: string; text: string }[] }
  modules: Modules
  secondary?: SecondaryCard[]
}

export type SearchResponse = {
  search_id: number
  query: string
  sort: string
  is_empty: boolean
  results: { service: ServiceCard; relevance: number; score: number; exact: boolean; matched_term: string | null }[]
  clarifications: { label: string; query: string; service_id: number | null }[]
  clarification_term: string | null
  popular: ServiceCard[]
  free_form: { prefill_text: string; suggested_category: CategoryShort | null } | null
  ask_assistant: boolean
}

export type SuggestResponse = {
  query: string
  items: { service: ServiceCard; matched_term: string | null }[]
  ask_assistant: boolean
}

export type BotButton = {
  label: string
  node_id: number | null
  action: string | null
  service_id: number | null
  url: string | null
}

export type TicketDraft = {
  service: ServiceCard
  summary: string
  fields: { name: string; label: string; value: unknown }[]
  values: Record<string, unknown>
  missing_fields: string[]
  awaiting_field: string | null
}

export type BotReply = {
  messages: { text: string; source: { type: string; id: number | null; title: string } | null }[]
  buttons: BotButton[]
  draft: TicketDraft | null
  tickets: TicketShort[]
  ticket: TicketShort | null
  feedback: boolean
  free_form_text: string | null
}

export type HistoryItem = { role: 'user' | 'bot'; text: string }

export type TicketCreated = { ticket: Ticket; message: string }

export type CoffeeProfile = {
  enabled: boolean
  frequency: string
  format: string
  interests: string[]
  paused_until: string | null
  visibility: string
  channel: string
  new_acquaintances: number
}

export type CoffeePartner = {
  id: number
  fio: string
  position: string | null
  department: string | null
  site: string | null
  business_unit: string
  interests: string[]
}

export type CoffeePair = {
  id: number
  period: string
  status: string
  status_label: string
  format: string
  partner: CoffeePartner
  meeting_at: string | null
  proposed_by_me: boolean
  can_message: boolean
  ask_met: boolean
  my_answer: boolean | null
  can_thank: boolean
  messages: number
}

export type CoffeeCurrent = {
  enabled: boolean
  paused: boolean
  pair: CoffeePair | null
  new_acquaintances: number
  hint: string
}

export type CoffeeMessage = {
  id: number
  sender_id: number
  mine: boolean
  text: string
  created_at: string
}

export type RepeatPrefill = {
  service: ServiceDetail
  fields: Record<string, unknown>
  repeat_of_id: number
}
