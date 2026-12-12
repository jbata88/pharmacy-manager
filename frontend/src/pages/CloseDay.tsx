import { useEffect, useState } from 'react'
import { useSearchParams } from 'react-router-dom'
import { api, fmtTime, jod, toFils } from '../api'
import { useAuth } from '../auth'

type Summary = { business_date: string; sales_count: number; void_count: number; total_fils: number; cash_fils: number; card_fils: number; credit_fils: number; tax_fils: number; gross_profit_fils: number; purchases_fils: number; purchase_count: number; discount_fils: number; void_fils: number; return_count?: number; returns_fils?: number; cash_refund_fils?: number; net_sales_fils?: number; purchase_returns_fils?: number }
type Closing = Summary & { id: number; status: string; closed_by: string; closed_at: string; opening_cash_fils: number; expected_cash_fils: number; counted_cash_fils: number | null; cash_difference_fils: number | null; notes: string; reopened_at: string | null; backup?: { path: string | null; extra_path: string | null; extra_error: string | null } }
type Status = { today: string; today_closed: boolean; unclosed_days: string[] }

export default function CloseDay() {
  const { user } = useAuth()
  const [status, setStatus] = useState<Status | null>(null); const [day, setDay] = useState('')
  const [sum, setSum] = useState<Summary | null>(null); const [history, setHistory] = useState<Closing[]>([])
  const [params] = useSearchParams()
  const [opening, setOpening] = useState(''); const [counted, setCounted] = useState(params.get('counted') ?? ''); const [notes, setNotes] = useState('')
  const [err, setErr] = useState(''); const [done, setDone] = useState<Closing | null>(null)

  const load = async () => {
    const st = await api<Status>('/days/status'); setStatus(st)
    setDay(d => d || st.unclosed_days[st.unclosed_days.length - 1] || st.today)
    setHistory(await api<Closing[]>('/days'))
  }
  useEffect(() => { load() }, [])
  useEffect(() => { if (day) api<Summary>(`/days/summary?day=${day}`).then(setSum) }, [day, done])

  const closed = history.find(h => h.business_date === day && h.status === 'closed')
  const expected = toFils(opening) + (sum?.cash_fils ?? 0) - (sum?.cash_refund_fils ?? 0)
  const diff = counted !== '' ? toFils(counted) - expected : null

  const close = async () => {
    setErr('')
    if (!window.confirm(`Close ${day}? No more sales, purchases or voids can be entered for this day.`)) return
    try {
      const c = await api<Closing>('/days/close', { body: { business_date: day, opening_cash_fils: toFils(opening),
        counted_cash_fils: counted === '' ? null : toFils(counted), notes } })
      setDone(c); setOpening(''); setCounted(''); setNotes(''); setDay(''); load()
    } catch (x) { setErr((x as Error).message) }
  }
  const reopen = async (d: string) => {
    if (!window.confirm(`Reopen ${d}? Sales and purchases can be entered for it again.`)) return
    try { await api(`/days/${d}/reopen`, { method: 'POST' }); setDone(null); load() } catch (x) { setErr((x as Error).message) }
  }

  return (
    <div>
      <h2>Close day</h2>
      {status && status.unclosed_days.length > 0 && <div className="error">These past days have sales but were not closed: {status.unclosed_days.join(', ')}. Close the oldest first.</div>}
      {done && <div className="ok">Closed {done.business_date}: {done.sales_count} sales, {jod(done.total_fils)} JOD.
        {done.cash_difference_fils !== null && <> Cash difference {jod(done.cash_difference_fils)} JOD.</>} Backup saved{done.backup?.extra_path ? ' (also to your second backup folder)' : ''}. You can shut down now.</div>}
      {done?.backup?.extra_error && <div className="error">Backup to the second folder failed: {done.backup.extra_error}</div>}
      <section className="card">
        <div className="row">
          <label>Day<select value={day} onChange={e => setDay(e.target.value)}>
            {[...(status?.unclosed_days ?? []), status?.today].filter(Boolean).filter((d, i, a) => a.indexOf(d) === i).map(d =>
              <option key={d} value={d!}>{d === status?.today ? `${d} (today)` : d}</option>)}</select></label>
          {closed && <span className="tag">closed by {closed.closed_by} at {fmtTime(closed.closed_at)}</span>}
        </div>
        {sum && <>
          <div className="tiles">
            <div className="tile"><span>Sales</span><b>{sum.sales_count}</b></div>
            <div className="tile"><span>Total (JOD)</span><b>{jod(sum.total_fils)}</b></div>
            <div className="tile"><span>Cash (JOD)</span><b>{jod(sum.cash_fils)}</b></div>
            <div className="tile"><span>Credit card (JOD)</span><b>{jod(sum.card_fils)}</b></div>
            <div className="tile"><span>On account (JOD)</span><b>{jod(sum.credit_fils)}</b></div>
            <div className="tile"><span>Sale returns ({sum.return_count ?? 0}) (JOD)</span><b>{jod(sum.returns_fils ?? 0)}</b></div>
            <div className="tile"><span>Cash refunded (JOD)</span><b>{jod(sum.cash_refund_fils ?? 0)}</b></div>
            <div className="tile"><span>Net sales after returns (JOD)</span><b>{jod(sum.net_sales_fils ?? sum.total_fils)}</b></div>
            <div className="tile"><span>Discounts given (JOD)</span><b>{jod(sum.discount_fils)}</b></div>
            <div className="tile"><span>Voided sales ({sum.void_count}) (JOD)</span><b>{jod(sum.void_fils)}</b></div>
            <div className="tile"><span>Tax included (JOD)</span><b>{jod(sum.tax_fils)}</b></div>
            <div className="tile"><span>Gross profit (JOD)</span><b>{jod(sum.gross_profit_fils)}</b></div>
            <div className="tile"><span>Purchases ({sum.purchase_count} invoices) (JOD)</span><b>{jod(sum.purchases_fils)}</b></div>
            <div className="tile"><span>Purchase returns (JOD)</span><b>{jod(sum.purchase_returns_fils ?? 0)}</b></div>
          </div>
          {!closed && <>
            <h3>Cash drawer</h3>
            <div className="row">
              <label>Opening cash in drawer (JOD)<input className="money" placeholder="0.000" value={opening} onChange={e => setOpening(e.target.value)} /></label>
              <label>Expected cash (JOD)<input className="money" disabled value={jod(expected)} /></label>
              <label>Counted cash (JOD, optional)<input className="money" placeholder="0.000" value={counted} onChange={e => setCounted(e.target.value)} /></label>
              {diff !== null && <span className={diff === 0 ? 'ok' : 'error'}>{diff === 0 ? 'Cash matches' : `${diff > 0 ? 'Over' : 'Short'} by ${jod(Math.abs(diff))} JOD`}</span>}
            </div>
            <label>Notes<input value={notes} onChange={e => setNotes(e.target.value)} /></label>
            {err && <div className="error">{err}</div>}
            <p><button className="primary big" onClick={close}>Close day {day}</button></p>
          </>}
        </>}
      </section>
      <h3>Past closings</h3>
      <table><thead><tr><th>Day</th><th>Closed by</th><th className="num">Sales</th><th className="num">Total</th><th className="num">Cash</th><th className="num">Card</th><th className="num">Counted cash</th><th className="num">Difference</th><th>Status</th><th /></tr></thead>
        <tbody>{history.map(h => <tr key={h.id} className={h.status === 'closed' ? '' : 'muted'}>
          <td>{h.business_date}</td><td>{h.closed_by}</td><td className="num">{h.sales_count}</td><td className="num">{jod(h.total_fils)}</td>
          <td className="num">{jod(h.cash_fils)}</td><td className="num">{jod(h.card_fils)}</td>
          <td className="num">{h.counted_cash_fils === null ? '—' : jod(h.counted_cash_fils)}</td>
          <td className={`num ${h.cash_difference_fils ? 'bad-text' : ''}`}>{h.cash_difference_fils === null ? '—' : jod(h.cash_difference_fils)}</td>
          <td>{h.status}</td>
          <td>{user?.role === 'admin' && h.status === 'closed' && <button className="link" onClick={() => reopen(h.business_date)}>reopen</button>}</td></tr>)}</tbody></table>
    </div>
  )
}
