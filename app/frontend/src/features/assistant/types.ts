import type { TicketStatus } from '@/shared/mocks/types.ts'

export type ChatChip = { label: string; value: string }

export type ChatBody =
  | { type: 'user'; text: string }
  | { type: 'ruta'; text: string }
  | { type: 'chips'; items: ChatChip[]; used: boolean }
  | {
      type: 'draft'
      serviceId: string
      kicker: string
      title: string
      rows: { label: string; value: string }[]
      actions?: { label: string; value: string }[]
    }
  | {
      type: 'ticket'
      number: string
      title: string
      status: TicketStatus
      statusLabel?: string
      stageLabel: string
      stageIndex: number
      stageTotal: number
      detail: string
      href: string
    }
  | {
      type: 'ticketList'
      items: { number: string; title: string; status: TicketStatus; statusLabel?: string; detail: string; href?: string }[]
    }
  | {
      type: 'callout'
      tone: 'peach' | 'mint'
      title: string
      text: string
      action?: ChatChip
    }
  | {
      type: 'approval'
      title: string
      rows: { label: string; value: string }[]
      deadline: string
    }
  | { type: 'handoff'; place: number }
  | { type: 'agent'; name: string; role: string; text: string }
  | { type: 'person'; name: string; role: string; lines: string[]; email: string }
  | { type: 'rating'; score: number | null }
  | { type: 'links'; items: { label: string; to: string }[] }

export type ChatItem = ChatBody & { id: string }

export type Incoming = ChatBody

export type Pending = null | { kind: 'idea' } | { kind: 'edit'; serviceId: string } | { kind: 'reply' }

export type Turn = {
  items: Incoming[]
  pending: Pending
  takeNumber?: boolean
}
