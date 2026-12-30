import { useEffect, useState } from 'react'
import { Link } from 'react-router-dom'
import { api, fmtTime, jod } from '../api'

type Month = { month: string; sales_count: number; total_fils: number; cash_fils: number; card_fils: number; credit_fils: number; gross_profit_fils: number; purchases_fils: number }
type Summary = {
  year: number; stock_as_of: string; sales_count: number; void_count: number; void_fils: number; total_fils: number; cash_fils: number; card_fils: number
  credit_fils: number; tax_fils: number; discount_fils: number; gross_profit_fils: number; purchases_fils: number; purchase_count: number
  stock_value_fils: number; stock_batches: number; expired_value_fils: number; expired_batches: number; months: Month[]
  days_closed: number; unclosed_days: string[]
  closed: { status: string; closed_by: string; closed_at: string; backup_path: string; notes: string; closed_through: string; early: boolean } | null
}
const dmy = (d: string) => d.split('-').reverse().join('/')
const MONTHS = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec']

export default function CloseYear() {
  const [years, setYears] = useState<{ year: number; status: string }[]>([])
  const [year, setYear] = useState(0); const [s, setS] = useState<Summary | null>(null)
  const [notes, setNotes] = useState(''); const [err, setErr] = useState(''); const [msg, setMsg] = useState('')
  const [early, setEarly] = useState(false); const [todayClosed, setTodayClosed] = useState(false)
  const loadYears = () => api<{ year: number; status: string }[]>('/years').then(ys => {
    setYears(ys)
    // default: the most recent year that is not closed yet and has ended, else the current year
    const cur = new Date().getFullYear()
    setYear(y => y || (ys.find(x => x.status !== 'closed' && x.year < cur)?.year ?? cur))
  })
  useEffect(() => { loadYears() }, [])
  const load = () => { if (year) { setS(null); api<Summary>(`/years/${year}/summary`).then(setS) } }
  useEffect(load, [year])
  useEffect(() => { setEarly(false); api<{ today_closed: boolean }>('/days/status').then(d => setTodayClosed(d.today_closed)) }, [year])

  const today = new Date(); const cur = today.getFullYear()
  const isLastDay = today.getMonth() === 11 && today.getDate() === 31
  const canCloseNow = year < cur || (year === cur && isLastDay)

  const run = async (fn: () => Promise<unknown>, ok: string) => {
    setErr(''); setMsg('')
    try { await fn(); setMsg(ok); loadYears(); load() } catch (x) { setErr((x as Error).message) }
  }
  const close = () => {
    if (!window.confirm(`Close the year ${year}?\n\nAfter this, nothing dated ${year} can be added or changed (sales, voids, purchases, day reopening). The year's figures are saved and a year-end backup is kept. Stock carries over to the new year.`)) return
    run(() => api('/years/close', { body: { year, notes } }), `The year ${year} is closed and a year-end backup was saved.`)
  }
  const closeEarly = () => {
    if (!window.confirm(`Close the year ${year} early, up to today?\n\nEverything dated ${year} up to today is locked. From tomorrow you can sell and buy as usual. After 31 December, close the year again to include the days after today. An admin can reopen the year at any time.`)) return
    run(() => api('/years/close', { body: { year, notes, early: true } }), `The year ${year} is closed up to today and a backup was saved.`)
  }
  const reopen = () => {
    if (!window.confirm(`Reopen ${year}? Its days and invoices can be changed again until you close it again.`)) return
    run(() => api(`/years/${year}/reopen`, { method: 'POST' }), `${year} was reopened.`)
  }

  return (
    <div>
      <h2>Close year</h2>
      <div className="row">
        <label>Year<select value={year} onChange={e => setYear(+e.target.value)}>
          {years.map(y => <option key={y.year} value={y.year}>{y.year}{y.status === 'closed' ? ' (closed)' : y.year === cur ? ' (current)' : ''}</option>)}</select></label>
        {s?.closed && <span className="tag">closed by {s.closed.closed_by} on {fmtTime(s.closed.closed_at)}</span>}
      </div>
      {err && <div className="error">{err}</div>}{msg && <div className="ok">{msg}</div>}
      {!s ? <p className="muted">Loading…</p> : <>
        {(!s.closed || s.closed.early) && s.unclosed_days.length > 0 && <div className="error">
          {s.unclosed_days.length} day(s) in {year} have sales but were not closed: {s.unclosed_days.slice(0, 8).join(', ')}{s.unclosed_days.length > 8 ? '…' : ''}.
          Close them first in <Link to="/close-day">Close day</Link>.</div>}
        <h3>Sales and purchases in {year}</h3>
        <div className="tiles">
          <div className="tile"><span>Sales</span><b>{s.sales_count}</b></div>
          <div className="tile"><span>Total sales (JOD)</span><b>{jod(s.total_fils)}</b></div>
          <div className="tile"><span>Cash (JOD)</span><b>{jod(s.cash_fils)}</b></div>
          <div className="tile"><span>Credit card (JOD)</span><b>{jod(s.card_fils)}</b></div>
          <div className="tile"><span>On account (JOD)</span><b>{jod(s.credit_fils)}</b></div>
          <div className="tile"><span>Discounts (JOD)</span><b>{jod(s.discount_fils)}</b></div>
          <div className="tile"><span>Voided sales ({s.void_count}) (JOD)</span><b>{jod(s.void_fils)}</b></div>
          <div className="tile"><span>Tax included (JOD)</span><b>{jod(s.tax_fils)}</b></div>
          <div className="tile"><span>Gross profit (JOD)</span><b>{jod(s.gross_profit_fils)}</b></div>
          <div className="tile"><span>Purchases ({s.purchase_count} invoices) (JOD)</span><b>{jod(s.purchases_fils)}</b></div>
        </div>
        <h3>Stock on {s.stock_as_of}</h3>
        <div className="tiles">
          <div className="tile"><span>Stock value at cost (JOD)</span><b>{jod(s.stock_value_fils)}</b></div>
          <div className="tile"><span>Batches in stock</span><b>{s.stock_batches}</b></div>
          <div className={`tile ${s.expired_batches ? 'bad' : ''}`}><span>Of which expired ({s.expired_batches} batches) (JOD)</span><b>{jod(s.expired_value_fils)}</b></div>
          <div className="tile"><span>Days closed in {year}</span><b>{s.days_closed}</b></div>
        </div>
        <h3>By month</h3>
        <table><thead><tr><th>Month</th><th className="num">Sales</th><th className="num">Total</th><th className="num">Cash</th><th className="num">Card</th><th className="num">On account</th><th className="num">Gross profit</th><th className="num">Purchases</th></tr></thead>
          <tbody>{s.months.map(m => <tr key={m.month}><td>{MONTHS[+m.month.slice(5) - 1]} {m.month.slice(0, 4)}</td>
            <td className="num">{m.sales_count}</td><td className="num">{jod(m.total_fils)}</td><td className="num">{jod(m.cash_fils)}</td>
            <td className="num">{jod(m.card_fils)}</td><td className="num">{jod(m.credit_fils)}</td><td className="num">{jod(m.gross_profit_fils)}</td>
            <td className="num">{jod(m.purchases_fils)}</td></tr>)}</tbody>
          <tfoot><tr><th>Total</th><th className="num">{s.sales_count}</th><th className="num">{jod(s.total_fils)}</th><th className="num">{jod(s.cash_fils)}</th>
            <th className="num">{jod(s.card_fils)}</th><th className="num">{jod(s.credit_fils)}</th><th className="num">{jod(s.gross_profit_fils)}</th><th className="num">{jod(s.purchases_fils)}</th></tr></tfoot></table>
        <section className="card">
          {s.closed ? <>
            <p>This year is closed. The figures above are the ones saved at closing. Year-end backup: <code>{s.closed.backup_path || '—'}</code></p>
            {s.closed.notes && <p>Notes: {s.closed.notes}</p>}
            {s.closed.early && <p>This year was closed early. The figures and the lock cover the days up to: <b>{dmy(s.closed.closed_through)}</b>. <span>Later days stay open. After 31 December, close the year again to include them.</span></p>}
            {s.closed.early && canCloseNow && <p><button className="primary big" disabled={s.unclosed_days.length > 0} onClick={close}>Close year {year}</button></p>}
            <button onClick={reopen}>Reopen {year}</button>
          </> : canCloseNow ? <>
            <p>Closing the year saves these figures, keeps a year-end backup for good, and locks every day of {year}. Stock carries over to the new year automatically.</p>
            <label>Notes<input value={notes} onChange={e => setNotes(e.target.value)} /></label>
            <p><button className="primary big" disabled={s.unclosed_days.length > 0} onClick={close}>Close year {year}</button></p>
          </> : <>
            <p className="muted">{year} can be closed after 31 December {year}, once that day is closed. Until then these are the figures so far.</p>
            <label className="check"><input type="checkbox" checked={early} onChange={e => setEarly(e.target.checked)} /> <span>Close the year early (optional)</span></label>
            {early && <>
              <p>This saves the figures up to today, keeps a backup for good, and locks every day up to today. From tomorrow you can sell and buy as usual, and after 31 December you can close the year again to include those days.</p>
              {!todayClosed && <div className="error"><span>To close the year early, close today first in</span> <Link to="/close-day">Close day</Link></div>}
              <label>Notes<input value={notes} onChange={e => setNotes(e.target.value)} /></label>
              <p><button className="primary big" disabled={!todayClosed || s.unclosed_days.length > 0} onClick={closeEarly}>Close year {year} early</button></p>
            </>}
          </>}
        </section>
      </>}
    </div>
  )
}
