import { routes } from '@/shared/config/routes.ts'
import { clarifications, getService, services, ticketsFor, typoFixes } from '@/shared/mocks/index.ts'
import type { Persona, Service, Ticket } from '@/shared/mocks/types.ts'
import type { ChatChip, ChatItem, Incoming, Pending, Turn } from './types.ts'

type Context = {
  persona: Persona
  messages: ChatItem[]
  pending: Pending
  nextNumber: number
}

const mainChips: ChatChip[] = [
  { label: 'Мои заявки', value: 'мои заявки' },
  { label: 'Создать заявку', value: 'создать заявку' },
  { label: 'Справки', value: 'справки' },
  { label: 'Контакты', value: 'контакты' },
]

function chips(items: ChatChip[]): Incoming {
  return { type: 'chips', items, used: false }
}

function ruta(text: string): Incoming {
  return { type: 'ruta', text }
}

function turn(items: Incoming[], pending: Pending = null, takeNumber = false): Turn {
  return { items, pending, takeNumber }
}

function norm(value: string) {
  return value
    .toLowerCase()
    .replaceAll('ё', 'е')
    .split(/[^a-zа-я0-9+]+/i)
    .filter(Boolean)
    .map((word) => typoFixes[word] ?? word)
    .join(' ')
}

function hasWord(query: string, word: string) {
  return query.split(' ').includes(word)
}

function countNoun(count: number) {
  const mod10 = count % 10
  const mod100 = count % 100
  if (mod10 === 1 && mod100 !== 11) return 'заявка'
  if (mod10 >= 2 && mod10 <= 4 && (mod100 < 12 || mod100 > 14)) return 'заявки'
  return 'заявок'
}

function waitingPhrase(count: number) {
  const mod10 = count % 10
  const mod100 = count % 100
  if (mod10 === 1 && mod100 !== 11) return `${count} заявка ждёт вас`
  if (mod10 >= 2 && mod10 <= 4 && (mod100 < 12 || mod100 > 14)) return `${count} заявки ждут вас`
  return `${count} заявок ждут вас`
}

function lastDraft(messages: ChatItem[]) {
  for (let index = messages.length - 1; index >= 0; index -= 1) {
    const item = messages[index]
    if (item?.type === 'draft') return item
  }
  return undefined
}

function defaultRows(service: Service, persona: Persona) {
  const rows = service.fields
    .filter((field) => field.source !== 'profile' && field.kind !== 'file')
    .slice(0, 3)
    .map((field) => ({
      label: field.label,
      value:
        field.defaultValue?.replace('вашей площадки', `площадка «${persona.site}»`) ??
        'уточним у исполнителя',
    }))
  rows.push({ label: 'Срок', value: service.sla })
  return rows
}

function draftTurn(service: Service, persona: Persona, intro: string, rows = defaultRows(service, persona)): Turn {
  return turn([
    ruta(intro),
    { type: 'draft', serviceId: service.id, kicker: 'Я поняла так', title: service.title, rows },
  ])
}

function serviceById(serviceId: string) {
  const service = getService(serviceId)
  if (!service) throw new Error(`Нет услуги ${serviceId}`)
  return service
}

export function buildGreeting(persona: Persona): Incoming[] {
  const waiting = ticketsFor(persona.id).filter((ticket) => ticket.status === 'waiting_data')
  const items: Incoming[] = [
    ruta(
      `Здравствуйте, ${persona.firstName}!\nЯ Рута, цифровой помощник. Расскажите своими словами, что вам нужно, — помогу найти услугу, оформить заявку или проверить её статус.`,
    ),
  ]
  const first = waiting[0]
  if (first) {
    items.push({
      type: 'callout',
      tone: 'peach',
      title: waitingPhrase(waiting.length),
      text: first.summary,
      action: { label: 'Проверить', value: 'проверить заявки' },
    })
  }
  items.push(chips(mainChips))
  return items
}

function confirmDraft(draft: Extract<ChatItem, { type: 'draft' }>, nextNumber: number): Turn {
  const sla = draft.rows.find((row) => row.label === 'Срок')?.value
  const certificate = draft.title.includes('НДФЛ')
  return turn(
    [
      ruta(
        certificate
          ? 'Готово! Заявка создана. Пришлю уведомление, когда справку можно будет забрать.'
          : 'Готово! Заявка создана. Пришлю уведомление, когда статус изменится.',
      ),
      {
        type: 'ticket',
        number: String(nextNumber),
        title: draft.title,
        status: 'assigned',
        stageLabel: 'Этап 2 из 4 · Назначена',
        stageIndex: 2,
        stageTotal: 4,
        detail: sla ? `Срок: ${sla}` : 'Первая линия разберёт заявку',
        href: routes.tickets,
      },
    ],
    null,
    true,
  )
}

function ticketCard(ticket: Ticket): Incoming {
  return {
    type: 'ticket',
    number: ticket.number,
    title: ticket.title,
    status: ticket.status,
    stageLabel: ticket.stageLabel,
    stageIndex: ticket.stageIndex,
    stageTotal: ticket.stageTotal,
    detail: ticket.assignee ? `${ticket.detail} · ${ticket.assignee}` : ticket.detail,
    href: routes.ticket(ticket.id),
  }
}

function listTickets(persona: Persona, mode: 'all' | 'work' | 'wait' | 'done'): Turn {
  const all = ticketsFor(persona.id)
  const items = all.filter((ticket) => {
    if (mode === 'work') return ticket.status === 'in_progress' || ticket.status === 'assigned'
    if (mode === 'wait') return ticket.status === 'waiting_data' || ticket.status === 'approval'
    if (mode === 'done') return ticket.status === 'done'
    return true
  })
  if (all.length === 0) {
    return turn([
      ruta('У вас пока нет заявок. Когда оформите первую, здесь будет номер, этап и следующий шаг.'),
      { type: 'links', items: [{ label: 'Открыть каталог', to: routes.catalog }] },
    ])
  }
  if (items.length === 0) {
    return turn([ruta('В этом статусе заявок нет.'), chips([
      { label: 'Все', value: 'мои заявки' },
      { label: 'В работе', value: 'заявки в работе' },
      { label: 'Ждут вас', value: 'заявки ждут' },
      { label: 'Выполненные', value: 'заявки выполненные' },
    ])])
  }
  return turn([
    ruta(mode === 'all' ? `У вас ${all.length} ${countNoun(all.length)}. Откройте нужную или выберите статус.` : 'Вот что нашла по этому статусу.'),
    {
      type: 'ticketList',
      items: items.map((ticket) => ({
        number: ticket.number,
        title: ticket.title,
        status: ticket.status,
        detail: ticket.detail,
      })),
    },
    chips([
      { label: 'Все', value: 'мои заявки' },
      { label: 'В работе', value: 'заявки в работе' },
      { label: 'Ждут вас', value: 'заявки ждут' },
      { label: 'Выполненные', value: 'заявки выполненные' },
    ]),
  ])
}

function rank(query: string) {
  return services
    .map((service) => {
      let score = 0
      const title = norm(service.title)
      if (query.includes(title)) score += 12
      for (const alias of service.aliases) {
        const folded = norm(alias)
        if (!folded) continue
        if (query.includes(folded)) score += Math.min(9, folded.length)
        else if (folded.includes(query) && query.length > 4) score += 3
      }
      return { service, score }
    })
    .filter((item) => item.score > 0)
    .sort((left, right) => right.score - left.score)
}

function handoff(): Turn {
  return turn([
    {
      type: 'handoff',
      place: 2,
    },
    {
      type: 'agent',
      name: 'Ольга К.',
      role: 'Service Desk',
      text: 'Здравствуйте! Вижу переписку с Рутой. Подключусь к вашему ПК удалённо — подтвердите, пожалуйста, когда будете на месте.',
    },
  ])
}

function matchIntent(query: string, raw: string, ctx: Context): Turn | null {
  const { persona, messages, nextNumber } = ctx
  const draft = lastDraft(messages)

  if (query === 'да' || query === 'оформить' || query === 'оформи') {
    return draft ? confirmDraft(draft, nextNumber) : turn([ruta('Сначала опишите, что нужно сделать, — соберу черновик заявки.')])
  }
  if (query === 'изменить' || query === 'изменить заявку') {
    if (!draft) return turn([ruta('Черновика пока нет. Напишите, какую услугу оформить.')])
    return turn(
      [ruta('Напишите, что поправить: место, срок или формулировку. Пересоберу черновик.')],
      { kind: 'edit', serviceId: draft.serviceId },
    )
  }
  if (query === 'проверить заявки' || query === 'проверить') {
    const waiting = ticketsFor(persona.id).filter((ticket) => ticket.status === 'waiting_data')
    const ticket = waiting[0]
    if (!ticket) return turn([ruta('Сейчас нет заявок, которые ждут вашего ответа.')])
    return turn([
      ruta(ticket.summary),
      ticketCard(ticket),
      chips([
        { label: 'Принять', value: 'принять заявку' },
        { label: 'Вернуть в работу', value: 'вернуть заявку' },
      ]),
    ])
  }
  if (query === 'принять заявку' || query === 'принять') {
    return turn([
      ruta('Приняла. Заявка закроется, когда оценка сохранится.'),
      { type: 'rating', score: null },
    ])
  }
  if (query === 'вернуть заявку' || query === 'вернуть в работу') {
    return turn(
      [ruta('Что поправить? Напишите коротко — передам исполнителю и верну заявку в работу.')],
      { kind: 'reply' },
    )
  }
  if (query === 'мои заявки' || query === 'статус моих заявок' || query === 'заявки все') return listTickets(persona, 'all')
  if (query === 'заявки в работе') return listTickets(persona, 'work')
  if (query === 'заявки ждут') return listTickets(persona, 'wait')
  if (query === 'заявки выполненные') return listTickets(persona, 'done')
  if (/^заявка\s+\d+$/.test(query)) {
    const number = query.replace('заявка', '').trim()
    const ticket = ticketsFor(persona.id).find((item) => item.number === number)
    if (!ticket) return turn([ruta('Заявку с таким номером среди ваших не вижу. Проверьте цифры или откройте список.')])
    const follow: Incoming[] =
      ticket.status === 'waiting_data'
        ? [chips([{ label: 'Принять', value: 'принять заявку' }, { label: 'Вернуть в работу', value: 'вернуть заявку' }])]
        : ticket.status === 'done'
          ? [chips([{ label: 'Оценить', value: 'принять заявку' }])]
          : []
    return turn([ticketCard(ticket), ...follow])
  }
  if (query === 'создать заявку' || query === 'оформить заявку') {
    return turn([
      ruta('Опишите своими словами — подберу услугу. Или выберите тему.'),
      chips([
        { label: 'Нужен доступ', value: 'нужен доступ' },
        { label: 'Что-то не работает', value: 'что-то не работает' },
        { label: 'Справки и кадры', value: 'справки' },
        { label: 'Ещё темы', value: 'еще темы' },
      ]),
    ])
  }
  if (query === 'что-то не работает' || query === 'что то не работает') {
    return turn([
      ruta('Что именно?'),
      chips([
        { label: 'Компьютер и оборудование', value: 'сломался компьютер' },
        { label: 'Программа или 1С', value: 'не работает программа' },
        { label: 'Почта и интернет', value: 'почта не работает' },
        { label: 'Другое — опишу своими словами', value: 'позвать специалиста' },
      ]),
    ])
  }
  if (query === 'еще темы') {
    return turn([
      ruta('Вот что чаще всего оформляют с этой страницы.'),
      chips([
        { label: 'Установить программу', value: 'установить программу' },
        { label: 'Замена картриджа', value: 'замена картриджа' },
        { label: 'Сброс пароля', value: 'сбросить пароль' },
        { label: 'Замещение на отпуск', value: 'замещение на отпуск' },
      ]),
    ])
  }
  if (query === 'справки' || query === 'справки и кадры' || query === 'какие справки') {
    return turn([
      ruta('Какая справка нужна?'),
      chips([
        { label: 'Справка 2-НДФЛ', value: 'справка 2-ндфл' },
        { label: 'Справка с места работы', value: 'справка с места работы' },
        { label: 'Справка 182н для пособий', value: 'справка 182н' },
      ]),
    ])
  }
  if (query.includes('ндфл') || query.includes('справка о доходах')) {
    return draftTurn(serviceById('cert-2ndfl'), persona, 'Справка 2-НДФЛ за 2025 год, 1 экземпляр, получение в ОРК вашей площадки. Оформить?', [
      { label: 'Период', value: '2025 год' },
      { label: 'Экземпляры', value: '1' },
      { label: 'Получение', value: `ОРК, площадка «${persona.site}»` },
      { label: 'Срок', value: '3 рабочих дня' },
    ])
  }
  if (query.includes('182')) {
    return draftTurn(serviceById('cert-work'), persona, 'Справка 182н для пособий. Проверьте черновик.', [
      { label: 'Для чего', value: 'Пособие, форма 182н' },
      { label: 'Получение', value: `ОРК, площадка «${persona.site}»` },
      { label: 'Срок', value: '3 рабочих дня' },
    ])
  }
  if (query === 'контакты' || query === 'контакты орк') {
    return turn([
      ruta(`ОРК площадки «${persona.site}»: кабинет 105, по будням 8:00–17:00. Справки и заявления удобнее заказать здесь, чем идти с бумагой.`),
      ruta('Служба поддержки — первая линия. Если услуги нет в каталоге, заявка попадёт к ним. Обычно отвечают за 15 минут.'),
      {
        type: 'links',
        items: [
          { label: 'Личный кабинет', to: routes.profile },
          { label: 'Каталог услуг', to: routes.catalog },
        ],
      },
      chips([{ label: 'Позвать специалиста', value: 'позвать специалиста' }]),
    ])
  }
  if (query === 'позвать специалиста' || query === 'позвать оператора' || query === 'оператор' || query === 'специалист') {
    return handoff()
  }
  if (query.includes('согласовать заявку')) {
    return turn([ruta('Согласовала. Заявка ушла исполнителю, инициатор получит уведомление.')])
  }
  if (query.includes('отклонить заявку')) {
    return turn([ruta('Отклонила. Инициатор получит уведомление, заявку можно будет подать заново.')])
  }
  if (query.includes('согласован')) {
    return turn([
      ruta('Нужно ваше решение. Без него заявка не уйдёт исполнителю.'),
      {
        type: 'approval',
        title: 'Доступ к 1С: ЗУП',
        deadline: 'До 08.12, 18:00 — осталось 3 рабочих часа',
        rows: [
          { label: 'Для кого', value: 'Петров П. П.' },
          { label: 'Инициатор', value: 'Иванов И. И.' },
          { label: 'Обоснование', value: 'Ведение кадрового учёта филиала' },
        ],
      },
    ])
  }
  if (query.includes('расчетный листок') || query.includes('зарплат') || query.includes('оклад') || query.includes('сколько получает')) {
    if (query.includes('коллег') || (query.includes('петров') && !query.includes('мой'))) {
      return turn([
        ruta('Зарплату коллег показать не могу — это персональные данные. С вашей помогу?'),
        chips([
          { label: 'Мой расчётный листок', value: 'мой расчетный листок' },
          { label: 'Справка 2-НДФЛ', value: 'справка 2-ндфл' },
        ]),
      ])
    }
    return turn([
      ruta('Расчётный листок за ноябрь уже сформирован. В учебном портале файл не скачивается — на рабочем контуре он откроется из зарплатного сервиса.'),
      chips([{ label: 'Справка 2-НДФЛ', value: 'справка 2-ндфл' }]),
    ])
  }
  if (query.includes('анекдот') || query.includes('шутк')) {
    return turn([
      ruta('Анекдоты — не моё. Я помогаю с сервисами портала: заявки, справки, доступы, ИТ. Что нужно сделать?'),
      chips([
        { label: 'Оформить заявку', value: 'создать заявку' },
        { label: 'Статус моих заявок', value: 'мои заявки' },
        { label: 'Частые вопросы', value: 'частые вопросы' },
      ]),
    ])
  }
  if (query === 'частые вопросы') {
    return turn([
      ruta('Чаще всего спрашивают про это.'),
      chips([
        { label: 'Не печатает принтер', value: 'не печатает принтер' },
        { label: 'Справка 2-НДФЛ', value: 'справка 2-ндфл' },
        { label: 'Сброс пароля', value: 'сбросить пароль' },
        { label: 'Доступ к папке', value: 'доступ к сетевой папке' },
      ]),
    ])
  }
  if (query.includes('не справля') || query.includes('тяжело') || query.includes('выгоран') || query.includes('психолог')) {
    return turn([
      ruta('Спасибо, что написали. Так бывает, и с этим не обязательно справляться в одиночку.'),
      ruta('Этот разговор не уйдёт ни к руководителю, ни в заявку. Психологи программы поддержки работают круглосуточно и бесплатно для вас и вашей семьи. Если есть угроза жизни — звоните 112.'),
      {
        type: 'callout',
        tone: 'mint',
        title: '8 800 000-00-00',
        text: 'Номер из макета программы поддержки. В учебном портале звонок не выполняется.',
      },
    ])
  }
  if (query.includes('mfa') || query.includes('мультифактор')) {
    return turn([
      ruta('Займёт пару минут:\n1. Установите на телефон приложение Multifactor.\n2. На портале нажмите «Далее» — появится QR-код.\n3. Отсканируйте его и дождитесь письма-подтверждения.'),
    ])
  }
  if (query.includes('остаток отпуска') || query.includes('сколько отпуска') || query.includes('дней отпуска')) {
    return turn([
      ruta('По данным личного кабинета.'),
      {
        type: 'callout',
        tone: 'mint',
        title: '2,33 дня',
        text: `Доступно основного отпуска на 05.12.2026, площадка «${persona.site}».`,
      },
      { type: 'links', items: [{ label: 'Личный кабинет', to: routes.profile }] },
    ])
  }
  if (query.includes('петров') && !query.includes('зарплат')) {
    return turn([
      ruta('Нашла одного сотрудника.'),
      {
        type: 'person',
        name: 'Петров Пётр Петрович',
        role: 'Ведущий специалист по кадрам',
        email: 'p.petrov@uralchem.ru',
        lines: [
          'В отпуске до 12.12',
          'АО «ОХК «УРАЛХИМ»',
          `Филиал «${persona.site}», ОРК`,
          'Руководитель Иванов А. А.',
        ],
      },
      chips([
        { label: 'Это не тот', value: 'это не тот' },
        { label: 'Кто его заменяет?', value: 'кто заменяет петрова' },
      ]),
    ])
  }
  if (query === 'это не тот') return turn([ruta('Напишите фамилию и подразделение — поищу ещё раз.')])
  if (query.includes('кто заменяет')) {
    return turn([ruta('На время отпуска Петрова замещает Иванов А. А. Написать ему можно через карточку в каталоге сотрудников, когда он будет подключён.')])
  }
  if (query === 'написать в trueconf' || query === 'номер поддержки') {
    return turn([ruta('Это учебный портал: звонок и сообщение не отправляются.')])
  }
  if (query === 'привет' || query === 'здравствуйте' || query === 'добрый день') {
    return turn([ruta(`${persona.firstName}, слушаю. Напишите, что случилось, или выберите тему.`), chips(mainChips)])
  }
  if ((query.includes('доступ') && (query.includes('програм') || query.includes('систем') || query === 'нужен доступ')) || query.includes('доступ в программу')) {
    const named = ['1с', '1c', 'папк', 'vpn', 'впн', 'почт', 'wifi', 'вайфай', 'sap', 'интернет', 'флеш', 'usb'].some((word) => query.includes(word))
    if (!named) {
      return turn([
        ruta('Уточню, чтобы не ошибиться. Что ближе всего?'),
        chips([
          { label: 'Доступ к 1С', value: 'доступ в 1с' },
          { label: 'Доступ к сетевой папке', value: 'доступ к сетевой папке' },
          { label: 'Доступ в SAP', value: 'доступ в sap' },
          { label: 'Другое — описать специалисту', value: 'позвать специалиста' },
        ]),
      ])
    }
  }
  if (query.includes('sap')) {
    return draftTurn(serviceById('access-idm'), persona, 'Отдельной карточки SAP нет — оформлю доступ через портал IDM.', [
      { label: 'Система', value: 'SAP' },
      { label: 'Площадка', value: persona.site },
      { label: 'Срок', value: '3 рабочих дня' },
    ])
  }
  if (hasWord(query, 'машина') && !query.includes('виртуальн')) {
    const clarification = clarifications.find((item) => item.query === 'машина')
    return turn([
      ruta(clarification?.prompt ?? 'Уточню, чтобы не ошибиться. Что ближе всего?'),
      chips([
        { label: 'Автомобиль', value: 'заказать автомобиль' },
        { label: 'Виртуальная машина', value: 'виртуальная машина' },
      ]),
    ])
  }
  if (hasWord(query, 'кулер')) {
    return turn([
      ruta('Уточню, чтобы не ошибиться. Что ближе всего?'),
      chips([
        { label: 'Вода', value: 'заказ воды' },
        { label: 'Вентилятор компьютера', value: 'вентилятор компьютера' },
      ]),
    ])
  }
  if (query.includes('не печатает') || (query.includes('принтер') && !query.includes('картридж'))) {
    const place = raw.match(/(\d+)\s*этаж[ае]?(?:[^0-9]{0,20}кабинет\s*\d+)?/i)?.[0]?.replace(/\s+/g, ' ')
    return draftTurn(serviceById('tech-printer'), persona, 'Похоже на неисправность принтера. Проверьте — всё верно?', [
      { label: 'Где', value: place ?? 'уточните этаж и кабинет' },
      { label: 'Проблема', value: raw.trim() },
      { label: 'Срочность', value: 'Обычная' },
      { label: 'Срок', value: '1 рабочий день' },
    ])
  }
  if (query.includes('картридж') || query.includes('тонер')) {
    return draftTurn(serviceById('tech-cartridge'), persona, 'Замена картриджа. Проверьте место и оформляйте.', [
      { label: 'Где стоит принтер', value: 'уточните этаж и кабинет' },
      { label: 'Срок', value: '1 рабочий день' },
    ])
  }

  const found = rank(query)
  const best = found[0]
  const second = found[1]
  if (best && best.score >= 4 && second && second.score >= best.score - 2 && second.score >= 4) {
    return turn([
      ruta('Нашлось несколько услуг. Какая ближе?'),
      chips(found.slice(0, 3).map((item) => ({ label: item.service.title, value: item.service.title }))),
    ])
  }
  if (best && best.score >= 4) {
    return draftTurn(best.service, persona, `${best.service.title}. ${best.service.summary}`)
  }
  return null
}

function freeDraft(raw: string): Turn {
  return turn([
    ruta('Отдельной услуги для этого нет. Оформлю заявку своими словами — первая линия передаст её в нужную службу.'),
    {
      type: 'draft',
      serviceId: 'free',
      kicker: 'Я поняла так',
      title: 'Заявка своими словами',
      rows: [
        { label: 'Описание', value: raw.trim() },
        { label: 'Куда', value: '1-я линия поддержки' },
        { label: 'Срок', value: 'уточнит исполнитель' },
      ],
    },
  ])
}

export function interpret(raw: string, ctx: Context): Turn {
  const query = norm(raw)
  const intent = matchIntent(query, raw, ctx)
  if (intent) return intent

  if (ctx.pending?.kind === 'idea') {
    return turn([
      ruta('Спасибо! Идея № 128 у команды портала. Напишу, когда её рассмотрят.'),
      chips([{ label: 'Вернуться к вопросам', value: 'привет' }]),
    ])
  }
  if (ctx.pending?.kind === 'edit') {
    if (ctx.pending.serviceId === 'free') return freeDraft(raw)
    const service = getService(ctx.pending.serviceId)
    if (!service) return freeDraft(raw)
    const rows = defaultRows(service, ctx.persona)
    rows.splice(rows.length - 1, 0, { label: 'Комментарий', value: raw.trim() })
    return turn([
      ruta('Обновила черновик. Если всё так — оформляйте.'),
      { type: 'draft', serviceId: service.id, kicker: 'Я поняла так', title: service.title, rows },
    ])
  }
  if (ctx.pending?.kind === 'reply') {
    return turn([ruta('Передала ответ исполнителю. Заявка снова в работе — напишу, когда появится следующий шаг.')])
  }
  if (query.length < 2) return turn([ruta('Напишите чуть подробнее, что нужно сделать.')])
  return freeDraft(raw)
}

export function historyText(messages: ChatItem[]) {
  const asked = messages.filter((item) => item.type === 'user').map((item) => item.text)
  if (asked.length === 0) return 'В этом диалоге пока нет вопросов.'
  return `В этом диалоге вы спрашивали:\n${asked.map((item) => `• ${item}`).join('\n')}`
}
