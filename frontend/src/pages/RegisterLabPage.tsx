import { useState } from 'react'
import { Link } from 'react-router-dom'
import { Button, Card, Field, NotInPoc } from '../components/ui'
import './pages.css'

/** RegisterLabPage «boundary» (UC19 Register lab): submitRegistration, showVerifyNotice, showError.
 *  Not part of the POC: the form is shown for structure only and sends nothing (LabController returns 501). */
export function RegisterLabPage() {
  const [form, setForm] = useState({ labName: '', adminName: '', email: '', password: '' })
  const set = (k: keyof typeof form) => (e: React.ChangeEvent<HTMLInputElement>) => setForm({ ...form, [k]: e.target.value })
  return (
    <div className="login-bg">
      <Card className="login-card">
        <div className="brand">Register a lab</div>
        <div className="caption">Create a lab account and its first Lab Admin</div>
        <form onSubmit={e => e.preventDefault()}>
          <Field label="Lab name"><input value={form.labName} onChange={set('labName')} /></Field>
          <Field label="Your name"><input value={form.adminName} onChange={set('adminName')} /></Field>
          <Field label="Email"><input type="email" value={form.email} onChange={set('email')} /></Field>
          <Field label="Password"><input type="password" value={form.password} onChange={set('password')} /></Field>
          <NotInPoc>Lab registration and e-mail verification are not built. Demo labs and users are seeded.</NotInPoc>
          <Button variant="primary" type="submit" disabled>Register</Button>
        </form>
        <p className="hint"><Link to="/login">Back to sign in</Link></p>
      </Card>
    </div>
  )
}
