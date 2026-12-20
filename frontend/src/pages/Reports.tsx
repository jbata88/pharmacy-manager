import { useEffect, useState } from 'react'
import { useSearchParams } from 'react-router-dom'
import { api, jod, type Supplier } from '../api'
import QtyInput from '../components/QtyInput'
import { t as tl } from '../i18n'

type Col = { key: string; label: string; type: 'text' | 'int' | 'money' | 'pct' | 'date' | 'datetime' }
type Table = { title: string; columns: Col[]; rows: Record<string, unknown>[]; totals: Record<string, unknown> | null }
type Report = { title: string; tables: Table[]; notes: string[] }

type Param = 'range' | 'days' | 'reorder' | 'dead' | 'batch' | 'product' | 'supplier' | 'limit'
const GROUPS: { name: string; items: { key: string; title: string; help: string; params: Param[] }[] }[] = [
  { name: 'Inventory and expiry', items: [
    { key: 'near_expiry', title: 'Near-expiry stock', help: 'Batches expiring in 30/60/90 days, with qty and cost value.', params: ['days'] },
    { key: 'write_offs', title: 'Write-off log', help: 'Expired or damaged stock written off: what, when, by whom, value lost.', params: ['range'] },
    { key: 'reorder', title: 'Reorder / low stock', help: 'Suggested order quantity from recent sales speed.', params: ['reorder'] },
    { key: 'dead_stock', title: 'Dead and slow-moving stock', help: 'Items in stock with no (or few) sales in X days.', params: ['dead'] },
    { key: 'valuation', title: 'Stock valuation', help: 'Stock value at cost and at retail, by category and item.', params: [] },
    { key: 'batch_trace', title: 'Batch / lot traceability', help: 'Where a batch came from and every sale it went to (for recalls).', params: ['batch', 'product'] },
  ] },
  { name: 'Sales', items: [
    { key: 'z_report', title: 'Daily sales summary (Z-report)', help: 'Totals by payment method, voids, discounts, tax and cashier.', params: ['range'] },
    { key: 'margin', title: 'Gross margin', help: 'Profit and margin % by item, category, and prescription vs OTC.', params: ['range'] },
    { key: 'top_sellers', title: 'Top sellers', help: 'Best items by sales value and by profit.', params: ['range', 'limit'] },
    { key: 'sales_by_time', title: 'Sales by hour and weekday', help: 'Busy hours and days, to plan staffing.', params: ['range'] },
    { key: 'by_cashier', title: 'Sales by cashier', help: 'Sales, voids and discounts per user.', params: ['range'] },
  ] },
  { name: 'Purchasing', items: [
    { key: 'purchase_history', title: 'Purchase history by supplier', help: 'Every purchase line, with price changes from the last time.', params: ['range', 'supplier', 'product'] },
    { key: 'supplier_compare', title: 'Supplier price comparison', help: 'Who sells an item cheapest (bonus goods included).', params: ['product'] },
  ] },
]
const ALL = GROUPS.flatMap(g => g.items)

const iso = (d: Date) => `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`
const ago = (n: number) => { const d = new Date(); d.setDate(d.getDate() - n); return iso(d) }

function fmt(v: unknown, t: Col['type']) {
  if (v === null || v === undefined || v === '') return '—'
  if (t === 'money') return jod(Number(v))
  if (t === 'pct') return `${Number(v).toFixed(1)}%`
  if (t === 'int') return Number(v).toLocaleString()
  if (t === 'datetime') return String(v).slice(0, 16).replace('T', ' ')
  return String(v)
}

function csv(r: Report) {
  const esc = (v: unknown) => { const s = v === null || v === undefined ? '' : String(v); return /[",\n]/.test(s) ? `"${s.replace(/"/g, '""')}"` : s }
  const raw = (v: unknown, t: Col['type']) => (t === 'money' && v !== null && v !== undefined ? jod(Number(v)) : v)
  const lines: string[] = [esc(tl(r.title))]
  for (const t of r.tables) {
    lines.push('', esc(tl(t.title)), t.columns.map(c => esc(tl(c.label) + (c.type === 'money' ? ' (' + tl('JOD') + ')' : ''))).join(','))
    for (const row of t.rows) lines.push(t.columns.map(c => esc(raw(row[c.key], c.type))).join(','))
    if (t.totals) lines.push(t.columns.map((c, i) => esc(i === 0 ? tl('Total') : raw(t.totals![c.key], c.type))).join(','))
  }
  const blob = new Blob(['﻿' + lines.join('\r\n')], { type: 'text/csv;charset=utf-8' })
  const a = document.createElement('a'); a.href = URL.createObjectURL(blob)
  a.download = `${r.title.replace(/[^\w-]+/g, '-').toLowerCase()}.csv`; a.click(); URL.revokeObjectURL(a.href)
}

export default function Reports() {
  const [sp, setSp] = useSearchParams(); const key = sp.get('r')
  const setKey = (k: string | null) => setSp(k ? { r: k } : {})
  const [f, setF] = useState({ from: '', to: iso(new Date()), days: 90, lookback: 30, cover: 30, deadDays: 90, maxSold: 0, batch: '', product: '', supplier: '', limit: 20 })
  const [rep, setRep] = useState<Report | null>(null); const [err, setErr] = useState(''); const [busy, setBusy] = useState(false)
  const [suppliers, setSuppliers] = useState<Supplier[]>([])
  useEffect(() => { api<Supplier[]>('/suppliers').then(setSuppliers).catch(() => {}) }, [])
  useEffect(() => { if (key && ALL.some(r => r.key === key)) open(key); else setRep(null) }, [key]) // eslint-disable-line react-hooks/exhaustive-deps
  const def = ALL.find(r => r.key === key)

  const run = async (k = key, ff = f) => {
    const d = ALL.find(r => r.key === k); if (!d) return
    const p = new URLSearchParams()
    if (d.params.includes('range')) { if (ff.from) p.set('date_from', ff.from); if (ff.to) p.set('date_to', ff.to) }
    if (d.params.includes('days')) p.set('days', String(ff.days))
    if (d.params.includes('reorder')) { p.set('lookback_days', String(ff.lookback)); p.set('cover_days', String(ff.cover)) }
    if (d.params.includes('dead')) { p.set('days', String(ff.deadDays)); p.set('max_sold', String(ff.maxSold)) }
    if (d.params.includes('batch') && ff.batch) p.set('batch', ff.batch)
    if (d.params.includes('product') && ff.product) p.set('product', ff.product)
    if (d.params.includes('supplier') && ff.supplier) p.set('supplier_id', ff.supplier)
    if (d.params.includes('limit')) p.set('limit', String(ff.limit))
    if ((k === 'batch_trace' && !ff.batch && !ff.product) || (k === 'supplier_compare' && !ff.product)) { setRep(null); setErr(''); return }
    setBusy(true); setErr('')
    try { setRep(await api<Report>(`/reports/${k}?${p}`)) } catch (x) { setErr((x as Error).message); setRep(null) } finally { setBusy(false) }
  }
  const open = (k: string) => {
    const d = ALL.find(r => r.key === k)!
    // sensible default period per report
    const from = k === 'z_report' ? iso(new Date()) : k === 'purchase_history' ? ago(364) : k === 'write_offs' ? ago(89) : ago(29)
    const nf = { ...f, from: d.params.includes('range') ? from : f.from, to: iso(new Date()) }
    setF(nf); setRep(null); run(k, nf)
  }
  const quick = (from: string, to = iso(new Date())) => { const nf = { ...f, from, to }; setF(nf); run(key, nf) }

  if (!key || !def) return (
    <div>
      <h2>Reports</h2>
      <div className="report-list">{GROUPS.map(g => <div key={g.name} className="card">
        <h4>{g.name}</h4>
        {g.items.map(r => <div key={r.key}><button onClick={() => setKey(r.key)}><b>{r.title}</b></button><p className="muted small">{r.help}</p></div>)}
      </div>)}</div>
    </div>
  )

  const now = new Date()
  return (
    <div>
      <div className="row no-print"><button onClick={() => setKey(null)}>← All reports</button></div>
      <h2>{rep?.title ?? def.title}</h2>
      <form className="filters card no-print" onSubmit={e => { e.preventDefault(); run() }}>
        {def.params.includes('range') && <>
          <label>From<input type="date" value={f.from} onChange={e => setF({ ...f, from: e.target.value })} /></label>
          <label>To<input type="date" value={f.to} onChange={e => setF({ ...f, to: e.target.value })} /></label>
          <div className="row">
            <button type="button" onClick={() => quick(iso(now), iso(now))}>Today</button>
            <button type="button" onClick={() => quick(ago(1), ago(1))}>Yesterday</button>
            <button type="button" onClick={() => quick(ago(6))}>7 days</button>
            <button type="button" onClick={() => quick(iso(new Date(now.getFullYear(), now.getMonth(), 1)))}>This month</button>
            <button type="button" onClick={() => quick(`${now.getFullYear()}-01-01`)}>This year</button>
          </div></>}
        {def.params.includes('days') && <label>Expiring within<select value={f.days} onChange={e => setF({ ...f, days: +e.target.value })}>
          {[30, 60, 90, 180, 365].map(d => <option key={d} value={d}>{d} days</option>)}</select></label>}
        {def.params.includes('reorder') && <>
          <label>Sales speed from last (days)<QtyInput className="" min={7} value={f.lookback} onChange={n => setF({ ...f, lookback: n })} /></label>
          <label>Order enough for (days)<QtyInput className="" min={1} value={f.cover} onChange={n => setF({ ...f, cover: n })} /></label></>}
        {def.params.includes('dead') && <>
          <label>No sales in last (days)<QtyInput className="" min={7} value={f.deadDays} onChange={n => setF({ ...f, deadDays: n })} /></label>
          <label>Sold at most (base units)<QtyInput className="" min={0} value={f.maxSold} onChange={n => setF({ ...f, maxSold: n })} /></label></>}
        {def.params.includes('batch') && <label>Batch no.<input value={f.batch} onChange={e => setF({ ...f, batch: e.target.value })} placeholder="e.g. A123" /></label>}
        {def.params.includes('product') && <label>Item name<input value={f.product} onChange={e => setF({ ...f, product: e.target.value })} placeholder="e.g. Panadol" /></label>}
        {def.params.includes('supplier') && <label>Supplier<select value={f.supplier} onChange={e => setF({ ...f, supplier: e.target.value })}>
          <option value="">All suppliers</option>{suppliers.map(s => <option key={s.id} value={s.id}>{s.name}</option>)}</select></label>}
        {def.params.includes('limit') && <label>Show top<select value={f.limit} onChange={e => setF({ ...f, limit: +e.target.value })}>
          {[10, 20, 50, 100].map(n => <option key={n} value={n}>{n}</option>)}</select></label>}
        <button className="primary">{busy ? 'Loading…' : 'Show'}</button>
        {rep && <><button type="button" onClick={() => csv(rep)}>Export CSV (Excel)</button><button type="button" onClick={() => window.print()}>Print</button></>}
      </form>
      {err && <div className="error">{err}</div>}
      {!rep && !err && (key === 'batch_trace' || key === 'supplier_compare') && <p className="muted">Type {key === 'batch_trace' ? 'a batch number or an item' : 'an item'} and press Show.</p>}
      {rep?.tables.map((t, i) => <div key={i} className="report-table">
        <h3>{t.title}</h3>
        {t.rows.length === 0 ? <p className="empty">Nothing to show.</p> :
          <div className="scroll-x"><table><thead><tr>{t.columns.map(c => <th key={c.key} className={c.type === 'text' || c.type.startsWith('date') ? '' : 'num'}>{c.label}{c.type === 'money' ? ' (JOD)' : ''}</th>)}</tr></thead>
            <tbody>{t.rows.map((r, j) => <tr key={j} className={r._class ? String(r._class) : ''}>{t.columns.map(c => <td key={c.key} className={c.type === 'text' || c.type.startsWith('date') ? '' : 'num'}>{fmt(r[c.key], c.type)}</td>)}</tr>)}</tbody>
            {t.totals && <tfoot><tr>{t.columns.map((c, k) => <th key={c.key} className={k === 0 ? '' : 'num'}>{k === 0 ? 'Total' : c.key in t.totals! ? fmt(t.totals![c.key], c.type) : ''}</th>)}</tr></tfoot>}
          </table></div>}
      </div>)}
      {rep && rep.notes.length > 0 && <div className="notes">{rep.notes.map((n, i) => <p key={i}>{n}</p>)}</div>}
    </div>
  )
}
