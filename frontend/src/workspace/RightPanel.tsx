import { useState, type ReactNode } from 'react'
import { api } from '../api'
import { Button, Pill, useAction } from '../components/ui'
import type { Case, CaseStatus, Jaw } from '../types/api'
import type { ViewName } from '../viewer/ViewerEngine'
import type { MapMode } from './WorkspacePage'

const TRACK: { key: CaseStatus; label: string }[] = [
  { key: 'queued', label: 'Queued' }, { key: 'processing', label: 'Processing' }, { key: 'ready_for_review', label: 'Ready for review' },
  { key: 'dentist_approval', label: 'Dentist approval (optional)' }, { key: 'exported', label: 'Exported' },
]

/** Status tracker chips above the viewer: reached steps keep their status colour, the rest are grey. */
export function StatusTracker({ status }: { status: CaseStatus }) {
  const cur = status === 'failed' ? 1 : TRACK.findIndex(t => t.key === status)
  return (
    <div className="tracker" aria-label="Case status">
      {TRACK.map((t, i) => (
        <span key={t.key} className={`tchip ${i <= cur ? `reached t-${t.key}` : ''} ${i === cur ? 'current' : ''} ${status === 'failed' && i === 1 ? 't-failed' : ''}`}>
          {status === 'failed' && i === 1 ? 'Failed' : t.label}
        </span>
      ))}
    </div>
  )
}

export function DentistFeedback({ status = 'pending', comments = [] }: { status?: 'pending' | 'approved'; comments?: { text: string; at: string }[] }) {
  return (
    <div className="rp-section">
      <h4>Dentist feedback <span className="opt">(optional)</span></h4>
      <Pill kind={status === 'approved' ? 'green' : 'amber'}>{status === 'approved' ? 'Approved' : 'Pending'}</Pill>
      <p className="caption" style={{ marginTop: 6 }}>Approval and comments from the dentist link appear here.</p>
      {comments.map((c, i) => <p key={i} className="fb-comment">{c.text}</p>)}
    </div>
  )
}

interface Props {
  c: Case
  mapOn: boolean; setMapOn: (v: boolean) => void; mapMode: MapMode
  onView: (v: ViewName) => void
  visible: { upper: boolean; lower: boolean }; setVisible: (v: { upper: boolean; lower: boolean }) => void
  jaws: Jaw[]
  dimensions?: ReactNode
}

export function RightPanel({ c, mapOn, setMapOn, mapMode, onView, visible, setVisible, jaws, dimensions }: Props) {
  const act = useAction()
  const [note, setNote] = useState('')
  const legend = mapMode === 'confidence' ? ['high', 'confidence', 'low'] : ['-0.10', '0.00', '0.10']
  return (
    <aside className="ws-right">
      {dimensions}
      <div className="rp-section">
        <label className="rp-row"><h4>Color map</h4><input type="checkbox" checked={mapOn} onChange={e => setMapOn(e.target.checked)} aria-label="Color map" /></label>
        <div className="ramp" />
        <div className="ramp-labels">{legend.map(l => <span key={l}>{l}</span>)}</div>
        {mapOn && <p className="caption ramp-caption">{mapMode === 'confidence' ? 'Per-face model confidence on the selected jaw.' : 'Undercut depth (mm) on the target tooth for the insertion direction.'}</p>}
      </div>
      <div className="rp-section">
        <h4>Views</h4>
        <div className="views">
          {(['front', 'top', 'left', 'right', 'bottom', 'reset'] as ViewName[]).map(v => (
            <button key={v} className="view-btn" onClick={() => onView(v)}>{v[0].toUpperCase() + v.slice(1)}</button>
          ))}
        </div>
      </div>
      <div className="rp-section">
        <h4>Note</h4>
        <textarea rows={3} placeholder="Click to add notes" value={note} onChange={e => setNote(e.target.value)} aria-label="Note" />
        <Button onClick={() => act(() => api.saveNote(c.case_id, note), 'Note saved.')} style={{ marginTop: 10 }}>Save note</Button>
      </div>
      <div className="rp-section">
        <h4>Model list</h4>
        <label className="rp-row ml"><span>Upper</span><input type="checkbox" disabled={!jaws.includes('upper')} checked={visible.upper && jaws.includes('upper')} onChange={e => setVisible({ ...visible, upper: e.target.checked })} /></label>
        <label className="rp-row ml"><span>Lower</span><input type="checkbox" disabled={!jaws.includes('lower')} checked={visible.lower && jaws.includes('lower')} onChange={e => setVisible({ ...visible, lower: e.target.checked })} /></label>
        <label className="rp-row ml" title="No crown is designed in the POC"><span className="muted">Crown</span><input type="checkbox" disabled checked={false} readOnly /></label>
      </div>
      <DentistFeedback />
    </aside>
  )
}
