/* Return Sales, Return Purchase and the IN/OUT voucher, laid out like Falcon's screens. */
import { Fragment, useEffect, useRef, useState } from 'react'
import { api, ApiError, dmy, dmyhm, jod, localDate, spread, taxIncluded, toFils, type Batch, type Product, type Sold, type StockDoc, type Supplier } from '../api'
import { useAuth } from '../auth'
import { DealerFields, DocFooter, DocHead, EntryRow, ExpiryInput, FillerRows, GridMoney, GridQty, ModeRadio, focusLastLine, gridEnter, type SearchMode } from '../components/falcon'
import { GONE_MSG, refreshKept, useDraft } from '../components/draft'

type Kind = 'sale_return' | 'purchase_return' | 'stock_in' | 'stock_out'
type Line = { product: Product; unitId: number; qty: number; bonus: number; expiry: string; batchId: number; price: string; batches: Batch[]; sale?: Sold }

const SETUP: Record<Kind, { no: string; date: string; pay: [string, string][]; bonus: boolean; out: boolean }> = {
  sale_return: { no: 'Return Sales No', date: 'Return Sales V. Date', pay: [['cash', 'CASH'], ['card', 'CREDIT CARD'], ['credit', 'ON ACCOUNT']], bonus: false, out: false },
  purchase_return: { no: 'Return Purchase No', date: 'Return Purchase Date', pay: [['credit', 'CREDIT'], ['cash', 'CASH']], bonus: true, out: true },
  stock_in: { no: 'Voucher No', date: 'Voucher Date', pay: [], bonus: false, out: false },
  stock_out: { no: 'Voucher No', date: 'Voucher Date', pay: [], bonus: false, out: true },
}

export default function StockDocs({ kind: fixedKind }: { kind: 'sale_return' | 'purchase_return' | 'voucher' }) {
  const { user } = useAuth()
  const [voucherKind, setVoucherKind] = useDraft<'stock_in' | 'stock_out'>(fixedKind, 'voucherKind', 'stock_in')
  const kind: Kind = fixedKind === 'voucher' ? voucherKind : fixedKind
  const cfg = SETUP[kind]
  const [mode, setMode] = useState<SearchMode>('trade'); const [lines, setLines] = useDraft<Line[]>(fixedKind, 'lines', [])
  const [payment, setPayment] = useDraft(fixedKind, 'payment', cfg.pay[0]?.[0] ?? ''); const [supplierId, setSupplierId] = useDraft(fixedKind, 'supplier', 0)
  const [party, setParty] = useDraft(fixedKind, 'party', ''); const [origNo, setOrigNo] = useDraft(fixedKind, 'origNo', ''); const [remark, setRemark] = useDraft(fixedKind, 'remark', ''); const [discount, setDiscount] = useDraft(fixedKind, 'discount', '')
  const [suppliers, setSuppliers] = useState<Supplier[]>([]); const [nextNo, setNextNo] = useState<number | null>(null)
  const [recent, setRecent] = useState<StockDoc[]>([]); const [open, setOpen] = useState<number | null>(null)
  const [err, setErr] = useState(''); const [saved, setSaved] = useState<StockDoc | null>(null)
  const codeRef = useRef<HTMLInputElement>(null); const table = useRef<HTMLTableElement>(null)

  const load = () => {
    api<{ doc_no: number }>(`/docs/next?kind=${kind}`).then(r => setNextNo(r.doc_no))
    api<StockDoc[]>(`/docs?kind=${fixedKind === 'voucher' ? 'stock_in,stock_out' : kind}&limit=30`).then(setRecent)
  }
  const firstKind = useRef(kind)  // on opening the screen keep the kept (unsaved) lines; only a switch IN <-> OUT empties them
  useEffect(() => {
    load(); setErr(''); setSaved(null); codeRef.current?.focus()
    if (firstKind.current === kind) return
    firstKind.current = kind; setLines([]); setPayment(SETUP[kind].pay[0]?.[0] ?? '')
  }, [kind])  // eslint-disable-line react-hooks/exhaustive-deps
  // kept lines: fetch the item and its batches again so stock, prices and expiry choices are current
  useEffect(() => {
    if (kind === 'sale_return' && lines.some(l => !l.sale)) { setLines(ls => ls.filter(l => l.sale)); return }
    if (!lines.length) return
    const ids = [...new Set(lines.map(l => l.product.id))]
    Promise.all([refreshKept(lines), Promise.all(ids.map(id => api<Batch[]>(`/stock/batches?product_id=${id}`).then(b => [id, b] as const).catch(() => [id, null] as const)))])
      .then(([r, found]) => {
        const batches = new Map(found)
        const live = (l: Line): Line | null => {
          const b = batches.get(l.product.id)
          if (!b || l.sale) return l
          if (!cfg.out) return { ...l, batches: b }
          if (!b.length) return null  // nothing left to send out
          return { ...l, batches: b, batchId: b.some(x => x.id === l.batchId) ? l.batchId : b[0].id }
        }
        setLines(ls => r.apply(ls).map(live).filter((l): l is Line => l !== null))
        if (r.dropped) setErr(GONE_MSG)
      })
  }, [])  // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => { if (kind === 'purchase_return') api<Supplier[]>('/suppliers').then(s => setSuppliers(s.filter(x => x.active))) }, [kind])

  const costOf = (batches: Batch[], b?: Batch) => (b ?? [...batches].sort((x, y) => y.id - x.id)[0])?.cost_per_base_fils
  const add = async (p: Product) => {
    setErr(''); setSaved(null)
    const batches = await api<Batch[]>(`/stock/batches?product_id=${p.id}`)
    if (cfg.out && !batches.length) { setErr(`${p.name} has no stock to send out`); return codeRef.current?.focus() }
    const unit = p.units[p.units.length - 1]
    const first = cfg.out ? batches[0] : undefined
    const base = kind === 'sale_return' ? unit.sell_price_fils : (costOf(batches, first) ?? p.cost_price_fils) * unit.factor
    setLines(ls => [...ls, { product: p, unitId: unit.id!, qty: 1, bonus: 0, expiry: '', batchId: first?.id ?? 0, price: base ? jod(base) : '', batches }])
    focusLastLine(table)
  }
  // Return Sales: only a line of a real sale can come back, and no more than was sold and not yet returned
  const [soldQ, setSoldQ] = useState('')
  const maxOf = (l: Line) => l.sale ? Math.floor(l.sale.can_return_base / l.sale.factor) : Infinity
  const addSold = async (s: Sold) => {
    setErr(''); setSaved(null)
    const at = lines.findIndex(l => l.sale?.sale_line_id === s.sale_line_id)
    if (at >= 0) {
      if (lines[at].qty + 1 > maxOf(lines[at])) setErr(`Only ${maxOf(lines[at])} ${lines[at].sale!.unit_name} of ${s.product_name} from receipt #${s.sale_id} can be returned`)
      else upd(at, { qty: lines[at].qty + 1 })
      return focusLastLine(table, at)
    }
    if (s.can_return_base < s.factor) { setErr(`${s.product_name} from receipt #${s.sale_id} was already returned`); return codeRef.current?.focus() }
    const p = await api<Product>(`/products/${s.product_id}`)
    if (s.customer && !party) setParty(s.customer)
    setLines(ls => [...ls, { product: p, unitId: s.unit_id, qty: 1, bonus: 0, expiry: s.expiry_date ?? '', batchId: 0, price: jod(s.unit_price_fils), batches: [], sale: s }])
    focusLastLine(table)
  }
  const setQty = (i: number, l: Line, n: number) => {
    if (n > maxOf(l)) { setErr(`Only ${maxOf(l)} ${l.sale!.unit_name} of ${l.product.name} from receipt #${l.sale!.sale_id} can be returned`); n = maxOf(l) } else setErr('')
    upd(i, { qty: n })
  }
  const scan = async (c: string) => {
    if (kind === 'sale_return') { setSoldQ(c); codeRef.current?.focus(); return }
    try { await add(await api<Product>(`/products/barcode/${encodeURIComponent(c)}`)) } catch (x) {
      if (x instanceof ApiError && x.status === 404) { setErr(`No item has the code ${c}.`); codeRef.current?.focus() } else throw x
    }
  }
  const upd = (i: number, patch: Partial<Line>) => setLines(ls => ls.map((l, j) => j === i ? { ...l, ...patch } : l))
  const unitOf = (l: Line) => l.product.units.find(u => u.id === l.unitId)!
  const setUnit = (i: number, l: Line, unitId: number) => {
    const u = l.product.units.find(x => x.id === unitId)!
    const b = l.batches.find(x => x.id === l.batchId)
    const price = kind === 'sale_return' ? u.sell_price_fils : (costOf(l.batches, b) ?? l.product.cost_price_fils) * u.factor
    upd(i, { unitId, price: price ? jod(price) : '' })
  }
  const lineTotal = (l: Line) => toFils(l.price) * l.qty
  const totals = lines.map(lineTotal)
  const total = totals.reduce((s, x) => s + x, 0)
  const disc = toFils(discount); const discOk = Number.isFinite(disc) ? disc : 0
  const net = total - discOk
  const shares = spread(discOk, totals)
  const tax = kind === 'sale_return' ? lines.reduce((s, l, i) => s + taxIncluded(totals[i] - shares[i], l.product.tax_rate_bp), 0) : undefined

  const busy = useRef(false)
  const save = async () => {
    if (busy.current) return
    setErr('')
    if (kind === 'purchase_return' && !supplierId) return setErr('Choose the dealer (Dealer No or Dealer Name)')
    const bad = lines.find(l => !Number.isFinite(toFils(l.price)))
    if (bad) return setErr(`Check the price of ${bad.product.name}`)
    if (!Number.isFinite(disc) || disc > total) return setErr('The discount must be a number no bigger than the total')
    busy.current = true
    try {
      const d = await api<StockDoc>('/docs', { body: {
        kind, payment_method: payment, supplier_id: supplierId || null, party, original_no: origNo, notes: remark, discount_fils: discOk,
        lines: lines.map(l => ({ product_id: l.product.id, unit_id: l.unitId, qty: l.qty, bonus_qty: l.bonus, sale_line_id: l.sale?.sale_line_id ?? null,
          unit_price_fils: l.sale || l.price.trim() === '' ? null : toFils(l.price),
          expiry_date: cfg.out ? null : (l.expiry || null), batch_id: cfg.out ? (l.batchId || null) : null })) } })
      setSaved(d); setLines([]); setSoldQ(''); setParty(''); setOrigNo(''); setRemark(''); setDiscount(''); setPayment(cfg.pay[0]?.[0] ?? ''); load(); codeRef.current?.focus()
    } catch (x) { setErr((x as Error).message) } finally { busy.current = false }
  }

  const COLS = cfg.bonus ? 9 : 8
  const title = fixedKind === 'voucher' ? (kind === 'stock_in' ? 'IN VOUCHER' : 'OUT VOUCHER') : null
  return (
    <div className="falcon">
      {fixedKind === 'voucher' && <div className="f-title">
        <div className="tabs">
          <button className={kind === 'stock_in' ? 'active' : ''} onClick={() => setVoucherKind('stock_in')}>IN voucher</button>
          <button className={kind === 'stock_out' ? 'active' : ''} onClick={() => setVoucherKind('stock_out')}>OUT voucher</button>
        </div>
        <b>{title}</b><span className="muted">User: {user?.full_name || user?.username}</span>
      </div>}
      <DocHead label={cfg.no} no={nextNo} dateLabel={cfg.date} date={localDate()} />
      <div className="f-form">
        {kind === 'sale_return' && <div className="f-row">
          <label className="f-field"><span>Payment Method</span><select value={payment} onChange={e => setPayment(e.target.value)}>
            {cfg.pay.map(([k, l]) => <option key={k} value={k}>{l}</option>)}</select></label>
          <label className="f-field wide"><span>Customer Name</span><input value={party} onChange={e => setParty(e.target.value)} /></label>
        </div>}
        {kind === 'purchase_return' && <>
          <div className="f-row">
            <label className="f-field"><span>Payment Method</span><select value={payment} onChange={e => setPayment(e.target.value)}>
              {cfg.pay.map(([k, l]) => <option key={k} value={k}>{l}</option>)}</select></label>
            <label className="f-field"><span>Orig. V. No</span><input value={origNo} onChange={e => setOrigNo(e.target.value)} /></label>
          </div>
          <DealerFields suppliers={suppliers} value={supplierId} onChange={setSupplierId} inline={false} />
        </>}
        {fixedKind === 'voucher' && <div className="f-row">
          <label className="f-field wide"><span>{kind === 'stock_in' ? 'From Pharmacy' : 'To Pharmacy'}</span><input value={party} onChange={e => setParty(e.target.value)} /></label>
          <label className="f-field"><span>Original V. No</span><input value={origNo} onChange={e => setOrigNo(e.target.value)} /></label>
        </div>}
        {kind !== 'sale_return' && <ModeRadio mode={mode} onChange={setMode} />}
      </div>
      <table className="fgrid" ref={table} onKeyDown={e => gridEnter(e, codeRef)}>
        <thead><tr><th className="w-code">Item Code</th><th>Item Name</th><th className="w-unit">Unit</th><th className="w-qty">Qty</th>
          {cfg.bonus && <th className="w-qty">Bonus</th>}<th className="w-exp">{fixedKind === 'voucher' ? 'Exp. Date' : 'Expiry'}</th>
          <th className="w-money">Price</th><th className="w-money">{fixedKind === 'voucher' ? 'Net Tot.' : 'Total'}</th><th className="w-x" /></tr></thead>
        <tbody>
          {lines.map((l, i) => <tr key={i} className="line" data-pid={l.product.id}>
            <td className="muted small">{l.sale ? `#${l.sale.sale_id}` : l.product.barcodes[0] ?? ''}</td>
            <td>{l.product.name}<div className="muted small">{l.sale
              ? `sold ${dmyhm(l.sale.sold_at)} · ${l.sale.sold_qty} ${l.sale.unit_name}${l.sale.returned_qty ? ` · ${l.sale.returned_qty} returned before` : ''}`
              : `in stock ${l.product.qty_on_hand} ${l.product.base_unit_name}`}</div></td>
            <td>{l.sale ? <span className="g-fixed">{l.sale.unit_name}</span> : <select className="g-in" value={l.unitId} onChange={e => setUnit(i, l, +e.target.value)}>{l.product.units.map(u => <option key={u.id} value={u.id}>{u.name}</option>)}</select>}</td>
            <td><GridQty min={cfg.bonus ? 0 : 1} value={l.qty} onChange={n => setQty(i, l, n)} onScan={scan} /></td>
            {cfg.bonus && <td><GridQty min={0} value={l.bonus} onChange={n => upd(i, { bonus: n })} /></td>}
            <td>{l.sale ? <span className="g-fixed">{dmy(l.sale.expiry_date) || '—'}</span> : cfg.out
              ? <select className="g-in" data-nav value={l.batchId} onChange={e => {
                  const b = l.batches.find(x => x.id === +e.target.value)
                  upd(i, { batchId: +e.target.value, price: b ? jod(b.cost_per_base_fils * unitOf(l).factor) : l.price })
                }}>{l.batches.map(b => <option key={b.id} value={b.id}>{dmy(b.expiry_date) || 'no expiry'} ({b.qty_on_hand}){b.days_to_expiry !== null && b.days_to_expiry < 0 ? ' expired' : ''}</option>)}</select>
              : <ExpiryInput value={l.expiry} onChange={v => upd(i, { expiry: v })} />}</td>
            <td>{l.sale ? <span className="g-fixed num-t">{l.price}</span> : <GridMoney value={l.price} placeholder="0.000" onChange={v => upd(i, { price: v })} />}</td>
            <td className="num-t">{jod(lineTotal(l))}</td>
            <td><button className="link x" data-f4 title="Delete line (F4)" onClick={() => setLines(ls => ls.filter((_, j) => j !== i))}>✕</button></td>
          </tr>)}
          {kind === 'sale_return'
            ? <SoldEntryRow q={soldQ} setQ={setSoldQ} onPick={addSold} cols={COLS} codeRef={codeRef} />
            : <EntryRow mode={mode} onPick={add} cols={COLS - 2} codeRef={codeRef} showStock={cfg.out}
              onNotFound={t => setErr(`No item has the code ${t}.`)} />}
          <FillerRows have={lines.length + 1} cols={COLS} />
        </tbody>
      </table>
      <p className="muted small">{kind === 'sale_return' ? 'Only items that were sold can be returned: scan or type the Item Code (or a receipt number like #12), or type the Item Name, and pick the sale. The price is what the customer paid; the stock goes back to the batch it was sold from.'
        : cfg.out ? 'Pick which expiry date leaves (stock and expired stock are listed, earliest first). Price = cost.'
        : 'Type the expiry on the pack. Price = cost per unit.'}</p>
      {err && <div className="error">{err}</div>}
      {saved && <div className="ok">{saved.label} {saved.doc_no} saved: {jod(saved.total_fils)} JOD{saved.payment_method === 'cash' && kind === 'sale_return' ? ' (cash refund, counted in Close day)' : ''}.</div>}
      <DocFooter remark={remark} setRemark={setRemark} discount={fixedKind === 'voucher' ? undefined : discount} setDiscount={fixedKind === 'voucher' ? undefined : setDiscount}
        tax={tax} total={total} net={net} onSave={save} canSave={lines.length > 0} />
      <details className="f-recent">
        <summary>Recent {fixedKind === 'voucher' ? 'vouchers' : 'returns'}</summary>
        <table><thead><tr><th>No</th><th>Type</th><th>Date</th><th>{kind === 'purchase_return' ? 'Dealer' : fixedKind === 'voucher' ? 'Pharmacy' : 'Customer'}</th><th>By</th><th className="num">Net total (JOD)</th></tr></thead>
          <tbody>{recent.map(d => <Fragment key={d.id}>
            <tr className="clickable" onClick={() => setOpen(open === d.id ? null : d.id)}><td>{d.doc_no}</td><td>{d.label}{d.payment_method ? ` · ${d.payment_method}` : ''}</td><td>{dmy(d.doc_date)}</td>
              <td>{d.supplier_name || d.party}</td><td>{d.user_name}</td><td className="num">{jod(d.total_fils)}</td></tr>
            {open === d.id && <tr><td colSpan={6}><table className="inner"><tbody>{d.lines.map((l, i) =>
              <tr key={i}><td>{l.product_name}</td><td>{l.qty}{l.bonus_qty ? ` + ${l.bonus_qty} bonus` : ''} {l.unit_name}</td><td>exp {dmy(l.expiry_date) || '—'}</td>{kind === 'sale_return' && <td className="muted">{l.sale_id ? `receipt #${l.sale_id}` : ''}</td>}<td className="num">{jod(l.line_total_fils)}</td></tr>)}
              {d.notes && <tr><td colSpan={4} className="muted">Remark: {d.notes}</td></tr>}</tbody></table></td></tr>}
          </Fragment>)}</tbody></table>
      </details>
    </div>
  )
}

/** Return Sales entry row, like the other screens: Item Code (scan, short code or receipt #12, then Enter or Tab)
 *  and Item Name (type the name). Only sold items are listed, one row per item per sale, with the time it was sold. */
function SoldEntryRow({ q, setQ, onPick, cols, codeRef }: { q: string; setQ: (s: string) => void; onPick: (s: Sold) => void; cols: number; codeRef: React.RefObject<HTMLInputElement> }) {
  const [code, setCode] = useState('')
  const [res, setRes] = useState<Sold[]>([]); const [sel, setSel] = useState(0); const [open, setOpen] = useState(false)
  const [searched, setSearched] = useState<string | null>(null); const [fail, setFail] = useState('')
  const nameRef = useRef<HTMLInputElement>(null)
  const find = (text: string, by: 'code' | 'name') => api<Sold[]>(`/docs/returnable?q=${encodeURIComponent(text)}&by=${by}&limit=40`)
    .then(r => { setRes(r); setSel(0); setSearched(text); setFail(''); setOpen(true); return r })
    .catch(x => { setRes([]); setSearched(text); setFail((x as Error).message || 'The search did not work'); setOpen(true); return [] as Sold[] })
  // a barcode scanned into the Qty box comes here as a code
  useEffect(() => { if (q) { const c = q; setQ(''); setCode(''); find(c, 'code'); nameRef.current?.focus() } }, [q])  // eslint-disable-line react-hooks/exhaustive-deps
  const [name, setName] = useState('')
  useEffect(() => {
    const s = name.trim()
    if (!s) { if (!code) { setRes([]); setSearched(null); setFail('') } return }
    const t = setTimeout(() => find(s, 'name'), 200)
    return () => clearTimeout(t)
  }, [name])  // eslint-disable-line react-hooks/exhaustive-deps
  const pick = (s: Sold) => { setName(''); setCode(''); setRes([]); setSearched(null); setOpen(false); onPick(s) }
  const byCode = async () => {
    const c = code.trim(); if (!c) return nameRef.current?.focus()
    setName('')
    const r = await find(c, 'code'); setCode('')
    if (r.length === 1 && r[0].can_return_base >= r[0].factor) return pick(r[0])
    nameRef.current?.focus()  // several sales (or none): choose from the list under Item Name
  }
  return <tr className="entry">
    <td><input ref={codeRef} className="g-in code" value={code} placeholder="Scan / code" autoComplete="off"
      onChange={e => setCode(e.target.value)} onKeyDown={e => {
        if (e.key === 'Enter' || (e.key === 'Tab' && !e.shiftKey && code.trim())) { e.preventDefault(); e.stopPropagation(); byCode() }
      }} /></td>
    <td className="namecell" colSpan={cols - 1}>
      <input ref={nameRef} className="g-in sold-search" value={name} autoComplete="off" placeholder="Type the item name (only sold items are listed)"
        onFocus={() => setOpen(true)} onBlur={() => setTimeout(() => setOpen(false), 150)}
        onChange={e => { setName(e.target.value); setOpen(true) }}
        onKeyDown={e => {
          if (e.key === 'Escape') { setOpen(false); setName(''); setRes([]); setSearched(null) }
          if (e.key === 'ArrowDown') { e.preventDefault(); setSel(s => Math.min(s + 1, res.length - 1)) }
          if (e.key === 'ArrowUp') { e.preventDefault(); setSel(s => Math.max(s - 1, 0)) }
          if (e.key === 'Enter') { e.preventDefault(); e.stopPropagation(); if (res[sel]) pick(res[sel]) }
        }} />
      {open && searched !== null && <ul className="dropdown sold-list">
        {fail ? <li className="hint bad-text">{fail}</li>
          : res.length === 0 ? <li className="hint">No sale has "{searched}". Only items that were sold can be returned.</li>
          : <li className="hint sold-row"><span>Receipt</span><span>Sold on</span><span>Item</span><span className="num">Sold</span><span className="num">Returned</span><span className="num">Price</span><span>Cashier</span></li>}
        {res.map((r, i) => <li key={r.sale_line_id} className={`sold-row ${i === sel ? 'sel' : ''} ${r.can_return_base < r.factor ? 'muted' : ''}`} onMouseDown={() => pick(r)}>
          <span>#{r.sale_id}</span><span>{dmyhm(r.sold_at)}</span><span><b>{r.product_name}</b></span>
          <span className="num">{r.sold_qty} {r.unit_name}</span><span className="num">{r.returned_qty || ''}</span>
          <span className="num">{jod(r.unit_price_fils)}</span><span>{r.cashier}</span>
        </li>)}
      </ul>}
    </td>
  </tr>
}
