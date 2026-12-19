import { useState, type FormEvent } from 'react'
import { useAuth } from '../auth'
import { LangSwitch } from '../components/LangSwitch'

export default function Login() {
  const { login } = useAuth()
  const [u, setU] = useState(''); const [p, setP] = useState(''); const [err, setErr] = useState('')
  const submit = async (e: FormEvent) => {
    e.preventDefault(); setErr('')
    try { await login(u.trim().toLowerCase(), p) } catch (x) { setErr((x as Error).message) }
  }
  return (
    <div className="center">
      <form className="card narrow" onSubmit={submit}>
        <h1>Pharmacy Manager</h1>
        <label>Username<input autoFocus value={u} onChange={e => setU(e.target.value)} /></label>
        <label>Password<input type="password" value={p} onChange={e => setP(e.target.value)} /></label>
        {err && <div className="error">{err}</div>}
        <button className="primary">Sign in</button>
        <LangSwitch />
      </form>
    </div>
  )
}
