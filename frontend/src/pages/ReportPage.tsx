import { useState } from 'react'
import { Link, useParams } from 'react-router-dom'
import { api } from '../api'
import { Alert, Button, Spinner, ValueBadge, useAction, useLoad } from '../components/ui'
import { ApiError } from '../api/types'
import type { Report, ReportFact } from '../types/api'
import { formatDimension, metricLabels, SCOPES } from '../workspace/dimensions'
import './pages.css'

function FactsTable({ facts, anatomical = false }: { facts: ReportFact[]; anatomical?: boolean }) {
  return <table>
    <thead><tr><th>ID</th><th>Fact</th><th>Value</th><th>Status</th><th>Reason</th></tr></thead>
    <tbody>{facts.map(f => (
      <tr key={f.id} id={`fact-${f.id}`}><td>{f.id}</td>
        <td>{anatomical && f.metric ? metricLabels[f.metric] ?? f.label : f.label}</td>
        <td>{f.value !== null && !f.unit && !Array.isArray(f.value) ? String(f.value) : formatDimension(f.value, f.unit)}</td>
        <td><ValueBadge status={f.status} /></td><td className="muted">{f.reason ?? ''}</td></tr>
    ))}</tbody>
  </table>
}

function Paragraph({ text, ids }: { text: string; ids: Set<string> }) {
  return <p>{text.split(/(\[F\d+\])/).map((part, i) => ids.has(part.slice(1, -1)) && part.startsWith('[')
    ? <a key={i} href={`#fact-${part.slice(1, -1)}`}>{part}</a>
    : part)}</p>
}

type ReportState = { report: Report } | { pending: string }

/** S13 analysis report (C-01): sections from the ReportWriter, the full facts table, the fixed disclaimer. */
export function ReportPage() {
  const { id = '' } = useParams()
  return <CaseReport id={id} key={id} />
}

function CaseReport({ id }: { id: string }) {
  const act = useAction()
  const [requesting, setRequesting] = useState(false)
  const r = useLoad<ReportState>(async () => {
    try { return { report: await api.getReport(id) } }
    catch (error) {
      if (error instanceof ApiError && error.code === 'report_pending') return { pending: error.message }
      throw error
    }
  }, [id], state => state && 'pending' in state ? 1200 : null)
  const d = r.data && 'report' in r.data ? r.data.report : undefined
  const pending = r.data && 'pending' in r.data ? r.data.pending : null
  const dimensions = d?.facts.filter(f => f.group === 'dimensions') ?? []
  const unitEvidence = dimensions.find(f => f.label === 'Physical unit evidence')
  const otherDimensionFacts = dimensions.filter(f => !f.scope && f !== unitEvidence)
  const ids = new Set(d?.facts.map(f => f.id))
  const generation = d?.generation
  const generationLabel = generation ? {
    local_llm: 'Local AI report', template: 'Template report', template_fallback: 'Template fallback',
  }[generation.mode] : d?.writer === 'template' ? 'Template report' : d?.writer
  const refresh = async () => {
    setRequesting(true)
    try {
      const jobs = await act(() => api.runAnalysis(id, ['report']))
      if (jobs) {
        r.setData({ pending: 'Report generation queued…' })
        r.reload()
      }
    } finally { setRequesting(false) }
  }
  const download = () => {
    if (!d) return
    const a = document.createElement('a')
    a.href = URL.createObjectURL(new Blob([JSON.stringify(d, null, 2)], { type: 'application/json' }))
    a.download = `case${d.case_number}_report.json`; a.click()
  }
  return (
    <div className="page">
      <div className="report-actions">
        <Link to={`/cases/${id}/workspace?step=export`}><Button>← Back to workspace</Button></Link>
        <Button variant="primary" onClick={() => window.print()} disabled={!d}>Print / save as PDF</Button>
        <Button onClick={download} disabled={!d}>Download JSON</Button>
        {api.mode === 'real' && <Button onClick={refresh} disabled={requesting || r.loading || !!pending}>
          {requesting ? 'Requesting report…' : 'Generate report'}
        </Button>}
      </div>
      {r.error && <Alert kind="red">{r.error.message}</Alert>}
      {!d && !r.error && <Spinner label={pending ?? 'Loading report…'} />}
      {d && (
        <article className="report">
          <header>
            <div>
              <h1>Analysis report · Case #{d.case_number}</h1>
              <div className="meta">Target tooth FDI {d.target_fdi} · {new Date(d.created_at).toLocaleString()}<br />
                Segmentation model: {d.model_version}<br />{generationLabel}{generation?.mode === 'local_llm' && generation.model ? ` · ${generation.model}` : ''}</div>
            </div>
          </header>
          {d.mock && <Alert>Mock report: produced by the in-browser mock API for interface testing. No model or analysis method ran.</Alert>}
          {generation?.reason && <Alert>{generation.reason}</Alert>}
          {d.sections.map(s => (
            <section key={s.title}>
              <h2>{s.title}<span className="src">{s.source === 'template' ? 'template text' : generation?.mode === 'local_llm' ? 'local AI · fact-checked' : 'AI-assisted'}</span></h2>
              {s.paragraphs.map((p, i) => <Paragraph key={i} text={p} ids={ids} />)}
            </section>
          ))}
          {!!dimensions.length && <section aria-label="Anatomical dimensions">
            <h2>Anatomical dimensions</h2>
            {unitEvidence && <p id={`fact-${unitEvidence.id}`}>{unitEvidence.value === 'verified' ? 'Verified millimetres'
              : unitEvidence.value === 'declared' ? 'Declared millimetres' : 'Unconfirmed native units'}
              {unitEvidence.reason && <span className="muted"> · {unitEvidence.reason}</span>}</p>}
            {!!otherDimensionFacts.length && <FactsTable facts={otherDimensionFacts} />}
            {Object.entries(SCOPES).map(([scope, label]) => {
              const facts = dimensions.filter(f => f.scope === scope)
              return !!facts.length && <div key={scope}><h3>{label}</h3><FactsTable facts={facts} anatomical /></div>
            })}
          </section>}
          <h2>Facts</h2>
          <FactsTable facts={d.facts.filter(f => f.group !== 'dimensions')} />
          <div className="disclaimer"><Alert kind="grey">{d.disclaimer}</Alert></div>
        </article>
      )}
    </div>
  )
}
