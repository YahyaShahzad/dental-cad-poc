import { useState } from 'react'
import { api } from '../api'
import { useSession } from '../app/session'
import { Alert, Button, Card, Field, NotInPoc, PageTitle, Pill, Spinner, useAction, useLoad } from '../components/ui'
import type { MaterialRule, Role } from '../types/api'
import './pages.css'

/** S7 DashboardPage.manageUsers (core minimal: create, change role, deactivate; self-removal refused). */
export function UsersPage() {
  const { user } = useSession()
  const act = useAction()
  const users = useLoad(() => api.listUsers(), [])
  const [adding, setAdding] = useState(false)
  const [form, setForm] = useState({ display_name: '', email: '', role: 'lab_technician' as Role, password: '' })
  return (
    <div className="page">
      <PageTitle>Users &amp; roles</PageTitle>
      <div className="table-wrap">
        <table className="data-table users-table">
          <thead><tr><th>Name</th><th>Role</th><th aria-label="Actions" /></tr></thead>
          <tbody>
            {!users.data && !users.error && <tr><td colSpan={3}><Spinner /></td></tr>}
            {users.error && <tr><td colSpan={3}><LoadError e={users.error} /></td></tr>}
            {users.data?.map(u => {
              const self = u.is_self ?? u.user_id === user?.user_id
              return (
                <tr key={u.user_id}>
                  <td>{u.display_name}{self && <span className="muted"> (you)</span>}</td>
                  <td>
                    <select aria-label={`Role of ${u.display_name}`} value={u.role} onChange={async e => {
                      await act(() => api.assignRole(u.user_id, e.target.value as Role), 'Role updated.'); users.reload()
                    }}>
                      <option value="lab_technician">Technician</option><option value="lab_admin">Lab Admin</option>
                    </select>
                  </td>
                  <td>
                    <Button size="md" disabled={self} title={self ? 'You cannot remove yourself' : undefined}
                      onClick={async () => { await act(() => api.deactivateUser(u.user_id), `${u.display_name} removed.`); users.reload() }}>Remove</Button>
                  </td>
                </tr>
              )
            })}
          </tbody>
        </table>
      </div>
      {!adding ? <div className="add-user"><Button variant="primary" onClick={() => setAdding(true)}>+ Add user</Button></div> : (
        <form className="add-user" onSubmit={async e => {
          e.preventDefault()
          const r = await act(() => api.createUser(form), `${form.display_name} added.`)
          if (r) { setAdding(false); setForm({ display_name: '', email: '', role: 'lab_technician', password: '' }); users.reload() }
        }}>
          <Field label="Name"><input type="text" required value={form.display_name} onChange={e => setForm({ ...form, display_name: e.target.value })} /></Field>
          <Field label="Email"><input type="email" required value={form.email} onChange={e => setForm({ ...form, email: e.target.value })} /></Field>
          <Field label="Initial password"><input type="password" required minLength={8} autoComplete="new-password" value={form.password} onChange={e => setForm({ ...form, password: e.target.value })} /></Field>
          <Field label="Role">
            <select value={form.role} onChange={e => setForm({ ...form, role: e.target.value as Role })}>
              <option value="lab_technician">Technician</option><option value="lab_admin">Lab Admin</option>
            </select>
          </Field>
          <Button variant="primary" type="submit">Add user</Button>
          <Button type="button" onClick={() => setAdding(false)}>Cancel</Button>
        </form>
      )}
    </div>
  )
}

const PLANS = [
  { name: 'Starter', allowance: '50 cases / month' },
  { name: 'Professional', allowance: '200 cases / month' },
  { name: 'Enterprise', allowance: 'Custom allowance' },
]

function LoadError({ e }: { e: Error }) {
  const forbidden = (e as { status?: number }).status === 403
  return <Alert kind="red">{forbidden
    ? 'This page needs a different role. Sign in with the matching account (or pick the role in the header) and try again.'
    : `Could not load: ${e.message}`}</Alert>
}

/** S8 DashboardPage.changePlan (stub: POST /usage/plan returns 501). */
export function PlanPage() {
  const act = useAction()
  const usage = useLoad(() => api.getUsage(), [])
  return (
    <div className="page">
      <PageTitle extra={<Pill>test mode</Pill>}>Subscription plan</PageTitle>
      <div className="plans">
        {(usage.data?.plans?.map(p => ({ name: p.name, allowance: p.monthly_limit ? `${p.monthly_limit} cases / month` : 'Custom allowance' })) ?? PLANS).map(p => {
          const current = usage.data?.plan === p.name
          return (
            <Card key={p.name}>
              <h3>{p.name}</h3>
              <p>{p.allowance}</p>
              {current ? <Button disabled className="current-plan">Current plan</Button>
                : <Button variant="primary" onClick={() => act(() => api.changePlan(p.name))}>Select</Button>}
            </Card>
          )
        })}
      </div>
      <p className="caption foot-caption">Allowances are sample values. No real payment is taken.</p>
    </div>
  )
}

/** S9 DashboardPage.showAuditLog (core, read-only). */
export function AuditPage() {
  const [f, setF] = useState({ case_id: '', user_id: '', day: '' })
  const opts = useLoad(() => api.auditFilters(), [])
  const log = useLoad(() => api.listAudit({ case_id: f.case_id || undefined, user_id: f.user_id || undefined, day: f.day || undefined }), [f.case_id, f.user_id, f.day])
  const fmt = (t: string) => new Date(t).toLocaleTimeString([], { hour: '2-digit', minute: '2-digit', hour12: false })
  return (
    <div className="page">
      <PageTitle>Audit log</PageTitle>
      <div className="filters">
        <select aria-label="Case" value={f.case_id} onChange={e => setF({ ...f, case_id: e.target.value })}>
          <option value="">All cases</option>{opts.data?.cases.map(c => <option key={c.case_id} value={c.case_id}>#{c.case_number}</option>)}
        </select>
        <select aria-label="User" value={f.user_id} onChange={e => setF({ ...f, user_id: e.target.value })}>
          <option value="">All users</option>{opts.data?.users.map(u => <option key={u.user_id} value={u.user_id}>{u.display_name}</option>)}
        </select>
        <input type="date" aria-label="Date" value={f.day} onChange={e => setF({ ...f, day: e.target.value })} />
        <Button onClick={() => setF({ case_id: '', user_id: '', day: '' })}>Clear filters</Button>
      </div>
      <div className="table-wrap">
        <table className="data-table audit-table">
          <thead><tr><th style={{ width: 142 }}>Time</th><th style={{ width: 160 }}>Case</th><th style={{ width: 249 }}>Actor</th><th>Action</th></tr></thead>
          <tbody>
            {!log.data && !log.error && <tr><td colSpan={4}><Spinner /></td></tr>}
            {log.error && <tr><td colSpan={4}><LoadError e={log.error} /></td></tr>}
            {log.data?.length === 0 && <tr><td colSpan={4} className="muted">No entries match these filters.</td></tr>}
            {log.data?.map(e => (
              <tr key={e.audit_id}><td title={new Date(e.at).toLocaleString()}>{fmt(e.at)}</td><td>{e.case_number ? `#${e.case_number}` : '—'}</td><td>{e.actor}</td><td>{e.action}</td></tr>
            ))}
          </tbody>
        </table>
      </div>
      <p className="caption foot-caption">Entries cannot be edited or deleted by lab users.</p>
    </div>
  )
}

/** S10 PlatformAdminPage (stub: seeded reads, writes return 501). */
export function PlatformRulesPage() {
  const act = useAction()
  const rules = useLoad(() => api.getMaterialRules(), [])
  const templates = useLoad(() => api.getTemplates(), [])
  const [edit, setEdit] = useState<Record<string, string>>({})
  const val = (r: MaterialRule, k: keyof MaterialRule) => {
    const v = r[k]
    return edit[`${r.material}.${k}`] ?? (typeof v === 'number' && Number.isFinite(v) ? `${v.toFixed(2)} mm` : '—')
  }
  return (
    <div className="page">
      <PageTitle>Templates &amp; material rules</PageTitle>
      <div className="table-wrap">
        <table className="data-table rules-table">
          <thead><tr><th style={{ width: 116 }}>Material</th><th>Min. thickness</th><th>Cement gap</th><th>Contact tol.</th><th style={{ width: 228 }}>Source</th></tr></thead>
          <tbody>
            {!rules.data && !rules.error && <tr><td colSpan={5}><Spinner /></td></tr>}
            {rules.error && <tr><td colSpan={5}><LoadError e={rules.error} /></td></tr>}
            {rules.data?.map(r => (
              <tr key={r.material}>
                <td>{r.material}</td>
                {(['min_thickness_mm', 'cement_gap_mm', 'contact_tol_mm'] as const).map(k => (
                  <td key={k}><input type="text" aria-label={`${r.material} ${k}`} value={val(r, k)} onChange={e => setEdit({ ...edit, [`${r.material}.${k}`]: e.target.value })} /></td>
                ))}
                <td>{r.source}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <p className="caption" style={{ margin: '8px 0' }}>Sample values only – replace with sourced values. A change applies to new cases only.</p>
      <Card className="template-card">
        <h3 className="card-title" style={{ margin: 0 }}>Tooth template library</h3>
        <div className="row">
          <span>{templates.data ? (templates.data.length ? templates.data.join(' · ') + ' templates' : 'No templates seeded') : templates.error ? <LoadError e={templates.error} /> : '…'}</span>
          <Button onClick={() => act(() => api.updateTemplates())}>Update library</Button>
          <Button variant="primary" onClick={() => act(() => api.saveMaterialRules(rules.data ?? []))}>Save material rules</Button>
        </div>
      </Card>
      <Card className="template-card">
        <h3 className="card-title" style={{ margin: 0 }}>Lab accounts</h3>
        <div className="row">
          <span>List, suspend and reactivate labs (PlatformAdminPage: listLabs, suspendLab, reactivateLab).</span>
          <Button disabled>Suspend lab</Button>
          <Button disabled>Reactivate lab</Button>
        </div>
      </Card>
      <div style={{ marginTop: 14, maxWidth: 1080 }}><NotInPoc>Templates and material rules are read-only seed data in the POC; saving calls stub endpoints. Lab management is not built.</NotInPoc></div>
    </div>
  )
}
