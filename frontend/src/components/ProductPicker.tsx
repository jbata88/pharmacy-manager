import { useEffect, useState } from 'react'
import { api, ApiError, type Product } from '../api'

export default function ProductPicker({ onPick, placeholder = 'Scan or search product' }: { onPick: (p: Product) => void; placeholder?: string }) {
  const [q, setQ] = useState(''); const [res, setRes] = useState<Product[]>([]); const [sel, setSel] = useState(0)
  useEffect(() => {
    if (q.trim().length < 2) { setRes([]); return }
    const t = setTimeout(() => api<Product[]>(`/products?q=${encodeURIComponent(q.trim())}&limit=15`).then(r => { setRes(r); setSel(0) }), 150)
    return () => clearTimeout(t)
  }, [q])
  const pick = (p: Product) => { onPick(p); setQ(''); setRes([]) }
  return (
    <div className="search">
      <input placeholder={placeholder} value={q} onChange={e => setQ(e.target.value)} onKeyDown={async e => {
        if (e.key === 'ArrowDown') { e.preventDefault(); setSel(s => Math.min(s + 1, res.length - 1)) }
        if (e.key === 'ArrowUp') { e.preventDefault(); setSel(s => Math.max(s - 1, 0)) }
        if (e.key === 'Enter' && q.trim()) {
          e.preventDefault()
          const code = q.trim(); const picked = res[sel]
          setQ(''); setRes([])
          try { return pick(await api<Product>(`/products/barcode/${encodeURIComponent(code)}`)) } catch (x) { if (!(x instanceof ApiError)) throw x }
          if (picked) pick(picked)
        }
      }} />
      {res.length > 0 && <ul className="dropdown">{res.map((p, i) =>
        <li key={p.id} className={i === sel ? 'sel' : ''} onMouseDown={() => pick(p)}><b>{p.name}</b> <span className="muted">{p.generic_name} {p.strength}</span></li>)}</ul>}
    </div>
  )
}
