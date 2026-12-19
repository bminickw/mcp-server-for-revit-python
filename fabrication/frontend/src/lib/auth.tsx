import { createContext, useCallback, useContext, useEffect, useState, type ReactNode } from 'react'
import { api, getToken, setToken } from '../api/client'
import type { Role, User } from '../api/types'

interface AuthState {
  user: User | null
  loading: boolean
  login: (email: string, password: string) => Promise<void>
  logout: () => void
  can: (...roles: Role[]) => boolean
}

const Ctx = createContext<AuthState>(null!)

export function AuthProvider({ children }: { children: ReactNode }) {
  const [user, setUser] = useState<User | null>(null)
  const [loading, setLoading] = useState<boolean>(!!getToken())

  useEffect(() => {
    if (getToken()) {
      api<User>('/auth/me').then(setUser).catch(() => setToken(null)).finally(() => setLoading(false))
    }
    const onLogout = () => setUser(null)
    window.addEventListener('sbfab:logout', onLogout)
    return () => window.removeEventListener('sbfab:logout', onLogout)
  }, [])

  const login = useCallback(async (email: string, password: string) => {
    const t = await api<{ access_token: string }>('/auth/login/json', { method: 'POST', json: { email, password } })
    setToken(t.access_token)
    setUser(await api<User>('/auth/me'))
  }, [])

  const logout = useCallback(() => { setToken(null); setUser(null) }, [])
  const can = useCallback((...roles: Role[]) => !!user && (user.role === 'admin' || roles.includes(user.role)), [user])

  return <Ctx.Provider value={{ user, loading, login, logout, can }}>{children}</Ctx.Provider>
}

export const useAuth = () => useContext(Ctx)
