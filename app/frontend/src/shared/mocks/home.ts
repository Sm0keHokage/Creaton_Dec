import type { PersonaId } from './profile.ts'

export type HomeFrequent = {
  serviceId: string
  title: string
  meta: string
  action: 'repeat' | 'create'
}

export type HomeNewsItem = {
  id: string
  date: string
  site: string
  title: string
}

export type HomeBanner = {
  kind: 'favorite' | 'newcomer'
  eyebrow: string
  title: string
  text: string
  serviceId?: string
}

export type HomeView = {
  recentSearches: { label: string; query: string }[]
  frequentTitle: string
  frequentCaption: string
  frequent: HomeFrequent[]
  banner: HomeBanner | null
  thanksCount: number
  news: HomeNewsItem[]
  showTeam: boolean
  teamThanks: number
  teamUndescribed: number
  assistantUnread: number
}

const olgaNews: HomeNewsItem[] = [
  {
    id: 'olga-1',
    date: '03.12',
    site: 'Все площадки',
    title: 'Закрытие года по МСФО: график сдачи документов',
  },
  {
    id: 'olga-2',
    date: '02.12',
    site: 'Все площадки',
    title: '12 декабря ЭДО Диадок будет недоступен с 20:00 до 22:00',
  },
  {
    id: 'olga-3',
    date: '01.12',
    site: 'Площадка «Азот»',
    title: 'ОРК площадки «Азот» с 9 декабря работает до 18:00',
  },
]

const ivanNews: HomeNewsItem[] = [
  {
    id: 'ivan-1',
    date: '04.12',
    site: 'Все площадки',
    title: 'Как работает новый Сервисный портал: видео на 1 минуту',
  },
  {
    id: 'ivan-2',
    date: '03.12',
    site: 'Площадка «Азот»',
    title: 'Пропуск на парковку теперь оформляется на портале',
  },
  {
    id: 'ivan-3',
    date: '01.12',
    site: 'Все площадки',
    title: 'Корпоративная библиотека открыла онлайн-доступ',
  },
]

const annaNews: HomeNewsItem[] = [
  {
    id: 'anna-1',
    date: '03.12',
    site: 'Все площадки',
    title: 'Новые сроки подачи заявок на закрытие года',
  },
  {
    id: 'anna-2',
    date: '02.12',
    site: 'Площадка «Азот»',
    title: 'Пропуск на парковку теперь оформляется на портале',
  },
  {
    id: 'anna-3',
    date: '01.12',
    site: 'Все площадки',
    title: 'Как повторить заявку в один клик',
  },
]

export const homeViews: Record<PersonaId, HomeView> = {
  olga: {
    recentSearches: [
      { label: 'Акт сверки', query: 'акт сверки' },
      { label: 'Робот УУО МСФО', query: 'робот мсфо' },
      { label: 'Справка 2-НДФЛ', query: 'справка 2ндфл' },
    ],
    frequentTitle: 'Частые запросы',
    frequentCaption: 'Подобрано по вашим заявкам',
    frequent: [
      { serviceId: 'finance-robots', title: 'Запуск робота УУО МСФО', meta: '9 раз · последняя 02.12', action: 'repeat' },
      { serviceId: 'finance-close', title: 'Закрытие месяца МСФО', meta: '6 раз · последняя 29.11', action: 'repeat' },
      { serviceId: 'finance-edo', title: 'ЭДО Диадок: доступ', meta: '4 раза · последняя 21.11', action: 'repeat' },
      { serviceId: 'finance-adjust', title: 'Корректировка документов', meta: '3 раза · последняя 18.11', action: 'repeat' },
    ],
    banner: {
      kind: 'favorite',
      eyebrow: 'Подсказка',
      title: 'Вы трижды подавали «Корректировку документов»',
      text: 'Добавьте услугу в «Избранное» — она будет на главной в один клик.',
      serviceId: 'finance-adjust',
    },
    thanksCount: 3,
    news: olgaNews,
    showTeam: false,
    teamThanks: 0,
    teamUndescribed: 0,
    assistantUnread: 2,
  },
  ivan: {
    recentSearches: [
      { label: 'Справка с места работы', query: 'справка с места работы' },
      { label: 'Доступ к почте', query: 'доступ к почте' },
      { label: 'Пропуск', query: 'пропуск' },
    ],
    frequentTitle: 'Популярное в подразделении',
    frequentCaption: 'Ваших заявок пока нет — показываем, что чаще заказывают коллеги',
    frequent: [
      { serviceId: 'access-folder', title: 'Доступ к сетевой папке', meta: 'Заказывают чаще всего', action: 'create' },
      { serviceId: 'password-reset', title: 'Сброс пароля', meta: 'Если забыли пароль', action: 'create' },
      { serviceId: 'cert-work', title: 'Справка с места работы', meta: 'Готова за 2 рабочих дня', action: 'create' },
      { serviceId: 'tech-install', title: 'Установить программу', meta: 'Из списка разрешённого ПО', action: 'create' },
    ],
    banner: {
      kind: 'newcomer',
      eyebrow: 'Новичкам',
      title: 'Как подать заявку за 30 секунд',
      text: 'Покажем на примере справки 2-НДФЛ: найти услугу, проверить поля, отправить.',
    },
    thanksCount: 3,
    news: ivanNews,
    showTeam: false,
    teamThanks: 0,
    teamUndescribed: 0,
    assistantUnread: 2,
  },
  anna: {
    recentSearches: [
      { label: 'Доступ к папке', query: 'доступ к папке' },
      { label: 'Картридж', query: 'картридж' },
      { label: 'Справка 2-НДФЛ', query: 'справка 2ндфл' },
    ],
    frequentTitle: 'Частые запросы',
    frequentCaption: 'Подобрано по вашим заявкам',
    frequent: [
      { serviceId: 'access-folder', title: 'Доступ к сетевой папке', meta: '5 раз · последняя 01.12', action: 'repeat' },
      { serviceId: 'contractor-account', title: 'Продление учётки подрядчика', meta: '3 раза · последняя 15.11', action: 'repeat' },
      { serviceId: 'tech-cartridge', title: 'Замена картриджа', meta: '4 раза · последняя 28.11', action: 'repeat' },
      { serviceId: 'cert-2ndfl', title: 'Справка 2-НДФЛ', meta: '2 раза · последняя 10.10', action: 'repeat' },
    ],
    banner: null,
    thanksCount: 3,
    news: annaNews,
    showTeam: true,
    teamThanks: 12,
    teamUndescribed: 2,
    assistantUnread: 2,
  },
  polina: {
    recentSearches: [
      { label: 'Справка 2-НДФЛ', query: 'справка 2ндфл' },
      { label: 'Не печатает принтер', query: 'не печатает принтер' },
    ],
    frequentTitle: 'Популярное в подразделении',
    frequentCaption: 'Ваших заявок пока нет — показываем, что чаще заказывают коллеги',
    frequent: [
      { serviceId: 'tech-printer', title: 'Проблема с принтером', meta: 'Частый запрос на площадке', action: 'create' },
      { serviceId: 'cert-2ndfl', title: 'Справка 2-НДФЛ', meta: 'Готова за 3 рабочих дня', action: 'create' },
      { serviceId: 'tech-move', title: 'Переезд рабочего места', meta: 'Услуга новой бизнес-единицы', action: 'create' },
    ],
    banner: {
      kind: 'newcomer',
      eyebrow: 'Новичкам',
      title: 'Как подать заявку за 30 секунд',
      text: 'Покажем на примере справки 2-НДФЛ: найти услугу, проверить поля, отправить.',
    },
    thanksCount: 0,
    news: ivanNews,
    showTeam: false,
    teamThanks: 0,
    teamUndescribed: 0,
    assistantUnread: 0,
  },
}

export const favoriteLabels: Record<string, string> = {
  'finance-robots': 'Робот УУО МСФО',
  'finance-close': 'Закрытие месяца МСФО',
  'finance-edo': 'ЭДО Диадок',
  'finance-act': 'Акт сверки',
  'finance-invoice': 'Внести счёт',
  'access-folder': 'Доступ к сетевой папке',
  'cert-2ndfl': 'Справка 2-НДФЛ',
  'tech-cartridge': 'Замена картриджа',
  'password-reset': 'Сброс пароля',
  'access-1c': 'Доступ в 1С',
  'tech-install': 'Установить программу',
  substitution: 'Замещение на отпуск',
  'mail-group': 'Группа рассылки',
}

export const homeCategoryOrder = [
  'finance',
  'access',
  'tech',
  'hr',
  'account',
  'broken',
  'systems',
  'vacation',
] as const

export const homeCategoryBlurbs: Record<string, string> = {
  finance: 'Роботы МСФО, ЭДО, акты сверки',
  access: '1С, папки, VPN, почта коллеги',
  tech: 'ПО, принтер, переезд места',
  hr: '2-НДФЛ, с места работы, 182н',
  account: 'Сброс пароля, подрядчики',
  broken: 'Компьютер, программа, почта',
  systems: 'Отчёты, данные, доработки',
  vacation: 'Замещение, автоответ',
}

export const onboardingSteps = [
  {
    title: 'Ищите своими словами',
    text: 'Напишите, что случилось, — поиск поймёт и сокращения, и опечатки.',
    next: 'Далее',
  },
  {
    title: 'Соберите своё избранное',
    text: 'Нажмите на звезду у услуги — она появится здесь. До 8 услуг, порядок меняется перетаскиванием.',
    next: 'Далее',
  },
  {
    title: 'Не знаете, как назвать услугу?',
    text: 'Спросите помощника. Рута подберёт услугу и оформит заявку из вашего текста.',
    next: 'Готово',
  },
] as const
