import { useEffect, useRef, useState } from 'react'
import { NavLink, Outlet, useLocation, useNavigate } from 'react-router-dom'
import { ErrorBoundary } from './ErrorBoundary'
import { initials, useSession } from '../../app/session'
import type { Role } from '../../types/api'
import { API_MODE } from '../../api'
import './layout.css'

export type { Role }

export const ROLE_LABEL: Record<Role, string> = {
  lab_technician: 'Lab Technician',
  lab_admin: 'Lab Admin',
  platform_admin: 'Platform Admin',
  dentist_link: 'Dentist (case link)',
}

const BADGE: Record<Role, string> = {
  lab_technician: 'LAB TECHNICIAN',
  lab_admin: 'LAB ADMIN',
  platform_admin: 'PLATFORM ADMIN',
  dentist_link: 'DENTIST · AUTHORIZED CASE LINK',
}

// Menus exactly as in the prototypes (lab tech 1, lab admin 1, platform admin, Dentist link).
export const MENU: Record<Role, { label: string; to: string; match?: RegExp }[]> = {
  lab_technician: [
    { label: 'Dashboard & usage', to: '/dashboard' },
    { label: 'Create case', to: '/cases/new' },
    { label: 'Crown workspace', to: '/workspace', match: /^\/(workspace|cases\/[^/]+\/(workspace|report))/ },
  ],
  lab_admin: [
    { label: 'Dashboard & usage', to: '/dashboard', match: /^\/(dashboard|cases\/)/ },
    { label: 'Lab users & roles', to: '/admin/users' },
    { label: 'Subscription plan', to: '/admin/plan' },
    { label: 'Audit log', to: '/admin/audit' },
  ],
  platform_admin: [{ label: 'Templates & rules', to: '/platform/rules' }],
  dentist_link: [{ label: 'Crown workspace', to: '/review/demo', match: /^\/review/ }],
}

export const homeOf = (r: Role) => MENU[r][0].to

export function AppShell() {
  const { user, switchRole, logout } = useSession()
  const nav = useNavigate()
  const loc = useLocation()
  const [menuOpen, setMenuOpen] = useState(false)
  const [drawer, setDrawer] = useState(false)
  const ref = useRef<HTMLDivElement>(null)
  useEffect(() => {
    const close = (e: MouseEvent) => ref.current && !ref.current.contains(e.target as Node) && setMenuOpen(false)
    document.addEventListener('mousedown', close)
    return () => document.removeEventListener('mousedown', close)
  }, [])
  useEffect(() => setDrawer(false), [loc.pathname])
  if (!user) return null
  const role = user.role
  return (
    <div className={`shell ${drawer ? 'drawer-open' : ''}`}>
      <header className="shell-header">
        <button className="hamburger" aria-label="Menu" onClick={() => setDrawer(d => !d)}>☰</button>
        <div className="brand">Dental CAD</div>
        <span className="role-badge"><i />{BADGE[role]}</span>
        {API_MODE === 'mock' && <span className="mode-tag" title="VITE_API_MODE=mock: data comes from the in-browser mock API">mock API</span>}
        <div className="header-right">
          {switchRole && (
            <select aria-label="Role (demo)" value={role} onChange={async e => { const r = e.target.value as Role; await switchRole(r); nav(homeOf(r)) }}>
              {(Object.keys(ROLE_LABEL) as Role[]).map(r => <option key={r} value={r}>{ROLE_LABEL[r]}</option>)}
            </select>
          )}
          <div className="avatar-wrap" ref={ref}>
            <button className="avatar" aria-label="Account" onClick={() => setMenuOpen(o => !o)}>{initials(user.display_name)}</button>
            {menuOpen && (
              <div className="avatar-menu">
                <div className="avatar-name">{user.display_name}<span>{user.email}</span></div>
                <button onClick={async () => { await logout(); nav('/login') }}>Log out</button>
              </div>
            )}
          </div>
        </div>
      </header>
      <nav className="shell-sidebar">
        <div className="menu-title">MENU</div>
        {MENU[role].map(item => (
          <NavLink key={item.to} to={item.to}
            className={({ isActive }) => 'menu-item' + (isActive || item.match?.test(loc.pathname) ? ' active' : '')}>
            {item.label}
          </NavLink>
        ))}
      </nav>
      <main className="shell-content"><ErrorBoundary resetKey={loc.pathname}><Outlet /></ErrorBoundary></main>
    </div>
  )
}
