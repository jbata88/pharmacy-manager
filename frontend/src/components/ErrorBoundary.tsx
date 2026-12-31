import { Component, type ReactNode } from 'react'
import { clearDrafts } from './draft'

/** If a screen fails to draw, show this instead of a blank page, with a way out. */
export default class ErrorBoundary extends Component<{ children: ReactNode; resetKey: string }, { failed: boolean }> {
  state = { failed: false }
  static getDerivedStateFromError() { return { failed: true } }
  componentDidCatch(e: unknown) { console.error(e) }
  componentDidUpdate(prev: { resetKey: string }) { if (prev.resetKey !== this.props.resetKey && this.state.failed) this.setState({ failed: false }) }
  render() {
    if (!this.state.failed) return this.props.children
    return <div className="card">
      <h2>This screen could not be shown</h2>
      <p>Your saved data is safe. Try again first. If it still does not open, clear the unsaved entries: this empties only invoices that were typed and not saved.</p>
      <button className="primary" onClick={() => window.location.reload()}>Try again</button>{' '}
      <button onClick={() => { clearDrafts(); window.location.reload() }}>Clear unsaved entries</button>
    </div>
  }
}
