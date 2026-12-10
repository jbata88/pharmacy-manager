import { useEffect, useRef, useState, type KeyboardEvent } from 'react'
import { api, ApiError, jod, PAYMENT_LABELS, toFils, whole, type Product, type Sale } from '../api'
import { useAuth } from '../auth'

type Line = { product: Product; unitId: number; qty: number; discount: string; price: string }

const defaultUnit = (p: Product) => p.units[p.units.length - 1].id!  // largest pack (a scanned box)

export default function SalePage() {
  const { user } = useAuth()
  const [q, setQ] = useState(''); const [results, setResults] = useState<Product[]>([]); const [sel, setSel] = useState(0)
  const [lines, setLines] = useState<Line[]>([]); const [payment, setPayment] = useState('cash')
  const [customer, setCustomer] = useState(''); const [err, setErr] = useState(''); const [done, setDone] = useState<Sale | null>(null)
  const [alts, setAlts] = useState<Product[]>([])
  const input = useRef<HTMLInputElement>(null)  // item name box
  const barcodeBox = useRef<HTMLInputElement>(null)
  const [code, setCode] = useState(''); const lastBox = useRef<'barcode' | 'name'>('barcode')
  const refocus = () => (lastBox.current === 'barcode' ? barcodeBox : input).current?.focus()

  const [dayClosed, setDayClosed] = useState(false)
  useEffect(() => { barcodeBox.current?.focus(); api<{ today_closed: boolean }>('/days/status').then(d => setDayClosed(d.today_closed)) }, [])
  const [open, setOpen] = useState(false); const [searched, setSearched] = useState<string | null>(null)
  useEffect(() => {
    // The list stays closed until something is typed; then it shows matching items (out-of-stock ones offer alternatives).
    if (!q.trim()) { setResults([]); setSearched(null); return }
    const t = setTimeout(() => api<Product[]>(`/products?q=${encodeURIComponent(q.trim())}&limit=20`)
      .then(r => { setResults(r); setSel(0); setSearched(q.trim()) }), 150)
    return () => clearTimeout(t)
  }, [q])

  const add = async (p: Product) => {
    setErr(''); setDone(null); setAlts([]); setOpen(false)
    if (p.sellable_qty <= 0) {
      setErr(p.qty_on_hand > 0 ? `${p.name}: all stock is expired` : `${p.name} is out of stock`)
      setAlts((await api<Product[]>(`/products/${p.id}/alternatives`)).filter(a => a.sellable_qty > 0))
    } else {
      setLines(ls => {
        const unitId = defaultUnit(p)
        const i = ls.findIndex(l => l.product.id === p.id && l.unitId === unitId)
        if (i >= 0) return ls.map((l, j) => j === i ? { ...l, qty: l.qty + 1 } : l)
        return [...ls, { product: p, unitId, qty: 1, discount: '', price: '' }]
      })
      if (p.prescription_only) setErr(`${p.name} is prescription-only: check the prescription`)
    }
    refocus()
  }

  const scan = async () => {
    const c = code.trim(); if (!c) return
    setCode('')  // clear first so a fast second scan is not overwritten
    try { await add(await api<Product>(`/products/barcode/${encodeURIComponent(c)}`)) } catch (x) {
      if (x instanceof ApiError && x.status === 404) { setErr(`No item has the barcode ${c}. Try the Item name box.`); barcodeBox.current?.focus() } else throw x
    }
  }

  const onKey = async (e: KeyboardEvent<HTMLInputElement>) => {
    if (e.key === 'ArrowDown') { e.preventDefault(); setSel(s => Math.min(s + 1, results.length - 1)) }
    if (e.key === 'ArrowUp') { e.preventDefault(); setSel(s => Math.max(s - 1, 0)) }
    if (e.key === 'Enter' && q.trim()) {
      e.preventDefault()
      const picked = results[sel]
      if (picked) { setQ(''); setResults([]); add(picked) } else if (searched === q.trim()) setErr(`No item matches "${q.trim()}"`)
    }
  }

  const unitOf = (l: Line) => l.product.units.find(u => u.id === l.unitId)!
  const priceOf = (l: Line) => l.price !== '' ? toFils(l.price) : unitOf(l).sell_price_fils
  const lineTotal = (l: Line) => priceOf(l) * l.qty - toFils(l.discount)
  const total = lines.reduce((s, l) => s + lineTotal(l), 0)
  const upd = (i: number, patch: Partial<Line>) => setLines(ls => ls.map((l, j) => j === i ? { ...l, ...patch } : l))

  const complete = async () => {
    setErr('')
    const over = lines.find(l => lineTotal(l) < 0)
    if (over) return setErr(`${over.product.name}: the discount is bigger than the line total`)
    try {
      const s = await api<Sale>('/sales', { body: {
        payment_method: payment, customer_name: customer,
        lines: lines.map(l => ({ product_id: l.product.id, unit_id: l.unitId, qty: l.qty, discount_fils: toFils(l.discount),
          unit_price_fils: l.price !== '' ? toFils(l.price) : undefined })) } })
      setDone(s); setLines([]); setCustomer(''); setPayment('cash'); refocus()
    } catch (x) { setErr((x as Error).message) }
  }

  useEffect(() => {
    const h = (e: globalThis.KeyboardEvent) => { if (e.key === 'F9' && lines.length && !dayClosed) { e.preventDefault(); complete() } }
    window.addEventListener('keydown', h); return () => window.removeEventListener('keydown', h)
  })

  return (
    <div className="sale">
      <h2>New sale</h2>
      <div className="sale-boxes">
        <div>
          <span className="box-label">Barcode</span>
          <div className="search">
            <span className="search-icon" aria-hidden>&#9783;</span>
            <input ref={barcodeBox} className="with-icon" placeholder="Scan or type the barcode, then Enter" value={code} inputMode="numeric"
              onFocus={() => { lastBox.current = 'barcode' }} onChange={e => setCode(e.target.value)}
              onKeyDown={e => { if (e.key === 'Enter') { e.preventDefault(); scan() } }} />
          </div>
        </div>
        <div>
          <span className="box-label">Item name</span>
          <div className="search">
            <span className="search-icon" aria-hidden>&#128269;</span>
            <input ref={input} className="with-icon" placeholder="Type a trade name or scientific name" value={q}
              onFocus={() => { lastBox.current = 'name'; setOpen(true) }} onBlur={() => setTimeout(() => setOpen(false), 150)}
              onChange={e => { setQ(e.target.value); setOpen(true) }} onKeyDown={e => { if (e.key === 'Escape') { setOpen(false); setQ('') } else onKey(e) }} />
            {open && q.trim() !== '' && searched !== null && <ul className="dropdown">
              {results.length === 0 && <li className="hint">No item matches "{searched}".</li>}
              {results.map((p, i) =>
              <li key={p.id} className={i === sel ? 'sel' : ''} onMouseDown={() => { setQ(''); setResults([]); add(p) }}>
                <b>{p.name}</b> <span className="muted">{p.generic_name} {p.strength}</span>
                <span className={`right ${p.sellable_qty > 0 ? '' : 'bad-text'}`}>{p.sellable_qty > 0 ? `in stock: ${p.sellable_qty} ${p.base_unit_name}` : 'out of stock'} · {p.units.map(u => `${u.name} ${jod(u.sell_price_fils)}`).join(' · ')}</span>
              </li>)}</ul>}
          </div>
        </div>
      </div>
      {dayClosed && <div className="error">Today is closed, so no sales can be entered. An admin can reopen it from Close day.</div>}
      {err && <div className="error">{err}</div>}
      {alts.length > 0 && <div className="card">Same active ingredient, in stock: {alts.map(a =>
        <button key={a.id} className="chip" onClick={() => add(a)}>{a.name} ({a.sellable_qty})</button>)}</div>}
      {done && <div className="ok">Sale #{done.id} saved: {jod(done.total_fils)} JOD ({PAYMENT_LABELS[done.payment_method]}).</div>}
      <table className="cart">
        <thead><tr><th>Product</th><th>Unit</th><th className="num">Qty</th><th className="num">Price</th><th className="num">Discount</th><th className="num">Total</th><th /></tr></thead>
        <tbody>{lines.map((l, i) => <tr key={i}>
          <td>{l.product.name}<div className="muted small">{l.product.generic_name}{l.product.nearest_expiry ? ` · exp ${l.product.nearest_expiry}` : ''}</div></td>
          <td><select value={l.unitId} onChange={e => upd(i, { unitId: +e.target.value, price: '' })}>
            {l.product.units.map(u => <option key={u.id} value={u.id}>{u.name}</option>)}</select></td>
          <td className="num"><input className="qty" type="number" min={1} value={l.qty} onChange={e => upd(i, { qty: whole(e.target.value) })} /></td>
          <td className="num">{user?.role === 'admin'
            ? <input className="money" placeholder={jod(unitOf(l).sell_price_fils)} value={l.price} onChange={e => upd(i, { price: e.target.value })} />
            : jod(unitOf(l).sell_price_fils)}</td>
          <td className="num"><input className="money" placeholder="0.000" value={l.discount} onChange={e => upd(i, { discount: e.target.value })} /></td>
          <td className="num">{jod(lineTotal(l))}</td>
          <td><button className="link" onClick={() => setLines(ls => ls.filter((_, j) => j !== i))}>remove</button></td>
        </tr>)}</tbody>
      </table>
      <div className="checkout">
        <label>Customer (optional)<input value={customer} onChange={e => setCustomer(e.target.value)} /></label>
        <div className="paygroup" role="radiogroup" aria-label="Payment">
          <span className="muted small">Payment</span>
          <div>{Object.entries(PAYMENT_LABELS).map(([k, label]) =>
            <button key={k} type="button" role="radio" aria-checked={payment === k} className={payment === k ? 'active' : ''}
              onClick={() => setPayment(k)}>{label}</button>)}</div>
        </div>
        <div className="total">Total <b>{jod(total)}</b> JOD</div>
        <button className="primary big" disabled={!lines.length || dayClosed} onClick={complete}>Complete sale <kbd>F9</kbd></button>
      </div>
      <p className="muted small">Stock is taken from the batch that expires first. Expired batches are never sold.</p>
    </div>
  )
}
