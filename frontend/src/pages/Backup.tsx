import { useEffect, useRef, useState } from 'react'
import { api, getToken, setToken } from '../api'

type Info = { data_dir: string; backup_dir: string; extra_backup_dir: string; backups: { name: string; size: number; modified: string }[] }
type Result = { path: string | null; extra_path: string | null; extra_error: string | null }

export default function Backup() {
  const [info, setInfo] = useState<Info | null>(null); const [extra, setExtra] = useState('')
  const [msg, setMsg] = useState(''); const [err, setErr] = useState(''); const [busy, setBusy] = useState(false)
  const file = useRef<HTMLInputElement>(null)
  const load = () => api<Info>('/backup').then(i => { setInfo(i); setExtra(i.extra_backup_dir) })
  useEffect(() => { load() }, [])
  const run = async (fn: () => Promise<void>) => { setErr(''); setMsg(''); setBusy(true); try { await fn() } catch (x) { setErr((x as Error).message) } finally { setBusy(false) } }

  const download = () => run(async () => {
    const res = await fetch('/api/backup/download', { headers: { Authorization: `Bearer ${getToken()}` } })
    if (!res.ok) throw new Error('Could not create the backup')
    const name = /filename="?([^"]+)"?/.exec(res.headers.get('content-disposition') ?? '')?.[1] ?? 'pharmacy-backup.db'
    const url = URL.createObjectURL(await res.blob())
    const a = document.createElement('a'); a.href = url; a.download = name; a.click(); URL.revokeObjectURL(url)
    setMsg(`Backup file "${name}" was saved to your Downloads folder. Copy it to a USB drive or cloud folder.`)
  })
  const backupNow = () => run(async () => {
    const r = await api<Result>('/backup', { method: 'POST' })
    setMsg(`Backup saved: ${r.path}${r.extra_path ? ` and ${r.extra_path}` : ''}`); if (r.extra_error) setErr(r.extra_error); load()
  })
  const saveExtra = () => run(async () => {
    const r = await api<{ extra_backup_dir: string; backup: Result | null }>('/backup/settings', { method: 'PUT', body: { extra_backup_dir: extra } })
    setMsg(r.extra_backup_dir ? `Saved. A backup was copied to ${r.extra_backup_dir}, and every daily backup will be copied there too.` : 'Second backup folder removed.'); load()
  })
  const restore = () => run(async () => {
    const f = file.current?.files?.[0]
    if (!f) throw new Error('Choose a backup file first')
    if (!window.confirm(`Restore "${f.name}"?\n\nAll current data will be replaced by the data in this backup. A safety copy of the current data is saved first. Everyone will need to sign in again.`)) return
    const res = await fetch('/api/backup/restore', { method: 'POST', headers: { Authorization: `Bearer ${getToken()}`, 'Content-Type': 'application/octet-stream' }, body: f })
    const j = await res.json().catch(() => ({}))
    if (!res.ok) throw new Error(j.detail ?? 'Restore failed')
    window.alert(`Restore finished. Your previous data was kept as ${j.safety_copy}.\n\nPlease sign in again.`)
    setToken(null); window.location.href = '/'
  })
  const kb = (n: number) => `${(n / 1024 / 1024).toFixed(1)} MB`

  return (
    <div>
      <h2>Backup &amp; restore</h2>
      {err && <div className="error">{err}</div>}{msg && <div className="ok">{msg}</div>}
      <section className="card">
        <h3>Save a backup now</h3>
        <p>Downloads a copy of all your data (products, stock, sales, purchases, users) as one file. Keep it on a USB drive or in a cloud folder, away from this laptop.</p>
        <button className="primary big" disabled={busy} onClick={download}>Download backup file</button>
      </section>
      <section className="card">
        <h3>Automatic backups</h3>
        <p>A backup is made every day when the app starts and again when you close the day. The last 30 are kept in:<br /><code>{info?.backup_dir}</code></p>
        <p className="muted small">That folder is on this laptop, so it does not protect you if the laptop is lost or its disk fails. Add a second folder below.</p>
        <div className="row">
          <label style={{ flex: 1 }}>Second backup folder (USB drive, OneDrive, Google Drive…)
            <input placeholder="for example E:\PharmacyBackups or C:\Users\you\OneDrive\PharmacyBackups" value={extra} onChange={e => setExtra(e.target.value)} /></label>
          <button className="primary" disabled={busy} onClick={saveExtra}>Save</button>
          <button disabled={busy} onClick={backupNow}>Back up now</button>
        </div>
        <table><thead><tr><th>Backup</th><th>Made</th><th className="num">Size</th></tr></thead>
          <tbody>{info?.backups.map(b => <tr key={b.name}><td>{b.name}</td><td>{b.modified.replace('T', ' ')}</td><td className="num">{kb(b.size)}</td></tr>)}</tbody></table>
      </section>
      <section className="card">
        <h3>Restore from a backup</h3>
        <p>Use this on a new laptop, or to go back to an earlier day. <b>All current data is replaced</b> by the backup; a safety copy of the current data is saved first.</p>
        <div className="row"><input ref={file} type="file" accept=".db" /><button disabled={busy} onClick={restore}>Restore this backup</button></div>
      </section>
      <p className="muted small">Live data file: <code>{info?.data_dir}\pharmacy.db</code></p>
    </div>
  )
}
