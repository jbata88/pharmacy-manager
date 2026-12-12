import { useEffect, useRef, useState, type FormEvent } from 'react'
import { api, jod, toFils, type Product } from '../api'
import { ItemLookup } from '../pages/Products'

type Result = { changed: boolean; message: string; product: Product }

/** F3 on the Sales screen: open boxes of an item and sell it by the strip. */
export default function SplitBoxes({ initial, onDone, onClose }: { initial: Product | null; onDone: (p: Product, msg: string) => void; onClose: () => void }) {
  const [p, setP] = useState<Product | null>(initial)
  const [boxes, setBoxes] = useState('1'); const [strips, setStrips] = useState(''); const [price, setPrice] = useState('')
  const [err, setErr] = useState('')
  const boxesRef = useRef<HTMLInputElement>(null)
  const big = p ? p.units[p.units.length - 1] : null
  const hasStrips = !!big && big.factor > 1
  const boxesInStock = p && big ? Math.floor(p.qty_on_hand / big.factor) : 0
  useEffect(() => {
    if (!p || !big) return
    setStrips(hasStrips ? String(big.factor) : ''); setPrice(''); setErr('')
    setTimeout(() => { boxesRef.current?.focus(); boxesRef.current?.select() }, 0)
  }, [p?.id])  // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => {
    const h = (e: KeyboardEvent) => { if (e.key === 'Escape') onClose() }
    window.addEventListener('keydown', h); return () => window.removeEventListener('keydown', h)
  }, [onClose])
  const n = parseInt(strips) || 0
  const suggested = big && n > 1 ? Math.round(big.sell_price_fils / n / 5) * 5 : 0
  const save = async (e?: FormEvent) => {
    e?.preventDefault(); setErr('')
    if (!p) return  // Enter in the item search picks the item; nothing to save yet
    const b = parseInt(boxes) || 0
    if (b < 1) return setErr('Type how many boxes to open')
    if (n < 2) return setErr('Type how many strips are in one box (2 or more)')
    const body: Record<string, number> = { boxes: b, strips_per_box: n }
    if (!hasStrips && price.trim()) { const f = toFils(price); if (!Number.isFinite(f) || f <= 0) return setErr('Prices are numbers with a dot, for example 1.250'); body.strip_price_fils = f }
    try {
      const r = await api<Result>(`/products/${p.id}/split`, { body })
      onDone(r.product, r.changed ? `${p.name}: ${r.message}. It can now be sold by the strip.` : `${p.name}: ${r.message}.`)
    } catch (x) { setErr((x as Error).message) }
  }
  return <div className="modal-bg" onClick={onClose}>
    <form className="card modal split-modal" onClick={e => e.stopPropagation()} onSubmit={save}>
      <h3>Split boxes into strips <kbd>F3</kbd></h3>
      {!p ? <>
        <p className="muted small">Scan the item or type its code or name.</p>
        <ItemLookup onPick={setP} />
      </> : <>
        <div className="split-item"><b>{p.name}</b> <button type="button" className="link" onClick={() => setP(null)}>change item</button><br />
          <span className="muted"><span>In stock:</span> {boxesInStock} <span>box</span>{hasStrips && <> ({p.qty_on_hand} <span>strip</span>)</>} · <span>Box price</span> {jod(big!.sell_price_fils)} <span>JOD</span></span></div>
        <label>Boxes to split<input ref={boxesRef} inputMode="numeric" value={boxes} onChange={e => setBoxes(e.target.value.replace(/\D/g, ''))} /></label>
        <label>Strips in each box<input inputMode="numeric" value={strips} readOnly={hasStrips} onChange={e => setStrips(e.target.value.replace(/\D/g, ''))} /></label>
        {!hasStrips && <label>Strip price (JOD)<input className="money" placeholder={suggested ? jod(suggested) : '0.000'} value={price} onChange={e => setPrice(e.target.value)} /></label>}
        <p className="muted small">{hasStrips
          ? 'This item is already sold by the strip, so its stock is counted in strips: choose Strip in the Unit column to sell one. Splitting notes the opened boxes in the stock history.'
          : 'From now on this item\'s stock is counted in strips (one box = the strips above), so it can be sold by the box or by the strip. Leave the strip price empty to use the box price divided by the strips.'}</p>
        {n > 1 && parseInt(boxes) > 0 && <p className="ok small">{`${parseInt(boxes) || 0} box = ${(parseInt(boxes) || 0) * n} strips`}</p>}
      </>}
      {err && <div className="error">{err}</div>}
      <div className="row"><button className="primary" data-f2 disabled={!p}>Split <kbd>F2</kbd></button><button type="button" onClick={onClose}>Cancel</button></div>
    </form>
  </div>
}
