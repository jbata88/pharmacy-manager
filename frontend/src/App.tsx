import OrderPrep from './pages/OrderPrep'
import { useEffect, useRef, useState } from 'react'
import { api } from './api'
import { NavLink, Navigate, Route, Routes, useLocation } from 'react-router-dom'
import { useAuth } from './auth'
import ErrorBoundary from './components/ErrorBoundary'
import { LangSwitch } from './components/LangSwitch'
import Login from './pages/Login'
import ChangePassword from './pages/ChangePassword'
import SalePage from './pages/Sale'
import Products from './pages/Products'
import ImportCatalog from './pages/ImportCatalog'
import Purchases from './pages/Purchases'
import Stock from './pages/Stock'
import SalesHistory from './pages/SalesHistory'
import Suppliers from './pages/Suppliers'
import Users from './pages/Users'
import Dashboard from './pages/Dashboard'
import CloseDay from './pages/CloseDay'
import Backup, { type BackupStatus } from './pages/Backup'
import CloseYear from './pages/CloseYear'
import Reports from './pages/Reports'
import StockDocs from './pages/StockDocs'
import { DailyTransactions, ItemInquiry, SalesCost, SalesProfit, SuggestedOrder, TallyAmounts } from './pages/Inquiry'

// Menu categories, like Falcon's menus: click a category to show the screens under it.
const NAV: { title: string; admin?: boolean; items: [string, string][] }[] = [
  { title: 'Transactions', items: [['/sale', 'Sales'], ['/purchases', 'Purchase'], ['/return-sales', 'Return Sales'], ['/return-purchase', 'Return Purchase'], ['/voucher', 'IN/OUT Voucher'], ['/sales', 'Sales history']] },
  { title: 'Items & stock', items: [['/products', 'Items'], ['/item-inquiry', 'Item Inquiry'], ['/suggested-order', 'Suggested Order'], ['/order-prep', 'Orders preparation'], ['/stock', 'Stock & expiry'], ['/suppliers', 'Dealers (suppliers)']] },
  { title: 'Daily & reports', items: [['/tally', 'Daily Inquiry'], ['/close-day', 'Close day'], ['/daily-transactions', 'Daily Transactions'], ['/sales-profit', 'Sales Profit List'], ['/sales-cost', 'Sales Cost'], ['/reports', 'Other reports']] },
  { title: 'Admin', admin: true, items: [['/close-year', 'Close year'], ['/users', 'Users'], ['/backup', 'Backup']] },
]

export default function App() {
  const { user, loading, logout } = useAuth()
  const location = useLocation()
  const [openGroup, setOpenGroup] = useState<string | null>(null)  // null: show the category of the open screen
  useEffect(() => setOpenGroup(null), [location.pathname])
  const [stopped, setStopped] = useState(false)
  const [backupWarning, setBackupWarning] = useState<string | null>(null)
  const isAdmin = user?.role === 'admin' && !user.must_change_password
  useEffect(() => {  // admins see a banner if the nightly backup failed or is overdue (checked every 10 minutes)
    if (!isAdmin) return
    const check = () => api<BackupStatus>('/backup/status').then(s => setBackupWarning(s.warning)).catch(() => {})
    check(); const t = window.setInterval(check, 10 * 60 * 1000); return () => window.clearInterval(t)
  }, [isAdmin])
  const shutdown = async () => {
    if (!window.confirm('Shut down Pharmacy Manager? Everything is already saved. Remember to close the day first.')) return
    try { await api('/shutdown', { method: 'POST' }) } catch { /* the server may stop before answering */ }
    setStopped(true)
  }
  const [inquiry, setInquiry] = useState<number | null>(null)  // F6 popup: product id, 0 = no item yet
  const inqBack = useRef<HTMLElement | null>(null)
  const closeInquiry = () => { setInquiry(null); window.setTimeout(() => { if (inqBack.current?.isConnected) inqBack.current.focus() }, 0) }
  useEffect(() => {
    // F4 deletes the line you are on (its button marked data-f4); F6 opens Item Inquiry for that line's item.
    const h = (e: KeyboardEvent) => {
      if (e.key !== 'F4' && e.key !== 'F6') return
      if (document.querySelector('.modal, .inq-pop')) return
      e.preventDefault()
      const active = document.activeElement as HTMLElement | null
      const row = active?.closest('tr')
      if (e.key === 'F4') {
        const btn = row?.querySelector<HTMLButtonElement>('button[data-f4]')
        if (!btn || btn.disabled) return
        const body = row!.parentElement; const idx = Array.from(body?.children ?? []).indexOf(row!)
        btn.click()
        window.setTimeout(() => {  // stay in the grid: the line now in that place, else the entry row
          const next = body?.children[idx] as HTMLElement | undefined
          const box = next?.querySelector<HTMLElement>('input:not([disabled]), select') ?? document.querySelector<HTMLElement>('tr.entry input.code')
          box?.focus()
        }, 0)
      } else {
        // Item Inquiry opens in a popup over the screen; closing it leaves everything as typed
        const pid = active?.closest<HTMLElement>('[data-pid]')?.dataset.pid
        inqBack.current = active
        setInquiry(pid ? +pid : 0)
      }
    }
    window.addEventListener('keydown', h); return () => window.removeEventListener('keydown', h)
  }, [])
  useEffect(() => {
    // F2 saves on every screen: it presses the screen's Save button (marked data-f2), if it is enabled.
    const h = (e: KeyboardEvent) => {
      if (e.key !== 'F2') return
      e.preventDefault()
      if (document.querySelector('.inq-pop')) return  // nothing to save in the Item Inquiry popup
      const visible = (b: HTMLButtonElement) => b.offsetParent !== null
      const active = document.activeElement as HTMLElement | null
      const scope = active?.closest('form, .card, .modal')
      // leave the box first so what was just typed (an expiry date, a price) is taken in, then press Save
      active?.blur()
      window.setTimeout(() => {
        const near = scope?.querySelector<HTMLButtonElement>('button[data-f2]')
        const btn = (near && visible(near) ? near : null) ?? Array.from(document.querySelectorAll<HTMLButtonElement>('button[data-f2]')).find(visible)
        if (btn && !btn.disabled) btn.click(); else if (active?.isConnected) active.focus()
      }, 0)
    }
    window.addEventListener('keydown', h); return () => window.removeEventListener('keydown', h)
  }, [])
  if (stopped) return <div className="center"><div className="card narrow"><h2>Pharmacy Manager is shut down</h2>
    <p>You can close this browser tab. To start again, double-click the Pharmacy Manager shortcut on your desktop.</p></div></div>
  if (loading) return <div className="center">Loading…</div>
  if (!user) return <Login />
  if (user.must_change_password) return <ChangePassword forced />
  const admin = user.role === 'admin'
  return (
    <div className="layout">
      <nav className="sidebar">
        <div className="brand">Pharmacy Manager</div>
        <NavLink to="/" end>Dashboard</NavLink>
        {NAV.filter(g => !g.admin || admin).map(g => {
          const here = g.items.some(([to]) => location.pathname === to)
          const open = openGroup === null ? here : openGroup === g.title
          return <div key={g.title} className={'nav-cat' + (open ? ' open' : '') + (here ? ' here' : '')}>
            <button type="button" className="nav-cat-head" aria-expanded={open} onClick={() => setOpenGroup(open ? '' : g.title)}>
              <span>{g.title}</span><span className="caret">▾</span></button>
            {open && <div className="nav-cat-items">{g.items.map(([to, label]) => <NavLink key={to} to={to}>{label}</NavLink>)}</div>}
          </div>
        })}
        <div className="spacer" />
        <div className="who">{user.full_name || user.username} <span className="tag">{user.role}</span></div>
        <NavLink to="/password">Change password</NavLink>
        <button className="link" onClick={logout}>Sign out</button>
        <button className="link" onClick={shutdown}>Shut down app</button>
        <LangSwitch />
      </nav>
      <main>
        {admin && backupWarning && <div className="error">Backup problem: {backupWarning} <NavLink to="/backup">Open Backup page</NavLink></div>}
        <ErrorBoundary resetKey={location.pathname}><Routes>
          <Route path="/" element={<Dashboard />} />
          <Route path="/sale" element={<SalePage />} />
          <Route path="/sales" element={<SalesHistory />} />
          <Route path="/purchases" element={<Purchases />} />
          <Route path="/return-sales" element={<StockDocs key="sr" kind="sale_return" />} />
          <Route path="/return-purchase" element={<StockDocs key="pr" kind="purchase_return" />} />
          <Route path="/tally" element={<TallyAmounts />} />
          <Route path="/daily-transactions" element={<DailyTransactions />} />
          <Route path="/daily-inquiry" element={<Navigate to="/tally" />} />
          <Route path="/sales-profit" element={<SalesProfit />} />
          <Route path="/sales-cost" element={<SalesCost />} />
          <Route path="/suggested-order" element={<SuggestedOrder />} />
          <Route path="/order-prep" element={<OrderPrep />} />
          <Route path="/item-inquiry" element={<ItemInquiry />} />
          <Route path="/voucher" element={<StockDocs key="v" kind="voucher" />} />
          <Route path="/stock" element={<Stock />} />
          <Route path="/products" element={<Products />} />
          <Route path="/products/import" element={admin ? <ImportCatalog /> : <Navigate to="/" />} />
          <Route path="/suppliers" element={<Suppliers />} />
          <Route path="/reports" element={<Reports />} />
          <Route path="/users" element={admin ? <Users /> : <Navigate to="/" />} />
          <Route path="/close-day" element={<CloseDay />} />
          <Route path="/close-year" element={admin ? <CloseYear /> : <Navigate to="/" />} />
          <Route path="/backup" element={admin ? <Backup /> : <Navigate to="/" />} />
          <Route path="/password" element={<ChangePassword />} />
          <Route path="*" element={<Navigate to="/" />} />
        </Routes></ErrorBoundary>
        {inquiry !== null && <ErrorBoundary resetKey={String(inquiry)}><InquiryPopup pid={inquiry} onClose={closeInquiry} /></ErrorBoundary>}
        <StatusBar user={user.full_name || user.username} />
      </main>
    </div>
  )
}


/** Falcon-style status bar at the bottom: working date, clock and user. */
function StatusBar({ user }: { user: string }) {
  const [now, setNow] = useState(new Date())
  useEffect(() => { const t = setInterval(() => setNow(new Date()), 30000); return () => clearInterval(t) }, [])
  const p = (n: number) => String(n).padStart(2, '0')
  const d = `${p(now.getDate())}/${p(now.getMonth() + 1)}/${now.getFullYear()}`
  return <div className="statusbar no-print"><span>Pharmacy Manager</span><span>{`Current Working Date is ${d}`}</span><span className="num">{`${p(now.getHours())}:${p(now.getMinutes())}`}</span><span>{user}</span></div>
}

function InquiryPopup({ pid, onClose }: { pid: number; onClose: () => void }) {
  useEffect(() => {
    const h = (e: KeyboardEvent) => { if (e.key === 'Escape' && !e.defaultPrevented) { e.preventDefault(); onClose() } }
    window.addEventListener('keydown', h); return () => window.removeEventListener('keydown', h)
  }, [onClose])
  return <div className="modal-bg" onMouseDown={e => { if (e.target === e.currentTarget) onClose() }}>
    <div className="inq-pop" role="dialog" aria-modal="true">
      <div className="inq-pop-head"><span>Item Inquiry</span><button className="inq-close" onClick={onClose} title="Close (Esc)">Close <kbd>Esc</kbd></button></div>
      <div className="inq-pop-body"><ItemInquiry pid={pid || undefined} /></div>
    </div>
  </div>
}
