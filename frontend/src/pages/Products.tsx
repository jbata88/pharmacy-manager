import { useEffect, useState, type FormEvent } from 'react'
import { Link } from 'react-router-dom'
import { api, jod, toFils, type Product } from '../api'
import { useAuth } from '../auth'
import QtyInput from '../components/QtyInput'
import UnitSelect from '../components/UnitSelect'

type Form = Omit<Product, 'id' | 'qty_on_hand' | 'sellable_qty' | 'nearest_expiry' | 'units' | 'barcodes'> & {
  id?: number; units: { id?: number; name: string; factor: number; price: string }[]; barcodes: string; tax: string
}
const blank = (): Form => ({ name: '', generic_name: '', form: '', strength: '', manufacturer: '', category: '', base_unit_name: '',
  tax_rate_bp: 0, tax: '0', reorder_level: 0, prescription_only: false, active: true, barcodes: '',
  units: [{ name: 'box', factor: 1, price: '' }] })
const toForm = (p: Product): Form => ({ ...p, tax: String(p.tax_rate_bp / 100), barcodes: p.barcodes.join(', '),
  units: p.units.map(u => ({ id: u.id, name: u.name, factor: u.factor, price: jod(u.sell_price_fils) })) })

export default function Products() {
  const { user } = useAuth(); const admin = user?.role === 'admin'
  const [q, setQ] = useState(''); const [list, setList] = useState<Product[]>([]); const [inactive, setInactive] = useState(false)
  const [form, setForm] = useState<Form | null>(null); const [err, setErr] = useState('')
  const load = () => api<Product[]>(`/products?q=${encodeURIComponent(q)}&include_inactive=${inactive}&limit=200`).then(setList)
  useEffect(() => { const t = setTimeout(load, 200); return () => clearTimeout(t) }, [q, inactive])

  const save = async (e: FormEvent) => {
    e.preventDefault(); if (!form) return; setErr('')
    const noPrice = form.units.find(u => !u.price.trim())
    if (noPrice) return setErr(`Enter a sell price for "${noPrice.name || 'each unit'}" (type 0 only if it is really free)`)
    const body = { ...form, tax_rate_bp: Math.round(parseFloat(form.tax || '0') * 100),
      barcodes: form.barcodes.split(/[,\s]+/).filter(Boolean),
      units: form.units.map(u => ({ id: u.id, name: u.name, factor: +u.factor, sell_price_fils: toFils(u.price) })) }
    try {
      await api(form.id ? `/products/${form.id}` : '/products', { method: form.id ? 'PUT' : 'POST', body })
      setForm(null); load()
    } catch (x) { setErr((x as Error).message) }
  }
  const set = (patch: Partial<Form>) => setForm(f => f && { ...f, ...patch })

  return (
    <div>
      <h2>Products {admin && <button className="primary" onClick={() => { setErr(''); setForm(blank()) }}>Add product</button>}
        {admin && <> <Link to="/products/import"><button>Import drug list</button></Link></>}</h2>
      {form && <form className="card" onSubmit={save}>
        <h3>{form.id ? `Edit ${form.name}` : 'New product'}</h3>
        <div className="row">
          <label>Trade name<input required value={form.name} onChange={e => set({ name: e.target.value })} /></label>
          <label>Scientific name<input value={form.generic_name} onChange={e => set({ generic_name: e.target.value })} /></label>
          <label>Strength<input value={form.strength} onChange={e => set({ strength: e.target.value })} /></label>
          <label>Form<input value={form.form} placeholder="tablet, syrup…" onChange={e => set({ form: e.target.value })} /></label>
        </div>
        <div className="row">
          <label>Manufacturer<input value={form.manufacturer} onChange={e => set({ manufacturer: e.target.value })} /></label>
          <label>Category<input value={form.category} onChange={e => set({ category: e.target.value })} /></label>
          <label>Tax % (included in price)<input value={form.tax} onChange={e => set({ tax: e.target.value })} /></label>
          <label>Reorder level (smallest unit)<QtyInput className="" min={0} value={form.reorder_level} onChange={n => set({ reorder_level: n })} /></label>
        </div>
        <label>Barcodes (comma separated)<input value={form.barcodes} onChange={e => set({ barcodes: e.target.value })} /></label>
        <h4>Units and prices</h4>
        <p className="muted small">The smallest unit you sell has size 1. Larger packs say how many smallest units they hold, e.g. strip = 1, box = 3.</p>
        <table><thead><tr><th>Unit</th><th>Size</th><th>Sell price (JOD, incl. tax)</th><th /></tr></thead><tbody>
          {form.units.map((u, i) => <tr key={i}>
            <td><UnitSelect value={u.name} onChange={v => set({ units: form.units.map((x, j) => j === i ? { ...x, name: v } : x) })} /></td>
            <td><QtyInput className="" value={u.factor} onChange={n => set({ units: form.units.map((x, j) => j === i ? { ...x, factor: n } : x) })} /></td>
            <td><input value={u.price} onChange={e => set({ units: form.units.map((x, j) => j === i ? { ...x, price: e.target.value } : x) })} /></td>
            <td>{form.units.length > 1 && <button type="button" className="link" onClick={() => set({ units: form.units.filter((_, j) => j !== i) })}>remove</button>}</td>
          </tr>)}</tbody></table>
        <button type="button" onClick={() => set({ units: [...form.units, { name: form.units.some(u => u.name === 'box') ? 'strip' : 'box', factor: 1, price: '' }] })}>Add unit</button>
        <div className="row">
          <label className="check"><input type="checkbox" checked={form.prescription_only} onChange={e => set({ prescription_only: e.target.checked })} /> Prescription only</label>
          <label className="check"><input type="checkbox" checked={form.active} onChange={e => set({ active: e.target.checked })} /> Active</label>
        </div>
        {err && <div className="error">{err}</div>}
        <button className="primary">Save</button> <button type="button" onClick={() => setForm(null)}>Cancel</button>
      </form>}
      <div className="row">
        <input placeholder="Search by name, scientific name or barcode" value={q} onChange={e => setQ(e.target.value)} />
        <label className="check"><input type="checkbox" checked={inactive} onChange={e => setInactive(e.target.checked)} /> Show inactive</label>
      </div>
      <table><thead><tr><th>Name</th><th>Scientific name</th><th>Prices (JOD)</th><th className="num">Stock</th><th>Nearest expiry</th><th>Tax</th><th /></tr></thead>
        <tbody>{list.map(p => <tr key={p.id} className={p.active ? '' : 'muted'}>
          <td>{p.name} {p.strength}{p.prescription_only && <span className="tag">Rx</span>}</td><td>{p.generic_name}</td>
          <td>{p.units.map(u => `${u.name} ${jod(u.sell_price_fils)}`).join(' · ')}</td>
          <td className="num">{p.qty_on_hand} {p.base_unit_name}</td><td>{p.nearest_expiry ?? '—'}</td><td>{p.tax_rate_bp / 100}%</td>
          <td>{admin && <button className="link" onClick={() => { setErr(''); setForm(toForm(p)) }}>edit</button>}</td></tr>)}</tbody></table>
    </div>
  )
}
