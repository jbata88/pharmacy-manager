export type User = { id: number; username: string; full_name: string; role: 'admin' | 'user'; active: boolean; must_change_password: boolean }
export type Unit = { id?: number; name: string; factor: number; sell_price_fils: number }
export type Product = {
  id: number; name: string; generic_name: string; form: string; strength: string; manufacturer: string; category: string
  base_unit_name: string; tax_rate_bp: number; reorder_level: number; prescription_only: boolean; active: boolean
  units: Unit[]; barcodes: string[]; qty_on_hand: number; sellable_qty: number; nearest_expiry: string | null
}
export type Supplier = { id: number; name: string; phone: string; notes: string; active: boolean; invoice_count?: number }
export type Batch = { id: number; product_id: number; product_name: string; batch_no: string; expiry_date: string | null; qty_on_hand: number; cost_per_base_fils: number; days_to_expiry: number | null }
export type SaleLine = { id: number; product_id: number; product_name: string; unit_name: string; batch_no: string; expiry_date: string | null; base_qty: number; unit_price_fils: number; line_total_fils: number; tax_fils: number; matched?: boolean }
export type Sale = { id: number; user_name: string; customer_name: string; total_fils: number; discount_fils: number; tax_fils: number; payment_method: string; status: string; created_at: string; lines: SaleLine[] }
export type Purchase = { id: number; supplier_name: string; invoice_no: string; invoice_date: string; total_fils: number; created_at: string; warnings: string[]; lines: { product_name: string; unit_name: string; batch_no: string; expiry_date: string | null; qty: number; bonus_qty: number; unit_cost_fils: number; line_total_fils: number }[] }

const TOKEN_KEY = 'pharmacy_token'
export const getToken = () => { try { return sessionStorage.getItem(TOKEN_KEY) } catch { return null } }
export const setToken = (t: string | null) => { try { t ? sessionStorage.setItem(TOKEN_KEY, t) : sessionStorage.removeItem(TOKEN_KEY) } catch { /* ignore */ } }

export class ApiError extends Error { constructor(public status: number, message: string) { super(message) } }

export async function api<T>(path: string, opts: { method?: string; body?: unknown } = {}): Promise<T> {
  const headers: Record<string, string> = { 'Content-Type': 'application/json' }
  const t = getToken()
  if (t) headers.Authorization = `Bearer ${t}`
  let bad = false
  const body = opts.body ? JSON.stringify(opts.body, (_k, v) => { if (typeof v === 'number' && !Number.isFinite(v)) bad = true; return v }) : undefined
  // A mistyped amount (letters, a comma instead of a dot, a minus sign) must never be sent as 0 or a wrong number.
  if (bad) throw new ApiError(400, 'Please check the amounts you typed: use numbers with a dot for decimals, for example 1.250')
  const res = await fetch(`/api${path}`, { method: opts.method ?? (opts.body ? 'POST' : 'GET'), headers, body })
  if (!res.ok) {
    let msg = res.statusText
    try {
      const j = await res.json()
      msg = typeof j.detail === 'string' ? j.detail : Array.isArray(j.detail) ? j.detail.map((d: { loc: string[]; msg: string }) => `${d.loc.slice(1).join('.')}: ${d.msg}`).join('; ') : msg
    } catch { /* ignore */ }
    if (res.status === 401 && path !== '/auth/login') { setToken(null); window.dispatchEvent(new Event('pharmacy-logout')) }
    throw new ApiError(res.status, msg)
  }
  return res.json()
}

/** 1250 fils -> "1.250" */
export const jod = (fils: number) => Number.isFinite(fils) ? (fils / 1000).toFixed(3) : '?'
/** "1.25" -> 1250; blank -> 0; anything that is not a plain amount (e.g. "1,5", "-2", "abc") -> NaN */
export const toFils = (s: string) => {
  const t = (s ?? '').trim()
  if (t === '') return 0
  return /^\d+(\.\d{0,3})?$|^\.\d{1,3}$/.test(t) ? Math.round(parseFloat(t) * 1000) : NaN
}
/** Today's date on this computer (not UTC), as YYYY-MM-DD */
export const localDate = (d: Date = new Date()) =>
  `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`
/** A whole number of at least `min` from a number box (blank or decimals are corrected) */
export const whole = (v: string, min = 1) => Math.max(min, Math.floor(Number(v)) || min)
export const fmtDate = (s: string | null) => s ?? '—'
export const fmtTime = (s: string) => new Date(s.replace(' ', 'T')).toLocaleString()

export const PAYMENT_LABELS: Record<string, string> = { cash: 'Cash', card: 'Credit card', credit: 'On account' }
