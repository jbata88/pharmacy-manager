/* Falcon-style inquiry screens: Daily Inquiry (shift hand-over), Daily Transactions Report, Sales Profit List, Sales Cost,
   Suggested Order Items and Item Inquiry. */
import { Fragment, useEffect, useState } from 'react'
import { useNavigate, useSearchParams } from 'react-router-dom'
import { api, dealerNo, dmy, findDealer, fmtTime, jod, localDate, toFils, type Product, type Supplier } from '../api'
import { ItemLookup } from './Products'
import { FillerRows } from '../components/falcon'
import { t } from '../i18n'

type UserRef = { id: number; name: string; username: string }
type TallyStatus = { user_id: number; user_name: string; date: string; since: string; sales_count: number; cash_sales_fils: number; card_fils: number
  credit_fils: number; cash_refund_fils: number; expected_cash_fils: number; users: UserRef[]
  purchase_count: number; purchase_cash_fils: number; purchase_credit_fils: number }
type Tally = { id: number; user_name: string; to_user_name: string; created_at: string; counted_fils: number; expected_cash_fils: number; difference_fils: number; card_fils: number; credit_fils: number; notes: string }

/** Save rows as a CSV file that Excel opens (UTF-8 with BOM). */
export function exportCsv(name: string, header: string[], rows: (string | number | null | undefined)[][]) {
  const esc = (v: string | number | null | undefined) => { const s = v === null || v === undefined ? '' : String(v); return /[",\n]/.test(s) ? `"${s.replace(/"/g, '""')}"` : s }
  const csv = '﻿' + [header.map(t), ...rows].map(r => r.map(esc).join(',')).join('\r\n')
  const a = document.createElement('a'); a.href = URL.createObjectURL(new Blob([csv], { type: 'text/csv' })); a.download = name; a.click()
  setTimeout(() => URL.revokeObjectURL(a.href), 1000)
}

function Dates({ from, to, setFrom, setTo, fromLabel = 'From Date', toLabel = 'To Date' }: { from: string; to: string; setFrom: (s: string) => void; setTo: (s: string) => void; fromLabel?: string; toLabel?: string }) {
  return <>
    <label className="f-field"><span>{fromLabel}</span><input type="date" value={from} onChange={e => setFrom(e.target.value)} /></label>
    <label className="f-field"><span>{toLabel}</span><input type="date" value={to} onChange={e => setTo(e.target.value)} /></label>
  </>
}

function useUsers() {
  const [users, setUsers] = useState<UserRef[]>([])
  useEffect(() => { api<TallyStatus>('/inquiry/tally/status').then(s => setUsers([{ id: s.user_id, name: s.user_name, username: '' }, ...s.users].sort((a, b) => a.id - b.id))) }, [])
  return users
}

/* ---------------- Daily Inquiry (was Tally Amounts) ---------------- */
export function TallyAmounts() {
  const navigate = useNavigate()
  const [st, setSt] = useState<TallyStatus | null>(null); const [hist, setHist] = useState<Tally[]>([])
  const [cash, setCash] = useState(''); const [mode, setMode] = useState<'handover' | 'daily'>('handover')
  const [toUser, setToUser] = useState(0); const [pw, setPw] = useState(''); const [notes, setNotes] = useState('')
  const [err, setErr] = useState(''); const [msg, setMsg] = useState('')
  const load = () => { api<TallyStatus>('/inquiry/tally/status').then(setSt); api<Tally[]>('/inquiry/tally').then(setHist) }
  useEffect(load, [])
  const counted = toFils(cash)
  const diff = cash.trim() && Number.isFinite(counted) && st ? counted - st.expected_cash_fils : null
  const save = async () => {
    setErr(''); setMsg('')
    if (!cash.trim() || !Number.isFinite(counted)) return setErr('Enter the cash amount you counted')
    if (mode === 'daily') return navigate(`/close-day?counted=${encodeURIComponent(cash.trim())}`)
    if (!toUser) return setErr('Choose the user who takes over (To User No)')
    try {
      const t = await api<Tally>('/inquiry/tally', { body: { counted_fils: counted, to_user_id: toUser, to_password: pw, notes } })
      setMsg(`Drawer handed to ${t.to_user_name}. Counted ${jod(t.counted_fils)}, expected ${jod(t.expected_cash_fils)}, difference ${jod(t.difference_fils)} JOD.`)
      setCash(''); setPw(''); setNotes(''); setToUser(0); load()
    } catch (x) { setErr((x as Error).message) }
  }
  const target = st?.users.find(u => u.id === toUser)
  return <div className="falcon">
    <div className="f-card-wrap f-narrow">
      <h3>Daily Inquiry</h3>
      <div className="f-summary"><span><b>User No</b> {st?.user_id}</span><span><b>User</b> {st?.user_name}</span><span><b>Date</b> {dmy(st?.date)}</span>
        {st && <span className="muted small">takings since {fmtTime(st.since)}</span>}</div>
      <div className="f-row">
        <label className="f-field"><span>Cash Amount</span><input className="f-short num" autoFocus value={cash} placeholder="0.000" onChange={e => setCash(e.target.value)} /></label>
        <label className="check"><input type="radio" checked={mode === 'handover'} onChange={() => setMode('handover')} /> Hand over to another user</label>
        <label className="check"><input type="radio" checked={mode === 'daily'} onChange={() => setMode('daily')} /> Daily Close</label>
      </div>
      {mode === 'handover' && <><div className="f-row">
        <label className="f-field"><span>To User No</span><select value={toUser} onChange={e => setToUser(+e.target.value)}>
          <option value={0}>Choose…</option>{st?.users.map(u => <option key={u.id} value={u.id}>{u.id} · {u.name}</option>)}</select></label>
        <label className="f-field"><span>User Password</span><input type="password" value={pw} onChange={e => setPw(e.target.value)} placeholder={target ? `${target.name} types it` : ''} /></label>
      </div>
      <div className="f-row"><label className="f-field"><span>User Name</span><b>{target?.name ?? ''}</b></label>
        <label className="f-field wide"><span>Remark</span><input value={notes} onChange={e => setNotes(e.target.value)} /></label></div></>}
      {mode === 'daily' && <p className="muted small">Daily Close closes the whole day for everyone. Save opens Close day with this cash amount filled in.</p>}
      <table className="fgrid compact">
        <thead><tr><th>Account</th><th className="w-money">Amount</th></tr></thead>
        <tbody>{st && <>
          <tr><td>Cash sales ({st.sales_count} sales in total)</td><td className="num-t">{jod(st.cash_sales_fils)}</td></tr>
          <tr><td>Cash refunded (return sales)</td><td className="num-t">-{jod(st.cash_refund_fils)}</td></tr>
          <tr><td><b>Expected cash</b></td><td className="num-t"><b>{jod(st.expected_cash_fils)}</b></td></tr>
          <tr><td>Credit card</td><td className="num-t">{jod(st.card_fils)}</td></tr>
          <tr><td>On account</td><td className="num-t">{jod(st.credit_fils)}</td></tr>
          <tr className="sub-head"><td colSpan={2}><b>Purchase</b> <span className="muted small">{`${st.purchase_count} invoices`}</span></td></tr>
          <tr><td>Cash purchases</td><td className="num-t">{jod(st.purchase_cash_fils)}</td></tr>
          <tr><td>Credit purchases</td><td className="num-t">{jod(st.purchase_credit_fils)}</td></tr>
          <tr><td><b>Total purchases</b></td><td className="num-t"><b>{jod(st.purchase_cash_fils + st.purchase_credit_fils)}</b></td></tr>
          {diff !== null && <tr><td><b>Difference (counted − expected)</b></td><td className={`num-t ${diff < 0 ? 'bad-text' : ''}`}><b>{jod(diff)}</b></td></tr>}
        </>}</tbody>
      </table>
      {err && <div className="error">{err}</div>}{msg && <div className="ok">{msg}</div>}
      <button className="primary big" data-f2 onClick={save}>Save <kbd>F2</kbd></button>
    </div>
    <h3>Today's hand-overs</h3>
    <table className="fgrid compact"><thead><tr><th>Time</th><th>From</th><th>To</th><th>Counted</th><th>Expected</th><th>Difference</th><th>Card</th><th>Remark</th></tr></thead>
      <tbody>{hist.map(t => <tr key={t.id}><td>{fmtTime(t.created_at)}</td><td>{t.user_name}</td><td>{t.to_user_name}</td><td className="num-t">{jod(t.counted_fils)}</td>
        <td className="num-t">{jod(t.expected_cash_fils)}</td><td className={`num-t ${t.difference_fils < 0 ? 'bad-text' : ''}`}>{jod(t.difference_fils)}</td><td className="num-t">{jod(t.card_fils)}</td><td>{t.notes}</td></tr>)}
        {!hist.length && <tr><td colSpan={8} className="muted">No hand-overs today.</td></tr>}</tbody></table>
  </div>
}

/* ---------------- Daily Transactions Report ---------------- */
type TLine = { item_code: string; item_name: string; exp_date: string | null; qty: number; unit: string; bonus: number; price_fils: number; total_fils: number; disc_fils: number; net_fils: number; tax_pct: number }
type Trans = { kind: string; trans_name: string; date: string; no: number; acc_code: string; acc_name: string; case: string; total_fils: number; disc_fils: number; tax_fils: number; net_fils: number; user: string; notes: string; original_no?: string; lines: TLine[] }
const TKINDS: [string, string][] = [['all', 'All Moves'], ['sale', 'Sales Voucher'], ['purchase', 'Purchase Voucher'], ['sale_return', 'Return Sales Voucher'],
  ['purchase_return', 'Return Purchase Voucher'], ['stock_in', 'IN VOUCHER'], ['stock_out', 'OUT VOUCHER']]

export function DailyTransactions() {
  const users = useUsers()
  const [kind, setKind] = useState('all'); const [useDate, setUseDate] = useState(true); const [useNo, setUseNo] = useState(false); const [useUser, setUseUser] = useState(false)
  const [from, setFrom] = useState(localDate()); const [to, setTo] = useState(localDate()); const [noFrom, setNoFrom] = useState(''); const [noTo, setNoTo] = useState(''); const [userId, setUserId] = useState(0)
  const [rows, setRows] = useState<Trans[] | null>(null); const [sel, setSel] = useState(0); const [tab, setTab] = useState<'items' | 'accounts'>('items'); const [err, setErr] = useState('')
  const prepare = async () => {
    setErr('')
    const p = new URLSearchParams({ kind, use_dates: String(useDate), date_from: from, date_to: to })
    if (useNo && noFrom) p.set('no_from', noFrom); if (useNo && (noTo || noFrom)) p.set('no_to', noTo || noFrom)
    if (useUser && userId) p.set('user_id', String(userId))
    try { setRows(await api<Trans[]>(`/inquiry/transactions?${p}`)); setSel(0) } catch (x) { setErr((x as Error).message) }
  }
  useEffect(() => { const h = (e: KeyboardEvent) => { if (e.key === 'F8') { e.preventDefault(); prepare() } }; window.addEventListener('keydown', h); return () => window.removeEventListener('keydown', h) })
  const cur = rows?.[sel]
  const tot = (k: 'total_fils' | 'disc_fils' | 'tax_fils' | 'net_fils') => (rows ?? []).reduce((s, r) => s + (r.trans_name.includes('void') ? 0 : r[k]), 0)
  return <div className="falcon">
    <div className="f-card-wrap">
      <h3>Daily Transactions Report</h3>
      <div className="f-row">
        <label className="f-field"><span>Transaction</span><select value={kind} onChange={e => setKind(e.target.value)}>{TKINDS.map(([k, l]) => <option key={k} value={k}>{l}</option>)}</select></label>
        <label className="check"><input type="checkbox" checked={useDate} onChange={e => setUseDate(e.target.checked)} /> Consider Date</label>
        <label className="check"><input type="checkbox" checked={useNo} onChange={e => setUseNo(e.target.checked)} /> Consider No</label>
        <label className="check"><input type="checkbox" checked={useUser} onChange={e => setUseUser(e.target.checked)} /> Consider User</label>
      </div>
      <div className="f-row">{useDate && <Dates from={from} to={to} setFrom={setFrom} setTo={setTo} />}
        {useNo && <><label className="f-field"><span>From No</span><input className="f-short" value={noFrom} onChange={e => setNoFrom(e.target.value.replace(/\D/g, ''))} /></label>
          <label className="f-field"><span>To No</span><input className="f-short" value={noTo} onChange={e => setNoTo(e.target.value.replace(/\D/g, ''))} /></label></>}
        {useUser && <label className="f-field"><span>User No</span><select value={userId} onChange={e => setUserId(+e.target.value)}><option value={0}>Choose…</option>{users.map(u => <option key={u.id} value={u.id}>{u.id} · {u.name}</option>)}</select></label>}
      </div>
      <div className="f-row no-print">
        <button className="primary" onClick={prepare}>Prepare <kbd>F8</kbd></button>
        <button disabled={!rows?.length} onClick={() => window.print()}>Print</button>
        <button disabled={!rows?.length} onClick={() => exportCsv('daily-transactions.csv', ['Trans Name', 'V.Date', 'V.No', 'Acc. Code', 'Acc. Name', 'Case', 'Total', 'Disc', 'Tax', 'Net', 'User'],
          (rows ?? []).map(r => [r.trans_name, dmy(r.date.slice(0, 10)), r.no, r.acc_code, r.acc_name, r.case, jod(r.total_fils), jod(r.disc_fils), jod(r.tax_fils), jod(r.net_fils), r.user]))}>Export to Excel</button>
      </div>
      {err && <div className="error">{err}</div>}
    </div>
    {rows && <>
      <div className="scroll-x f-scroll"><table className="fgrid compact">
        <thead><tr><th>Trans Name</th><th>V.Date</th><th>V. No</th><th>Acc. Code</th><th>Acc. Name</th><th>Case</th><th>Total</th><th>Disc</th><th>Tax</th><th>Net</th><th>User</th></tr></thead>
        <tbody>{rows.map((r, i) => <tr key={i} className={`clickable ${i === sel ? 'f-sel' : ''}`} onClick={() => setSel(i)}>
          <td>{r.trans_name}</td><td>{dmy(r.date.slice(0, 10))} {r.date.slice(11, 16)}</td><td>{r.no}</td><td>{r.acc_code}</td><td>{r.acc_name}</td><td>{r.case.toUpperCase()}</td>
          <td className="num-t">{jod(r.total_fils)}</td><td className="num-t">{jod(r.disc_fils)}</td><td className="num-t">{jod(r.tax_fils)}</td><td className="num-t">{jod(r.net_fils)}</td><td>{r.user}</td></tr>)}
          {!rows.length && <tr><td colSpan={11} className="muted">Nothing found.</td></tr>}</tbody>
        {rows.length > 0 && <tfoot><tr><th colSpan={6}>{rows.length} vouchers (voided sales not counted)</th><th className="num">{jod(tot('total_fils'))}</th><th className="num">{jod(tot('disc_fils'))}</th><th className="num">{jod(tot('tax_fils'))}</th><th className="num">{jod(tot('net_fils'))}</th><th /></tr></tfoot>}
      </table></div>
      {cur && <>
        <div className="tabs"><button className={tab === 'items' ? 'active' : ''} onClick={() => setTab('items')}>Items</button><button className={tab === 'accounts' ? 'active' : ''} onClick={() => setTab('accounts')}>Accounts</button>
          <span className="muted">{cur.trans_name} {cur.no}</span></div>
        {tab === 'items' ? <table className="fgrid compact">
          <thead><tr><th>Item Code</th><th>Item Name</th><th>Exp. Date</th><th>Qty</th><th>Bonus</th><th>Price</th><th>Total</th><th>Disc</th><th>Net</th><th>Tax %</th></tr></thead>
          <tbody>{cur.lines.map((l, i) => <tr key={i}><td className="small">{l.item_code}</td><td>{l.item_name}</td><td>{dmy(l.exp_date)}</td><td className="num-t">{+l.qty.toFixed(2)} {l.unit}</td><td className="num-t">{l.bonus || ''}</td>
            <td className="num-t">{jod(l.price_fils)}</td><td className="num-t">{jod(l.total_fils)}</td><td className="num-t">{jod(l.disc_fils)}</td><td className="num-t">{jod(l.net_fils)}</td><td className="num-t">{l.tax_pct}</td></tr>)}</tbody>
        </table> : <table className="fgrid compact"><tbody>
          <tr><td>Account</td><td>{cur.acc_code} {cur.acc_name || '—'}</td></tr><tr><td>Payment</td><td>{cur.case.toUpperCase() || '—'}</td></tr>
          {cur.original_no !== undefined && <tr><td>Original V. No</td><td>{cur.original_no || '—'}</td></tr>}
          <tr><td>Net</td><td>{jod(cur.net_fils)} JOD</td></tr><tr><td>Remark</td><td>{cur.notes || '—'}</td></tr><tr><td>User</td><td>{cur.user}</td></tr></tbody></table>}
      </>}
    </>}
  </div>
}

/* ---------------- Sales Profit List ---------------- */
export function SalesProfit() {
  const [from, setFrom] = useState(localDate()); const [to, setTo] = useState(localDate())
  const [data, setData] = useState<{ rows: { title: string; amount_fils: number; style: string }[]; notes: string[] } | null>(null); const [err, setErr] = useState('')
  const prepare = async () => { setErr(''); try { setData(await api(`/inquiry/sales-profit?date_from=${from}&date_to=${to}`)) } catch (x) { setErr((x as Error).message) } }
  return <div className="falcon"><div className="f-card-wrap f-narrow">
    <h3>Sales Profit List</h3>
    <div className="f-row"><Dates from={from} to={to} setFrom={setFrom} setTo={setTo} /></div>
    <div className="f-row no-print"><button className="primary" onClick={prepare}>Prepare Data</button><button disabled={!data} onClick={() => window.print()}>Print</button></div>
    {err && <div className="error">{err}</div>}
    {data && <><table className="fgrid compact"><thead><tr><th>Title</th><th className="w-money">Amount</th></tr></thead>
      <tbody>{data.rows.map(r => <Fragment key={r.title}>
        {r.style === 'red' && <tr className="f-rule"><td /><td>==========</td></tr>}
        <tr className={`f-${r.style}`}><td>{r.title}</td><td className="num-t">{jod(r.amount_fils)}</td></tr></Fragment>)}</tbody></table>
      {data.notes.map(n => <p key={n} className="muted small">{n}</p>)}</>}
  </div></div>
}

/* ---------------- Sales Cost ---------------- */
type SCItem = { item_code: string; item_name: string; qty: number; bonus: number; net_fils: number; cost_fils: number; profit_fils: number }
type SC = { groups: { trans_name: string; items: SCItem[]; totals: { qty: number; bonus: number; net_fils: number; cost_fils: number; profit_fils: number } }[]; totals: { net_fils: number; cost_fils: number; profit_fils: number }; notes: string[] }
export function SalesCost() {
  const [from, setFrom] = useState(localDate()); const [to, setTo] = useState(localDate()); const [data, setData] = useState<SC | null>(null)
  const [open, setOpen] = useState<Record<string, boolean>>({ 'Sales Invoice': true, 'Return Sales': true }); const [err, setErr] = useState('')
  const prepare = async () => { setErr(''); try { setData(await api<SC>(`/inquiry/sales-cost?date_from=${from}&date_to=${to}`)) } catch (x) { setErr((x as Error).message) } }
  return <div className="falcon"><div className="f-card-wrap">
    <h3>Sales Cost</h3>
    <div className="f-row"><Dates from={from} to={to} setFrom={setFrom} setTo={setTo} />
      <span className="no-print"><button className="primary" onClick={prepare}>Prepare Data</button>{' '}
      <button disabled={!data} onClick={() => data && exportCsv(`sales-cost-${from}-${to}.csv`, ['Trans Name', 'Item Code', 'Item Name', 'QTY', 'BONUS', 'Net Total', 'COST', 'PROFIT'],
        data.groups.flatMap(g => g.items.map(i => [g.trans_name, i.item_code, i.item_name, i.qty, i.bonus, jod(i.net_fils), jod(i.cost_fils), jod(i.profit_fils)])))}>Export to Excel</button>{' '}
      <button disabled={!data} onClick={() => window.print()}>Print</button></span></div>
    {err && <div className="error">{err}</div>}
    {data && <table className="fgrid compact">
      <thead><tr><th>Item Code</th><th>Item Name</th><th>QTY</th><th>BONUS</th><th>Net Total</th><th>COST</th><th>PROFIT</th></tr></thead>
      <tbody>{data.groups.map(g => <Fragment key={g.trans_name}>
        <tr className="f-group clickable" onClick={() => setOpen(o => ({ ...o, [g.trans_name]: !o[g.trans_name] }))}><td colSpan={2}>{open[g.trans_name] ? '▾' : '▸'} Trans Name : {g.trans_name} ({g.items.length})</td>
          <td className="num-t">{g.totals.qty}</td><td className="num-t">{g.totals.bonus || ''}</td><td className="num-t">{jod(g.totals.net_fils)}</td><td className="num-t">{jod(g.totals.cost_fils)}</td><td className="num-t">{jod(g.totals.profit_fils)}</td></tr>
        {open[g.trans_name] && g.items.map(i => <tr key={g.trans_name + i.item_name}><td className="small">{i.item_code}</td><td>{i.item_name}</td><td className="num-t">{i.qty}</td><td className="num-t">{i.bonus || ''}</td>
          <td className="num-t">{jod(i.net_fils)}</td><td className="num-t">{jod(i.cost_fils)}</td><td className="num-t">{jod(i.profit_fils)}</td></tr>)}
      </Fragment>)}</tbody>
      <tfoot><tr><th colSpan={4}>Total</th><th className="num">{jod(data.totals.net_fils)}</th><th className="num">{jod(data.totals.cost_fils)}</th><th className="num">{jod(data.totals.profit_fils)}</th></tr></tfoot>
    </table>}
    {data?.notes.map(n => <p key={n} className="muted small">{n}</p>)}
  </div></div>
}

/* ---------------- Suggested Order Items ---------------- */
type SO = { product_id: number; item_name: string; available: number; sold: number; year_sale: number; prev_year: number; monthly_avg: number; soq: number }
export function SuggestedOrder() {
  const [suppliers, setSuppliers] = useState<Supplier[]>([]); const [sid, setSid] = useState(0); const [no, setNo] = useState('')
  const [from, setFrom] = useState(() => { const d = new Date(); d.setDate(d.getDate() - 90); const jan = `${new Date().getFullYear()}-01-01`; return localDate(d) < jan ? localDate(d) : jan }); const [to, setTo] = useState(localDate()); const [months, setMonths] = useState('1')
  const [only, setOnly] = useState(false); const [rows, setRows] = useState<SO[] | null>(null); const [err, setErr] = useState('')
  useEffect(() => { api<Supplier[]>('/suppliers').then(setSuppliers) }, [])
  useEffect(() => { setNo(dealerNo(suppliers.find(x => x.id === sid))) }, [sid, suppliers])
  const prepare = async () => {
    setErr('')
    try { setRows((await api<{ rows: SO[] }>(`/inquiry/suggested-order?date_from=${from}&date_to=${to}&months=${parseFloat(months) || 1}&only_needed=${only}${sid ? `&supplier_id=${sid}` : ''}`)).rows) } catch (x) { setErr((x as Error).message) }
  }
  const n = (v: number) => +v.toFixed(2)
  return <div className="falcon"><div className="f-card-wrap">
    <h3>Suggested Order Items</h3>
    <div className="f-row">
      <label className="f-field"><span>Dealer No</span><input className="f-short" value={no} onChange={e => setNo(e.target.value.replace(/\D/g, ''))}
        onBlur={() => { const s = findDealer(suppliers, no); setSid(s ? s.id : 0) }} onKeyDown={e => { if (e.key === 'Enter') (e.target as HTMLInputElement).blur() }} /></label>
      <label className="f-field wide"><span>Dealer Name</span><select value={sid} onChange={e => setSid(+e.target.value)}><option value={0}>All dealers</option>{suppliers.map(s => <option key={s.id} value={s.id}>{s.name}</option>)}</select></label>
    </div>
    <div className="f-row"><Dates from={from} to={to} setFrom={setFrom} setTo={setTo} fromLabel="Sold Items From Date" />
      <label className="f-field"><span>Months to cover</span><input className="f-short num" value={months} onChange={e => setMonths(e.target.value)} /></label>
      <label className="check"><input type="checkbox" checked={only} onChange={e => setOnly(e.target.checked)} /> Only items to order</label></div>
    <div className="f-row no-print"><button className="primary" onClick={prepare}>Prepare Data</button>
      <button disabled={!rows?.length} onClick={() => rows && exportCsv(`suggested-order-${to}.csv`, ['Item Name', 'Available', 'Sold (period)', 'Y.Sale', 'P.Year', 'M.S.Avg', 'S.O.Q'], rows.map(r => [r.item_name, n(r.available), n(r.sold), n(r.year_sale), n(r.prev_year), r.monthly_avg, r.soq]))}>Export to Excel</button>
      <button disabled={!rows?.length} onClick={() => window.print()}>Print</button></div>
    {err && <div className="error">{err}</div>}
    {rows && <table className="fgrid compact">
      <thead><tr><th>Item Name</th><th className="w-qty">Available</th><th className="w-qty">Sold</th><th className="w-qty">Y.Sale</th><th className="w-qty">P.Year</th><th className="w-qty">M.S.Avg</th><th className="w-qty">S.O.Q</th></tr></thead>
      <tbody>{rows.map(r => <tr key={r.product_id}><td>{r.item_name}</td><td className="num-t f-avail">{n(r.available)}</td><td className="num-t">{n(r.sold)}</td><td className="num-t">{n(r.year_sale)}</td>
        <td className="num-t">{n(r.prev_year)}</td><td className="num-t f-avg">{r.monthly_avg}</td><td className={`num-t ${r.soq ? 'f-soq' : ''}`}>{r.soq}</td></tr>)}
        {!rows.length && <tr><td colSpan={7} className="muted">No items for this dealer.</td></tr>}</tbody></table>}
    <p className="muted small">Avail = available quantity (not expired) · Sold = sold between the two dates · Y.Sale = sold since the start of the year · P.Year = sold last year ·
      M.S.Avg = monthly sold average over the chosen dates · S.O.Q = suggested order quantity = M.S.Avg × months to cover − Avail. Quantities are in boxes; sales copied from Falcon count too.</p>
  </div></div>
}

/* ---------------- Item Inquiry (with price range search) ---------------- */
const EMPTY_DETAILS: [string, string][] = ['Dealer', 'Generic Name', 'Category', 'Classification', 'Location', 'Order Level', 'OnHand', 'O. Cost', 'O. Retail', 'Sold this year'].map(k => [k, ''])
type II = { product_id: number; item_name: string; item_code: string; unit: string; details: [string, string][]
  falcon_count: number; falcon_history: { date: string; kind: string; no: string; qty: number; bonus: number; price_fils: number; total_fils: number; expiry_date: string | null; party: string }[]
  quantities: { expiry_date: string | null; qty: number; retail_fils: number; expired: boolean }[]
  alternatives: { product_id: number; item_name: string; on_hand: number; cost_fils: number; retail_fils: number; sales: number }[]
  info: { dosage: string; precautions: string; interactions: string; remarks: string } }
export function ItemInquiry({ pid }: { pid?: number } = {}) {
  const [sp] = useSearchParams()  // the screen can be opened with ?pid=; the F6 popup passes pid
  const [id, setId] = useState(pid ?? (+(sp.get('pid') ?? 0) || 0)); const [only, setOnly] = useState(false); const [data, setData] = useState<II | null>(null)
  const [pMin, setPMin] = useState(''); const [pMax, setPMax] = useState(''); const [found, setFound] = useState<Product[] | null>(null); const [err, setErr] = useState('')
  useEffect(() => { const q = +(sp.get('pid') ?? 0); if (q && pid === undefined) setId(q) }, [sp, pid])
  useEffect(() => { if (id) api<II>(`/inquiry/item/${id}?only_with_qty=${only}`).then(setData) }, [id, only])
  const byPrice = async () => {
    setErr('')
    const a = toFils(pMin), b = toFils(pMax)
    if (!pMin.trim() && !pMax.trim()) return setErr('Type a From price, a To price, or both')
    if (!Number.isFinite(a) || !Number.isFinite(b)) return setErr('Prices are numbers with a dot, for example 1.250')
    const p = new URLSearchParams({ limit: '500' }); if (pMin.trim()) p.set('min_price_fils', String(a)); if (pMax.trim()) p.set('max_price_fils', String(b))
    setFound(await api<Product[]>(`/products?${p}`))
  }
  return <div className="falcon">
    <div className="f-split2">
      <div className="f-card-wrap">
        <h3>Item Inquiry</h3>
        <ItemLookup onPick={p => { setId(p.id); setFound(null) }} />
        <div className="f-row f-price"><span className="f-label">Price range (JOD)</span>
          <label className="f-field"><span>From</span><input className="f-short num" value={pMin} placeholder="0.000" onChange={e => setPMin(e.target.value)} onKeyDown={e => { if (e.key === 'Enter') byPrice() }} /></label>
          <label className="f-field"><span>To</span><input className="f-short num" value={pMax} placeholder="0.000" onChange={e => setPMax(e.target.value)} onKeyDown={e => { if (e.key === 'Enter') byPrice() }} /></label>
          <button onClick={byPrice}>Find</button></div>
        {err && <div className="error">{err}</div>}
        <table className="fgrid compact f-details"><tbody>
          <tr><td>Item</td><td>{data && <><b>{data.item_name}</b> <span className="muted small">{data.item_code}</span></>}</td></tr>
          {(data?.details ?? EMPTY_DETAILS).map(([k, v]) => <tr key={k}><td>{k}</td><td>{v}</td></tr>)}</tbody></table>
      </div>
      <div className="f-card-wrap">
        <div className="f-row"><b>Alternatives Filter</b>
          <label className="check"><input type="radio" checked={!only} onChange={() => setOnly(false)} /> Show All Alternatives</label>
          <label className="check"><input type="radio" checked={only} onChange={() => setOnly(true)} /> Show Only Alternatives With Quantity</label></div>
        <table className="fgrid compact"><thead><tr><th>Item Name</th><th className="w-qty">OnHand</th><th className="w-money">Cost</th><th className="w-money">Retail</th><th className="w-qty">Sales</th></tr></thead>
          <tbody>{data?.alternatives.map(a => <tr key={a.product_id} className="clickable" onClick={() => setId(a.product_id)}><td>{a.item_name}</td><td className="num-t">{a.on_hand}</td>
            <td className="num-t">{jod(a.cost_fils)}</td><td className="num-t">{jod(a.retail_fils)}</td><td className="num-t">{a.sales}</td></tr>)}
            {data && !data.alternatives.length && <tr><td colSpan={5} className="muted">No other item with the same generic name{only ? ' in stock' : ''}.</td></tr>}
            <FillerRows min={6} have={data?.alternatives.length || (data ? 1 : 0)} cols={5} /></tbody></table>
        <p className="muted small">Sales = boxes sold this year. Click an alternative to see it.</p>
      </div>
    </div>
    {found && <div className="f-card-wrap"><h3>Items priced {pMin || '0'} to {pMax || 'any'} JOD ({found.length})</h3>
      <table className="fgrid compact"><thead><tr><th>Item Name</th><th>Generic Name</th><th>Prices (JOD)</th><th className="w-qty">Stock</th><th>Nearest expiry</th></tr></thead>
        <tbody>{found.map(p => <tr key={p.id} className="clickable" onClick={() => { setId(p.id); setFound(null) }}><td>{p.name}</td><td>{p.generic_name}</td>
          <td>{p.units.map(u => `${u.name} ${jod(u.sell_price_fils)}`).join(' · ')}</td><td className="num-t">{p.sellable_qty} {p.base_unit_name}</td><td>{dmy(p.nearest_expiry)}</td></tr>)}
          {!found.length && <tr><td colSpan={5} className="muted">No item in this price range.</td></tr>}</tbody></table>
      <p className="muted small">An item is listed if its box or strip price is in the range. Click one to see its details.</p></div>}
    <div className="f-split2">
      <div className="f-card-wrap"><b className="f-label">Available Quantities</b>
        <table className="fgrid compact"><thead><tr><th>Expiry Date</th><th className="w-qty">Quantity</th><th className="w-money">Retail</th></tr></thead>
          <tbody>{data?.quantities.map((q, i) => <tr key={i} className={q.expired ? 'bad' : ''}><td>{dmy(q.expiry_date) || 'no expiry'}{q.expired ? ' (expired)' : ''}</td><td className="num-t">{q.qty}</td><td className="num-t">{jod(q.retail_fils)}</td></tr>)}
            {data && !data.quantities.length && <tr><td colSpan={3} className="muted">No stock.</td></tr>}
            <FillerRows min={4} have={data?.quantities.length || (data ? 1 : 0)} cols={3} /></tbody></table></div>
      <div className="f-card-wrap"><b className="f-label">Item Preview</b>
        <table className="fgrid compact"><tbody>{(['dosage', 'precautions', 'interactions', 'remarks'] as const).map(k => <tr key={k}><td className="cap">{k}</td><td>{data ? data.info[k] || '—' : ''}</td></tr>)}</tbody></table></div>
    </div>
    <div className="f-card-wrap"><b className="f-label">Falcon history</b> <span className="muted small">{!data ? '' : data.falcon_count > data.falcon_history.length ? `latest ${data.falcon_history.length} of ${data.falcon_count} lines` : `${data.falcon_count} lines`}</span>
      <table className="fgrid compact"><thead><tr><th>Date</th><th>Transaction</th><th>V.No</th><th>Dealer</th><th className="w-qty">Qty</th><th className="w-qty">Bonus</th><th className="w-money">Price</th><th className="w-money">Total</th><th className="w-exp">Expiry</th></tr></thead>
        <tbody>{data?.falcon_history.map((h, i) => <tr key={i}><td>{dmy(h.date)}</td><td>{h.kind}</td><td>{h.no}</td><td>{h.party}</td><td className="num-t">{h.qty}</td>
          <td className="num-t">{h.bonus || ''}</td><td className="num-t">{jod(h.price_fils)}</td><td className="num-t">{jod(h.total_fils)}</td><td>{dmy(h.expiry_date)}</td></tr>)}
          {data && !data.falcon_count && <tr><td colSpan={9} className="muted">No Falcon history for this item.</td></tr>}
          <FillerRows min={4} have={data?.falcon_history.length || (data ? 1 : 0)} cols={9} /></tbody></table>
      <p className="muted small">Lines copied from Falcon (old system), read only. Transactions made in this app are in Daily Transactions.</p></div>
  </div>
}
