import { useState } from 'react'
import { Link, Navigate, useNavigate } from 'react-router-dom'
import { useSession } from '../app/session'
import { API_MODE } from '../api'
import { Alert, Button, Card, Field } from '../components/ui'
import { homeOf } from '../components/layout/AppShell'
import './pages.css'

/** S12 LoginPage (not in the prototypes; designed in their style). Local password sign-in; the diagram's
 *  identity-provider flow (startSignIn, receiveToken) is not part of the POC. */
export function LoginPage() {
  const { login, user } = useSession()
  const nav = useNavigate()
  const [email, setEmail] = useState('')
  const [password, setPassword] = useState('')
  const [error, setError] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)
  if (user) return <Navigate to={homeOf(user.role)} replace />
  return (
    <div className="login-bg">
      <Card className="login-card">
        <div className="brand">Dental CAD</div>
        <div className="caption">AI dental scan analysis · research prototype</div>
        <form onSubmit={async e => {
          e.preventDefault(); setBusy(true); setError(null)
          try { await login(email, password); nav('/') } catch (err) { setError(err instanceof Error ? err.message : String(err)) } finally { setBusy(false) }
        }}>
          <Field label="Email"><input type="email" autoComplete="username" required value={email} onChange={e => setEmail(e.target.value)} /></Field>
          <Field label="Password"><input type="password" autoComplete="current-password" required value={password} onChange={e => setPassword(e.target.value)} /></Field>
          {error && <Alert kind="red">{error}</Alert>}
          <Button variant="primary" type="submit" disabled={busy}>{busy ? 'Signing in…' : 'Sign in'}</Button>
        </form>
        <p className="hint"><Link to="/register">Register a lab</Link> (not part of the POC)</p>
        {API_MODE === 'mock' && <p className="hint">Mock API: sign in as tech@demo.lab, admin@demo.lab or platform@demo.lab with any password.</p>}
      </Card>
    </div>
  )
}
