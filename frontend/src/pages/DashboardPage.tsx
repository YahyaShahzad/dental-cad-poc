import { useNavigate } from 'react-router-dom'
import { api } from '../api'
import { Alert, Button, Card, PageTitle, ProgressBar, Spinner, StatusChip, relTime, useAction, useLoad } from '../components/ui'
import type { CaseStatus } from '../types/api'
import './pages.css'

const MATERIAL: Record<string, string> = { zirconia: 'Zirconia', metal: 'Metal', pfm: 'PFM', emax: 'Lithium disilicate' }
export const materialLabel = (m: string) => MATERIAL[m] ?? m

/** S1 DashboardPage: usage card (stub data), pipeline counts and case table (core). */
export function DashboardPage() {
  const nav = useNavigate()
  const act = useAction()
  const usage = useLoad(() => api.getUsage(), [])
  const cases = useLoad(() => api.listCases(), [], d => (d?.some(c => c.status === 'queued' || c.status === 'processing') ? 2000 : 10000))
  const counts = (['queued', 'processing', 'ready_for_review', 'failed'] as CaseStatus[]).map(s => [s, cases.data?.filter(c => c.status === s).length ?? 0] as const)
  const u = usage.data
  const frac = u ? u.used / u.allowance : 0
  return (
    <div className="page">
      <PageTitle>Dashboard</PageTitle>
      <div className="dash-cards">
        <Card title="Cases processed this month" className="usage-card">
          {u ? <>
            <div className="usage-num"><b>{u.used}</b> <span>/ {u.allowance} allowance</span></div>
            <ProgressBar value={frac} />
            {(u.warning ?? (frac >= 0.8 ? `Usage has reached ${Math.floor(frac * 10) * 10}% of your plan allowance.` : null)) && <Alert>{u.warning ?? `Usage has reached ${Math.floor(frac * 10) * 10}% of your plan allowance.`}</Alert>}
          </> : <Spinner />}
        </Card>
        <Card title="Pipeline status">
          <div className="chip-row">{counts.map(([s, n]) => <StatusChip key={s} status={s} count={n} />)}</div>
          <p className="caption">Notifications appear when a design is ready.</p>
        </Card>
      </div>
      <div className="section-head">
        <h2>Cases</h2>
        <Button variant="primary" onClick={() => nav('/cases/new')}>+ New case</Button>
      </div>
      {cases.error && <Alert kind="red">{cases.error.message}</Alert>}
      <div className="table-wrap">
        <table className="data-table cases-table">
          <thead><tr><th>Case</th><th>Tooth (FDI)</th><th>Material</th><th>Status</th><th>Updated</th><th aria-label="Action" /></tr></thead>
          <tbody>
            {cases.loading && !cases.data && <tr><td colSpan={6}><Spinner /></td></tr>}
            {cases.data?.length === 0 && <tr><td colSpan={6} className="muted">No cases yet. Create one with “+ New case”.</td></tr>}
            {cases.data?.map(c => (
              <tr key={c.case_id}>
                <td>#{c.case_number}</td>
                <td>{c.target_fdi}</td>
                <td>{materialLabel(c.material)}</td>
                <td><StatusChip status={c.status} reason={c.status === 'failed' ? c.status_reason : null} /></td>
                <td>{relTime(c.updated_at)}</td>
                <td className="action-cell">
                  {c.action === 'open' && <Button size="md" onClick={() => nav(`/cases/${c.case_id}/workspace`)}>Open</Button>}
                  {c.can_stop && (
                    <Button onClick={async () => {
                      if (!window.confirm(`Stop case #${c.case_number}? Running segmentation or analysis is stopped; you can retry it later.`)) return
                      await act(() => api.stopCase(c.case_id), `Case #${c.case_number} stopped.`); cases.reload()
                    }}>Stop</Button>
                  )}
                  {c.action === 'retry' && c.retry_job_id && (
                    <Button onClick={async () => { await act(() => api.retryJob(c.retry_job_id!), `Case #${c.case_number} queued again.`); cases.reload() }}>Retry</Button>
                  )}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  )
}
