/* Orders preparation: pick a dealer, see all its items with stock and expiry, type how many boxes to order
 * (and, if needed, the expected bonus and cost), switch to another dealer and go on. The order list below
 * collects the items of every dealer, grouped by dealer, and stays (also when you leave the screen or close
 * the app) until Finish order is pressed. */
import { Fragment, useEffect, useMemo, useState } from 'react'
import { api, dealerNo, dmy, findDealer, jod, localDate, toFils, type Supplier } from '../api'
import { useDraft } from '../components/draft'
import { t } from '../i18n'
import { exportCsv } from './Inquiry'

type Row = { product_id: number; code: string; name: string; generic_name: string; unit: string; factor: number; stock: number; expired: number
  nearest_expiry: string | null; reorder_level: number; sold_30_days: number; cost_fils: number | null; price_fils: number }
/** One ordered item. Kept with its own copy of the item details, so it shows while another dealer is open. */
// Bonus: free units ("2") or a % discount ("10%")
const isPct = (b: string) => /%\s*$/.test(b.trim())
const bonusPct = (b: string) => isPct(b) ? Math.min(100, Math.max(0, parseFloat(b) || 0)) : 0
const bonusUnits = (b: string) => isPct(b) ? 0 : Math.max(0, +b || 0)
const hasBonus = (b: string) => bonusPct(b) > 0 || bonusUnits(b) > 0
const bonusText = (b: string) => isPct(b) ? (bonusPct(b) ? `${bonusPct(b)}%` : '') : (bonusUnits(b) || '')
type Pick = { sid: number; dealer: string; pid: number; code: string; name: string; unit: string; defCost: number | null; qty: string; bonus: string; cost: string }

const key = (sid: number, pid: number) => `${sid}:${pid}`

export default function OrderPrep() {
  const [suppliers, setSuppliers] = useState<Supplier[]>([])
  const [sid, setSid] = useDraft('orderprep', 'supplier', 0)
  const [picks, setPicks] = useDraft<Record<string, Pick>>('orderprep', 'order', {})
  const [no, setNo] = useState(''); const [rows, setRows] = useState<Row[] | null>(null); const [q, setQ] = useState(''); const [low, setLow] = useState(false)
  const [err, setErr] = useState(''); const [done, setDone] = useState('')
  useEffect(() => { api<Supplier[]>('/suppliers').then(s => setSuppliers(s.filter(x => x.active))) }, [])
  useEffect(() => {
    setRows(null); setErr('')
    if (sid) api<{ rows: Row[] }>(`/inquiry/order-prep?supplier_id=${sid}`).then(r => setRows(r.rows)).catch(x => setErr((x as Error).message))
  }, [sid])
  useEffect(() => { setNo(dealerNo(suppliers.find(x => x.id === sid))) }, [sid, suppliers])
  const dealer = suppliers.find(s => s.id === sid)
  const pickOf = (r: Row) => picks[key(sid, r.product_id)]
  const setField = (r: Row, field: 'qty' | 'bonus' | 'cost', v: string) => {
    v = field === 'cost' ? v.replace(/[^\d.]/g, '') : field === 'bonus' ? v.replace(/[٪]/g, '%').replace(/[^\d.%]/g, '').replace(/%(?=.)/g, '') : v.replace(/[^\d]/g, '')
    setDone('')
    setPicks(o => {
      const k = key(sid, r.product_id)
      const cur: Pick = o[k] ?? { sid, dealer: dealer?.name ?? String(sid), pid: r.product_id, code: r.code, name: r.name, unit: r.unit, defCost: r.cost_fils, qty: '', bonus: '', cost: '' }
      const next = { ...cur, [field]: v }
      const c = { ...o }
      if (!+next.qty && !hasBonus(next.bonus) && !next.cost) delete c[k]; else c[k] = next
      return c
    })
  }
  const shown = useMemo(() => (rows ?? []).filter(r => {
    const s = q.trim().toLowerCase()
    if (s && !r.name.toLowerCase().includes(s) && !r.generic_name.toLowerCase().includes(s) && !r.code.toLowerCase().includes(s)) return false
    return !low || r.stock <= r.reorder_level
  }), [rows, q, low])

  // the order list: every dealer, items with a quantity or bonus
  const costOf = (p: Pick) => p.cost.trim() && Number.isFinite(toFils(p.cost)) ? toFils(p.cost) : p.defCost
  const lines = Object.values(picks).filter(p => +p.qty > 0 || hasBonus(p.bonus))
  const groups = useMemo(() => {
    const g = new Map<number, Pick[]>()
    for (const p of lines) g.set(p.sid, [...(g.get(p.sid) ?? []), p])
    return [...g.entries()].map(([id, ps]) => ({ id, dealer: ps[0].dealer, lines: ps.sort((a, b) => a.name.localeCompare(b.name)) }))
  }, [picks])  // eslint-disable-line react-hooks/exhaustive-deps
  const lineTotal = (p: Pick) => Math.round((costOf(p) ?? 0) * (+p.qty || 0) * (1 - bonusPct(p.bonus) / 100))
  const total = lines.reduce((s, p) => s + lineTotal(p), 0)
  const soon = (d: string | null) => !!d && (new Date(d).getTime() - Date.now()) / 864e5 < 90
  const n = (v: number) => +v.toFixed(2)
  const move = (e: React.KeyboardEvent<HTMLInputElement>, cls: string) => {
    if (e.key !== 'Enter' && e.key !== 'ArrowDown' && e.key !== 'ArrowUp') return
    e.preventDefault()
    const all = Array.from(document.querySelectorAll<HTMLInputElement>(`input.${cls}`))
    all[all.indexOf(e.currentTarget) + (e.key === 'ArrowUp' ? -1 : 1)]?.focus()
  }
  const finish = () => {
    if (!confirm('Finish this order? The order list will be emptied. Export or print it first if you need a copy.')) return
    setPicks({}); setDone(`Order finished (${lines.length} items).`)
  }

  return <div className="falcon"><div className="f-card-wrap">
    <h3>Orders preparation</h3>
    <div className="f-row no-print">
      <label className="f-field"><span>Dealer No</span><input className="f-short" value={no} onChange={e => setNo(e.target.value.replace(/\D/g, ''))}
        onBlur={() => { const s = findDealer(suppliers, no); if (s) setSid(s.id); else setNo(dealerNo(suppliers.find(x => x.id === sid))) }}
        onKeyDown={e => { if (e.key === 'Enter') (e.target as HTMLInputElement).blur() }} /></label>
      <label className="f-field wide"><span>Dealer Name</span><select value={sid} onChange={e => setSid(+e.target.value)}>
        <option value={0}>Choose…</option>{suppliers.map(s => <option key={s.id} value={s.id}>{s.name}</option>)}</select></label>
    </div>
    {err && <div className="error">{err}</div>}
    {rows && <div className="no-print">
      <div className="f-row">
        <input className="with-icon order-search" placeholder="Search this dealer's items by name, generic name or code" value={q} onChange={e => setQ(e.target.value)} />
        <label className="check"><input type="checkbox" checked={low} onChange={e => setLow(e.target.checked)} /> Only items at or below the order level</label>
        <span className="muted">{`${shown.length} of ${rows.length} items`}</span>
      </div>
      <div className="scroll-x f-scroll"><table className="fgrid compact order-items">
        <thead><tr><th>Item Code</th><th>Item Name</th><th>Unit</th><th className="w-qty">Stock</th><th className="w-exp">Nearest expiry</th><th className="w-qty">Expired</th>
          <th className="w-qty">Order Level</th><th className="w-qty">Sold (30 days)</th><th className="w-money">Last Cost</th>
          <th className="w-qty">Order Qty</th><th className="w-qty">Bonus</th><th className="w-money">Cost Price</th></tr></thead>
        <tbody>{shown.map(r => { const p = pickOf(r); return <tr key={r.product_id} data-pid={r.product_id} className={p && (+p.qty > 0 || hasBonus(p.bonus)) ? 'picked' : ''}>
          <td className="small">{r.code}</td><td>{r.name}{r.generic_name && <div className="muted small">{r.generic_name}</div>}</td><td>{r.unit}</td>
          <td className={`num-t ${r.stock <= r.reorder_level ? 'bad-text' : ''}`}>{n(r.stock)}</td>
          <td className={soon(r.nearest_expiry) ? 'warn-text' : ''}>{dmy(r.nearest_expiry) || '—'}</td>
          <td className="num-t">{r.expired ? n(r.expired) : ''}</td><td className="num-t">{n(r.reorder_level)}</td><td className="num-t">{n(r.sold_30_days)}</td>
          <td className="num-t">{r.cost_fils != null ? jod(r.cost_fils) : '—'}</td>
          <td><input className="g-in num order-qty" inputMode="numeric" autoComplete="off" value={p?.qty ?? ''} placeholder="0"
            onFocus={e => e.target.select()} onChange={e => setField(r, 'qty', e.target.value)} onKeyDown={e => move(e, 'order-qty')} /></td>
          <td><input className="g-in num order-bonus" autoComplete="off" value={p?.bonus ?? ''} placeholder="0 / %" title="Free units (e.g. 2) or a discount (e.g. 10%)"
            onFocus={e => e.target.select()} onChange={e => setField(r, 'bonus', e.target.value)} onKeyDown={e => move(e, 'order-bonus')} /></td>
          <td><input className="g-in num order-cost" inputMode="decimal" autoComplete="off" value={p?.cost ?? ''} placeholder={r.cost_fils != null ? jod(r.cost_fils) : '0.000'}
            onFocus={e => e.target.select()} onChange={e => setField(r, 'cost', e.target.value)} onKeyDown={e => move(e, 'order-cost')} />
            <button hidden data-f4 onClick={() => setPicks(o => { const c = { ...o }; delete c[key(sid, r.product_id)]; return c })} /></td>
        </tr> })}
        {!shown.length && <tr><td colSpan={12} className="muted">{rows.length ? 'No item matches.' : 'This dealer has no items yet (set the dealer on the item card, or buy from them).'}</td></tr>}</tbody>
      </table></div>
      <p className="muted small">Quantities are in boxes (each item's largest unit). Stock does not count expired packs. Red stock = at or below the order level; orange expiry = within 90 days. Bonus and Cost Price are optional. Bonus is free units (type 2) or a discount (type 10%), and a % bonus lowers the line total. An empty Cost Price uses the last cost. Enter goes to the next item. F4 clears the item you are on; F6 opens its Item Inquiry.</p>
    </div>}

    <div className="order-list">
      <h3>Order list</h3>
      <p className="muted small print-only">{localDate()}</p>
      {done && <div className="ok no-print">{done}</div>}
      {lines.length ? <table className="fgrid compact no-sort">
        <thead><tr><th>#</th><th>Item Code</th><th>Item Name</th><th>Unit</th><th className="w-qty">Order Qty</th><th className="w-qty">Bonus</th><th className="w-money">Cost</th><th className="w-money">Total</th></tr></thead>
        <tbody>{groups.map(g => <Fragment key={g.id}>
          <tr className="order-dealer"><td colSpan={8}><b>{g.dealer}</b> <span className="muted">{`(${g.lines.length} items)`}</span>
            {g.id !== sid && <button className="link no-print" onClick={() => setSid(g.id)}>open</button>}</td></tr>
          {g.lines.map((p, i) => <tr key={p.pid}><td>{i + 1}</td><td className="small">{p.code}</td><td>{p.name}</td><td>{p.unit}</td>
            <td className="num-t"><b>{+p.qty || 0}</b></td><td className="num-t">{bonusText(p.bonus)}</td>
            <td className="num-t">{costOf(p) != null ? jod(costOf(p)!) : '—'}</td><td className="num-t">{jod(lineTotal(p))}</td></tr>)}
          <tr className="order-subtotal"><td colSpan={4} className="muted"><span>Total</span> <span>{g.dealer}</span></td><td className="num-t">{g.lines.reduce((s, p) => s + (+p.qty || 0), 0)}</td>
            <td className="num-t">{g.lines.reduce((s, p) => s + bonusUnits(p.bonus), 0) || ''}</td><td /><td className="num-t">{jod(g.lines.reduce((s, p) => s + lineTotal(p), 0))}</td></tr>
        </Fragment>)}</tbody>
        <tfoot><tr><th colSpan={4}>{`${lines.length} items, ${groups.length} dealers`}</th><th className="num">{lines.reduce((s, p) => s + (+p.qty || 0), 0)}</th>
          <th className="num">{lines.reduce((s, p) => s + bonusUnits(p.bonus), 0) || ''}</th><th /><th className="num">{jod(total)}</th></tr></tfoot>
      </table> : <p className="muted">No quantities typed yet. Choose a dealer and type an Order Qty next to the items you need.</p>}
      <div className="f-row no-print">
        <button disabled={!lines.length} onClick={() => exportCsv(`order-${localDate()}.csv`, ['Dealer', 'Item Code', 'Item Name', 'Unit', 'Order Qty', 'Bonus', 'Cost', 'Total'],
          groups.flatMap(g => g.lines.map(p => [g.dealer, p.code, p.name, t(p.unit), +p.qty || 0, bonusText(p.bonus), costOf(p) != null ? jod(costOf(p)!) : '', jod(lineTotal(p))])))}>Export to Excel</button>
        <button disabled={!lines.length} onClick={() => window.print()}>Print</button>
        <button className="primary" disabled={!lines.length} onClick={finish}>Finish order</button>
      </div>
    </div>
  </div></div>
}
