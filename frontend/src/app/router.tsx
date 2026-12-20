import { createBrowserRouter } from 'react-router'

import PublicLayout from '../layouts/PublicLayout'
import HomePage from '../pages/HomePage'

export const router = createBrowserRouter([
  {
    element: <PublicLayout />,
    children: [
      {
        path: '/',
        element: <HomePage />,
      },
    ],
  },
])