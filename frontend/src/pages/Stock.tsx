import { useEffect, useState, type FormEvent } from 'react'
import { api, jod, toFils, type Batch, type Product } from '../api'
import { useAuth } from '../auth'
import ProductPicker from '../components/ProductPicker'
import QtyInput from '../components/QtyInput'

type Low = { product_id: number; name: string; reorder_level: number; base_unit_name: string; qty_on_hand: number }

export default function Stock() {
  const { user } = useAuth()
  const [tab, setTab] = useState<'expiring' | 'all' | 'low'>('expiring'); const [days, setDays] = useState(90)
  const [batches, setBatches] = useState<Batch[]>([]); const [low, setLow] = useState<Low[]>([])
  const [opening, setOpening] = useState<Product | null>(null)
  const [ob, setOb] = useState({ batch: '', expiry: '', qty: 1, cost: '' }); const [msg, setMsg] = useState(''); const [err, setErr] = useState('')
  const load = () => {
    if (tab === 'low') api<Low[]>('/stock/low').then(setLow)
    else api<Batch[]>(tab === 'expiring' ? `/stock/expiring?days=${days}` : '/stock/batches').then(setBatches)
  }
  useEffect(load, [tab, days])
  const [wo, setWo] = useState<Batch | null>(null); const [woF, setWoF] = useState({ qty: 1, reason: 'expired', note: '' })
  const [woErr, setWoErr] = useState('')
  const isAdmin = user?.role === 'admin'
  const openWo = (b: Batch) => { setWo(b); setWoErr(''); setWoF({ qty: b.qty_on_hand, reason: b.days_to_expiry !== null && b.days_to_expiry < 0 ? 'expired' : 'damaged', note: '' }) }
  const saveWo = async (e: FormEvent) => {
    e.preventDefault(); if (!wo) return; setWoErr('')
    try {
      await api('/stock/write-off', { body: { batch_id: wo.id, base_qty: woF.qty, reason: woF.reason, note: woF.note } })
      setMsg(`Wrote off ${woF.qty} of ${wo.product_name} (batch ${wo.batch_no || '—'}), value ${jod(woF.qty * wo.cost_per_base_fils)} JOD`); setWo(null); load()
    } catch (x) { setWoErr((x as Error).message) }
  }
  // Item name search: every word typed must be in the item name (or the batch number)
  const [q, setQ] = useState('')
  const words = q.trim().toLowerCase().split(/\s+/).filter(Boolean)
  const hit = (...texts: string[]) => { const t = texts.join(' ').toLowerCase(); return words.every(w => t.includes(w)) }
  const shown = words.length ? batches.filter(b => hit(b.product_name, b.batch_no)) : batches
  const shownLow = words.length ? low.filter(l => hit(l.name)) : low
  const value = shown.reduce((s, b) => s + b.qty_on_hand * b.cost_per_base_fils, 0)

  const saveOpening = async (e: FormEvent) => {
    e.preventDefault(); if (!opening) return; setErr(''); setMsg('')
    try {
      await api('/stock/opening', { body: { product_id: opening.id, batch_no: ob.batch, expiry_date: ob.expiry || null, base_qty: ob.qty, cost_per_base_fils: toFils(ob.cost) } })
      setMsg(`Added ${ob.qty} ${opening.base_unit_name} of ${opening.name}`); setOpening(null); setOb({ batch: '', expiry: '', qty: 1, cost: '' }); load()
    } catch (x) { setErr((x as Error).message) }
  }

  return (
    <div>
      <h2>Stock &amp; expiry</h2>
      <div className="tabs">
        <button className={tab === 'expiring' ? 'active' : ''} onClick={() => setTab('expiring')}>Expiring / expired</button>
        <button className={tab === 'all' ? 'active' : ''} onClick={() => setTab('all')}>All batches</button>
        <button className={tab === 'low' ? 'active' : ''} onClick={() => setTab('low')}>Reorder</button>
      </div>
      <div className="search"><span className="search-icon">🔍</span>
        <input className="with-icon" value={q} placeholder="Type an item name (or part of it) to find its stock" autoFocus
          onChange={e => { setQ(e.target.value); if (e.target.value.trim() && tab === 'expiring') setTab('all') }} />
        {q && <button type="button" onClick={() => setQ('')}>Clear</button>}</div>
      {user?.role === 'admin' && <details className="card"><summary>Add opening stock (admin)</summary>
        <p className="muted small">Use this for stock you already have when you start using the system. New stock from suppliers goes through Purchases.</p>
        {!opening ? <ProductPicker onPick={setOpening} /> : <form onSubmit={saveOpening} className="row">
          <b>{opening.name}</b>
          <label>Batch no.<input value={ob.batch} onChange={e => setOb({ ...ob, batch: e.target.value })} /></label>
          <label>Expiry<input type="date" value={ob.expiry} onChange={e => setOb({ ...ob, expiry: e.target.value })} /></label>
          <label>Qty ({opening.base_unit_name})<QtyInput className="" value={ob.qty} onChange={n => setOb({ ...ob, qty: n })} /></label>
          <label>Cost per {opening.base_unit_name} (JOD)<input value={ob.cost} onChange={e => setOb({ ...ob, cost: e.target.value })} /></label>
          <button className="primary" data-f2>Add <kbd>F2</kbd></button><button type="button" onClick={() => setOpening(null)}>Cancel</button>
        </form>}
        {err && <div className="error">{err}</div>}
      </details>}
      {msg && <div className="ok">{msg}</div>}
      {wo && <div className="modal-bg" onClick={() => setWo(null)}><form className="card modal" onClick={e => e.stopPropagation()} onSubmit={saveWo}>
        <h3>Write off stock</h3>
        <p><b>{wo.product_name}</b> · batch {wo.batch_no || '—'} · expiry {wo.expiry_date ?? 'unknown'} · {wo.qty_on_hand} in stock</p>
        <label>Quantity ({wo.qty_on_hand} max)<QtyInput className="" max={wo.qty_on_hand} value={woF.qty} autoFocus onChange={n => setWoF({ ...woF, qty: n })} /></label>
        <label>Reason<select value={woF.reason} onChange={e => setWoF({ ...woF, reason: e.target.value })}>
          {['expired', 'damaged', 'lost', 'recalled', 'other'].map(r => <option key={r} value={r}>{r[0].toUpperCase() + r.slice(1)}</option>)}</select></label>
        <label>Note (optional)<input value={woF.note} onChange={e => setWoF({ ...woF, note: e.target.value })} /></label>
        <p className="muted">Value lost at cost: <b>{jod(woF.qty * wo.cost_per_base_fils)} JOD</b>. This removes the stock and shows in the Write-off log report.</p>
        {woErr && <div className="error">{woErr}</div>}
        <div className="row"><button className="primary" data-f2>Write off <kbd>F2</kbd></button><button type="button" onClick={() => setWo(null)}>Cancel</button></div>
      </form></div>}
      {tab === 'expiring' && <div className="row">Show batches expiring within
        <select value={days} onChange={e => setDays(+e.target.value)}>{[30, 60, 90, 180, 365].map(d => <option key={d} value={d}>{d} days</option>)}</select>
        (expired batches are always shown, in red)</div>}
      {tab !== 'low' ? <>
        <p className="muted">{shown.length} batches · cost value {jod(value)} JOD</p>
        <table><thead><tr><th>Product</th><th>Batch</th><th>Expiry</th><th className="num">Days left</th><th className="num">Qty</th><th className="num">Cost value (JOD)</th>{isAdmin && <th></th>}</tr></thead>
          <tbody>{shown.map(b => {
            const d = b.days_to_expiry
            return <tr key={b.id} className={d !== null && d < 0 ? 'bad' : d !== null && d <= 90 ? 'warn' : ''}>
              <td>{b.product_name}</td><td>{b.batch_no || '—'}</td><td>{b.expiry_date ?? 'unknown'}</td><td className="num">{d ?? '—'}</td>
              <td className="num">{b.qty_on_hand}</td><td className="num">{jod(b.qty_on_hand * b.cost_per_base_fils)}</td>
              {isAdmin && <td>{b.qty_on_hand > 0 && <button className="small" onClick={() => openWo(b)}>Write off</button>}</td>}</tr>
          })}</tbody></table>
        {words.length > 0 && !shown.length && <p className="empty">Nothing found.</p>}
      </> : <table><thead><tr><th>Product</th><th className="num">Unexpired stock</th><th className="num">Reorder level</th></tr></thead>
        <tbody>{shownLow.map(l => <tr key={l.product_id}><td>{l.name}</td><td className="num">{l.qty_on_hand} {l.base_unit_name}</td><td className="num">{l.reorder_level}</td></tr>)}</tbody></table>}
    </div>
  )
}
