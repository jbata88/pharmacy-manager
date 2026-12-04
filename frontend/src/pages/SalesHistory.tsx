import { Fragment, useEffect, useState } from 'react'
import { api, fmtTime, jod, PAYMENT_LABELS, type Sale } from '../api'
import { useAuth } from '../auth'

export default function SalesHistory() {
  const { user } = useAuth()
  const [day, setDay] = useState(new Date().toISOString().slice(0, 10)); const [list, setList] = useState<Sale[]>([])
  const [open, setOpen] = useState<number | null>(null); const [err, setErr] = useState('')
  const load = () => api<Sale[]>(`/sales?day=${day}`).then(setList)
  useEffect(() => { load() }, [day])
  const done = list.filter(s => s.status === 'completed')
  const voidSale = async (id: number) => {
    if (!window.confirm(`Void sale #${id}? Stock will be returned.`)) return
    try { await api(`/sales/${id}/void`, { method: 'POST' }); load() } catch (x) { setErr((x as Error).message) }
  }
  return (
    <div>
      <h2>Sales history</h2>
      <div className="row"><label>Day<input type="date" value={day} onChange={e => setDay(e.target.value)} /></label>
        <span>{done.length} sales · {jod(done.reduce((s, x) => s + x.total_fils, 0))} JOD · tax {jod(done.reduce((s, x) => s + x.tax_fils, 0))} JOD</span>
        {Object.entries(PAYMENT_LABELS).map(([k, label]) => {
          const t = done.filter(x => x.payment_method === k).reduce((s, x) => s + x.total_fils, 0)
          return t ? <span key={k} className="tag">{label}: {jod(t)} JOD</span> : null
        })}</div>
      {err && <div className="error">{err}</div>}
      <table><thead><tr><th>#</th><th>Time</th><th>By</th><th>Payment</th><th>Customer</th><th className="num">Total (JOD)</th><th>Status</th><th /></tr></thead>
        <tbody>{list.map(s => <Fragment key={s.id}>
          <tr className={`clickable ${s.status === 'void' ? 'muted' : ''}`} onClick={() => setOpen(open === s.id ? null : s.id)}>
            <td>{s.id}</td><td>{fmtTime(s.created_at)}</td><td>{s.user_name}</td><td>{PAYMENT_LABELS[s.payment_method] ?? s.payment_method}</td><td>{s.customer_name}</td>
            <td className="num">{jod(s.total_fils)}</td><td>{s.status}</td>
            <td>{user?.role === 'admin' && s.status === 'completed' && <button className="link" onClick={e => { e.stopPropagation(); voidSale(s.id) }}>void</button>}</td></tr>
          {open === s.id && <tr><td colSpan={8}><table className="inner"><tbody>{s.lines.map(l =>
            <tr key={l.id}><td>{l.product_name}</td><td>{l.base_qty} (sold as {l.unit_name})</td><td>batch {l.batch_no || '—'} · exp {l.expiry_date ?? '—'}</td><td className="num">{jod(l.line_total_fils)}</td></tr>)}</tbody></table></td></tr>}
        </Fragment>)}</tbody></table>
    </div>
  )
}
