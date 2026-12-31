import { useEffect, useRef, useState } from 'react'
import { api, ApiError, jod, localDate, PAYMENT_LABELS, spread, taxIncluded, toFils, dmy, type Product, type Sale } from '../api'
import { useAuth } from '../auth'
import { DocFooter, DocHead, EntryRow, FillerRows, GridMoney, GridQty, ModeRadio, focusLastLine, gridEnter, type SearchMode } from '../components/falcon'
import { GONE_MSG, refreshKept, useDraft } from '../components/draft'
import SplitBoxes from '../components/SplitBoxes'

type Line = { product: Product; unitId: number; qty: number; discount: string; price: string }
type Prev = { total: number; paid: number; change: number }

const defaultUnit = (p: Product) => p.units[p.units.length - 1].id!  // largest pack (a scanned box)
const unitPrice = (p: Product, unitId: number) => p.units.find(u => u.id === unitId)?.sell_price_fils ?? 0
const COLS = 9

export default function SalePage() {
  const { user } = useAuth(); const admin = user?.role === 'admin'
  const [mode, setMode] = useState<SearchMode>('trade')
  const [lines, setLines] = useDraft<Line[]>('sale', 'lines', []); const [payment, setPayment] = useDraft('sale', 'payment', 'cash')
  const [customer, setCustomer] = useDraft('sale', 'customer', ''); const [remark, setRemark] = useDraft('sale', 'remark', ''); const [discount, setDiscount] = useDraft('sale', 'discount', '')
  const [paid, setPaid] = useDraft('sale', 'paid', ''); const [prev, setPrev] = useState<Prev | null>(null)
  const [err, setErr] = useState(''); const [done, setDone] = useState<Sale | null>(null); const [alts, setAlts] = useState<Product[]>([])
  const [split, setSplit] = useState<{ p: Product | null } | null>(null); const [note, setNote] = useState('')
  const [nextNo, setNextNo] = useState<number | null>(null); const [dayClosed, setDayClosed] = useState(false)
  const codeRef = useRef<HTMLInputElement>(null); const table = useRef<HTMLTableElement>(null)

  const loadNo = () => api<Sale[]>('/sales?limit=1').then(s => setNextNo((s[0]?.id ?? 0) + 1))
  // F3: split boxes into strips, for the item on the line the cursor is on (or the last line)
  useEffect(() => {
    const h = (e: globalThis.KeyboardEvent) => {
      if (e.key !== 'F3') return
      e.preventDefault()
      const rows = Array.from(table.current?.querySelectorAll('tbody tr.line') ?? [])
      const at = rows.indexOf((document.activeElement as HTMLElement | null)?.closest('tr.line') as Element)
      const line = lines[at >= 0 ? at : lines.length - 1]
      setSplit({ p: line?.product ?? null })
    }
    window.addEventListener('keydown', h); return () => window.removeEventListener('keydown', h)
  }, [lines])
  const splitDone = (p: Product, msg: string) => {
    setSplit(null); setNote(msg); setErr('')
    setLines(ls => ls.map(l => l.product.id === p.id ? { ...l, product: p } : l))
    codeRef.current?.focus()
  }
  // kept lines: fetch each item again so stock and shelf prices are current
  useEffect(() => {
    if (!lines.length) return
    refreshKept(lines).then(r => { setLines(r.apply); if (r.dropped) setErr(GONE_MSG) })
  }, [])  // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => { codeRef.current?.focus(); loadNo(); api<{ today_closed: boolean }>('/days/status').then(d => setDayClosed(d.today_closed)) }, [])

  const add = async (p: Product) => {
    setErr(''); setDone(null); setAlts([]); setNote('')
    if (p.sellable_qty <= 0) {
      setErr(p.qty_on_hand > 0 ? `${p.name}: all stock is expired` : `${p.name} is out of stock`)
      setAlts((await api<Product[]>(`/products/${p.id}/alternatives`)).filter(a => a.sellable_qty > 0))
      return codeRef.current?.focus()
    }
    const unitId = defaultUnit(p)
    const same = lines.findIndex(l => l.product.id === p.id && l.unitId === unitId)  // scanned again: one more on that line
    setLines(ls => {
      const i = ls.findIndex(l => l.product.id === p.id && l.unitId === unitId)
      if (i >= 0) return ls.map((l, j) => j === i ? { ...l, qty: l.qty + 1 } : l)
      return [...ls, { product: p, unitId, qty: 1, discount: '', price: '' }]
    })
    if (!unitPrice(p, unitId)) setErr(admin ? `${p.name} has no price: type it in the Price box` : `${p.name} has no price: ask an admin to set it`)
    else if (p.prescription_only) setErr(`${p.name} is prescription-only: check the prescription`)
    focusLastLine(table, same)
  }
  const scan = async (c: string) => {
    try { await add(await api<Product>(`/products/barcode/${encodeURIComponent(c)}`)) } catch (x) {
      if (x instanceof ApiError && x.status === 404) { setErr(`No item has the code ${c}. Try typing the name.`); codeRef.current?.focus() } else throw x
    }
  }

  const unitOf = (l: Line) => l.product.units.find(u => u.id === l.unitId)!
  const priceOf = (l: Line) => l.price !== '' ? toFils(l.price) : unitOf(l).sell_price_fils
  const lineTotal = (l: Line) => priceOf(l) * l.qty - toFils(l.discount)
  const totals = lines.map(lineTotal)
  const total = totals.reduce((s, x) => s + x, 0)
  const invDisc = toFils(discount)
  const shares = spread(Number.isFinite(invDisc) ? invDisc : 0, totals)
  const net = total - (Number.isFinite(invDisc) ? invDisc : 0)
  const tax = lines.reduce((s, l, i) => s + taxIncluded(totals[i] - shares[i], l.product.tax_rate_bp), 0)
  const paidF = toFils(paid); const change = paid.trim() && Number.isFinite(paidF) ? paidF - net : 0
  const upd = (i: number, patch: Partial<Line>) => setLines(ls => ls.map((l, j) => j === i ? { ...l, ...patch } : l))

  const busy = useRef(false)  // a second press while the first save is on its way must not sell twice
  const complete = async () => {
    if (busy.current) return
    setErr('')
    const over = lines.find(l => lineTotal(l) < 0)
    if (over) return setErr(`${over.product.name}: the discount is bigger than the line total`)
    if (!Number.isFinite(invDisc) || invDisc > total) return setErr('The invoice discount must be a number no bigger than the total')
    if (paid.trim() && (!Number.isFinite(paidF) || paidF < net) && payment === 'cash') return setErr('Amount paid is less than the net total')
    busy.current = true
    try {
      const s = await api<Sale>('/sales', { body: {
        payment_method: payment, customer_name: customer, notes: remark,
        lines: lines.map((l, i) => ({ product_id: l.product.id, unit_id: l.unitId, qty: l.qty, discount_fils: toFils(l.discount) + shares[i],
          unit_price_fils: l.price !== '' ? toFils(l.price) : undefined })) } })
      setPrev({ total: s.total_fils, paid: paid.trim() ? paidF : s.total_fils, change: paid.trim() ? Math.max(0, change) : 0 })
      setDone(s); setLines([]); setCustomer(''); setRemark(''); setDiscount(''); setPaid(''); setPayment('cash'); loadNo()
      codeRef.current?.focus()
    } catch (x) { setErr((x as Error).message) } finally { busy.current = false }
  }


  return (
    <div className="falcon">
      <DocHead label="Sales V. No" no={nextNo} dateLabel="Sales V. Date" date={localDate()} />
      <div className="f-form">
        <div className="f-row">
          <label className="f-field"><span>Payment Method</span>
            <select value={payment} onChange={e => setPayment(e.target.value)}>
              {Object.entries(PAYMENT_LABELS).map(([k, label]) => <option key={k} value={k}>{label.toUpperCase()}</option>)}</select></label>
          <label className="f-field wide"><span>Customer Name</span><input value={customer} onChange={e => setCustomer(e.target.value)} /></label>
        </div>
        <ModeRadio mode={mode} onChange={setMode} />
      </div>
      {dayClosed && <div className="error">Today is closed, so no sales can be entered. An admin can reopen it from Close day.</div>}
      <table className="fgrid" ref={table} onKeyDown={e => gridEnter(e, codeRef)}>
        <thead><tr><th className="w-code">Item Code</th><th>Item Name</th><th className="w-unit">Unit</th><th className="w-qty">Qty</th>
          <th className="w-exp">Expiry</th><th className="w-money">Price</th><th className="w-money">Disc</th><th className="w-money">Total</th><th className="w-x" /></tr></thead>
        <tbody>
          {lines.map((l, i) => <tr key={i} className="line" data-pid={l.product.id}>
            <td className="muted small">{l.product.barcodes[0] ?? ''}</td>
            <td>{l.product.name}{l.product.prescription_only && <span className="tag">Rx</span>}{priceOf(l) === 0 && <span className="tag bad-text">no price</span>}</td>
            <td><select className="g-in" value={l.unitId} onChange={e => upd(i, { unitId: +e.target.value, price: '' })}>
              {l.product.units.map(u => <option key={u.id} value={u.id}>{u.name}</option>)}</select></td>
            <td><GridQty value={l.qty} onChange={n => upd(i, { qty: n })} onScan={scan} /></td>
            <td className="center-t">{dmy(l.product.nearest_expiry)}</td>
            <td>{admin ? <GridMoney nav={false} value={l.price} placeholder={jod(unitOf(l).sell_price_fils)} onChange={v => upd(i, { price: v })} />
              : <span className="num-t">{jod(unitOf(l).sell_price_fils)}</span>}</td>
            <td><GridMoney nav={false} value={l.discount} placeholder="0.000" onChange={v => upd(i, { discount: v })} /></td>
            <td className="num-t">{jod(lineTotal(l))}</td>
            <td><button className="link x" data-f4 title="Delete line (F4)" onClick={() => setLines(ls => ls.filter((_, j) => j !== i))}>✕</button></td>
          </tr>)}
          <EntryRow mode={mode} onPick={add} cols={COLS - 2} codeRef={codeRef} disabled={dayClosed}
            onNotFound={t => setErr(`No item has the code ${t}. Try typing the name.`)} />
          <FillerRows have={lines.length + 1} cols={COLS} />
        </tbody>
      </table>
      {err && <div className="error">{err}</div>}
      {note && !err && <div className="ok">{note}</div>}
      {split && <SplitBoxes initial={split.p} onDone={splitDone} onClose={() => { setSplit(null); codeRef.current?.focus() }} />}
      {alts.length > 0 && <div className="card">Same active ingredient, in stock: {alts.map(a =>
        <button key={a.id} className="chip" onClick={() => add(a)}>{a.name} ({a.sellable_qty})</button>)}</div>}
      {done && <div className="ok">Sale #{done.id} saved: {jod(done.total_fils)} JOD ({PAYMENT_LABELS[done.payment_method]}).</div>}
      <DocFooter remark={remark} setRemark={setRemark} discount={discount} setDiscount={setDiscount} tax={tax} total={total} net={net}
        extraLeft={<label className="f-field"><span>Amount Paid</span><input className="f-short num" placeholder="0.000" value={paid} onChange={e => setPaid(e.target.value)} /></label>}
        onSave={complete} canSave={lines.length > 0 && !dayClosed} />
      <div className="f-prev">
        <span className="f-prev-title">Previous Sales Receipt Amount</span>
        <span>TOTAL <b>{jod(prev?.total ?? 0)}</b></span>
        <span>PAID AMT <b>{jod(prev?.paid ?? 0)}</b></span>
        <span>CHANGE <b>{jod(prev?.change ?? 0)}</b></span>
        {paid.trim() !== '' && <span className="f-change-now">Change now <b className={change < 0 ? 'bad-text' : ''}>{jod(change)}</b></span>}
      </div>
      <p className="muted small"><button type="button" className="small" onClick={() => setSplit({ p: lines[lines.length - 1]?.product ?? null })}>Split boxes into strips <kbd>F3</kbd></button></p>
      <p className="muted small">Stock is taken from the batch that expires first (the Expiry column shows it). Expired batches are never sold.
        Enter after the quantity goes back to Item Code.</p>
    </div>
  )
}
