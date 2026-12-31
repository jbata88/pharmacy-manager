import { useEffect, useState, type FormEvent } from 'react'
import { api, dealerNo, type Supplier } from '../api'
import { useAuth } from '../auth'

type Form = { id?: number; code: string; name: string; phone: string; notes: string; active: boolean }
const blank: Form = { code: '', name: '', phone: '', notes: '', active: true }

export default function Suppliers() {
  const { user } = useAuth(); const admin = user?.role === 'admin'
  const [list, setList] = useState<Supplier[]>([]); const [f, setF] = useState<Form>(blank)
  const [err, setErr] = useState(''); const [msg, setMsg] = useState(''); const [showInactive, setShowInactive] = useState(false)
  const load = () => api<Supplier[]>('/suppliers').then(setList)
  useEffect(() => { load() }, [])
  const run = async (fn: () => Promise<unknown>, done: string) => {
    setErr(''); setMsg('')
    try { await fn(); setMsg(done); load(); return true } catch (x) { setErr((x as Error).message); return false }
  }
  const save = (e: FormEvent) => {
    e.preventDefault()
    const body = { code: f.code, name: f.name, phone: f.phone, notes: f.notes, active: f.active }
    run(() => f.id ? api(`/suppliers/${f.id}`, { method: 'PUT', body }) : api('/suppliers', { body }),
      f.id ? `Saved ${f.name.trim()}` : `Added ${f.name.trim()}`).then(ok => { if (ok) setF(blank) })
  }
  const toggle = (s: Supplier) => run(() => api(`/suppliers/${s.id}`, { method: 'PUT', body: { code: s.code ?? '', name: s.name, phone: s.phone, notes: s.notes, active: !s.active } }),
    s.active ? `${s.name} deactivated: it no longer appears when entering purchases` : `${s.name} is active again`)
  const remove = (s: Supplier) => {
    if (!window.confirm(`Delete supplier "${s.name}"?`)) return
    run(() => api(`/suppliers/${s.id}`, { method: 'DELETE' }), `Deleted ${s.name}`)
  }
  const shown = list.filter(s => showInactive || s.active)

  return (
    <div>
      <h2>Suppliers</h2>
      <form className="card" onSubmit={save}>
        <h3>{f.id ? `Edit ${list.find(s => s.id === f.id)?.name ?? ''}` : 'Add supplier'}</h3>
        <div className="row">
          <label>Dealer No<input className="f-short" value={f.code} placeholder="next number" onChange={e => setF({ ...f, code: e.target.value.replace(/\D/g, '') })} /></label>
          <label>Name<input required value={f.name} onChange={e => setF({ ...f, name: e.target.value })} /></label>
          <label>Phone<input value={f.phone} onChange={e => setF({ ...f, phone: e.target.value })} /></label>
          <label style={{ flex: 1 }}>Notes (address, sales rep, payment terms…)<input value={f.notes} onChange={e => setF({ ...f, notes: e.target.value })} /></label>
          <button className="primary" data-f2>{f.id ? 'Save changes' : 'Add supplier'} <kbd>F2</kbd></button>
          {f.id && <button type="button" onClick={() => setF(blank)}>Cancel</button>}
        </div>
      </form>
      {err && <div className="error">{err}</div>}{msg && <div className="ok">{msg}</div>}
      <div className="row"><label className="check"><input type="checkbox" checked={showInactive} onChange={e => setShowInactive(e.target.checked)} /> Show deactivated suppliers</label></div>
      <table><thead><tr><th>Dealer No</th><th>Name</th><th>Phone</th><th>Notes</th><th className="num">Invoices</th><th>Status</th><th /></tr></thead>
        <tbody>{shown.map(s => <tr key={s.id} className={s.active ? '' : 'muted'}>
          <td>{dealerNo(s)}</td><td>{s.name}</td><td>{s.phone}</td><td>{s.notes}</td><td className="num">{s.invoice_count ?? 0}</td><td>{s.active ? 'active' : 'deactivated'}</td>
          <td>{admin && <>
            <button className="link" onClick={() => { setErr(''); setMsg(''); setF({ id: s.id, code: s.code ?? '', name: s.name, phone: s.phone, notes: s.notes, active: s.active }); window.scrollTo(0, 0) }}>edit</button>{' '}
            <button className="link" title="Suppliers with invoices are kept for your records" onClick={() => toggle(s)}>{s.active ? 'deactivate' : 'activate'}</button>
            {!s.invoice_count && <>{' '}<button className="link bad-text" onClick={() => remove(s)}>delete</button></>}
          </>}</td></tr>)}</tbody></table>
      {shown.length === 0 && <div className="empty">No suppliers yet.</div>}
      <p className="muted small">A supplier with purchase invoices cannot be deleted, because those invoices must stay in your records and reports. Deactivate it instead: it is hidden from the Purchases screen, and you can activate it again later.</p>
    </div>
  )
}
