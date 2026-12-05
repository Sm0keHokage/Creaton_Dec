import { createBrowserRouter } from 'react-router'
import { AppLayout } from '@/widgets/layout/index.ts'
import { AssistantPage } from '@/pages/assistant/index.ts'
import { CatalogPage, ServicePage } from '@/pages/catalog/index.ts'
import { CoffeePage } from '@/pages/coffee/index.ts'
import { HomePage } from '@/pages/home/index.ts'
import { NotFoundPage } from '@/pages/not-found/index.ts'
import { ProfilePage } from '@/pages/profile/index.ts'
import { SearchPage } from '@/pages/search/index.ts'
import { TeamPage } from '@/pages/team/index.ts'
import { ThanksPage } from '@/pages/thanks/index.ts'
import { TicketDetailsPage, TicketFormPage, TicketsPage } from '@/pages/tickets/index.ts'

export const router = createBrowserRouter([
  {
    path: '/',
    element: <AppLayout />,
    children: [
      { index: true, element: <HomePage /> },
      { path: 'search', element: <SearchPage /> },
      { path: 'catalog', element: <CatalogPage /> },
      { path: 'catalog/:categoryId', element: <CatalogPage /> },
      { path: 'services/:serviceId', element: <ServicePage /> },
      { path: 'tickets', element: <TicketsPage /> },
      { path: 'tickets/free', element: <TicketFormPage kind="free" /> },
      { path: 'tickets/new/:serviceId', element: <TicketFormPage kind="service" /> },
      { path: 'tickets/:ticketId', element: <TicketDetailsPage /> },
      { path: 'assistant', element: <AssistantPage /> },
      { path: 'thanks', element: <ThanksPage key="thanks" /> },
      { path: 'thanks/new', element: <ThanksPage key="thanks-new" /> },
      { path: 'thanks/mine', element: <ThanksPage key="thanks-mine" /> },
      { path: 'feed', element: <ThanksPage key="feed" /> },
      { path: 'merch', element: <ThanksPage key="merch" /> },
      { path: 'coffee', element: <CoffeePage /> },
      { path: 'team', element: <TeamPage /> },
      { path: 'me', element: <ProfilePage /> },
      { path: 'me/grains', element: <ProfilePage /> },
      { path: 'me/settings', element: <ProfilePage /> },
      { path: '*', element: <NotFoundPage /> },
    ],
  },
])
