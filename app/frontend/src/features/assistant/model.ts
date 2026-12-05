import { create } from 'zustand'
import { ApiError, errorText } from '@/shared/api/client.ts'
import {
  botConfirm,
  botFeedback,
  botFreeForm,
  botMessage,
  botOperator,
  botStart,
  uploadAttachment,
} from '@/shared/api/portal.ts'
import type { BotButton, BotReply, HistoryItem, TicketDraft, TicketShort } from '@/shared/api/types.ts'
import type { ChatItem, Incoming } from './types.ts'

let sequence = 0

function nextId() {
  sequence += 1
  return `m${sequence}`
}

function stamp(items: Incoming[]): ChatItem[] {
  return items.map((item) => ({ ...item, id: nextId() }))
}

function freeze(items: ChatItem[]): ChatItem[] {
  return items.map((item) => (item.type === 'chips' ? { ...item, used: true } : item))
}

function buttonValue(button: BotButton) {
  if (button.node_id != null) return `node:${button.node_id}`
  if (button.url) return `open:${button.url}`
  if (button.action) return `action:${button.action}`
  return button.label
}

function ticketStatus(status: string): 'waiting_data' | 'assigned' | 'in_progress' | 'approval' | 'done' {
  if (status === 'data_request' || status === 'review') return 'waiting_data'
  if (status === 'assigned' || status === 'queued') return 'assigned'
  if (status === 'approval') return 'approval'
  if (status === 'done' || status === 'closed' || status === 'cancelled') return 'done'
  return 'in_progress'
}

function ticketCard(ticket: TicketShort): Incoming {
  return {
    type: 'ticket',
    number: ticket.number ?? String(ticket.id),
    title: ticket.title,
    status: ticketStatus(ticket.status),
    statusLabel: ticket.status_label,
    stageLabel: ticket.stage.label,
    stageIndex: ticket.stage.index,
    stageTotal: ticket.stage.total,
    detail: ticket.due_at ? `Срок ${new Date(ticket.due_at).toLocaleDateString('ru-RU')}` : ticket.status_label,
    href: `/tickets/${ticket.id}`,
  }
}

function fromReply(reply: BotReply): Incoming[] {
  const items: Incoming[] = reply.messages.map((message) => ({
    type: 'ruta',
    // «Источник: Мои заявки» на кнопках меню выглядит как мусор: подпись нужна только для статей базы знаний.
    text:
      message.source?.title && message.source.type === 'kb'
        ? `${message.text}\nИсточник: ${message.source.title}`
        : message.text,
  }))
  const draftActions = reply.draft
    ? reply.buttons.filter((button) => button.action === 'confirm' || button.action === 'edit')
    : []
  if (reply.draft) {
    items.push({
      type: 'draft',
      serviceId: String(reply.draft.service.id),
      kicker: 'Я поняла так',
      title: reply.draft.service.name,
      rows: reply.draft.fields
        .filter((field) => field.value !== null && field.value !== '')
        .map((field) => ({ label: field.label, value: String(field.value) })),
      actions: draftActions.map((button) => ({ label: button.label, value: buttonValue(button) })),
    })
  }
  if (reply.tickets.length > 0) {
    items.push({
      type: 'ticketList',
      items: reply.tickets.map((ticket) => ({
        number: ticket.number ?? String(ticket.id),
        title: ticket.title,
        status: ticketStatus(ticket.status),
        statusLabel: ticket.status_label,
        detail: ticket.status_label,
        href: `/tickets/${ticket.id}`,
      })),
    })
  }
  if (reply.ticket) items.push(ticketCard(reply.ticket))
  const chips = reply.buttons.filter((button) => !draftActions.includes(button))
  if (chips.length > 0) {
    items.push({
      type: 'chips',
      used: false,
      items: chips.map((button) => ({ label: button.label, value: buttonValue(button) })),
    })
  }
  return items
}

function remember(history: HistoryItem[], role: 'user' | 'bot', text: string) {
  return [...history, { role, text }].slice(-50)
}

type AssistantState = {
  open: boolean
  sound: boolean
  menuOpen: boolean
  busy: boolean
  userId: number | null
  draft: TicketDraft | null
  freeFormText: string | null
  history: HistoryItem[]
  messages: ChatItem[]
  setOpen: (open: boolean) => void
  setMenuOpen: (open: boolean) => void
  toggleSound: () => void
  ensure: (userId: number) => Promise<void>
  send: (text: string, label?: string) => Promise<void>
  note: (text: string) => void
  restart: () => Promise<void>
  showHistory: () => void
  attach: (file: { name: string; size: number; file: File }) => Promise<void>
}

async function apply(get: () => AssistantState, set: (partial: Partial<AssistantState>) => void, reply: BotReply, userText?: string) {
  const state = get()
  let history = state.history
  if (userText) history = remember(history, 'user', userText)
  const botText = reply.messages.map((message) => message.text).join('\n')
  if (botText) history = remember(history, 'bot', botText)
  set({
    messages: [...freeze(state.messages), ...stamp(fromReply(reply))],
    draft: reply.draft,
    freeFormText: reply.free_form_text,
    history,
    busy: false,
  })
}

export const useAssistant = create<AssistantState>((set, get) => ({
  open: false,
  sound: true,
  menuOpen: false,
  busy: false,
  userId: null,
  draft: null,
  freeFormText: null,
  history: [],
  messages: [],
  setOpen: (open) => set({ open, menuOpen: false }),
  setMenuOpen: (menuOpen) => set({ menuOpen }),
  toggleSound: () => set((state) => ({ sound: !state.sound })),
  ensure: async (userId) => {
    const state = get()
    if (state.userId === userId && state.messages.length > 0) return
    set({ userId, messages: [], history: [], draft: null, freeFormText: null, busy: true })
    try {
      const reply = await botStart()
      set({ messages: stamp(fromReply(reply)), history: [], busy: false })
    } catch (error) {
      if (error instanceof ApiError && error.status === 401) return
      set({
        busy: false,
        messages: stamp([{ type: 'ruta', text: errorText(error) }]),
      })
    }
  },
  send: async (text, label) => {
    const trimmed = text.trim()
    if (!trimmed || get().busy) return
    const state = get()
    const shown = label ?? trimmed
    set({
      busy: true,
      menuOpen: false,
      messages: [...freeze(state.messages), { id: nextId(), type: 'user', text: shown }],
    })
    try {
      const reply = await dispatch(trimmed, get())
      await apply(get, set, reply, shown)
    } catch (error) {
      if (error instanceof ApiError && error.status === 401) {
        set({ busy: false })
        return
      }
      set((current) => ({
        busy: false,
        messages: [...current.messages, { id: nextId(), type: 'ruta', text: errorText(error) }],
      }))
    }
  },
  note: (text) => set((state) => ({ messages: [...state.messages, { id: nextId(), type: 'ruta', text }] })),
  restart: async () => {
    const userId = get().userId
    set({ messages: [], history: [], draft: null, freeFormText: null, menuOpen: false })
    if (userId) await get().ensure(userId)
  },
  showHistory: () => {
    const asked = get().history.filter((item) => item.role === 'user').map((item) => item.text)
    const text = asked.length === 0 ? 'В этом диалоге пока нет вопросов.' : `В этом диалоге вы спрашивали:\n${asked.map((item) => `• ${item}`).join('\n')}`
    set((state) => ({ menuOpen: false, messages: [...state.messages, { id: nextId(), type: 'ruta', text }] }))
  },
  attach: async (file) => {
    set({ busy: true })
    try {
      const uploaded = await uploadAttachment(file.file)
      set((state) => ({
        busy: false,
        messages: [
          ...state.messages,
          { id: nextId(), type: 'user', text: uploaded.filename },
          {
            id: nextId(),
            type: 'ruta',
            text: `Файл «${uploaded.filename}» загружен. Приложить его можно в форме заявки на портале.`,
          },
        ],
      }))
    } catch (error) {
      set((state) => ({
        busy: false,
        messages: [...state.messages, { id: nextId(), type: 'ruta', text: errorText(error) }],
      }))
    }
  },
}))

async function dispatch(value: string, state: AssistantState) {
  if (value.startsWith('node:')) {
    return botMessage({ node_id: Number(value.slice(5)), history: state.history })
  }
  if (value === 'action:start') return botStart()
  if (value === 'action:confirm') {
    if (!state.draft) return botStart()
    return botConfirm(state.draft.service.id, state.draft.values)
  }
  if (value === 'action:free_form') return botFreeForm(state.history, state.freeFormText)
  if (value === 'action:operator') return botOperator(state.history, state.freeFormText)
  if (value === 'action:helped') return botFeedback(true, state.history)
  if (value === 'action:not_helped') return botFeedback(false, state.history)
  const draft = state.draft?.awaiting_field
    ? {
        service_id: state.draft.service.id,
        fields: state.draft.values,
        awaiting_field: state.draft.awaiting_field,
      }
    : null
  return botMessage({ text: value, history: state.history, draft })
}
