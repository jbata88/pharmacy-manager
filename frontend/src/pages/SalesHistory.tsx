import { Fragment, useEffect, useRef, useState } from 'react'
import { api, fmtTime, jod, localDate, PAYMENT_LABELS, type Sale } from '../api'
import { useAuth } from '../auth'

type Totals = { rows: number; count: number; total_fils: number; tax_fils: number; by_payment_fils: Record<string, number>; matched_qty: number; matched_fils: number }
const iso = (d: Date) => localDate(d)

export default function SalesHistory() {
  const { user } = useAuth()
  const today = iso(new Date())
  const [from, setFrom] = useState(today); const [to, setTo] = useState(today); const [q, setQ] = useState('')
  const [list, setList] = useState<Sale[]>([]); const [open, setOpen] = useState<number | null>(null); const [err, setErr] = useState('')
  const [edit, setEdit] = useState<{ id: number; method: string } | null>(null); const [msg, setMsg] = useState<string[]>([])
  const [tot, setTot] = useState<Totals | null>(null); const asked = useRef(0)
  const label = (m: string) => PAYMENT_LABELS[m] ?? m

  const load = () => {
    const params = new URLSearchParams({ limit: '500' })
    if (from) params.set('date_from', from)
    if (to) params.set('date_to', to)
    if (q.trim()) params.set('q', q.trim())
    const n = ++asked.current  // a slow answer for earlier dates must not replace a newer one
    return Promise.all([api<Sale[]>(`/sales?${params}`), api<Totals>(`/sales/totals?${params}`)])
      .then(([l, t]) => { if (n === asked.current) { setList(l); setTot(t) } }).catch(x => { if (n === asked.current) setErr((x as Error).message) })
  }
  useEffect(() => { const t = setTimeout(load, 200); return () => clearTimeout(t) }, [from, to, q])

  const term = q.trim().toLowerCase()
  // The server marks lines whose item matched the search (by name, scientific name or barcode).
  const matched = new Set(term ? list.flatMap(s => s.lines.filter(l => l.matched).map(l => l.product_name)) : [])
  const matches = (name: string) => matched.has(name)
  const quick = (days: number) => { const d = new Date(); d.setDate(d.getDate() - days); setFrom(days < 0 ? '' : iso(d)); setTo(days < 0 ? '' : today) }

  const voidSale = async (id: number) => {
    if (!window.confirm(`Void sale #${id}? Stock will be returned.`)) return
    try { await api(`/sales/${id}/void`, { method: 'POST' }); load() } catch (x) { setErr((x as Error).message) }
  }
  const savePayment = async () => {
    if (!edit) return
    setErr(''); setMsg([])
    try {
      const s = await api<Sale>(`/sales/${edit.id}/payment`, { body: { payment_method: edit.method } })
      setEdit(null)
      setMsg([`Sale #${s.id}: payment changed to ${label(s.payment_method)}.`,
        ...(s.handed_over ? ['This shift was already handed over. The hand-over record in Daily Inquiry keeps its original figures.'] : [])])
      await load()
    } catch (x) { setErr((x as Error).message) }
  }
  return (
    <div>
      <h2>Sales history</h2>
      <div className="search">
        <span className="search-icon" aria-hidden>&#128269;</span>
        <input className="with-icon" autoFocus placeholder="Type an item name or scientific name, or scan a barcode, to find the sales that include it"
          value={q} onChange={e => setQ(e.target.value)} />
      </div>
      <div className="row">
        <label>From<input type="date" value={from} onChange={e => setFrom(e.target.value)} /></label>
        <label>To<input type="date" value={to} onChange={e => setTo(e.target.value)} /></label>
        <button type="button" onClick={() => quick(0)}>Today</button>
        <button type="button" onClick={() => quick(6)}>Last 7 days</button>
        <button type="button" onClick={() => quick(29)}>Last 30 days</button>
        <button type="button" onClick={() => quick(-1)}>All dates</button>
      </div>
      <div className="row">
        <span>{tot?.count ?? 0} sales · {jod(tot?.total_fils ?? 0)} JOD · tax {jod(tot?.tax_fils ?? 0)} JOD</span>
        {Object.entries(PAYMENT_LABELS).map(([k, label]) => {
          const t = tot?.by_payment_fils[k] ?? 0
          return t ? <span key={k} className="tag">{label}: {jod(t)} JOD</span> : null
        })}
        {term && <span className="tag">Matching items sold: {tot?.matched_qty ?? 0} (smallest unit) · {jod(tot?.matched_fils ?? 0)} JOD</span>}
      </div>
      {tot && tot.rows > list.length && <p className="muted small">{`The list shows the newest ${list.length} of ${tot.rows} sales. The totals above count all of them.`}</p>}
      {err && <div className="error">{err}</div>}
      {msg.length > 0 && <div className="ok">{msg.map(m => <div key={m}>{m}</div>)}</div>}
      <table><thead><tr><th>#</th><th>Time</th><th>Items</th><th>By</th><th>Payment</th><th className="num">Total (JOD)</th><th>Status</th><th /></tr></thead>
        <tbody>{list.map(s => <Fragment key={s.id}>
          <tr className={`clickable ${s.status === 'void' ? 'muted' : ''}`} onClick={() => setOpen(open === s.id ? null : s.id)}>
            <td>{s.id}</td><td>{fmtTime(s.created_at)}</td>
            <td>{[...new Set(s.lines.map(l => l.product_name))].map((n, i) => <span key={n}>{i > 0 && ', '}{matches(n) ? <mark>{n}</mark> : n}</span>)}</td>
            <td>{s.user_name}</td>
            {edit?.id === s.id
              ? <td className="pay-edit" onClick={e => e.stopPropagation()}>
                <select autoFocus aria-label="Payment" value={edit.method} onChange={e => setEdit({ id: s.id, method: e.target.value })}
                  onKeyDown={e => { if (e.key === 'Escape') setEdit(null) }}>
                  {Object.entries(PAYMENT_LABELS).map(([k, l]) => <option key={k} value={k}>{l}</option>)}</select>
                <button type="button" className="primary" data-f2 disabled={edit.method === s.payment_method} onClick={savePayment}>Save <kbd>F2</kbd></button>
                <button type="button" onClick={() => setEdit(null)}>Cancel</button></td>
              : <td><span>{label(s.payment_method)}</span>
                {!!s.payment_changes?.length && <span className="muted small"> (changed)</span>}
                {user?.role === 'admin' && s.status === 'completed' && <button className="link pay-change" title="Change the payment method of this sale"
                  onClick={e => { e.stopPropagation(); setErr(''); setMsg([]); setEdit({ id: s.id, method: s.payment_method }) }}>change</button>}</td>}
            <td className="num">{jod(s.total_fils)}</td><td>{s.status}</td>
            <td>{user?.role === 'admin' && s.status === 'completed' && <button className="link" onClick={e => { e.stopPropagation(); voidSale(s.id) }}>void</button>}</td></tr>
          {open === s.id && <tr><td colSpan={8}><table className="inner"><tbody>{s.lines.map(l =>
            <tr key={l.id}><td>{matches(l.product_name) ? <mark>{l.product_name}</mark> : l.product_name}</td><td>{l.base_qty} (sold as {l.unit_name})</td><td>batch {l.batch_no || '—'} · exp {l.expiry_date ?? '—'}</td><td className="num">{jod(l.line_total_fils)}</td></tr>)}</tbody></table>
            {s.payment_changes?.map((c, i) => <div key={i} className="muted small">{`Payment changed from ${label(c.from_method)} to ${label(c.to_method)} by ${c.user_name} on ${fmtTime(c.changed_at)}`}</div>)}
            {s.customer_name && <div className="muted small">Customer: {s.customer_name}</div>}</td></tr>}
        </Fragment>)}</tbody></table>
      {list.length === 0 && <div className="empty">{term ? `No sales of "${q.trim()}" in these dates. Try "All dates".` : 'No sales in these dates.'}</div>}
    </div>
  )
}
