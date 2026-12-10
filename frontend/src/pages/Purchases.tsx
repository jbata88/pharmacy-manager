import { Fragment, useEffect, useState } from 'react'
import { api, jod, localDate, toFils, whole, type Product, type Purchase, type Supplier } from '../api'
import ProductPicker from '../components/ProductPicker'

type Line = { product: Product; unitId: number; qty: number; bonus: number; cost: string; batch: string; expiry: string; price: string }
const today = () => localDate()

export default function Purchases() {
  const [suppliers, setSuppliers] = useState<Supplier[]>([]); const [list, setList] = useState<Purchase[]>([])
  const [supplierId, setSupplierId] = useState(0); const [invNo, setInvNo] = useState(''); const [invDate, setInvDate] = useState(today())
  const [lines, setLines] = useState<Line[]>([]); const [err, setErr] = useState(''); const [saved, setSaved] = useState<Purchase | null>(null)
  const [open, setOpen] = useState<number | null>(null)
  const load = () => api<Purchase[]>('/purchases').then(setList)
  useEffect(() => { api<Supplier[]>('/suppliers').then(s => setSuppliers(s.filter(x => x.active))); load() }, [])

  const add = (p: Product) => setLines(ls => [...ls, { product: p, unitId: p.units[p.units.length - 1].id!, qty: 1, bonus: 0, cost: '', batch: '', expiry: '', price: '' }])
  const upd = (i: number, patch: Partial<Line>) => setLines(ls => ls.map((l, j) => j === i ? { ...l, ...patch } : l))
  const total = lines.reduce((s, l) => s + toFils(l.cost) * l.qty, 0)

  const save = async () => {
    setErr(''); setSaved(null)
    if (!supplierId) return setErr('Choose a supplier')
    const noCost = lines.find(l => l.cost.trim() === '')
    if (noCost) return setErr(`Enter the cost for ${noCost.product.name} (type 0 if it was free)`)
    const missing = lines.find(l => !l.expiry)
    if (missing && !confirmMissing(missing)) return
    try {
      const r = await api<Purchase>('/purchases', { body: { supplier_id: supplierId, invoice_no: invNo, invoice_date: invDate,
        lines: lines.map(l => ({ product_id: l.product.id, unit_id: l.unitId, qty: l.qty, bonus_qty: l.bonus, unit_cost_fils: toFils(l.cost),
          batch_no: l.batch, expiry_date: l.expiry || null, new_sell_price_fils: l.price ? toFils(l.price) : null })) } })
      setSaved(r); setLines([]); setInvNo(''); load()
    } catch (x) { setErr((x as Error).message) }
  }
  const [allowNoExpiry, setAllowNoExpiry] = useState(false)
  const confirmMissing = (l: Line) => { if (allowNoExpiry) return true; setErr(`${l.product.name} has no expiry date. Tick "allow lines without expiry" to save anyway.`); return false }

  return (
    <div>
      <h2>Purchases</h2>
      <section className="card">
        <h3>New supplier invoice</h3>
        <div className="picker-label">Step 1: supplier and invoice details</div>
        <div className="row">
          <label>Supplier<select value={supplierId} onChange={e => setSupplierId(+e.target.value)}>
            <option value={0}>Choose…</option>{suppliers.map(s => <option key={s.id} value={s.id}>{s.name}</option>)}</select></label>
          <label>Invoice no.<input value={invNo} onChange={e => setInvNo(e.target.value)} /></label>
          <label>Invoice date<input type="date" value={invDate} onChange={e => setInvDate(e.target.value)} /></label>
        </div>
        <ProductPicker onPick={add} allowCreate label="Step 2: add the items on this invoice" />
        {lines.length === 0 && <div className="empty">No items yet. Click the search box above to see your products, type a name, or scan a barcode.
          If the item is new, use <b>+ New product</b>.</div>}
        {lines.length > 0 && <p className="muted small">Step 3: for each item enter the quantity you received, any free bonus quantity, the cost per unit, the batch number and the expiry date.</p>}
        {lines.length > 0 && <table className="cart"><thead><tr><th>Product</th><th>Unit</th><th>Quantity</th><th>Free bonus</th><th>Cost per unit (JOD)</th><th>Batch no.</th><th>Expiry</th><th>New sell price</th><th className="num">Total</th><th /></tr></thead>
          <tbody>{lines.map((l, i) => {
            const unit = l.product.units.find(u => u.id === l.unitId)!
            return <tr key={i}>
              <td><b>{l.product.name}</b><div className="muted small">in stock: {l.product.sellable_qty} {l.product.base_unit_name}</div></td>
              <td><select value={l.unitId} onChange={e => upd(i, { unitId: +e.target.value })}>{l.product.units.map(u => <option key={u.id} value={u.id}>{u.name}</option>)}</select></td>
              <td><input className="qty big-qty" type="number" min={1} value={l.qty} autoFocus={i === lines.length - 1} onFocus={e => e.target.select()} onChange={e => upd(i, { qty: whole(e.target.value) })} /></td>
              <td><input className="qty" type="number" min={0} value={l.bonus} onChange={e => upd(i, { bonus: whole(e.target.value, 0) })} /></td>
              <td><input className="money" placeholder="0.000" value={l.cost} onChange={e => upd(i, { cost: e.target.value })} /></td>
              <td><input className="batch" value={l.batch} onChange={e => upd(i, { batch: e.target.value })} /></td>
              <td><input type="date" value={l.expiry} onChange={e => upd(i, { expiry: e.target.value })} /></td>
              <td><input className="money" placeholder={jod(unit.sell_price_fils)} value={l.price} onChange={e => upd(i, { price: e.target.value })} /></td>
              <td className="num">{jod(toFils(l.cost) * l.qty)}</td>
              <td><button className="link" onClick={() => setLines(ls => ls.filter((_, j) => j !== i))}>remove</button></td>
            </tr>
          })}</tbody></table>}
        <div className="checkout">
          <label className="check"><input type="checkbox" checked={allowNoExpiry} onChange={e => setAllowNoExpiry(e.target.checked)} /> Allow lines without expiry</label>
          <div className="total">Invoice total <b>{jod(total)}</b> JOD</div>
          <button className="primary" disabled={!lines.length} onClick={save}>Save invoice</button>
        </div>
        {err && <div className="error">{err}</div>}
        {saved && <div className="ok">Invoice #{saved.id} saved, {jod(saved.total_fils)} JOD.{saved.warnings.map(w => <div key={w} className="warn-text">⚠ {w}</div>)}</div>}
      </section>
      <h3>Recent invoices</h3>
      <table><thead><tr><th>#</th><th>Date</th><th>Supplier</th><th>Invoice no.</th><th className="num">Total (JOD)</th></tr></thead>
        <tbody>{list.map(p => <Fragment key={p.id}>
          <tr className="clickable" onClick={() => setOpen(open === p.id ? null : p.id)}><td>{p.id}</td><td>{p.invoice_date}</td><td>{p.supplier_name}</td><td>{p.invoice_no}</td><td className="num">{jod(p.total_fils)}</td></tr>
          {open === p.id && <tr><td colSpan={5}><table className="inner"><tbody>{p.lines.map((l, i) =>
            <tr key={i}><td>{l.product_name}</td><td>{l.qty}{l.bonus_qty ? ` + ${l.bonus_qty} bonus` : ''} {l.unit_name}</td><td>batch {l.batch_no || '—'}</td><td>exp {l.expiry_date ?? '—'}</td><td className="num">{jod(l.line_total_fils)}</td></tr>)}</tbody></table></td></tr>}
        </Fragment>)}</tbody></table>
    </div>
  )
}
