import { useEffect, useRef, useState } from 'react'
import { api, getToken, setToken } from '../api'

export type BackupStatus = {
  last_ok_at?: string | null; last_ok_kind?: string; last_ok_path?: string; last_error?: string | null; last_error_at?: string | null
  extra_ok_at?: string | null; extra_path?: string; extra_error?: string | null; next_at: string; warning: string | null; keep: number
}
type Info = { data_dir: string; backup_dir: string; extra_backup_dir: string; backups: { name: string; size: number; modified: string }[]; status: BackupStatus }
const KIND: Record<string, string> = { automatic: 'automatic backup', 'close-day': 'Close day', manual: 'Back up now', 'go-live': 'Falcon go-live' }
export const when = (iso?: string | null) => iso ? new Date(iso).toLocaleString('en-GB', { weekday: 'short', day: 'numeric', month: 'short', year: 'numeric', hour: '2-digit', minute: '2-digit' }) : 'never'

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
  const [reset, setReset] = useState({ words: '', password: '', users: false })
  const words = reset.words.trim().replace(/\s+/g, ' ').toUpperCase()
  const startFresh = () => run(async () => {
    if (words !== 'DELETE ALL DATA') throw new Error('Type the words DELETE ALL DATA in the first box (English letters) to confirm.')
    if (!reset.password) throw new Error('Enter your own password in the second box.')
    if (!window.confirm('Delete ALL products, stock, suppliers, sales, purchases, closed days and reports data?\n\nA full copy is saved first, so it can be brought back with Restore.')) return
    const r = await api<{ safety_copy: string }>('/backup/reset', { body: { confirm: words, password: reset.password, remove_other_users: reset.users } })
    window.alert(`All data was cleared. The old data was saved as:\n${r.safety_copy}\n\nTo bring it back, use Restore with that file.`)
    setReset({ words: '', password: '', users: false }); window.location.href = '/'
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
        {info && <div className={info.status.warning ? 'error' : 'ok'}>
          {info.status.warning ? <b>{info.status.warning}</b> : <b>Backups are working.</b>}<br />
          Last good backup: <b>{when(info.status.last_ok_at)}</b>{info.status.last_ok_kind && <> ({KIND[info.status.last_ok_kind] ?? info.status.last_ok_kind})</>}<br />
          {info.extra_backup_dir && <>Copy in second folder: <b>{info.status.extra_error ? 'failed, will retry' : when(info.status.extra_ok_at)}</b><br /></>}
          Next automatic backup: <b>{when(info.status.next_at)}</b>
        </div>}
        <p>A full backup of all data is made automatically <b>every night at 00:00</b>, and again when you close the day.
          If the laptop is off, asleep or the app is closed at midnight, the backup is made as soon as the app is running again.
          The last {info?.status.keep ?? 30} days are kept in:<br /><code>{info?.backup_dir}</code></p>
        <p className="muted small">That folder is on this laptop, so it does not protect you if the laptop is lost or its disk fails. Add a second folder below.</p>
        <div className="row">
          <label style={{ flex: 1 }}>Second backup folder (USB drive, OneDrive, Google Drive…)
            <input placeholder="for example E:\PharmacyBackups or C:\Users\you\OneDrive\PharmacyBackups" value={extra} onChange={e => setExtra(e.target.value)} /></label>
          <button className="primary" data-f2 disabled={busy} onClick={saveExtra}>Save <kbd>F2</kbd></button>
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
      <section className="card danger-zone">
        <h3>Start fresh (empty all data)</h3>
        <p>Removes every product, batch and stock record, supplier, sale, purchase, write-off, closed day and closed year, and the activity log.
          User accounts and settings are kept. <b>A full copy is saved first</b> (in the backups folder above, named <code>before-reset-…</code>), so it can be undone with Restore.</p>
        <div className="row">
          <label>Type <b>DELETE ALL DATA</b><input autoComplete="off" placeholder="DELETE ALL DATA" value={reset.words} onChange={e => setReset({ ...reset, words: e.target.value })} /></label>
          <label>Your password<input type="password" autoComplete="new-password" value={reset.password} onChange={e => setReset({ ...reset, password: e.target.value })} /></label>
          <label className="check"><input type="checkbox" checked={reset.users} onChange={e => setReset({ ...reset, users: e.target.checked })} /> Also remove all other user accounts</label>
          <button className="danger" disabled={busy} onClick={startFresh}>Empty all data</button>
        </div>
        {err && <div className="error">{err}</div>}
      </section>
      <p className="muted small">Live data file: <code>{info?.data_dir}\pharmacy.db</code></p>
    </div>
  )
}
