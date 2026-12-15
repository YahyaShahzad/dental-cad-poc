import { createContext, useCallback, useContext, useEffect, useState, type ReactNode } from 'react'
import { api, ApiError } from '../api'
import type { Role, User } from '../types/api'

interface Session {
  user: User | null
  ready: boolean
  login(email: string, password: string): Promise<void>
  logout(): Promise<void>
  /** Demo role switcher (prototype header select). Null when VITE_DEMO_ROLE_SWITCHER=false. */
  switchRole: ((r: Role) => Promise<void>) | null
}
const Ctx = createContext<Session>(null as unknown as Session)
export const useSession = () => useContext(Ctx)
export const DEMO_SWITCHER = import.meta.env.VITE_DEMO_ROLE_SWITCHER !== 'false'
/** Seeded local-development accounts (backend/app/scripts/seed.py); used only by the demo role switcher. */
const DEMO_ACCOUNTS: Partial<Record<Role, string>> = {
  lab_technician: 'tech@demo.lab', lab_admin: 'admin@demo.lab', platform_admin: 'platform@demo.lab',
}
const DEMO_PASSWORD = import.meta.env.VITE_DEMO_PASSWORD ?? 'demo1234'

export function SessionProvider({ children }: { children: ReactNode }) {
  const [user, setUser] = useState<User | null>(null)
  const [ready, setReady] = useState(false)
  useEffect(() => {
    api.me().then(setUser).catch(e => { if (!(e instanceof ApiError && e.status === 401)) console.error(e) }).finally(() => setReady(true))
  }, [])
  const login = useCallback(async (email: string, password: string) => setUser(await api.login(email, password)), [])
  const logout = useCallback(async () => { await api.logout(); setUser(null) }, [])
  const switchRole = useCallback(async (r: Role) => {
    if (api.demoSetRole) { setUser(await api.demoSetRole(r)); return }
    // Real backend: the role comes from the signed-in account, so switching signs in as the seeded demo account of
    // that role (backend/app/scripts/seed.py). Without one (dentist link) only the menu changes locally.
    const email = DEMO_ACCOUNTS[r]
    if (email) {
      try { setUser(await api.login(email, DEMO_PASSWORD)); return } catch (e) { console.error('demo sign-in failed', e) }
    }
    setUser(u => (u ? { ...u, role: r } : u))
  }, [])
  return <Ctx.Provider value={{ user, ready, login, logout, switchRole: DEMO_SWITCHER ? switchRole : null }}>{children}</Ctx.Provider>
}

export function initials(name: string) {
  return name.split(/\s+/).map(p => p[0]).join('').replace(/[^A-Za-z]/g, '').slice(0, 2).toUpperCase() || '?'
}
