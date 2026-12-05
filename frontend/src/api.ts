export type User = { id: number; username: string; full_name: string; role: 'admin' | 'user'; active: boolean; must_change_password: boolean }
export type Unit = { id?: number; name: string; factor: number; sell_price_fils: number }
export type Product = {
  id: number; name: string; generic_name: string; form: string; strength: string; manufacturer: string; category: string
  base_unit_name: string; tax_rate_bp: number; reorder_level: number; prescription_only: boolean; active: boolean
  units: Unit[]; barcodes: string[]; qty_on_hand: number; sellable_qty: number; nearest_expiry: string | null
}
export type Supplier = { id: number; name: string; phone: string; notes: string; active: boolean }
export type Batch = { id: number; product_id: number; product_name: string; batch_no: string; expiry_date: string | null; qty_on_hand: number; cost_per_base_fils: number; days_to_expiry: number | null }
export type SaleLine = { id: number; product_id: number; product_name: string; unit_name: string; batch_no: string; expiry_date: string | null; base_qty: number; unit_price_fils: number; line_total_fils: number; tax_fils: number }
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
  const res = await fetch(`/api${path}`, { method: opts.method ?? (opts.body ? 'POST' : 'GET'), headers, body: opts.body ? JSON.stringify(opts.body) : undefined })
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
export const jod = (fils: number) => (fils / 1000).toFixed(3)
/** "1.25" -> 1250 */
export const toFils = (s: string) => Math.round(parseFloat(s || '0') * 1000)
export const fmtDate = (s: string | null) => s ?? '—'
export const fmtTime = (s: string) => new Date(s.replace(' ', 'T')).toLocaleString()

export const PAYMENT_LABELS: Record<string, string> = { cash: 'Cash', card: 'Credit card', credit: 'On account' }
