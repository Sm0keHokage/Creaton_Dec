export const grainsAccount = {
  programName: 'Урожай вклада',
  currency: 'гранулы',
  perThanks: 10,
  balance: 186,
  history: [
    {
      id: 'g-q3',
      date: '2026-09-30',
      title: 'Итоги III квартала',
      amount: 30,
    },
  ],
}

export const thanksReasons = [
  'Сверхрезультат',
  'Помощь в кросс-функциональном проекте',
  'Поддержка вне полномочий или рабочего времени',
  'Реализованная задача или улучшение',
  'Проявление ценностей компании',
  'Другое',
] as const

export const thanksItems = [
  {
    id: 'th-1',
    from: 'Анна Соколова',
    to: 'Пётр Орлов',
    toDepartment: 'Логистика',
    reason: 'Помощь в кросс-функциональном проекте',
    text: 'Пётр собрал отгрузки за выходные и закрыл разрыв в графике поставок на площадку. Без этой правки месяц пришлось бы переносить.',
    status: 'approved' as const,
  },
]

export const merchItems = [
  { id: 'm-hoodie', title: 'Толстовка', price: 80, sizes: ['S', 'M', 'L', 'XL'] },
  { id: 'm-bottle', title: 'Бутылка', price: 25, sizes: ['Один размер'] },
]

export const coffeeOffer = {
  title: 'Кофе с коллегой',
  collapsed: true,
  enabled: false,
  frequency: 'раз в месяц' as const,
  format: 'на площадке' as const,
  meetingsCount: 0,
  canHideForever: true,
}
