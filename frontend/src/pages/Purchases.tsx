import { Fragment, useEffect, useRef, useState } from 'react'
import { api, ApiError, dmy, jod, localDate, toFils, type Product, type Purchase, type Supplier, parseGs1 } from '../api'
import { useAuth } from '../auth'
import QuickProduct from '../components/QuickProduct'
import { DealerFields, DocFooter, DocHead, EntryRow, ExpiryInput, FillerRows, GridMoney, GridQty, ModeRadio, focusLastLine, gridEnter, type SearchMode } from '../components/falcon'
import { GONE_MSG, refreshKept, useDraft } from '../components/draft'

type Line = { product: Product; unitId: number; qty: number; bonus: number; cost: string; batch: string; expiry: string; price: string; disc: string }
const COLS = 13

export default function Purchases() {
  const { user } = useAuth(); const admin = user?.role === 'admin'
  const [suppliers, setSuppliers] = useState<Supplier[]>([]); const [list, setList] = useState<Purchase[]>([])
  const [supplierId, setSupplierId] = useDraft('purchase', 'supplier', 0); const [invNo, setInvNo] = useDraft('purchase', 'invNo', ''); const [invDate, setInvDate] = useDraft('purchase', 'invDate', localDate())
  const [payment, setPayment] = useDraft('purchase', 'payment', 'credit'); const [mode, setMode] = useState<SearchMode>('trade')
  const [remark, setRemark] = useDraft('purchase', 'remark', ''); const [discount, setDiscount] = useDraft('purchase', 'discount', '')
  const [lines, setLines] = useDraft<Line[]>('purchase', 'lines', []); const [err, setErr] = useState(''); const [saved, setSaved] = useState<Purchase | null>(null)
  const [open, setOpen] = useState<number | null>(null); const [creating, setCreating] = useState<string | null>(null)
  const [allowNoExpiry, setAllowNoExpiry] = useDraft('purchase', 'allowNoExpiry', false)
  const codeRef = useRef<HTMLInputElement>(null); const table = useRef<HTMLTableElement>(null)
  const load = () => api<Purchase[]>('/purchases').then(setList)
  // the date stays with an invoice that is being typed; an empty screen always starts on today
  useEffect(() => { if (!lines.length && !invNo.trim()) setInvDate(localDate()) }, [])  // eslint-disable-line react-hooks/exhaustive-deps
  // kept lines: fetch each item again so stock and shelf prices are current
  useEffect(() => {
    if (!lines.length) return
    refreshKept(lines).then(r => { setLines(r.apply); if (r.dropped) setErr(GONE_MSG) })
  }, [])  // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => { api<Supplier[]>('/suppliers').then(s => setSuppliers(s.filter(x => x.active))); load() }, [])
  const nextNo = (list[0]?.id ?? 0) + 1

  const add = (p: Product, code?: string) => {
    setErr(''); setSaved(null)
    const unit = p.units[p.units.length - 1]
    const lc = p.last_cost_fils || p.cost_price_fils
    const cost = lc ? jod(Math.round(lc * unit.factor)) : ''
    const qr = code ? parseGs1(code) : {}  // a pack's QR code carries its expiry and batch
    setLines(ls => [...ls, { product: p, unitId: unit.id!, qty: 1, bonus: 0, cost, batch: qr.batch ?? '', expiry: qr.expiry ?? '', price: '', disc: '' }])
    focusLastLine(table)
  }
  const scan = async (c: string) => {
    try { add(await api<Product>(`/products/barcode/${encodeURIComponent(c)}`), c) } catch (x) {
      if (x instanceof ApiError && x.status === 404) notFound(c); else throw x
    }
  }
  const notFound = (t: string) => { if (admin) setCreating(t); else setErr(`No item has the code ${t}. Ask an admin to add it.`) }
  const autoCost = (l: Line, unitId: number) => {
    const lc = l.product.last_cost_fils || l.product.cost_price_fils; const u = l.product.units.find(x => x.id === unitId)
    return lc && u ? jod(Math.round(lc * u.factor)) : ''
  }
  // the price was filled in from the last cost: keep it right for the new unit; a typed price stays as typed
  const setUnit = (i: number, l: Line, unitId: number) => upd(i, { unitId, ...(l.cost === autoCost(l, l.unitId) ? { cost: autoCost(l, unitId) } : {}) })
  const upd = (i: number, patch: Partial<Line>) => setLines(ls => ls.map((l, j) => j === i ? { ...l, ...patch } : l))
  const lineTotal = (l: Line) => toFils(l.cost) * l.qty - toFils(l.disc)
  const total = lines.reduce((s, l) => s + lineTotal(l), 0)
  const invDisc = toFils(discount)
  // tax is added on top of the (before-tax) invoice prices, per item rate, after line and invoice discounts
  const disc = Number.isFinite(invDisc) ? invDisc : 0
  let left = disc
  const tax = lines.reduce((s, l, i) => {
    const lt = lineTotal(l)
    const share = i === lines.length - 1 ? left : (total ? Math.round(disc * lt / total) : 0)
    left -= share
    return s + Math.round((lt - share) * (l.product.tax_rate_bp || 0) / 10000)
  }, 0)
  const net = total - disc + (Number.isFinite(tax) ? tax : 0)

  const busy = useRef(false)
  const save = async () => {
    if (busy.current) return
    setErr(''); setSaved(null)
    if (!supplierId) return setErr('Choose the dealer (Dealer No or Dealer Name)')
    const noCost = lines.find(l => l.cost.trim() === '')
    if (noCost) return setErr(`Enter the price (cost) for ${noCost.product.name} (type 0 if it was free)`)
    const missing = lines.find(l => !l.expiry)
    if (missing && !allowNoExpiry) return setErr(`${missing.product.name} has no expiry date. Tick "Allow lines without expiry" to save anyway.`)
    const neg = lines.find(l => lineTotal(l) < 0)
    if (neg) return setErr(`${neg.product.name}: the discount is bigger than the line total`)
    if (!Number.isFinite(invDisc) || invDisc > total) return setErr('The invoice discount must be a number no bigger than the total')
    busy.current = true
    try {
      const r = await api<Purchase>('/purchases', { body: {
        supplier_id: supplierId, invoice_no: invNo, invoice_date: invDate, notes: remark, payment_method: payment, discount_fils: invDisc,
        lines: lines.map(l => ({ product_id: l.product.id, unit_id: l.unitId, qty: l.qty, bonus_qty: l.bonus, unit_cost_fils: toFils(l.cost),
          discount_fils: toFils(l.disc), batch_no: l.batch, expiry_date: l.expiry || null, new_sell_price_fils: l.price ? toFils(l.price) : null })) } })
      setSaved(r); setLines([]); setInvNo(''); setRemark(''); setDiscount(''); setInvDate(localDate()); setPayment('credit'); setAllowNoExpiry(false); load(); codeRef.current?.focus()
    } catch (x) { setErr((x as Error).message) } finally { busy.current = false }
  }

  return (
    <div className="falcon">
      <DocHead label="Purchase Computer No" no={nextNo} dateLabel="Purchase V. Date" date={invDate} onDate={setInvDate} />
      <div className="f-form">
        <div className="f-row">
          <label className="f-field"><span>Payment Method</span>
            <select value={payment} onChange={e => setPayment(e.target.value)}><option value="credit">CREDIT</option><option value="cash">CASH</option></select></label>
          <label className="f-field"><span>Original V. No</span><input value={invNo} onChange={e => setInvNo(e.target.value)} placeholder="dealer's invoice no." /></label>
        </div>
        <div className="f-row"><DealerFields suppliers={suppliers} value={supplierId} onChange={setSupplierId} /></div>
        <ModeRadio mode={mode} onChange={setMode} extra={admin && <button type="button" className="new-btn small-btn" onClick={() => setCreating('')}>+ New item</button>} />
      </div>
      {creating !== null && <QuickProduct initialName={creating} onCreated={p => { const c = creating ?? undefined; setCreating(null); add(p, c) }} onCancel={() => { setCreating(null); codeRef.current?.focus() }} />}
      <table className="fgrid purchase-grid" ref={table} onKeyDown={e => gridEnter(e, codeRef)}>
        <thead><tr><th className="w-code">Item Code</th><th>Item Name</th><th className="w-unit">Unit</th><th className="w-qty">Qty</th><th className="w-qty">Bonus</th>
          <th className="w-exp">Expiry</th><th className="w-batch">Batch</th><th className="w-money">Last Cost</th><th className="w-money">Price</th><th className="w-money">Disc</th><th className="w-money">Retail</th><th className="w-money">Total</th><th className="w-x" /></tr></thead>
        <tbody>
          {lines.map((l, i) => {
            const unit = l.product.units.find(u => u.id === l.unitId)!
            return <tr key={i} className="line" data-pid={l.product.id}>
              <td className="muted small">{l.product.barcodes[0] ?? ''}</td>
              <td>{l.product.name}<div className="muted small">in stock {l.product.qty_on_hand} {l.product.base_unit_name}</div></td>
              <td><select className="g-in" value={l.unitId} onChange={e => setUnit(i, l, +e.target.value)}>{l.product.units.map(u => <option key={u.id} value={u.id}>{u.name}</option>)}</select></td>
              <td><GridQty value={l.qty} onChange={n => upd(i, { qty: n })} onScan={scan} /></td>
              <td><GridQty min={0} value={l.bonus} onChange={n => upd(i, { bonus: n })} /></td>
              <td><ExpiryInput value={l.expiry} onChange={v => upd(i, { expiry: v })} /></td>
              <td><input className="g-in" value={l.batch} placeholder="optional" onChange={e => upd(i, { batch: e.target.value })} /></td>
              <td className="num-t muted">{(l.product.last_cost_fils || l.product.cost_price_fils) ? jod(Math.round((l.product.last_cost_fils || l.product.cost_price_fils) * unit.factor)) : '—'}</td>
              <td><GridMoney value={l.cost} placeholder="0.000" onChange={v => upd(i, { cost: v })} /></td>
              <td><GridMoney value={l.disc} placeholder="0.000" onChange={v => upd(i, { disc: v })} /></td>
              <td><GridMoney value={l.price} placeholder={jod(unit.sell_price_fils)} onChange={v => upd(i, { price: v })} /></td>
              <td className="num-t">{jod(lineTotal(l))}</td>
              <td><button className="link x" data-f4 title="Delete line (F4)" onClick={() => setLines(ls => ls.filter((_, j) => j !== i))}>✕</button></td>
            </tr>
          })}
          <EntryRow mode={mode} onPick={add} cols={COLS - 2} codeRef={codeRef} showStock={false} onNotFound={notFound} onCreate={admin ? t => setCreating(t) : undefined} />
          <FillerRows have={lines.length + 1} cols={COLS} />
        </tbody>
      </table>
      <p className="muted small">Last Cost = the item's last purchase cost (also filled into Price). Price = cost per unit from the dealer's invoice, before tax (each item's tax % is added in Tax). Retail = new shelf price (leave empty to keep it). Expiry: day/month/year, or type 052028 for May 2028. Batch is optional.</p>
      {err && <div className="error">{err}</div>}
      {saved && <div className="ok">Purchase #{saved.id} saved, {jod(saved.total_fils)} JOD.{saved.warnings.map(w => <div key={w} className="warn-text">⚠ {w}</div>)}</div>}
      <DocFooter remark={remark} setRemark={setRemark} discount={discount} setDiscount={setDiscount} tax={Number.isFinite(tax) ? tax : 0} total={total} net={net}
        extraLeft={<label className="check"><input type="checkbox" checked={allowNoExpiry} onChange={e => setAllowNoExpiry(e.target.checked)} /> Allow lines without expiry</label>}
        onSave={save} canSave={lines.length > 0} />
      <details className="f-recent">
        <summary>Recent purchases</summary>
        <table><thead><tr><th>#</th><th>Date</th><th>Dealer</th><th>Original V. No</th><th>Payment</th><th className="num">Net total (JOD)</th></tr></thead>
          <tbody>{list.map(p => <Fragment key={p.id}>
            <tr className="clickable" onClick={() => setOpen(open === p.id ? null : p.id)}><td>{p.id}</td><td>{dmy(p.invoice_date)}</td><td>{p.supplier_name}</td><td>{p.invoice_no}</td><td>{(p.payment_method ?? 'credit').toUpperCase()}</td><td className="num">{jod(p.total_fils)}</td></tr>
            {open === p.id && <tr><td colSpan={6}><table className="inner"><tbody>{p.lines.map((l, i) =>
              <tr key={i}><td>{l.product_name}</td><td>{l.qty}{l.bonus_qty ? ` + ${l.bonus_qty} bonus` : ''} {l.unit_name}</td><td>batch {l.batch_no || '—'}</td><td>exp {dmy(l.expiry_date) || '—'}</td><td className="num">{jod(l.line_total_fils)}</td></tr>)}
              {!!p.discount_fils && <tr><td colSpan={4}>Invoice discount</td><td className="num">-{jod(p.discount_fils)}</td></tr>}
              {!!p.tax_fils && <tr><td colSpan={4}>Tax</td><td className="num">+{jod(p.tax_fils)}</td></tr>}
              {p.notes && <tr><td colSpan={5} className="muted">Remark: {p.notes}</td></tr>}</tbody></table></td></tr>}
          </Fragment>)}</tbody></table>
      </details>
    </div>
  )
}
