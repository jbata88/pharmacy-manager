import { useEffect, useState } from 'react'
import { Link } from 'react-router-dom'
import { api, jod, type Batch } from '../api'

type Low = { product_id: number; name: string; reorder_level: number; base_unit_name: string; qty_on_hand: number }
type Summary = { sales_count: number; total_fils: number; tax_fils: number; gross_profit_fils: number; by_payment_fils: Record<string, number> }

export default function Dashboard() {
  const [s, setS] = useState<Summary | null>(null)
  const [exp, setExp] = useState<Batch[]>([]); const [low, setLow] = useState<Low[]>([])
  const [days, setDays] = useState<{ today_closed: boolean; unclosed_days: string[] } | null>(null)
  useEffect(() => {
    api<Summary>('/sales/summary/today').then(setS)
    api<Batch[]>('/stock/expiring?days=90').then(setExp)
    api<Low[]>('/stock/low').then(setLow)
    api<{ today_closed: boolean; unclosed_days: string[] }>('/days/status').then(setDays)
  }, [])
  const expired = exp.filter(b => (b.days_to_expiry ?? 0) < 0)
  return (
    <div>
      <h2>Today</h2>
      {days?.today_closed && <div className="ok">Today is closed. An admin can reopen it from <Link to="/close-day">Close day</Link>.</div>}
      {days && days.unclosed_days.length > 0 && <div className="error">Not closed yet: {days.unclosed_days.join(', ')}. <Link to="/close-day">Close day</Link></div>}
      <div className="tiles">
        <div className="tile"><span>Sales</span><b>{s?.sales_count ?? '…'}</b></div>
        <div className="tile"><span>Takings (JOD)</span><b>{s ? jod(s.total_fils) : '…'}</b></div>
        <div className="tile"><span>Cash (JOD)</span><b>{s ? jod(s.by_payment_fils.cash) : '…'}</b></div>
        <div className="tile"><span>Credit card (JOD)</span><b>{s ? jod(s.by_payment_fils.card) : '…'}</b></div>
        <div className="tile"><span>Gross profit (JOD)</span><b>{s ? jod(s.gross_profit_fils) : '…'}</b></div>
        <div className={`tile ${expired.length ? 'bad' : ''}`}><span>Expired batches in stock</span><b>{expired.length}</b></div>
        <div className="tile warn"><span>Expiring in 90 days</span><b>{exp.length - expired.length}</b></div>
        <div className="tile warn"><span>At or below reorder level</span><b>{low.length}</b></div>
      </div>
      <div className="grid2">
        <section className="card">
          <h3>Expiring soon <Link to="/stock">see all</Link></h3>
          <table><thead><tr><th>Product</th><th>Batch</th><th>Expiry</th><th className="num">Qty</th></tr></thead>
            <tbody>{exp.slice(0, 10).map(b => <tr key={b.id} className={(b.days_to_expiry ?? 0) < 0 ? 'bad' : ''}>
              <td>{b.product_name}</td><td>{b.batch_no}</td><td>{b.expiry_date} ({b.days_to_expiry}d)</td><td className="num">{b.qty_on_hand}</td></tr>)}</tbody></table>
        </section>
        <section className="card">
          <h3>Reorder</h3>
          <table><thead><tr><th>Product</th><th className="num">In stock</th><th className="num">Reorder at</th></tr></thead>
            <tbody>{low.slice(0, 10).map(l => <tr key={l.product_id}><td>{l.name}</td><td className="num">{l.qty_on_hand} {l.base_unit_name}</td><td className="num">{l.reorder_level}</td></tr>)}</tbody></table>
        </section>
      </div>
    </div>
  )
}
