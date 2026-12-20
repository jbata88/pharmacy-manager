import { useEffect, useState, type FormEvent } from 'react'
import { api, type User } from '../api'

export default function Users() {
  const [list, setList] = useState<User[]>([]); const [f, setF] = useState({ username: '', full_name: '', password: '', role: 'user' })
  const [err, setErr] = useState(''); const [msg, setMsg] = useState('')
  const load = () => api<User[]>('/users').then(setList)
  useEffect(() => { load() }, [])
  const run = async (fn: () => Promise<unknown>, ok: string) => { setErr(''); setMsg(''); try { await fn(); setMsg(ok); load() } catch (x) { setErr((x as Error).message) } }
  const add = (e: FormEvent) => { e.preventDefault(); run(() => api('/users', { body: f }), `User ${f.username} created; they must change the password at first sign-in`).then(() => setF({ username: '', full_name: '', password: '', role: 'user' })) }
  const reset = (u: User) => { const p = window.prompt(`New temporary password for ${u.username} (6+ characters)`); if (p) run(() => api(`/users/${u.id}`, { method: 'PATCH', body: { reset_password: p } }), 'Password reset') }
  return (
    <div>
      <h2>Users</h2>
      <form className="row card" onSubmit={add}>
        <label>Username<input required value={f.username} onChange={e => setF({ ...f, username: e.target.value })} /></label>
        <label>Full name<input value={f.full_name} onChange={e => setF({ ...f, full_name: e.target.value })} /></label>
        <label>Temporary password<input required minLength={6} value={f.password} onChange={e => setF({ ...f, password: e.target.value })} /></label>
        <label>Role<select value={f.role} onChange={e => setF({ ...f, role: e.target.value })}><option value="user">User</option><option value="admin">Admin</option></select></label>
        <button className="primary" data-f2>Add user <kbd>F2</kbd></button>
      </form>
      {err && <div className="error">{err}</div>}{msg && <div className="ok">{msg}</div>}
      <p className="muted small">Admin: everything, including product prices, users, opening stock and voiding sales. User: sales, purchases, stock views and suppliers.</p>
      <table><thead><tr><th>Username</th><th>Name</th><th>Role</th><th>Status</th><th /></tr></thead>
        <tbody>{list.map(u => <tr key={u.id} className={u.active ? '' : 'muted'}><td>{u.username}</td><td>{u.full_name}</td>
          <td><select value={u.role} onChange={e => run(() => api(`/users/${u.id}`, { method: 'PATCH', body: { role: e.target.value } }), 'Role changed')}><option value="user">User</option><option value="admin">Admin</option></select></td>
          <td>{u.active ? 'active' : 'disabled'}</td>
          <td><button className="link" onClick={() => run(() => api(`/users/${u.id}`, { method: 'PATCH', body: { active: !u.active } }), 'Saved')}>{u.active ? 'disable' : 'enable'}</button>{' '}
            <button className="link" onClick={() => reset(u)}>reset password</button></td></tr>)}</tbody></table>
    </div>
  )
}
