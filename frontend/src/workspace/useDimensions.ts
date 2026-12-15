import { useEffect, useState } from 'react'
import { api } from '../api'
import type { DimensionsAnalysis, DimensionIdentity, DimensionsResult } from '../types/dimensions'
import { matchesDimensions } from './dimensions'

export function useDimensions(identity: DimensionIdentity | null, revision: number, caseJobId?: string) {
  const key = identity ? JSON.stringify([identity, revision, caseJobId]) : ''
  const [state, setState] = useState<{
    key: string; entry: DimensionsAnalysis | null; error: string | null; loading: boolean
  }>()

  useEffect(() => {
    if (!identity || !key) return
    const abort = new AbortController()
    let timer: ReturnType<typeof setTimeout>
    let loadedJob = ''
    let stored: DimensionsResult | null = null
    const load = async () => {
      let interval = 3000
      try {
        const current = await api.getDimensions(identity.case_id, abort.signal)
        if (abort.signal.aborted) return
        if (current?.job.status === 'queued' || current?.job.status === 'running') interval = 850
        if (current?.result && matchesDimensions(current.result.inputs, identity, false)) {
          if (loadedJob !== current.job.job_id) {
            setState({ key, entry: { ...current, result: null }, error: null, loading: true })
            const result = await api.getDimensionsResult(current.job.job_id, abort.signal)
            if (abort.signal.aborted) return
            stored = matchesDimensions(result.inputs, current.result.inputs) ? result : null
            loadedJob = current.job.job_id
          }
          setState({ key, entry: { ...current, result: stored }, error: null, loading: false })
        } else {
          setState({ key, entry: current, error: null, loading: false })
        }
      } catch (error) {
        if (!abort.signal.aborted) setState({ key, entry: null, error: error instanceof Error ? error.message : String(error), loading: false })
      } finally {
        if (!abort.signal.aborted) timer = setTimeout(load, interval)
      }
    }
    void load()
    return () => { abort.abort(); clearTimeout(timer) }
    // The key captures every field of the identity and the request revision.
  }, [key]) // eslint-disable-line react-hooks/exhaustive-deps

  return key && state?.key === key ? state : { entry: null, error: null, loading: !!key }
}
