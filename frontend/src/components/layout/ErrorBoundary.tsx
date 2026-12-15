import { Component, type ReactNode } from 'react'

/** Shows a message instead of a white screen when a page crashes while rendering. Resets when the route changes. */
export class ErrorBoundary extends Component<{ children: ReactNode; resetKey?: string }, { error: Error | null }> {
  state: { error: Error | null } = { error: null }

  static getDerivedStateFromError(error: Error) {
    return { error }
  }

  componentDidCatch(error: Error) {
    console.error('page crashed', error)
  }

  componentDidUpdate(prev: { resetKey?: string }) {
    if (prev.resetKey !== this.props.resetKey && this.state.error) this.setState({ error: null })
  }

  render() {
    if (!this.state.error) return this.props.children
    return (
      <div className="page" role="alert">
        <h2>This page could not be shown</h2>
        <p className="muted">{this.state.error.message}</p>
        <button className="btn btn-secondary btn-md" onClick={() => this.setState({ error: null })}>Try again</button>
      </div>
    )
  }
}
