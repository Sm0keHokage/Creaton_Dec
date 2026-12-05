import { subscribePush, vapidKey } from '@/shared/api/portal.ts'

export type PushResult = 'ok' | 'denied' | 'unsupported' | 'disabled' | 'error'

function decodeKey(value: string) {
  const padding = '='.repeat((4 - (value.length % 4)) % 4)
  const base64 = (value + padding).replace(/-/g, '+').replace(/_/g, '/')
  const raw = window.atob(base64)
  return Uint8Array.from(raw, (char) => char.charCodeAt(0))
}

export async function enablePush(): Promise<PushResult> {
  if (!('serviceWorker' in navigator) || !('PushManager' in window) || !('Notification' in window)) {
    return 'unsupported'
  }
  try {
    const key = await vapidKey()
    if (!key.enabled || !key.public_key) return 'disabled'
    const permission = await Notification.requestPermission()
    if (permission !== 'granted') return 'denied'
    const registration = await navigator.serviceWorker.ready
    const current = await registration.pushManager.getSubscription()
    const subscription =
      current ??
      (await registration.pushManager.subscribe({
        userVisibleOnly: true,
        applicationServerKey: decodeKey(key.public_key),
      }))
    const json = subscription.toJSON()
    if (!json.endpoint || !json.keys?.p256dh || !json.keys.auth) return 'error'
    await subscribePush({
      endpoint: json.endpoint,
      keys: { p256dh: json.keys.p256dh, auth: json.keys.auth },
      user_agent: navigator.userAgent.slice(0, 512),
    })
    return 'ok'
  } catch {
    return 'error'
  }
}

export async function pushAvailability(): Promise<'ready' | 'disabled' | 'unsupported'> {
  if (!('serviceWorker' in navigator) || !('PushManager' in window)) return 'unsupported'
  try {
    const key = await vapidKey()
    return key.enabled && key.public_key ? 'ready' : 'disabled'
  } catch {
    return 'disabled'
  }
}
