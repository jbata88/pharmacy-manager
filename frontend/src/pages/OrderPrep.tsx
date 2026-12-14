/* Orders preparation: pick a dealer, see all its items with stock and expiry, type how many boxes to order,
 * and get the order list (items and quantities only) below. The typed quantities are kept per dealer until
 * the order is cleared, also when you leave the screen. */
import { useEffect, useMemo, useState } from 'react'
import { api, dmy, jod, localDate, type Supplier } from '../api'
import { useDraft } from '../components/draft'
import { t } from '../i18n'
import { exportCsv } from './Inquiry'

type Row = { product_id: number; code: string; name: string; generic_name: string; unit: string; factor: number; stock: number; expired: number
  nearest_expiry: string | null; reorder_level: number; sold_30_days: number; cost_fils: number | null; price_fils: number }

export default function OrderPrep() {
  const [suppliers, setSuppliers] = useState<Supplier[]>([])
  const [sid, setSid] = useDraft('orderprep', 'supplier', 0)
  const [orders, setOrders] = useDraft<Record<string, Record<string, string>>>('orderprep', 'qty', {})
  const [no, setNo] = useState(''); const [rows, setRows] = useState<Row[] | null>(null); const [q, setQ] = useState(''); const [low, setLow] = useState(false)
  const [err, setErr] = useState('')
  useEffect(() => { api<Supplier[]>('/suppliers').then(s => setSuppliers(s.filter(x => x.active))) }, [])
  useEffect(() => {
    setNo(sid ? String(sid) : ''); setRows(null); setErr('')
    if (sid) api<{ rows: Row[] }>(`/inquiry/order-prep?supplier_id=${sid}`).then(r => setRows(r.rows)).catch(x => setErr((x as Error).message))
  }, [sid])
  const qty = orders[String(sid)] ?? {}
  const setQty = (pid: number, v: string) => setOrders(o => ({ ...o, [String(sid)]: { ...(o[String(sid)] ?? {}), [String(pid)]: v.replace(/[^\d]/g, '') } }))
  const dealer = suppliers.find(s => s.id === sid)
  const shown = useMemo(() => (rows ?? []).filter(r => {
    const s = q.trim().toLowerCase()
    if (s && !r.name.toLowerCase().includes(s) && !r.generic_name.toLowerCase().includes(s) && !r.code.toLowerCase().includes(s)) return false
    return !low || r.stock <= r.reorder_level
  }), [rows, q, low])
  const order = (rows ?? []).filter(r => +(qty[String(r.product_id)] || 0) > 0).map(r => ({ ...r, qty: +qty[String(r.product_id)] }))
  const total = order.reduce((s, r) => s + (r.cost_fils ?? 0) * r.qty, 0)
  const soon = (d: string | null) => !!d && (new Date(d).getTime() - Date.now()) / 864e5 < 90
  const n = (v: number) => +v.toFixed(2)

  return <div className="falcon"><div className="f-card-wrap">
    <h3>Orders preparation</h3>
    <div className="f-row no-print">
      <label className="f-field"><span>Dealer No</span><input className="f-short" value={no} onChange={e => setNo(e.target.value.replace(/\D/g, ''))}
        onBlur={() => { const s = suppliers.find(x => x.id === +no); if (s) setSid(s.id); else setNo(sid ? String(sid) : '') }}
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
          <th className="w-qty">Order Level</th><th className="w-qty">Sold (30 days)</th><th className="w-money">Cost</th><th className="w-qty">Order Qty</th></tr></thead>
        <tbody>{shown.map(r => <tr key={r.product_id} className={+(qty[String(r.product_id)] || 0) > 0 ? 'picked' : ''}>
          <td className="small">{r.code}</td><td>{r.name}{r.generic_name && <div className="muted small">{r.generic_name}</div>}</td><td>{r.unit}</td>
          <td className={`num-t ${r.stock <= r.reorder_level ? 'bad-text' : ''}`}>{n(r.stock)}</td>
          <td className={soon(r.nearest_expiry) ? 'warn-text' : ''}>{dmy(r.nearest_expiry) || '—'}</td>
          <td className="num-t">{r.expired ? n(r.expired) : ''}</td><td className="num-t">{n(r.reorder_level)}</td><td className="num-t">{n(r.sold_30_days)}</td>
          <td className="num-t">{r.cost_fils != null ? jod(r.cost_fils) : '—'}</td>
          <td><input className="g-in num order-qty" inputMode="numeric" autoComplete="off" value={qty[String(r.product_id)] ?? ''} placeholder="0"
            onFocus={e => e.target.select()} onChange={e => setQty(r.product_id, e.target.value)}
            onKeyDown={e => {
              if (e.key !== 'Enter' && e.key !== 'ArrowDown' && e.key !== 'ArrowUp') return
              e.preventDefault()
              const all = Array.from(document.querySelectorAll<HTMLInputElement>('input.order-qty'))
              const next = all[all.indexOf(e.currentTarget) + (e.key === 'ArrowUp' ? -1 : 1)]
              next?.focus()
            }} /></td>
        </tr>)}
        {!shown.length && <tr><td colSpan={10} className="muted">{rows.length ? 'No item matches.' : 'This dealer has no items yet (set the dealer on the item card, or buy from them).'}</td></tr>}</tbody>
      </table></div>
      <p className="muted small">Quantities are in boxes (each item's largest unit). Stock does not count expired packs. Red stock = at or below the order level; orange expiry = within 90 days. Type the order quantity and press Enter to go to the next item.</p>
    </div>}

    {sid > 0 && <div className="order-list">
      <h3>Order list{dealer ? `: ${dealer.name}` : ''}</h3>
      <p className="muted small print-only">{localDate()}</p>
      {order.length ? <table className="fgrid compact">
        <thead><tr><th>#</th><th>Item Code</th><th>Item Name</th><th>Unit</th><th className="w-qty">Order Qty</th><th className="w-money">Cost</th><th className="w-money">Total</th></tr></thead>
        <tbody>{order.map((r, i) => <tr key={r.product_id}><td>{i + 1}</td><td className="small">{r.code}</td><td>{r.name}</td><td>{r.unit}</td>
          <td className="num-t"><b>{r.qty}</b></td><td className="num-t">{r.cost_fils != null ? jod(r.cost_fils) : '—'}</td><td className="num-t">{r.cost_fils != null ? jod(r.cost_fils * r.qty) : '—'}</td></tr>)}</tbody>
        <tfoot><tr><th colSpan={4}>{`${order.length} items`}</th><th className="num">{order.reduce((s, r) => s + r.qty, 0)}</th><th /><th className="num">{jod(total)}</th></tr></tfoot>
      </table> : <p className="muted">No quantities typed yet. Type an Order Qty next to the items above.</p>}
      <div className="f-row no-print">
        <button disabled={!order.length} onClick={() => exportCsv(`order-${dealer?.name ?? sid}-${localDate()}.csv`, ['Item Code', 'Item Name', 'Unit', 'Order Qty', 'Cost', 'Total'],
          order.map(r => [r.code, r.name, t(r.unit), r.qty, r.cost_fils != null ? jod(r.cost_fils) : '', r.cost_fils != null ? jod(r.cost_fils * r.qty) : '']))}>Export to Excel</button>
        <button disabled={!order.length} onClick={() => window.print()}>Print</button>
        <button disabled={!order.length} onClick={() => { if (confirm('Clear this order?')) setOrders(o => { const c = { ...o }; delete c[String(sid)]; return c }) }}>Clear order</button>
      </div>
    </div>}
  </div></div>
}
