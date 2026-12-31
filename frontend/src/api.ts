export type User = { id: number; username: string; full_name: string; role: 'admin' | 'user'; active: boolean; must_change_password: boolean; data_id?: string }
export type Unit = { id?: number; name: string; factor: number; sell_price_fils: number }
export type Product = {
  id: number; name: string; generic_name: string; form: string; strength: string; manufacturer: string; category: string
  base_unit_name: string; tax_rate_bp: number; reorder_level: number; prescription_only: boolean; active: boolean
  supplier_id: number | null; cost_price_fils: number; last_cost_fils?: number; location: string; expiry_warning_days: number; classification: string
  dosage: string; precautions: string; interactions: string; remarks: string
  units: Unit[]; barcodes: string[]; qr_codes?: string[]; qty_on_hand: number; sellable_qty: number; nearest_expiry: string | null
}
export type Supplier = { id: number; code?: string; name: string; phone: string; notes: string; active: boolean; invoice_count?: number }
export type Batch = { id: number; product_id: number; product_name: string; batch_no: string; expiry_date: string | null; qty_on_hand: number; cost_per_base_fils: number; days_to_expiry: number | null }
export type SaleLine = { id: number; product_id: number; product_name: string; unit_name: string; batch_no: string; expiry_date: string | null; base_qty: number; unit_price_fils: number; line_total_fils: number; tax_fils: number; matched?: boolean }
export type PaymentChange = { user_name: string; from_method: string; to_method: string; changed_at: string }
export type Sale = { id: number; user_name: string; customer_name: string; total_fils: number; discount_fils: number; tax_fils: number; payment_method: string; status: string; notes?: string; payment_changes?: PaymentChange[]; handed_over?: boolean; created_at: string; lines: SaleLine[] }
export type Purchase = { id: number; supplier_name: string; invoice_no: string; invoice_date: string; total_fils: number; payment_method?: string; discount_fils?: number; tax_fils?: number; notes?: string; created_at: string; warnings: string[]; lines: { product_name: string; unit_name: string; batch_no: string; expiry_date: string | null; qty: number; bonus_qty: number; unit_cost_fils: number; line_total_fils: number }[] }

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
  let res: Response
  try { res = await fetch(`/api${path}`, { method: opts.method ?? (opts.body ? 'POST' : 'GET'), headers, body }) } catch {
    throw new ApiError(0, 'Pharmacy Manager is not answering. Start it again from the desktop shortcut, then check whether your last entry was saved before entering it again.')
  }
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
/** Date and time as 13/12/2026 14:52 (the same on every laptop, whatever its Windows language) */
export const fmtTime = (s: string) => {
  const d = new Date(s.replace(' ', 'T')); if (isNaN(d.getTime())) return s
  const p = (n: number) => String(n).padStart(2, '0')
  return `${p(d.getDate())}/${p(d.getMonth() + 1)}/${d.getFullYear()} ${p(d.getHours())}:${p(d.getMinutes())}`
}

export const PAYMENT_LABELS: Record<string, string> = { cash: 'Cash', card: 'Credit card', credit: 'On account' }

/** Tax part of a tax-inclusive amount (rate in basis points), like the server */
export const taxIncluded = (amount: number, rateBp: number) => rateBp > 0 ? Math.round(amount * rateBp / (10000 + rateBp)) : 0
/** "2027-05-01" -> "01/05/2027" (Falcon shows dates day/month/year) */
export const dmy = (iso: string | null | undefined) => iso ? `${iso.slice(8, 10)}/${iso.slice(5, 7)}/${iso.slice(0, 4)}` : ''
/** Spread an invoice discount over amounts in proportion. No share is negative or bigger than its amount
 *  (a free line gets none), and the shares add up to the discount. */
export const spread = (discount: number, amounts: number[]) => {
  const sum = amounts.reduce((a, b) => a + b, 0)
  if (!(sum > 0) || !(discount > 0)) return amounts.map(() => 0)
  const shares = amounts.map(a => Math.min(a, Math.floor(discount * a / sum)))
  let left = discount - shares.reduce((a, b) => a + b, 0)
  for (let i = 0; left > 0 && i < amounts.length; i++) { const more = Math.min(left, amounts[i] - shares[i]); if (more > 0) { shares[i] += more; left -= more } }
  return shares
}
export type DocLine = { product_id: number; product_name: string; unit_name: string; qty: number; bonus_qty: number; batch_no: string; expiry_date: string | null; unit_price_fils: number; line_total_fils: number; sale_id?: number | null }
/** Return Sales search row: one item of one sale */
export type Sold = { sale_line_id: number; sale_id: number; sold_at: string; cashier: string; customer: string; product_id: number; product_name: string; unit_id: number; unit_name: string; factor: number; sold_qty: number; returned_qty: number; can_return_base: number; unit_price_fils: number; expiry_date: string | null }
/** 2026-12-12T14:05:33 -> 12/12/2026 14:05 */
export const dmyhm = (iso: string | null | undefined) => iso ? `${dmy(iso)} ${iso.slice(11, 16)}` : ''
export type StockDoc = { id: number; kind: string; label: string; doc_no: number; doc_date: string; payment_method: string; supplier_id: number | null; supplier_name: string; party: string; original_no: string; notes: string; discount_fils: number; total_fils: number; tax_fils: number; user_name: string; created_at: string; lines: DocLine[] }

/** GS1 QR / DataMatrix code on a pack: 01 = GTIN (14 digits), 17 = expiry YYMMDD, 10 = batch, 21 = serial.
 *  Returns {} for a code that is not GS1 (a normal barcode or a short item code). Same rules as backend/app/gs1.py. */
export function parseGs1(code: string): { gtin?: string; expiry?: string; batch?: string } {
  const GS = '\x1d'
  let s = code.trim()
  for (const pre of [']d2', ']Q3', ']C1', ']e0']) if (s.startsWith(pre)) { s = s.slice(pre.length); break }
  while (s.startsWith(GS)) s = s.slice(1)
  if (!/^01\d{14}/.test(s)) return {}
  const FIXED: Record<string, number> = { '01': 14, '02': 14, '11': 6, '12': 6, '13': 6, '15': 6, '16': 6, '17': 6, '20': 2 }
  const VAR = new Set(['10', '21', '22', '30', '240', '241', '710', '711', '712', '713', '714', '715'])
  const out: { gtin?: string; expiry?: string; batch?: string } = {}
  let i = 0
  while (i < s.length) {
    if (s[i] === GS) { i++; continue }
    const ai = [s.slice(i, i + 2), s.slice(i, i + 3)].find(a => a in FIXED || VAR.has(a))
    if (!ai) break
    i += ai.length
    let val: string
    if (ai in FIXED) { val = s.slice(i, i + FIXED[ai]); i += FIXED[ai] } else { let e = s.indexOf(GS, i); if (e < 0) e = s.length; val = s.slice(i, e).slice(0, 20); i = e }
    if (ai === '01') out.gtin = val
    else if (ai === '10') out.batch = val
    else if (ai === '17' && /^\d{6}$/.test(val)) {
      const y = 2000 + +val.slice(0, 2), m = +val.slice(2, 4); let d = +val.slice(4, 6)
      if (m >= 1 && m <= 12) { if (d === 0) d = new Date(y, m, 0).getDate(); out.expiry = `${y}-${String(m).padStart(2, '0')}-${String(d).padStart(2, '0')}` }
    }
  }
  return out
}

/** Dealer No as Falcon shows it (its account code); typed numbers match without the leading zeros. */
export const dealerNo = (s?: Supplier | null) => s ? (s.code || String(s.id)) : ''
export const findDealer = (list: Supplier[], typed: string) => {
  const t = typed.trim(); if (!t) return undefined
  return list.find(s => dealerNo(s) === t) ?? list.find(s => /^\d+$/.test(dealerNo(s)) && /^\d+$/.test(t) && +dealerNo(s) === +t)
}
