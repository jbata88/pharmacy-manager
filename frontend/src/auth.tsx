import { createContext, useContext, useEffect, useState, type ReactNode } from 'react'
import { api, setToken, getToken, type User } from './api'

type Ctx = { user: User | null; loading: boolean; login: (u: string, p: string) => Promise<void>; logout: () => void; refresh: () => Promise<void> }
const AuthCtx = createContext<Ctx>(null as unknown as Ctx)
export const useAuth = () => useContext(AuthCtx)

export function AuthProvider({ children }: { children: ReactNode }) {
  const [user, setUser] = useState<User | null>(null)
  const [loading, setLoading] = useState(true)
  const refresh = async () => {
    if (!getToken()) { setUser(null); return }
    try { setUser(await api<User>('/auth/me')) } catch { setUser(null) }
  }
  useEffect(() => {
    refresh().finally(() => setLoading(false))
    const onLogout = () => setUser(null)
    window.addEventListener('pharmacy-logout', onLogout)
    return () => window.removeEventListener('pharmacy-logout', onLogout)
  }, [])
  const login = async (username: string, password: string) => {
    const r = await api<{ token: string; user: User }>('/auth/login', { body: { username, password } })
    setToken(r.token); setUser(r.user)
  }
  const logout = () => { api('/auth/logout', { method: 'POST' }).catch(() => {}); setToken(null); setUser(null) }
  return <AuthCtx.Provider value={{ user, loading, login, logout, refresh }}>{children}</AuthCtx.Provider>
}
