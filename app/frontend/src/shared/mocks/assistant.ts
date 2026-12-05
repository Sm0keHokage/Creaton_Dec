export const assistantProfile = {
  name: 'Рута',
  role: 'Цифровой помощник',
}

export const assistantQuickActions = [
  { id: 'tickets', label: 'Мои заявки' },
  { id: 'create', label: 'Создать заявку' },
  { id: 'certificates', label: 'Справки' },
  { id: 'contacts', label: 'Контакты' },
  { id: 'operator', label: 'Позвать оператора' },
] as const

export const assistantScenarioNdfl = {
  userText: 'справка 2ндфл',
  reply:
    'Справка 2-НДФЛ за 2025 год, 1 экземпляр, получение в ОРК вашей площадки. Оформить?',
  serviceId: 'cert-2ndfl',
  fields: [
    { label: 'Период', value: '2025 год' },
    { label: 'Экземпляры', value: '1' },
    { label: 'Получение', value: 'ОРК, площадка сотрудника' },
    { label: 'Срок', value: '3 рабочих дня' },
  ],
  confirmLabel: 'Оформить',
  editLabel: 'Изменить',
  success: 'Заявка создана. Срок — 3 рабочих дня.',
}

export const assistantContacts = [
  {
    id: 'ork',
    title: 'Отдел кадров',
    detail: 'Справки и кадровые вопросы. Это кнопка в ответе, а не уровень меню.',
  },
  {
    id: 'desk',
    title: 'Служба поддержки',
    detail: 'Первая линия разбирает заявки, которые не нашлись в каталоге.',
  },
]
