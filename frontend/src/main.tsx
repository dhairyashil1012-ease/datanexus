import { StrictMode } from 'react'
import { createRoot } from 'react-dom/client'
import { QueryClientProvider } from '@tanstack/react-query'
import { RouterProvider } from 'react-router-dom'

import { queryClient } from '@/lib/queryClient'
import { AuthProvider } from '@/lib/auth'
import { router } from '@/router'
import { Toaster } from '@/components/ui/sonner'
import { initTheme } from '@/theme/redxColors'
import './styles/redx-colors.css'
import './index.css'

initTheme()

createRoot(document.getElementById('root')!).render(
  <StrictMode>
    <QueryClientProvider client={queryClient}>
      <AuthProvider>
        <RouterProvider router={router} />
        <Toaster position="bottom-right" />
      </AuthProvider>
    </QueryClientProvider>
  </StrictMode>,
)
