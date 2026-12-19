import { useEffect, useRef, useState, type FormEvent } from 'react'
import { api, jod, toFils, type Product } from '../api'

type Result = { changed: boolean; message: string; product: Product }

/** F3 on the Sales screen: one window with the item, the boxes to open, strips per box and the
 *  strip price. One press of Split (F2) does the job. */
export default function SplitBoxes({ initial, onDone, onClose }: { initial: Product | null; onDone: (p: Product, msg: string) => void; onClose: () => void }) {
  const [p, setP] = useState<Product | null>(initial)
  const [q, setQ] = useState(initial?.name ?? ''); const [res, setRes] = useState<Product[]>([]); const [sel, setSel] = useState(0); const [open, setOpen] = useState(false)
  const [boxes, setBoxes] = useState('1'); const [strips, setStrips] = useState(''); const [price, setPrice] = useState('')
  const [err, setErr] = useState('')
  const itemRef = useRef<HTMLInputElement>(null); const boxesRef = useRef<HTMLInputElement>(null)
  const big = p ? p.units[p.units.length - 1] : null
  const hasStrips = !!big && big.factor > 1
  const boxesInStock = p && big ? Math.floor(p.qty_on_hand / big.factor) : 0

  useEffect(() => { setTimeout(() => (initial ? boxesRef : itemRef).current?.select(), 0) }, [])  // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => { setStrips(hasStrips && big ? String(big.factor) : ''); setPrice('') }, [p?.id])  // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => {
    const h = (e: KeyboardEvent) => { if (e.key === 'Escape') onClose() }
    window.addEventListener('keydown', h); return () => window.removeEventListener('keydown', h)
  }, [onClose])
  // name search while typing (when the text is not the chosen item's name)
  useEffect(() => {
    const t = q.trim()
    if (!t || (p && t === p.name)) { setRes([]); return }
    const h = setTimeout(() => api<Product[]>(`/products?q=${encodeURIComponent(t)}&limit=12`).then(r => { setRes(r); setSel(0) }), 150)
    return () => clearTimeout(h)
  }, [q, p])

  const choose = (x: Product) => { setP(x); setQ(x.name); setRes([]); setOpen(false); setErr(''); setTimeout(() => boxesRef.current?.select(), 0) }
  // Enter / Tab in the item box: an exact code (barcode or short code like V) picks the item at once
  const resolve = async (): Promise<Product | null> => {
    const t = q.trim(); if (!t) return null
    if (p && t === p.name) return p
    const byCode = await api<Product[]>(`/products/code/${encodeURIComponent(t)}`)
    if (byCode.length === 1) { choose(byCode[0]); return byCode[0] }
    if (open && res[sel]) { choose(res[sel]); return res[sel] }
    if (res.length === 1) { choose(res[0]); return res[0] }
    setOpen(true); return null
  }
  const n = parseInt(strips) || 0
  const suggested = big && n > 1 ? Math.round(big.sell_price_fils / n / 5) * 5 : 0

  const save = async (e?: FormEvent) => {
    e?.preventDefault(); setErr('')
    const item = p && q.trim() === p.name ? p : await resolve()
    if (!item) return setErr('Choose an item first')
    const ibig = item.units[item.units.length - 1]
    const per = ibig.factor > 1 ? ibig.factor : n
    const b = parseInt(boxes) || 0
    if (b < 1) return setErr('Type how many boxes to open')
    if (per < 2) return setErr('Type how many strips are in one box (2 or more)')
    const body: Record<string, number> = { boxes: b, strips_per_box: per }
    if (ibig.factor === 1 && price.trim()) { const f = toFils(price); if (!Number.isFinite(f) || f <= 0) return setErr('Prices are numbers with a dot, for example 1.250'); body.strip_price_fils = f }
    try {
      const r = await api<Result>(`/products/${item.id}/split`, { body })
      onDone(r.product, r.changed ? `${item.name}: ${r.message}. It can now be sold by the strip.` : `${item.name}: ${r.message}.`)
    } catch (x) { setErr((x as Error).message) }
  }

  return <div className="modal-bg" onClick={onClose}>
    <form className="card modal split-modal" onClick={e => e.stopPropagation()} onSubmit={save}>
      <h3>Split boxes into strips <kbd>F3</kbd></h3>
      <label className="split-search">Item (code or name)
        <input ref={itemRef} value={q} autoComplete="off" placeholder="Type item name, scientific name, or scan the barcode"
          onChange={e => { setQ(e.target.value); setOpen(true); if (p && e.target.value !== p.name) setP(null) }}
          onKeyDown={e => {
            if (e.key === 'ArrowDown') { e.preventDefault(); setOpen(true); setSel(s => Math.min(s + 1, res.length - 1)) }
            if (e.key === 'ArrowUp') { e.preventDefault(); setSel(s => Math.max(s - 1, 0)) }
            if ((e.key === 'Enter' || (e.key === 'Tab' && !e.shiftKey)) && q.trim() && !(p && q.trim() === p.name)) { e.preventDefault(); e.stopPropagation(); resolve() }
          }} />
        {open && res.length > 0 && <ul className="dropdown">{res.map((x, i) =>
          <li key={x.id} className={i === sel ? 'sel' : ''} onMouseDown={ev => { ev.preventDefault(); choose(x) }}>
            <b>{x.name}</b> <span className="muted">{x.generic_name}</span></li>)}</ul>}
      </label>
      {p && big && <div className="split-item muted small"><span>In stock:</span> {boxesInStock} <span>box</span>{hasStrips && <> ({p.qty_on_hand} <span>strip</span>)</>} · <span>Box price</span> {jod(big.sell_price_fils)} <span>JOD</span></div>}
      <div className="row">
        <label>Boxes to split<input ref={boxesRef} inputMode="numeric" value={boxes} onChange={e => setBoxes(e.target.value.replace(/\D/g, ''))} /></label>
        <label>Strips in each box<input inputMode="numeric" value={strips} readOnly={hasStrips} onChange={e => setStrips(e.target.value.replace(/\D/g, ''))} /></label>
        <label>Strip price (JOD)<input className="money" disabled={hasStrips} placeholder={hasStrips && p ? jod(p.units[0].sell_price_fils) : suggested ? jod(suggested) : 'optional'} value={price} onChange={e => setPrice(e.target.value)} /></label>
      </div>
      {p && <p className="muted small">{hasStrips
        ? 'This item is already sold by the strip, so its stock is counted in strips: choose Strip in the Unit column to sell one. Splitting notes the opened boxes in the stock history.'
        : 'From now on this item\'s stock is counted in strips (one box = the strips above), so it can be sold by the box or by the strip. Leave the strip price empty to use the box price divided by the strips.'}</p>}
      {p && n > 1 && parseInt(boxes) > 0 && <p className="ok small">{`${parseInt(boxes) || 0} box = ${(parseInt(boxes) || 0) * n} strips`}</p>}
      {err && <div className="error">{err}</div>}
      <div className="row"><button className="primary" data-f2>Split <kbd>F2</kbd></button><button type="button" onClick={onClose}>Cancel</button></div>
    </form>
  </div>
}
