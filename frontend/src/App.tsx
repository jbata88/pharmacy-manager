import { useEffect, useState } from 'react'
import { api } from './api'
import { NavLink, Navigate, Route, Routes, useNavigate } from 'react-router-dom'
import { useAuth } from './auth'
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
import { DailyInquiry, DailyTransactions, ItemInquiry, SalesCost, SalesProfit, SuggestedOrder, TallyAmounts } from './pages/Inquiry'

export default function App() {
  const { user, loading, logout } = useAuth()
  const navigate = useNavigate()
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
  useEffect(() => {
    const h = (e: KeyboardEvent) => { if (e.key === 'F2') { e.preventDefault(); navigate('/sale') } }
    window.addEventListener('keydown', h); return () => window.removeEventListener('keydown', h)
  }, [navigate])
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
        <div className="nav-group">Transactions</div>
        <NavLink to="/sale">Sales <kbd>F2</kbd></NavLink>
        <NavLink to="/purchases">Purchase</NavLink>
        <NavLink to="/return-sales">Return Sales</NavLink>
        <NavLink to="/return-purchase">Return Purchase</NavLink>
        <NavLink to="/voucher">IN/OUT Voucher</NavLink>
        <NavLink to="/sales">Sales history</NavLink>
        <div className="nav-group">Items &amp; stock</div>
        <NavLink to="/products">Items</NavLink>
        <NavLink to="/item-inquiry">Item Inquiry</NavLink>
        <NavLink to="/suggested-order">Suggested Order</NavLink>
        <NavLink to="/stock">Stock &amp; expiry</NavLink>
        <NavLink to="/suppliers">Dealers (suppliers)</NavLink>
        <div className="nav-group">Daily &amp; reports</div>
        <NavLink to="/tally">Tally Amounts</NavLink>
        <NavLink to="/close-day">Close day</NavLink>
        <NavLink to="/daily-transactions">Daily Transactions</NavLink>
        <NavLink to="/daily-inquiry">Detail Daily Inquiry</NavLink>
        <NavLink to="/sales-profit">Sales Profit List</NavLink>
        <NavLink to="/sales-cost">Sales Cost</NavLink>
        <NavLink to="/reports">Other reports</NavLink>
        {admin && <div className="nav-group">Admin</div>}
        {admin && <NavLink to="/close-year">Close year</NavLink>}
        {admin && <NavLink to="/users">Users</NavLink>}
        {admin && <NavLink to="/backup">Backup</NavLink>}
        <div className="spacer" />
        <div className="who">{user.full_name || user.username} <span className="tag">{user.role}</span></div>
        <NavLink to="/password">Change password</NavLink>
        <button className="link" onClick={logout}>Sign out</button>
        <button className="link" onClick={shutdown}>Shut down app</button>
        <LangSwitch />
      </nav>
      <main>
        {admin && backupWarning && <div className="error">Backup problem: {backupWarning} <NavLink to="/backup">Open Backup page</NavLink></div>}
        <Routes>
          <Route path="/" element={<Dashboard />} />
          <Route path="/sale" element={<SalePage />} />
          <Route path="/sales" element={<SalesHistory />} />
          <Route path="/purchases" element={<Purchases />} />
          <Route path="/return-sales" element={<StockDocs key="sr" kind="sale_return" />} />
          <Route path="/return-purchase" element={<StockDocs key="pr" kind="purchase_return" />} />
          <Route path="/tally" element={<TallyAmounts />} />
          <Route path="/daily-transactions" element={<DailyTransactions />} />
          <Route path="/daily-inquiry" element={<DailyInquiry />} />
          <Route path="/sales-profit" element={<SalesProfit />} />
          <Route path="/sales-cost" element={<SalesCost />} />
          <Route path="/suggested-order" element={<SuggestedOrder />} />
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
        </Routes>
      </main>
    </div>
  )
}
