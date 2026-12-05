const tokenKey = 'portal_token'

let onUnauthorized = () => {}

export function setUnauthorizedHandler(handler: () => void) {
  onUnauthorized = handler
}

export function getToken() {
  return sessionStorage.getItem(tokenKey)
}

export function setToken(token: string | null) {
  if (token) sessionStorage.setItem(tokenKey, token)
  else sessionStorage.removeItem(tokenKey)
}

export class ApiError extends Error {
  status: number
  fieldErrors: Record<string, string> | null

  constructor(status: number, message: string, fieldErrors: Record<string, string> | null = null) {
    super(message)
    this.status = status
    this.fieldErrors = fieldErrors
  }
}

function messageFrom(status: number, body: unknown) {
  if (!body || typeof body !== 'object') return 'Не получилось выполнить запрос.'
  const detail = (body as { detail?: unknown }).detail
  if (typeof detail === 'string') return detail
  if (Array.isArray(detail)) return 'Проверьте введённые данные.'
  if (detail && typeof detail === 'object') {
    const nested = detail as { detail?: unknown; errors?: unknown }
    if (typeof nested.detail === 'string') return nested.detail
  }
  if (status === 401) return 'Нужно войти'
  return 'Не получилось выполнить запрос.'
}

function fieldErrorsFrom(body: unknown) {
  if (!body || typeof body !== 'object') return null
  // Бэкенд отдаёт ошибки полей на верхнем уровне: {detail, errors}. detail.errors - старый формат
  const detail = (body as { detail?: unknown }).detail
  let errors = (body as { errors?: unknown }).errors
  if (!errors && detail && typeof detail === 'object' && !Array.isArray(detail)) {
    errors = (detail as { errors?: unknown }).errors
  }
  if (!errors || typeof errors !== 'object' || Array.isArray(errors)) return null
  const fields: Record<string, string> = {}
  for (const [key, value] of Object.entries(errors)) {
    if (typeof value === 'string') fields[key] = value
  }
  return Object.keys(fields).length > 0 ? fields : null
}

export function errorText(error: unknown) {
  if (error instanceof ApiError) {
    if (error.fieldErrors) {
      return Object.values(error.fieldErrors).join(' ')
    }
    return error.message
  }
  return 'Нет связи с сервером.'
}

type ApiOptions = RequestInit & { timeoutMs?: number }

export async function api<T>(path: string, options: ApiOptions = {}): Promise<T> {
  const { timeoutMs = 15000, ...init } = options
  const headers = new Headers(init.headers)
  const token = getToken()
  if (token) headers.set('Authorization', `Bearer ${token}`)
  if (init.body && !(init.body instanceof FormData) && !headers.has('Content-Type')) {
    headers.set('Content-Type', 'application/json')
  }

  const controller = new AbortController()
  const timer = window.setTimeout(() => controller.abort(), timeoutMs)
  let response: Response
  try {
    response = await fetch(`/api${path}`, {
      ...init,
      headers,
      credentials: 'include',
      signal: controller.signal,
    })
  } catch (error) {
    if (error instanceof DOMException && error.name === 'AbortError') {
      throw new ApiError(0, 'Сервер долго не отвечает. Попробуйте ещё раз.')
    }
    throw new ApiError(0, 'Нет связи с сервером.')
  } finally {
    window.clearTimeout(timer)
  }

  if (response.status === 204) return undefined as T
  const text = await response.text()
  const body = text ? (JSON.parse(text) as unknown) : null
  if (response.status === 401) {
    setToken(null)
    onUnauthorized()
    throw new ApiError(401, 'Нужно войти')
  }
  if (!response.ok) {
    throw new ApiError(response.status, messageFrom(response.status, body), fieldErrorsFrom(body))
  }
  return body as T
}

export function query(params: Record<string, string | number | boolean | null | undefined>) {
  const search = new URLSearchParams()
  for (const [key, value] of Object.entries(params)) {
    if (value !== undefined && value !== null && value !== '') search.set(key, String(value))
  }
  const text = search.toString()
  return text ? `?${text}` : ''
}
