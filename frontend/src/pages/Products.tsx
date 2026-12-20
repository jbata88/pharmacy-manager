/* Items: Add Item, Change Item Information, Delete Item and Change Items Sales Price, laid out like Falcon. */
import { useEffect, useRef, useState } from 'react'
import { Link, useSearchParams } from 'react-router-dom'
import { api, ApiError, dmy, jod, toFils, type Product, type Supplier } from '../api'
import { useAuth } from '../auth'
import UnitSelect from '../components/UnitSelect'

type Tab = 'list' | 'add' | 'change' | 'delete' | 'prices'
const TABS: [Tab, string, boolean][] = [['list', 'Item list', false], ['add', 'Add item', true], ['change', 'Change item information', true],
  ['delete', 'Delete item', true], ['prices', 'Change items sales price', true]]

export default function Products() {
  const { user } = useAuth(); const admin = user?.role === 'admin'
  const [params, setParams] = useSearchParams()
  const tab = (params.get('tab') as Tab) || 'list'
  const go = (t: Tab, id?: number) => setParams(id ? { tab: t, id: String(id) } : { tab: t })
  const [suppliers, setSuppliers] = useState<Supplier[]>([])
  useEffect(() => { api<Supplier[]>('/suppliers').then(setSuppliers) }, [])
  return (
    <div className="falcon">
      <div className="tabs">{TABS.filter(t => admin || !t[2]).map(([t, label]) =>
        <button key={t} className={tab === t ? 'active' : ''} onClick={() => go(t)}>{label}</button>)}
        {admin && <Link to="/products/import"><button>Import drug list</button></Link>}</div>
      {tab === 'list' && <ItemList admin={admin} onEdit={id => go('change', id)} />}
      {tab === 'add' && admin && <AddItem suppliers={suppliers} />}
      {tab === 'change' && admin && <ChangeItem key={params.get('id') ?? ''} suppliers={suppliers} initialId={Number(params.get('id')) || 0} />}
      {tab === 'delete' && admin && <DeleteItem suppliers={suppliers} />}
      {tab === 'prices' && admin && <ChangePrices />}
    </div>
  )
}

/* ---------- item lookup: Item Code + Item Name, as on Falcon's change/delete screens ---------- */
export function ItemLookup({ onPick, autoFocus = true }: { onPick: (p: Product) => void; autoFocus?: boolean }) {
  const [code, setCode] = useState(''); const [q, setQ] = useState(''); const [res, setRes] = useState<Product[]>([])
  const [sel, setSel] = useState(0); const [err, setErr] = useState('')
  const codeRef = useRef<HTMLInputElement>(null)
  useEffect(() => { if (autoFocus) codeRef.current?.focus() }, [autoFocus])
  useEffect(() => {
    if (!q.trim()) { setRes([]); return }
    const t = setTimeout(() => api<Product[]>(`/products?q=${encodeURIComponent(q.trim())}&include_inactive=true&limit=20`).then(r => { setRes(r); setSel(0) }), 150)
    return () => clearTimeout(t)
  }, [q])
  const pick = (p: Product) => { setQ(''); setRes([]); setCode(''); setErr(''); onPick(p) }
  const byCode = async () => {
    try { pick(await api<Product>(`/products/barcode/${encodeURIComponent(code.trim())}`)) } catch (x) {
      if (x instanceof ApiError && x.status === 404) setErr(`No item has the code ${code.trim()}`); else throw x
    }
  }
  return <div className="f-row f-lookup">
    <label className="f-field"><span>Item Code</span><input ref={codeRef} value={code} onChange={e => setCode(e.target.value)}
      onKeyDown={e => { if (e.key === 'Enter' && code.trim()) byCode() }} /></label>
    <label className="f-field wide search"><span>Item Name</span><input value={q} onChange={e => setQ(e.target.value)} placeholder="Type to search"
      onKeyDown={e => {
        if (e.key === 'ArrowDown') { e.preventDefault(); setSel(s => Math.min(s + 1, res.length - 1)) }
        if (e.key === 'ArrowUp') { e.preventDefault(); setSel(s => Math.max(s - 1, 0)) }
        if (e.key === 'Enter' && res[sel]) pick(res[sel])
      }} />
      {res.length > 0 && <ul className="dropdown">{res.map((p, i) => <li key={p.id} className={i === sel ? 'sel' : ''} onMouseDown={() => pick(p)}>
        <b>{p.name}</b> <span className="muted">{p.generic_name}</span>{!p.active && <span className="tag">inactive</span>}<span className="right">{p.barcodes[0]}</span></li>)}</ul>}
    </label>
    {err && <span className="bad-text">{err}</span>}
  </div>
}

/* ---------- the item card form ---------- */
type Form = {
  id?: number; supplier_id: number; code: string; alt: string; qr: string; name: string; cost: string; price: string; reorder: string; location: string
  tax: string; warn: string; generic_name: string; manufacturer: string; category: string; classification: string; dosage: string
  precautions: string; interactions: string; remarks: string; strength: string; form: string; rx: boolean; active: boolean
  bigName: string; size: string; smallName: string; smallPrice: string; bigId?: number; smallId?: number
  extraUnits: { id?: number; name: string; factor: number; sell_price_fils: number }[]; stock: number
}
const blank = (): Form => ({ supplier_id: 0, code: '', alt: '', qr: '', name: '', cost: '', price: '', reorder: '0', location: '', tax: '0', warn: '0',
  generic_name: '', manufacturer: '', category: '', classification: '', dosage: '', precautions: '', interactions: '', remarks: '', strength: '',
  form: '', rx: false, active: true, bigName: 'box', size: '1', smallName: 'strip', smallPrice: '', extraUnits: [], stock: 0 })
const toForm = (p: Product): Form => {
  const sorted = [...p.units].sort((a, b) => a.factor - b.factor)
  const small = sorted[0]; const big = sorted[sorted.length - 1]
  return { id: p.id, supplier_id: p.supplier_id ?? 0, code: p.barcodes[0] ?? '', alt: p.barcodes.slice(1).join(', '), qr: p.qr_codes?.[0] ?? '', name: p.name,
    cost: p.cost_price_fils ? jod(p.cost_price_fils * big.factor) : '', price: jod(big.sell_price_fils), reorder: String(p.reorder_level),
    location: p.location, tax: String(p.tax_rate_bp / 100), warn: String(p.expiry_warning_days), generic_name: p.generic_name,
    manufacturer: p.manufacturer, category: p.category, classification: p.classification, dosage: p.dosage, precautions: p.precautions,
    interactions: p.interactions, remarks: p.remarks, strength: p.strength, form: p.form, rx: p.prescription_only, active: p.active,
    bigName: big.name, size: String(big.factor), smallName: small.name, smallPrice: big === small ? '' : jod(small.sell_price_fils),
    bigId: big.id, smallId: big === small ? undefined : small.id, extraUnits: sorted.slice(1, -1).map(u => ({ ...u })), stock: p.qty_on_hand }
}

function ItemForm({ suppliers, initial, onSaved, title }: { suppliers: Supplier[]; initial: Form; onSaved: (p: Product) => void; title: string }) {
  const [f, setF] = useState<Form>(initial); const [err, setErr] = useState(''); const [msg, setMsg] = useState('')
  const lastId = useRef(initial.id)
  useEffect(() => { setF(initial); setErr(''); if (initial.id !== lastId.current) setMsg(''); lastId.current = initial.id }, [initial])
  const set = (patch: Partial<Form>) => setF(x => ({ ...x, ...patch }))
  const size = Math.max(1, parseInt(f.size || '1') || 1)
  const save = async () => {
    setErr(''); setMsg('')
    if (!f.name.trim()) return setErr('Enter the item name')
    if (!f.price.trim()) return setErr('Enter the sale price')
    if (size > 1 && !f.smallPrice.trim()) return setErr(`Enter the price per ${f.smallName}, or set Unit Size to 1`)
    const money = [f.cost, f.price, f.smallPrice].map(toFils)
    if (money.some(m => !Number.isFinite(m))) return setErr('Check the prices: use numbers with a dot, for example 1.250')
    const initialSize = Math.max(1, parseInt(initial.size || '1') || 1)
    if (f.id && initialSize !== size && f.stock > 0)
      return setErr(`This item has ${f.stock} ${initial.size === '1' ? initial.bigName : initial.smallName} in stock, so its Unit Size cannot change. Ask for help if the pack size really changed.`)
    let units
    if (size > 1) {
      // was sold whole (one unit) and now gets a small unit: the old unit (no stock) becomes the small one
      const smallId = f.smallId ?? (initialSize === 1 ? f.bigId : undefined)
      const bigId = initialSize === 1 ? undefined : f.bigId
      units = [{ id: smallId, name: f.smallName, factor: 1, sell_price_fils: toFils(f.smallPrice) }, ...f.extraUnits,
        { id: bigId, name: f.bigName, factor: size, sell_price_fils: toFils(f.price) }]
    } else {
      units = [{ id: initialSize === 1 ? f.bigId : f.smallId, name: f.bigName, factor: 1, sell_price_fils: toFils(f.price) }]
    }
    const body = {
      name: f.name.trim(), generic_name: f.generic_name, form: f.form, strength: f.strength, manufacturer: f.manufacturer, category: f.category,
      base_unit_name: units[0].name, tax_rate_bp: Math.round(parseFloat(f.tax || '0') * 100), reorder_level: parseInt(f.reorder || '0') || 0,
      prescription_only: f.rx, active: f.active, supplier_id: f.supplier_id || null, cost_price_fils: Math.round(toFils(f.cost) / size),
      location: f.location, expiry_warning_days: parseInt(f.warn || '0') || 0, classification: f.classification, dosage: f.dosage,
      precautions: f.precautions, interactions: f.interactions, remarks: f.remarks, units,
      barcodes: [f.code, ...f.alt.split(/[,\s]+/)].map(s => s.trim()).filter(Boolean),
      qr_codes: f.qr.trim() ? [f.qr.trim()] : [],
    }
    try {
      const p = await api<Product>(f.id ? `/products/${f.id}` : '/products', { method: f.id ? 'PUT' : 'POST', body })
      setMsg(`${p.name} saved.`); onSaved(p)
    } catch (x) { setErr((x as Error).message) }
  }
  const T = (label: string, k: keyof Form, cls = '') => <label className={`f-field ${cls}`}><span>{label}</span>
    <input value={f[k] as string} onChange={e => set({ [k]: e.target.value } as Partial<Form>)} /></label>
  const dealer = suppliers.find(s => s.id === f.supplier_id)
  return <div className="f-card">
    <h3>{title}</h3>
    <div className="f-row">
      <label className="f-field"><span>Dealer No</span><input className="f-short" value={f.supplier_id || ''} onChange={e => set({ supplier_id: +e.target.value.replace(/\D/g, '') || 0 })} /></label>
      <label className="f-field wide"><span>Account Name</span><select value={f.supplier_id} onChange={e => set({ supplier_id: +e.target.value })}>
        <option value={0}>—</option>{suppliers.map(s => <option key={s.id} value={s.id}>{s.name}</option>)}</select></label>
      {f.supplier_id > 0 && !dealer && <span className="bad-text">No dealer with this number</span>}
    </div>
    <div className="f-grid2">
      {T('Item Code', 'code')}{T('Alternate Code', 'alt')}
      <label className="f-field span2"><span>QR Code</span>
        <input value={f.qr} placeholder="Scan the QR code on the pack (optional)" onChange={e => set({ qr: e.target.value })}
          onKeyDown={e => { if (e.key === 'Enter') e.preventDefault() }} /></label>
      {T('Item Name', 'name', 'span2')}
      {T(`Cost Price (per ${f.bigName})`, 'cost')}{T(`Sale Price (per ${f.bigName})`, 'price')}
      {T('Order Level', 'reorder')}{T('Location', 'location')}
      {T('Tax Perc %', 'tax')}{T('Expiry Days Warning', 'warn')}
    </div>
    <div className="f-grid2">
      <label className="f-field"><span>Unit</span><UnitSelect value={f.bigName} onChange={v => set({ bigName: v })} /></label>
      <label className="f-field"><span>Unit Size</span><input className="f-short" value={f.size} onChange={e => set({ size: e.target.value.replace(/\D/g, '') })}
        title="How many smaller units are inside one. 1 = sold only whole." /></label>
      {size > 1 && <><label className="f-field"><span>Small unit</span><UnitSelect value={f.smallName} onChange={v => set({ smallName: v })} /></label>
        {T(`Sale Price (per ${f.smallName})`, 'smallPrice')}</>}
    </div>
    <div className="f-grid1">
      {T('Generic Name', 'generic_name')}{T('Manufactory', 'manufacturer')}{T('Category', 'category')}{T('Classification', 'classification')}
      {T('Strength', 'strength')}{T('Display Form', 'form')}
      {T('Dosage', 'dosage')}
    </div>
    <div className="f-grid2">{T('Precautions', 'precautions')}{T('Interactions', 'interactions')}</div>
    <div className="f-grid1">{T('Remarks', 'remarks')}</div>
    <div className="f-row">
      <label className="check"><input type="checkbox" checked={f.rx} onChange={e => set({ rx: e.target.checked })} /> Prescription only</label>
      <label className="check"><input type="checkbox" checked={f.active} onChange={e => set({ active: e.target.checked })} /> Active</label>
    </div>
    {err && <div className="error">{err}</div>}{msg && <div className="ok">{msg}</div>}
    <button className="primary big" data-f2 onClick={save}>Save <kbd>F2</kbd></button>
  </div>
}

function AddItem({ suppliers }: { suppliers: Supplier[] }) {
  const [initial, setInitial] = useState<Form>(blank()); const [last, setLast] = useState<Product | null>(null)
  return <div className="f-split">
    <div className="f-side">
      <table className="fgrid compact"><thead><tr><th>Account No</th><th>Account Name</th></tr></thead>
        <tbody>{suppliers.filter(s => s.active).map(s => <tr key={s.id} className="clickable" onClick={() => setInitial(f => ({ ...blank(), ...f, supplier_id: s.id }))}>
          <td>{s.id}</td><td>{s.name}</td></tr>)}</tbody></table>
      <p className="muted small">Click a dealer to fill in Dealer No.</p>
    </div>
    <div>
      <ItemForm title="Add Item" suppliers={suppliers} initial={initial} onSaved={p => { setLast(p); setInitial({ ...blank(), supplier_id: p.supplier_id ?? 0 }) }} />
      <p className="muted small">Last Dealer Code: {last?.supplier_id ?? '—'} · Last Item Code Entered: {last?.barcodes[0] ?? '—'}</p>
    </div>
  </div>
}

function ChangeItem({ suppliers, initialId }: { suppliers: Supplier[]; initialId: number }) {
  const [p, setP] = useState<Product | null>(null)
  useEffect(() => { if (initialId) api<Product>(`/products/${initialId}`).then(setP) }, [initialId])
  const [form, setForm] = useState<Form | null>(null)
  useEffect(() => { setForm(p ? toForm(p) : null) }, [p])
  return <div className="f-card-wrap">
    <h3>Change Item Information</h3>
    <ItemLookup onPick={setP} autoFocus={!initialId} />
    {p && <ItemSummary p={p} suppliers={suppliers} />}
    {form && <ItemForm title={`New details for ${p?.name}`} suppliers={suppliers} initial={form} onSaved={setP} />}
  </div>
}

function ItemSummary({ p, suppliers }: { p: Product; suppliers: Supplier[] }) {
  return <div className="f-summary">
    <span><b>Dealer Name</b> {suppliers.find(s => s.id === p.supplier_id)?.name ?? '—'}</span>
    <span><b>Location</b> {p.location || '—'}</span>
    <span><b>Generic</b> {p.generic_name || '—'}</span>
    <span><b>Classification</b> {p.classification || '—'}</span>
    <span><b>Stock</b> {p.qty_on_hand} {p.base_unit_name}</span>
  </div>
}

function DeleteItem({ suppliers }: { suppliers: Supplier[] }) {
  const [p, setP] = useState<Product | null>(null); const [msg, setMsg] = useState(''); const [err, setErr] = useState('')
  const del = async () => {
    if (!p || !window.confirm(`Delete ${p.name}?`)) return
    setErr(''); setMsg('')
    try { const r = await api<{ message: string }>(`/products/${p.id}`, { method: 'DELETE' }); setMsg(r.message); setP(null) } catch (x) { setErr((x as Error).message) }
  }
  return <div className="f-card-wrap">
    <h3>DELETE ITEM</h3>
    <ItemLookup onPick={x => { setP(x); setMsg(''); setErr('') }} />
    {p && <><div className="f-summary"><span><b>Item</b> {p.name}</span></div><ItemSummary p={p} suppliers={suppliers} />
      <button className="danger big" onClick={del}>Delete</button></>}
    <p className="muted small">An item that was never used is deleted. One with past sales or purchases is made inactive (hidden) instead, so old records stay correct. An item with stock cannot be deleted.</p>
    {err && <div className="error">{err}</div>}{msg && <div className="ok">{msg}</div>}
  </div>
}

type PriceRow = { product_id: number; name: string; base_unit_name: string; qty_on_hand: number; nearest_expiry: string | null; cost_per_base_fils: number
  units: { id: number; name: string; factor: number; sell_price_fils: number; cost_fils: number }[] }

function ChangePrices() {
  const [q, setQ] = useState(''); const [rows, setRows] = useState<PriceRow[]>([]); const [edits, setEdits] = useState<Record<number, string>>({})
  const [msg, setMsg] = useState(''); const [err, setErr] = useState(''); const [all, setAll] = useState(false)
  const load = () => api<PriceRow[]>(`/products/prices/list?q=${encodeURIComponent(q.trim())}&in_stock=${!all}&limit=2000`).then(setRows)
  useEffect(() => { const t = setTimeout(load, 200); return () => clearTimeout(t) }, [q, all])  // eslint-disable-line react-hooks/exhaustive-deps
  const changed = Object.entries(edits).filter(([id, v]) => {
    const u = rows.flatMap(r => r.units).find(x => x.id === +id); return u && v.trim() !== '' && toFils(v) !== u.sell_price_fils
  })
  const save = async () => {
    setErr(''); setMsg('')
    if (changed.some(([, v]) => !Number.isFinite(toFils(v)))) return setErr('Check the prices: use numbers with a dot, for example 1.250')
    try {
      const r = await api<{ changed: number }>('/products/prices/save', { method: 'PUT', body: changed.map(([id, v]) => ({ unit_id: +id, sell_price_fils: toFils(v) })) })
      setMsg(`${r.changed} price(s) changed.`); setEdits({}); load()
    } catch (x) { setErr((x as Error).message) }
  }
  const big = (r: PriceRow) => [...r.units].sort((a, b) => b.factor - a.factor)[0]
  const small = (r: PriceRow) => r.units.length > 1 ? [...r.units].sort((a, b) => a.factor - b.factor)[0] : null
  const cell = (u: { id: number; sell_price_fils: number } | null) => u ? <input className={`g-in num ${edits[u.id] !== undefined && toFils(edits[u.id]) !== u.sell_price_fils ? 'changed' : ''}`}
    value={edits[u.id] ?? jod(u.sell_price_fils)} onFocus={e => e.target.select()} onChange={e => setEdits(x => ({ ...x, [u.id]: e.target.value }))} /> : null
  return <div className="f-card-wrap">
    <h3>Change Items Sales Price</h3>
    <div className="f-row">
      <input className="f-search" placeholder="Search by item name, generic name or barcode" value={q} onChange={e => setQ(e.target.value)} />
      <button onClick={() => setQ('')}>Clear</button>
      <label className="check"><input type="checkbox" checked={all} onChange={e => setAll(e.target.checked)} /> Include items with no stock</label>
      <button className="primary" data-f2 disabled={!changed.length} onClick={save}>Save {changed.length || ''} change{changed.length === 1 ? '' : 's'}</button>
    </div>
    {err && <div className="error">{err}</div>}{msg && <div className="ok">{msg}</div>}
    <table className="fgrid">
      <thead><tr><th>Item Name</th><th className="w-qty">Quantity</th><th className="w-money">Cost</th><th className="w-exp">Exp Date</th><th className="w-money">Retail</th><th className="w-money">Small unit retail</th></tr></thead>
      <tbody>{rows.map(r => { const b = big(r); const s = small(r)
        return <tr key={r.product_id} className="line">
          <td>{r.name}</td><td className="num-t">{r.qty_on_hand / b.factor % 1 === 0 ? r.qty_on_hand / b.factor : `${r.qty_on_hand} ${r.base_unit_name}`}</td>
          <td className="num-t">{jod(b.cost_fils)}</td><td className="center-t">{dmy(r.nearest_expiry)}</td>
          <td>{cell(b)}</td><td>{s ? <span className="f-inline">{cell(s)}<span className="muted small">/{s.name}</span></span> : null}</td>
        </tr> })}</tbody>
    </table>
    <p className="muted small">Retail is per {`box (or the item's largest unit)`}. Changed prices are highlighted until you save. Quantity is in boxes.</p>
  </div>
}

function ItemList({ admin, onEdit }: { admin: boolean; onEdit: (id: number) => void }) {
  const [q, setQ] = useState(''); const [list, setList] = useState<Product[]>([]); const [inactive, setInactive] = useState(false)
  const [pMin, setPMin] = useState(''); const [pMax, setPMax] = useState('')
  const priceBad = !Number.isFinite(toFils(pMin)) || !Number.isFinite(toFils(pMax))
  useEffect(() => {
    if (priceBad) return
    const p = new URLSearchParams({ q, include_inactive: String(inactive), limit: pMin.trim() || pMax.trim() ? '500' : '200' })
    if (pMin.trim()) p.set('min_price_fils', String(toFils(pMin))); if (pMax.trim()) p.set('max_price_fils', String(toFils(pMax)))
    const t = setTimeout(() => api<Product[]>(`/products?${p}`).then(setList), 250); return () => clearTimeout(t)
  }, [q, inactive, pMin, pMax, priceBad])
  return <>
    <div className="row">
      <input placeholder="Search by name, scientific name or barcode" value={q} onChange={e => setQ(e.target.value)} />
      <label className="f-field"><span>Price from</span><input className="f-short num" placeholder="0.000" value={pMin} onChange={e => setPMin(e.target.value)} /></label>
      <label className="f-field"><span>to</span><input className="f-short num" placeholder="0.000" value={pMax} onChange={e => setPMax(e.target.value)} /></label>
      <label className="check"><input type="checkbox" checked={inactive} onChange={e => setInactive(e.target.checked)} /> Show inactive</label>
    </div>
    {priceBad && <div className="error">Prices are numbers with a dot, for example 1.250</div>}
    {(pMin.trim() || pMax.trim()) && !priceBad && <p className="muted small">{list.length} item(s) with a box or strip price {pMin.trim() ? `from ${pMin}` : ''} {pMax.trim() ? `up to ${pMax}` : ''} JOD.</p>}
    <table className="fgrid"><thead><tr><th>Item Code</th><th>Item Name</th><th>Generic Name</th><th>Prices (JOD)</th><th className="num">Stock</th><th>Nearest expiry</th><th>Location</th><th /></tr></thead>
      <tbody>{list.map(p => <tr key={p.id} className={p.active ? '' : 'muted'}>
        <td className="small">{p.barcodes[0] ?? ''}</td>
        <td>{p.name} {p.strength}{p.prescription_only && <span className="tag">Rx</span>}</td><td>{p.generic_name}</td>
        <td>{p.units.map(u => `${u.name} ${jod(u.sell_price_fils)}`).join(' · ')}</td>
        <td className="num">{p.qty_on_hand} {p.base_unit_name}</td><td>{dmy(p.nearest_expiry) || '—'}</td><td>{p.location}</td>
        <td>{admin && <button className="link" onClick={() => onEdit(p.id)}>change</button>}</td></tr>)}</tbody></table>
  </>
}
