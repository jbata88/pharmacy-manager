import { useEffect, useRef, useState } from 'react'
import { api, ApiError, jod, type Product } from '../api'
import { useAuth } from '../auth'
import QuickProduct from './QuickProduct'

type Props = { onPick: (p: Product) => void; label?: string; placeholder?: string; allowCreate?: boolean }

export default function ProductPicker({ onPick, label, placeholder = 'Type item name, scientific name, or scan the barcode', allowCreate = false }: Props) {
  const { user } = useAuth(); const canCreate = allowCreate && user?.role === 'admin'
  const [q, setQ] = useState(''); const [res, setRes] = useState<Product[]>([]); const [sel, setSel] = useState(0)
  const [open, setOpen] = useState(false); const [searched, setSearched] = useState(''); const [creating, setCreating] = useState<string | null>(null)
  const input = useRef<HTMLInputElement>(null)

  useEffect(() => {
    if (!open) return
    const t = setTimeout(() => api<Product[]>(`/products?q=${encodeURIComponent(q.trim())}&limit=${q.trim() ? 20 : 12}`)
      .then(r => { setRes(r); setSel(0); setSearched(q.trim()) }), 150)
    return () => clearTimeout(t)
  }, [q, open])

  const pick = (p: Product) => { onPick(p); setQ(''); setRes([]); setOpen(false) }
  const startCreate = (name: string) => { setCreating(name); setOpen(false) }

  if (creating !== null) return <QuickProduct initialName={creating}
    onCreated={p => { setCreating(null); setQ(''); pick(p) }} onCancel={() => { setCreating(null); input.current?.focus() }} />

  return (
    <div className="picker">
      {label && <div className="picker-label">{label}</div>}
      <div className="search">
        <span className="search-icon" aria-hidden>&#128269;</span>
        <input ref={input} className="with-icon" placeholder={placeholder} value={q}
          onFocus={() => setOpen(true)} onBlur={() => setTimeout(() => setOpen(false), 150)}
          onChange={e => { setQ(e.target.value); setOpen(true) }}
          onKeyDown={async e => {
            if (e.key === 'Escape') setOpen(false)
            if (e.key === 'ArrowDown') { e.preventDefault(); setSel(s => Math.min(s + 1, res.length - 1)) }
            if (e.key === 'ArrowUp') { e.preventDefault(); setSel(s => Math.max(s - 1, 0)) }
            if (e.key === 'Enter' && q.trim()) {
              e.preventDefault()
              const code = q.trim(); const picked = res[sel]
              try { return pick(await api<Product>(`/products/barcode/${encodeURIComponent(code)}`)) } catch (x) { if (!(x instanceof ApiError)) throw x }
              if (picked) pick(picked); else if (canCreate) startCreate(code)
            }
          }} />
        {canCreate && <button type="button" className="new-btn" onClick={() => startCreate(q.trim())}>+ New product</button>}
        {open && <ul className="dropdown">
          {!q.trim() && res.length > 0 && <li className="hint">Your products (A to Z). Type to search.</li>}
          {res.map((p, i) =>
            <li key={p.id} className={i === sel ? 'sel' : ''} onMouseDown={() => pick(p)}>
              <b>{p.name}</b> <span className="muted">{p.generic_name} {p.strength}</span>
              <span className="right">in stock: {p.sellable_qty} {p.base_unit_name} · {p.units.map(u => `${u.name} ${jod(u.sell_price_fils)}`).join(' · ')}</span>
            </li>)}
          {searched && res.length === 0 && <li className="hint">No item matches "{searched}".</li>}
          {!q.trim() && res.length === 0 && <li className="hint">No products yet.{canCreate ? ' Use "+ New product" to add your first one.' : ''}</li>}
          {canCreate && q.trim() && <li className="create" onMouseDown={() => startCreate(q.trim())}>+ Create new product "{q.trim()}"</li>}
        </ul>}
      </div>
    </div>
  )
}
