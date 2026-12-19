import { useState, type FormEvent } from 'react'
import { api } from '../api'
import { useAuth } from '../auth'

export default function ChangePassword({ forced = false }: { forced?: boolean }) {
  const { refresh, logout } = useAuth()
  const [cur, setCur] = useState(''); const [n1, setN1] = useState(''); const [n2, setN2] = useState('')
  const [msg, setMsg] = useState(''); const [err, setErr] = useState('')
  const submit = async (e: FormEvent) => {
    e.preventDefault(); setErr(''); setMsg('')
    if (n1 !== n2) return setErr('New passwords do not match')
    try {
      await api('/auth/change-password', { body: { current_password: cur, new_password: n1 } })
      setMsg('Password changed'); setCur(''); setN1(''); setN2(''); await refresh()
    } catch (x) { setErr((x as Error).message) }
  }
  return (
    <div className={forced ? 'center' : ''}>
      <form className="card narrow" onSubmit={submit}>
        <h2>Change password</h2>
        {forced && <p>Please choose a new password before you continue.</p>}
        <label>Current password<input type="password" value={cur} onChange={e => setCur(e.target.value)} /></label>
        <label>New password (6+ characters)<input type="password" value={n1} onChange={e => setN1(e.target.value)} /></label>
        <label>Repeat new password<input type="password" value={n2} onChange={e => setN2(e.target.value)} /></label>
        {err && <div className="error">{err}</div>}{msg && <div className="ok">{msg}</div>}
        <button className="primary" data-f2>Save <kbd>F2</kbd></button>
        {forced && <button type="button" className="link" onClick={logout}>Sign out</button>}
      </form>
    </div>
  )
}
