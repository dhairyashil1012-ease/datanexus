import React, { createContext, useContext, useState, useEffect } from 'react'

export interface AuthUser {
  id: number
  username: string
  role: 'SUPER_ADMIN' | 'DATA_ENGINEER' | 'ANNOTATION_MANAGER' | 'ANNOTATOR' | string
}

interface AuthContextType {
  user: AuthUser | null
  token: string | null
  isLoading: boolean
  login: (token: string, user: AuthUser) => void
  logout: () => void
  hasRole: (roles: string[]) => boolean
}

const AuthContext = createContext<AuthContextType>({
  user: null,
  token: null,
  isLoading: true,
  login: () => {},
  logout: () => {},
  hasRole: () => false,
})

export function AuthProvider({ children }: { children: React.ReactNode }) {
  const [user, setUser] = useState<AuthUser | null>(null)
  const [token, setToken] = useState<string | null>(null)
  const [isLoading, setIsLoading] = useState(true)

  useEffect(() => {
    const savedToken = localStorage.getItem('nas_token')
    const savedUser = localStorage.getItem('nas_user')

    if (savedToken && savedUser) {
      try {
        setToken(savedToken)
        setUser(JSON.parse(savedUser))
      } catch {
        localStorage.removeItem('nas_token')
        localStorage.removeItem('nas_user')
      }
    }
    setIsLoading(false)
  }, [])

  const login = (newToken: string, newUser: AuthUser) => {
    setToken(newToken)
    setUser(newUser)
    localStorage.setItem('nas_token', newToken)
    localStorage.setItem('nas_user', JSON.stringify(newUser))
  }

  const logout = () => {
    setToken(null)
    setUser(null)
    localStorage.removeItem('nas_token')
    localStorage.removeItem('nas_user')
    // Trigger backend logout if needed
    fetch('/api/v1/auth/logout', { method: 'POST', credentials: 'include' }).catch(() => {})
  }

  const hasRole = (allowedRoles: string[]) => {
    if (!user) return false
    if (user.role === 'SUPER_ADMIN' || user.role === 'ADMIN') return true
    return allowedRoles.includes(user.role)
  }

  return (
    <AuthContext.Provider value={{ user, token, isLoading, login, logout, hasRole }}>
      {children}
    </AuthContext.Provider>
  )
}

export function useAuth() {
  return useContext(AuthContext)
}
