import { useState, type FormEvent } from 'react'
import { api, parseGs1, toFils, type Product } from '../api'
import UnitSelect from './UnitSelect'

/** Short "new product" form used from the purchase invoice. Full details can be edited later in Products. */
export default function QuickProduct({ initialName, onCreated, onCancel }: { initialName: string; onCreated: (p: Product) => void; onCancel: () => void }) {
  const looksLikeBarcode = /^\d{6,}$/.test(initialName.trim())
  const gs1 = parseGs1(initialName)  // a QR code from the pack: keep it, and its GTIN is the normal barcode
  const gtinBarcode = gs1.gtin ? (gs1.gtin.startsWith('0') ? gs1.gtin.slice(1) : gs1.gtin) : ''
  const [f, setF] = useState({
    name: looksLikeBarcode || gs1.gtin ? '' : initialName, generic_name: '', strength: '', barcode: gs1.gtin ? gtinBarcode : looksLikeBarcode ? initialName.trim() : '',
    qr: gs1.gtin ? initialName.trim() : '',
    small: 'strip', smallPrice: '', big: 'box', factor: '1', bigPrice: '', tax: '0', reorder: '0', rx: false,
  })
  const [err, setErr] = useState('')
  const set = (patch: Partial<typeof f>) => setF(x => ({ ...x, ...patch }))
  const save = async (e: FormEvent) => {
    e.preventDefault(); setErr('')
    const factor = Math.max(1, parseInt(f.factor || '1'))
    const units = factor > 1
      ? [{ name: f.small.trim(), factor: 1, sell_price_fils: toFils(f.smallPrice) }, { name: f.big.trim(), factor, sell_price_fils: toFils(f.bigPrice) }]
      : [{ name: f.big.trim(), factor: 1, sell_price_fils: toFils(f.bigPrice) }]
    if (factor > 1 && !f.smallPrice.trim()) return setErr(`Enter the sell price per ${f.small || 'piece'}, or set the pack size to 1`)
    try {
      const p = await api<Product>('/products', { body: {
        name: f.name.trim(), generic_name: f.generic_name.trim(), strength: f.strength.trim(), base_unit_name: units[0].name,
        tax_rate_bp: Math.round(parseFloat(f.tax || '0') * 100), reorder_level: parseInt(f.reorder || '0'), prescription_only: f.rx,
        units, barcodes: f.barcode.trim() ? [f.barcode.trim()] : [], qr_codes: f.qr.trim() ? [f.qr.trim()] : [] } })
      onCreated(p)
    } catch (x) { setErr((x as Error).message) }
  }
  const split = parseInt(f.factor || '1') > 1
  return (
    <form className="card quick" onSubmit={save}>
      <h3>New product</h3>
      <p className="muted small">Enter the basics now. You can add more details later under Products.</p>
      <div className="row">
        <label>Trade name *<input autoFocus required value={f.name} onChange={e => set({ name: e.target.value })} /></label>
        <label>Scientific name<input value={f.generic_name} onChange={e => set({ generic_name: e.target.value })} /></label>
        <label>Strength<input value={f.strength} placeholder="500mg" onChange={e => set({ strength: e.target.value })} /></label>
        <label>Barcode<input value={f.barcode} onChange={e => set({ barcode: e.target.value })} /></label>
        <label>QR code<input value={f.qr} placeholder="optional" onChange={e => set({ qr: e.target.value })} onKeyDown={e => { if (e.key === 'Enter') e.preventDefault() }} /></label>
      </div>
      <div className="row">
        <label>You buy it by the *<UnitSelect className="batch" value={f.big} onChange={v => set({ big: v })} /></label>
        <label>Sell price per {f.big || 'pack'} (JOD) *<input required className="money" placeholder="0.000" value={f.bigPrice} onChange={e => set({ bigPrice: e.target.value })} /></label>
        <label>Can you sell part of a {f.big || 'pack'}? How many pieces inside<input className="qty" type="number" min={1} value={f.factor} onChange={e => set({ factor: e.target.value })} /></label>
        {split && <>
          <label>Piece name<UnitSelect className="batch" value={f.small} onChange={v => set({ small: v })} /></label>
          <label>Sell price per {f.small || 'piece'} (JOD)<input className="money" placeholder="0.000" value={f.smallPrice} onChange={e => set({ smallPrice: e.target.value })} /></label>
        </>}
      </div>
      <p className="muted small">{split ? `One ${f.big} = ${f.factor} ${f.small}. You can sell a full ${f.big} or a single ${f.small}.` : `Leave "pieces inside" at 1 if you only sell full ${f.big || 'packs'}.`}</p>
      <div className="row">
        <label>Tax % (included in price)<input className="qty" value={f.tax} onChange={e => set({ tax: e.target.value })} /></label>
        <label>Reorder when stock falls to ({split ? f.small : f.big})<input className="qty" type="number" min={0} value={f.reorder} onChange={e => set({ reorder: e.target.value })} /></label>
        <label className="check"><input type="checkbox" checked={f.rx} onChange={e => set({ rx: e.target.checked })} /> Prescription only</label>
      </div>
      {err && <div className="error">{err}</div>}
      <button className="primary" data-f2>Save product and add to invoice <kbd>F2</kbd></button> <button type="button" onClick={onCancel}>Cancel</button>
    </form>
  )
}
