import { useEffect, useState, type FormEvent } from 'react'
import { api, type Supplier } from '../api'

export default function Suppliers() {
  const [list, setList] = useState<Supplier[]>([]); const [name, setName] = useState(''); const [phone, setPhone] = useState(''); const [err, setErr] = useState('')
  const load = () => api<Supplier[]>('/suppliers').then(setList)
  useEffect(() => { load() }, [])
  const add = async (e: FormEvent) => {
    e.preventDefault(); setErr('')
    try { await api('/suppliers', { body: { name, phone } }); setName(''); setPhone(''); load() } catch (x) { setErr((x as Error).message) }
  }
  return (
    <div>
      <h2>Suppliers</h2>
      <form className="row card" onSubmit={add}>
        <label>Name<input required value={name} onChange={e => setName(e.target.value)} /></label>
        <label>Phone<input value={phone} onChange={e => setPhone(e.target.value)} /></label>
        <button className="primary">Add supplier</button>
      </form>
      {err && <div className="error">{err}</div>}
      <table><thead><tr><th>Name</th><th>Phone</th></tr></thead><tbody>{list.map(s => <tr key={s.id}><td>{s.name}</td><td>{s.phone}</td></tr>)}</tbody></table>
    </div>
  )
}
