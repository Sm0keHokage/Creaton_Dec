import { api, query } from './client.ts'
import type {
  BotReply,
  Category,
  CategoryServices,
  DemoPersona,
  HistoryItem,
  CoffeeCurrent,
  CoffeeMessage,
  CoffeePair,
  CoffeeProfile,
  EmployeeShort,
  GrainsPage,
  HrThanks,
  HomeResponse,
  Me,
  MerchOrder,
  MerchPage,
  Nomination,
  NotificationPage,
  Page,
  PushSubscriptionOut,
  RepeatPrefill,
  SearchResponse,
  ServiceCard,
  ServiceDetail,
  SuggestResponse,
  TeamDashboard,
  Thanks,
  ThanksCheck,
  ThanksRecipient,
  ThanksReasons,
  Ticket,
  TicketCreated,
  TicketDraft,
  TicketShort,
  VapidKey,
  YearCandidate,
} from './types.ts'

export function login(adLogin: string) {
  return api<{ token: string; token_type: string; expires_in: number }>('/auth/login', {
    method: 'POST',
    body: JSON.stringify({ ad_login: adLogin }),
  })
}

export function logout() {
  return api<{ ok: boolean }>('/auth/logout', { method: 'POST' })
}

export function personas() {
  return api<DemoPersona[]>('/auth/personas')
}

export function me() {
  return api<Me>('/me')
}

export function myGrains() {
  return api<GrainsPage>('/me/grains')
}

export function patchSettings(body: { onboarding_done?: boolean; hidden_cards?: string[]; hide_from_feed?: boolean }) {
  return api<Me>('/me/settings', { method: 'PATCH', body: JSON.stringify(body) })
}

export function home() {
  return api<HomeResponse>('/home', { cache: 'no-store' })
}

export function coffeeProfile() {
  return api<CoffeeProfile>('/coffee/profile', { cache: 'no-store' })
}

export function updateCoffeeProfile(body: {
  enabled: boolean
  frequency: string
  format: string
  interests: string[]
  paused_until: string | null
  visibility: string
  channel: string
}) {
  return api<CoffeeProfile>('/coffee/profile', { method: 'PUT', body: JSON.stringify(body) })
}

export function coffeeCurrent() {
  return api<CoffeeCurrent>('/coffee/current', { cache: 'no-store' })
}

export function proposeCoffeeTime(pairId: number, meetingAt: string) {
  return api<CoffeePair>(`/coffee/${pairId}/propose-time`, {
    method: 'POST',
    body: JSON.stringify({ meeting_at: meetingAt }),
  })
}

export function markCoffeeMet(pairId: number, met: boolean) {
  return api<CoffeePair>(`/coffee/${pairId}/met`, { method: 'POST', body: JSON.stringify({ met }) })
}

export function skipCoffee(pairId: number) {
  return api<CoffeePair>(`/coffee/${pairId}/skip`, { method: 'POST' })
}

export function complainCoffee(pairId: number, text: string) {
  return api<{ ok: boolean }>(`/coffee/${pairId}/complain`, { method: 'POST', body: JSON.stringify({ text }) })
}

export function coffeeMessages(pairId: number) {
  return api<CoffeeMessage[]>(`/coffee/${pairId}/messages`, { cache: 'no-store' })
}

export function sendCoffeeMessage(pairId: number, text: string) {
  return api<CoffeeMessage>(`/coffee/${pairId}/messages`, { method: 'POST', body: JSON.stringify({ text }) })
}

export function patchNotificationSettings(prefs: Record<string, boolean>) {
  return api<Me>('/me/notification-settings', { method: 'PATCH', body: JSON.stringify({ prefs }) })
}

export function categories() {
  return api<Category[]>('/categories')
}

export function categoryServices(
  categoryId: number,
  filters: { type?: string; sla?: string; my_bu?: boolean } = {},
) {
  return api<CategoryServices>(`/categories/${categoryId}/services${query(filters)}`)
}

export function service(serviceId: number) {
  return api<ServiceDetail>(`/services/${serviceId}`)
}

export function addFavorite(serviceId: number) {
  return api<ServiceCard[]>(`/favorites/${serviceId}`, { method: 'PUT' })
}

export function removeFavorite(serviceId: number) {
  return api<ServiceCard[]>(`/favorites/${serviceId}`, { method: 'DELETE' })
}

export function reorderFavorites(serviceIds: number[]) {
  return api<ServiceCard[]>('/favorites/order', {
    method: 'PUT',
    body: JSON.stringify({ service_ids: serviceIds }),
  })
}

export function search(q: string, sort: 'relevance' | 'popular' = 'relevance') {
  return api<SearchResponse>(`/search${query({ q, sort })}`)
}

export function suggest(q: string) {
  return api<SuggestResponse>(`/search/suggest${query({ q })}`)
}

export function searchClick(searchId: number, serviceId: number) {
  return api<{ ok: boolean }>(`/search/${searchId}/click`, {
    method: 'POST',
    body: JSON.stringify({ service_id: serviceId }),
  })
}

export function tickets(status?: 'active' | 'waiting' | 'closed', limit = 20, offset = 0) {
  return api<Page<TicketShort>>(`/tickets${query({ status, limit, offset })}`)
}

export function ticket(ticketId: number) {
  return api<Ticket>(`/tickets/${ticketId}`)
}

export function createTicket(body: {
  service_id: number
  fields: Record<string, unknown>
  attachment_ids?: string[]
  search_id?: number | null
  repeat_of_id?: number | null
}) {
  return api<TicketCreated>('/tickets', { method: 'POST', body: JSON.stringify(body) })
}

export function createFreeForm(body: {
  text: string
  description?: string
  urgency?: 'normal' | 'high'
  category_id?: number | null
  attachment_ids?: string[]
  search_id?: number | null
}) {
  return api<TicketCreated>('/tickets/free-form', { method: 'POST', body: JSON.stringify(body) })
}

export function repeatTicket(ticketId: number) {
  return api<RepeatPrefill>(`/tickets/${ticketId}/repeat`, { method: 'POST' })
}

export function replyTicket(ticketId: number, text: string) {
  return api<Ticket>(`/tickets/${ticketId}/reply`, {
    method: 'POST',
    body: JSON.stringify({ text, attachment_ids: [] }),
  })
}

export function rateTicket(ticketId: number, rating: number) {
  return api<Ticket>(`/tickets/${ticketId}/rating`, {
    method: 'POST',
    body: JSON.stringify({ rating }),
  })
}

export function notifications(limit = 1) {
  return api<NotificationPage>(`/notifications${query({ limit })}`)
}

export function readNotification(id: number) {
  return api<{ ok: boolean }>(`/notifications/${id}/read`, { method: 'POST' })
}

export function readAllNotifications() {
  return api<{ ok: boolean }>('/notifications/read-all', { method: 'POST' })
}

export function vapidKey() {
  return api<VapidKey>('/push/vapid-public-key')
}

export function subscribePush(body: {
  endpoint: string
  keys: { p256dh: string; auth: string }
  user_agent?: string | null
}) {
  return api<PushSubscriptionOut>('/push/subscriptions', {
    method: 'POST',
    body: JSON.stringify(body),
  })
}

export function unsubscribePush(id: number) {
  return api<{ ok: boolean }>(`/push/subscriptions/${id}`, { method: 'DELETE' })
}

export function uploadAttachment(file: File) {
  const body = new FormData()
  body.append('file', file)
  return api<{ id: string; filename: string; content_type: string; size: number }>('/attachments', {
    method: 'POST',
    body,
  })
}

export function botStart() {
  return api<BotReply>('/bot/start')
}

export function botMessage(body: {
  text?: string
  node_id?: number
  history?: HistoryItem[]
  draft?: { service_id: number; fields: Record<string, unknown>; awaiting_field: string | null } | null
}) {
  return api<BotReply>('/bot/message', {
    method: 'POST',
    body: JSON.stringify(body),
    timeoutMs: body.text && body.node_id == null ? 30000 : 15000,
  })
}

export function botConfirm(serviceId: number, fields: Record<string, unknown>) {
  return api<BotReply>('/bot/confirm-ticket', {
    method: 'POST',
    body: JSON.stringify({ service_id: serviceId, fields }),
  })
}

export function botFeedback(helped: boolean, history: HistoryItem[]) {
  return api<BotReply>('/bot/feedback', {
    method: 'POST',
    body: JSON.stringify({ helped, history, context: {} }),
  })
}

export function botFreeForm(history: HistoryItem[], text: string | null) {
  return api<BotReply>('/bot/free-form', {
    method: 'POST',
    body: JSON.stringify({ history, text }),
  })
}

export function botOperator(history: HistoryItem[], text: string | null) {
  return api<BotReply>('/bot/operator', {
    method: 'POST',
    body: JSON.stringify({ history, text }),
  })
}

export function feed(limit = 20) {
  return api<Page<Thanks>>(`/feed${query({ limit })}`)
}

export function thanksReasons() {
  return api<ThanksReasons>('/thanks/reasons')
}

export function thanksRecipients() {
  return api<ThanksRecipient[]>('/thanks/recipients')
}

export function checkThanks(body: {
  recipient_id?: number | null
  reason?: string | null
  text: string
  ticket_id?: number | null
  coffee_pair_id?: number | null
}) {
  return api<ThanksCheck>('/thanks/check', { method: 'POST', body: JSON.stringify(body) })
}

export function createThanks(body: {
  recipient_id?: number | null
  reason: string
  text: string
  ticket_id?: number | null
  coffee_pair_id?: number | null
}) {
  return api<Thanks>('/thanks', { method: 'POST', body: JSON.stringify(body) })
}

export function myThanks(direction: 'sent' | 'received' = 'sent') {
  return api<Page<Thanks>>(`/thanks/mine${query({ direction })}`)
}

export function searchEmployees(q: string) {
  return api<EmployeeShort[]>(`/employees${query({ q })}`)
}

export function hrThanks(status = 'pending', flaggedOnly = false) {
  return api<Page<HrThanks>>(`/hr/thanks${query({ status, flagged_only: flaggedOnly })}`)
}

export function decideThanks(
  thanksId: number,
  action: 'approve' | 'return' | 'reject',
  body: { comment?: string | null; contribution_missing?: boolean } = {},
) {
  return api<HrThanks>(`/hr/thanks/${thanksId}/${action}`, {
    method: 'POST',
    body: JSON.stringify(body),
  })
}

export function merch() {
  return api<MerchPage>('/merch')
}

export function myMerchOrders() {
  return api<MerchOrder[]>('/merch/orders')
}

export function orderMerch(body: { item_id: number; size?: string | null; site: string }) {
  return api<{ order: MerchOrder; balance: number; message: string }>('/merch/orders', {
    method: 'POST',
    body: JSON.stringify(body),
  })
}

export function merchAdminOrders(status?: string) {
  return api<Page<MerchOrder>>(`/merch-admin/orders${query({ status })}`)
}

export function setMerchOrderStatus(orderId: number, status: 'ready' | 'issued' | 'cancelled') {
  return api<MerchOrder>(`/merch-admin/orders/${orderId}`, {
    method: 'PATCH',
    body: JSON.stringify({ status }),
  })
}

export function manualGrantReasons() {
  return api<string[]>('/hr/grains/reasons')
}

export function manualGrant(body: {
  employee_id: number
  amount: number
  reason: string
  comment?: string | null
}) {
  return api<{ id: number; amount: number; employee: EmployeeShort; reason: string }>('/hr/grains/manual', {
    method: 'POST',
    body: JSON.stringify(body),
  })
}

export function closeQuarter(quarter: string) {
  return api<{ quarter: string | null; released: number; credited: number; recipients: number }>(
    `/hr/quarters/${quarter}/close`,
    { method: 'POST' },
  )
}

export function teamDashboard(quarter?: string) {
  return api<TeamDashboard>(`/team/dashboard${query({ quarter })}`)
}

export function nominateLeaders(body: {
  quarter?: string | null
  nominations: { employee_id: number; justification: string }[]
}) {
  return api<Nomination[]>('/team/leaders', { method: 'POST', body: JSON.stringify(body) })
}

export function clarifyThanks(thanksId: number) {
  return api<{ ok: boolean }>(`/team/thanks/${thanksId}/request-clarification`, { method: 'POST' })
}

export function excludeThanks(thanksId: number, excluded = true) {
  return api<{ ok: boolean }>(`/team/thanks/${thanksId}/exclude${query({ excluded })}`, { method: 'POST' })
}

export function leaderApprovals(status = 'sent') {
  return api<Nomination[]>(`/approvals/leaders${query({ status })}`)
}

export function decideLeaderApproval(
  nominationId: number,
  decision: 'approve' | 'return',
  comment?: string | null,
) {
  return api<Nomination[]>(`/approvals/leaders/${nominationId}`, {
    method: 'POST',
    body: JSON.stringify({ decision, comment }),
  })
}

export function yearLeaderCandidates(year: number) {
  return api<YearCandidate[]>(`/approvals/year-candidates${query({ year })}`)
}

export function chooseYearLeaders(year: number, employeeIds: number[]) {
  return api<YearCandidate[]>('/approvals/year-leaders', {
    method: 'POST',
    body: JSON.stringify({ year, employee_ids: employeeIds }),
  })
}

export type { TicketDraft }
