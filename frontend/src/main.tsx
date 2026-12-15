import { StrictMode } from 'react'
import { createRoot } from 'react-dom/client'
import { BrowserRouter, Navigate, Outlet, Route, Routes, useLocation } from 'react-router-dom'
import '@fontsource/space-grotesk/400.css'
import '@fontsource/space-grotesk/500.css'
import '@fontsource/space-grotesk/600.css'
import '@fontsource/space-grotesk/700.css'
import './styles/tokens.css'
import { AppShell, homeOf } from './components/layout/AppShell'
import { SessionProvider, useSession } from './app/session'
import { Spinner, ToastProvider } from './components/ui'
import { DashboardPage } from './pages/DashboardPage'
import { CaseFormPage } from './pages/CaseFormPage'
import { AuditPage, PlanPage, PlatformRulesPage, UsersPage } from './pages/AdminPages'
import { LoginPage } from './pages/LoginPage'
import { ReportPage } from './pages/ReportPage'
import { WorkspaceLanding } from './pages/WorkspaceLanding'
import { DentistReviewPage } from './pages/DentistReviewPage'
import { RegisterLabPage } from './pages/RegisterLabPage'
import { AcceptInvitationPage } from './pages/AcceptInvitationPage'
import { WorkspacePage } from './workspace/WorkspacePage'

function RequireAuth() {
  const { user, ready } = useSession()
  const loc = useLocation()
  if (!ready) return <div className="login-bg"><Spinner /></div>
  if (!user) return <Navigate to="/login" replace state={{ from: loc.pathname }} />
  return <Outlet />
}

function Home() {
  const { user } = useSession()
  return <Navigate to={user ? homeOf(user.role) : '/login'} replace />
}

function App() {
  return (
    <BrowserRouter>
      <SessionProvider>
        <ToastProvider>
          <Routes>
            <Route path="/login" element={<LoginPage />} />
            <Route path="/register" element={<RegisterLabPage />} />
            <Route path="/invitations/:token" element={<AcceptInvitationPage />} />
            <Route element={<RequireAuth />}>
              <Route element={<AppShell />}>
                <Route path="/dashboard" element={<DashboardPage />} />
                <Route path="/cases/new" element={<CaseFormPage />} />
                <Route path="/workspace" element={<WorkspaceLanding />} />
                <Route path="/cases/:id/workspace" element={<WorkspacePage />} />
                <Route path="/cases/:id/report" element={<ReportPage />} />
                <Route path="/admin/users" element={<UsersPage />} />
                <Route path="/admin/plan" element={<PlanPage />} />
                <Route path="/admin/audit" element={<AuditPage />} />
                <Route path="/platform/rules" element={<PlatformRulesPage />} />
                <Route path="/review" element={<Navigate to="/review/demo" replace />} />
                <Route path="/review/:token" element={<DentistReviewPage />} />
                <Route path="*" element={<Home />} />
              </Route>
            </Route>
          </Routes>
        </ToastProvider>
      </SessionProvider>
    </BrowserRouter>
  )
}

createRoot(document.getElementById('root')!).render(<StrictMode><App /></StrictMode>)
