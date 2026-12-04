import { useEffect } from 'react'
import { NavLink, Navigate, Route, Routes, useNavigate } from 'react-router-dom'
import { useAuth } from './auth'
import Login from './pages/Login'
import ChangePassword from './pages/ChangePassword'
import SalePage from './pages/Sale'
import Products from './pages/Products'
import Purchases from './pages/Purchases'
import Stock from './pages/Stock'
import SalesHistory from './pages/SalesHistory'
import Suppliers from './pages/Suppliers'
import Users from './pages/Users'
import Dashboard from './pages/Dashboard'
import CloseDay from './pages/CloseDay'

export default function App() {
  const { user, loading, logout } = useAuth()
  const navigate = useNavigate()
  useEffect(() => {
    const h = (e: KeyboardEvent) => { if (e.key === 'F2') { e.preventDefault(); navigate('/sale') } }
    window.addEventListener('keydown', h); return () => window.removeEventListener('keydown', h)
  }, [navigate])
  if (loading) return <div className="center">Loading…</div>
  if (!user) return <Login />
  if (user.must_change_password) return <ChangePassword forced />
  const admin = user.role === 'admin'
  return (
    <div className="layout">
      <nav className="sidebar">
        <div className="brand">Pharmacy Manager</div>
        <NavLink to="/" end>Dashboard</NavLink>
        <NavLink to="/sale">New sale <kbd>F2</kbd></NavLink>
        <NavLink to="/sales">Sales history</NavLink>
        <NavLink to="/purchases">Purchases</NavLink>
        <NavLink to="/stock">Stock &amp; expiry</NavLink>
        <NavLink to="/products">Products</NavLink>
        <NavLink to="/suppliers">Suppliers</NavLink>
        <NavLink to="/close-day">Close day</NavLink>
        {admin && <NavLink to="/users">Users</NavLink>}
        <div className="spacer" />
        <div className="who">{user.full_name || user.username} <span className="tag">{user.role}</span></div>
        <NavLink to="/password">Change password</NavLink>
        <button className="link" onClick={logout}>Sign out</button>
      </nav>
      <main>
        <Routes>
          <Route path="/" element={<Dashboard />} />
          <Route path="/sale" element={<SalePage />} />
          <Route path="/sales" element={<SalesHistory />} />
          <Route path="/purchases" element={<Purchases />} />
          <Route path="/stock" element={<Stock />} />
          <Route path="/products" element={<Products />} />
          <Route path="/suppliers" element={<Suppliers />} />
          <Route path="/users" element={admin ? <Users /> : <Navigate to="/" />} />
          <Route path="/close-day" element={<CloseDay />} />
          <Route path="/password" element={<ChangePassword />} />
          <Route path="*" element={<Navigate to="/" />} />
        </Routes>
      </main>
    </div>
  )
}
