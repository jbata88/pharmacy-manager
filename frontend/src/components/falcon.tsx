/* Building blocks for the Falcon-style entry screens: the item entry row, Enter-to-next-field
   navigation, day/month/year expiry boxes, dealer fields and the totals footer. */
import { useEffect, useRef, useState, type KeyboardEvent, type ReactNode, type RefObject } from 'react'
import { api, dealerNo, findDealer, jod, parseGs1, type Product, type Supplier } from '../api'

export type SearchMode = 'trade' | 'generic'

/** "Work with Items By Trade Name / Generic Name" */
export function ModeRadio({ mode, onChange, extra }: { mode: SearchMode; onChange: (m: SearchMode) => void; extra?: ReactNode }) {
  return <div className="f-mode">
    <label className="check"><input type="radio" checked={mode === 'trade'} onChange={() => onChange('trade')} /> Work with Items By Trade Name</label>
    <label className="check"><input type="radio" checked={mode === 'generic'} onChange={() => onChange('generic')} /> Work with Items By Generic Name</label>
    {extra}
  </div>
}

/** Enter in a grid box moves to the next box marked data-nav in the same row; after the last one,
 *  back to the Item Code box of the entry row (like Falcon). */
export function gridEnter(e: KeyboardEvent<HTMLElement>, codeRef: RefObject<HTMLInputElement>) {
  if (e.key.startsWith('Arrow')) return gridArrows(e)
  if (e.key !== 'Enter') return
  const t = e.target as HTMLElement
  if (!t.matches('[data-nav]')) {  // other boxes in a line (price, discount on the sales screen): back to Item Code
    if (t.matches('input') && t.closest('tr.line')) { e.preventDefault(); codeRef.current?.focus() }
    return
  }
  e.preventDefault()
  const row = t.closest('tr'); if (!row) return
  const boxes = Array.from(row.querySelectorAll<HTMLElement>('[data-nav]'))
  const next = boxes[boxes.indexOf(t) + 1]
  if (next) { next.focus(); if (next instanceof HTMLInputElement) next.select() } else codeRef.current?.focus()
}

const cellBoxes = (el: Element) => Array.from(el.querySelectorAll<HTMLElement>('input:not([readonly]):not([disabled]):not([type=checkbox]):not([type=radio]), select:not([disabled])'))
const focusBox = (b: HTMLElement | undefined) => { if (!b) return false; b.focus(); if (b instanceof HTMLInputElement) b.select(); return true }

/** Arrow keys move between the boxes of the grid, like Falcon: Up/Down to the same column in the
 *  line above/below (the entry row included), Left/Right to the neighbouring box once the cursor
 *  is at the edge of the text (or the text is all selected, as it is when a box is entered). */
function gridArrows(e: KeyboardEvent<HTMLElement>) {
  const t = e.target as HTMLElement
  if (!(t instanceof HTMLInputElement || t instanceof HTMLSelectElement)) return
  const td = t.closest('td'), row = t.closest('tr'), body = row?.closest('tbody')
  if (!td || !row || !body) return
  const rtl = getComputedStyle(row).direction === 'rtl'
  if (e.key === 'ArrowUp' || e.key === 'ArrowDown') {
    if (row.classList.contains('entry') && td.classList.contains('namecell')) return  // name search list uses Up/Down
    const rows = Array.from(body.querySelectorAll<HTMLTableRowElement>('tr')).filter(r => cellBoxes(r).length)
    const target = rows[rows.indexOf(row as HTMLTableRowElement) + (e.key === 'ArrowUp' ? -1 : 1)]
    if (!target) return
    e.preventDefault()
    const col = Array.from(row.children).indexOf(td), inCell = cellBoxes(td).indexOf(t)
    const cells = Array.from(target.children)
    // same column, or the nearest column that has a box
    const order = cells.map((c, i) => ({ c, d: Math.abs(i - col) })).filter(x => cellBoxes(x.c).length).sort((a, b) => a.d - b.d)
    if (!order.length) return
    const boxes = cellBoxes(order[0].c)
    focusBox(boxes[Math.min(Math.max(inCell, 0), boxes.length - 1)])
    return
  }
  const forward = (e.key === 'ArrowRight') !== rtl  // towards the next box in reading order
  if (t instanceof HTMLInputElement) {
    const len = t.value.length, a = t.selectionStart ?? 0, b = t.selectionEnd ?? 0
    const all = len > 0 && a === 0 && b === len
    if (!all && len > 0 && (forward ? b < len : a > 0)) return  // still moving inside the text
  }
  const boxes = cellBoxes(row)
  if (focusBox(boxes[boxes.indexOf(t) + (forward ? 1 : -1)])) e.preventDefault()
}

/** Focus the first data-nav box of the last line of a grid (after an item is added). */
export function focusLastLine(table: RefObject<HTMLTableElement>, index?: number) {
  setTimeout(() => {
    const rows = table.current?.querySelectorAll('tbody tr.line'); if (!rows?.length) return
    const box = rows[index !== undefined && index >= 0 && index < rows.length ? index : rows.length - 1].querySelector<HTMLInputElement>('[data-nav]')
    box?.focus(); box?.select()
  }, 0)
}

/** A whole-number grid box. If a barcode is scanned into it by mistake (6+ digits then Enter),
 *  the quantity is kept and the code is handed to onScan as a new item. */
export function GridQty({ value, onChange, min = 1, onScan }: { value: number; onChange: (n: number) => void; min?: number; onScan?: (code: string) => void }) {
  const [text, setText] = useState(String(value))
  const raw = useRef('')  // every key as scanned: a QR code has letters (batch no.) that the number box does not show
  useEffect(() => { setText(String(value)) }, [value])
  const commit = () => { const n = Number(text); if (text !== '' && Number.isInteger(n) && n >= min && n < 100000) onChange(n); else setText(String(value)) }
  return <input className="g-in num" data-nav inputMode="numeric" autoComplete="off" value={text}
    onFocus={e => { raw.current = ''; e.target.select() }} onChange={e => setText(e.target.value.replace(/[^\d]/g, ''))} onBlur={commit}
    onKeyDown={e => {
      if (e.ctrlKey && e.key === ']') raw.current += '\x1d'
      else if (e.key.length === 1 && !e.ctrlKey && !e.metaKey) raw.current += e.key
      else if (e.key === 'Backspace' || e.key === 'Delete' || e.key.startsWith('Arrow')) raw.current = ''
      if (e.key === 'Enter' && onScan && text.length >= 6) { e.preventDefault(); e.stopPropagation(); const c = raw.current.replace(/\D/g, '') === text ? raw.current : text; raw.current = ''; setText(String(value)); onScan(c); return }
      if (e.key === 'Enter') commit()
      if (e.key === 'ArrowUp') { e.preventDefault(); onChange(value + 1) }
      if (e.key === 'ArrowDown') { e.preventDefault(); onChange(Math.max(min, value - 1)) }
    }} />
}

/** Money grid box (JOD with 3 decimals). */
export function GridMoney({ value, onChange, placeholder, disabled, nav = true }: { value: string; onChange: (v: string) => void; placeholder?: string; disabled?: boolean; nav?: boolean }) {
  return <input className="g-in num" data-nav={disabled || !nav ? undefined : ''} autoComplete="off" value={value} placeholder={placeholder}
    disabled={disabled} onFocus={e => e.target.select()} onChange={e => onChange(e.target.value)} />
}

/** "01/05/2028" style expiry box. Typing 01052028 or 052028 fills in the slashes. Value is ISO (YYYY-MM-DD) or ''. */
export function ExpiryInput({ value, onChange, nav = true }: { value: string; onChange: (iso: string) => void; nav?: boolean }) {
  const toText = (iso: string) => iso ? `${iso.slice(8, 10)}/${iso.slice(5, 7)}/${iso.slice(0, 4)}` : ''
  const [text, setText] = useState(toText(value)); const [bad, setBad] = useState(false)
  useEffect(() => { setText(toText(value)) }, [value])
  const parse = (t: string): string | null => {
    const d = t.replace(/[^\d]/g, '')
    let dd: string, mm: string, yyyy: string
    if (d.length === 8) [dd, mm, yyyy] = [d.slice(0, 2), d.slice(2, 4), d.slice(4)]
    else if (d.length === 6) [dd, mm, yyyy] = ['01', d.slice(0, 2), d.slice(2)]  // MM/YYYY: first of the month, as Falcon shows it
    else if (d.length === 4) [dd, mm, yyyy] = ['01', d.slice(0, 2), '20' + d.slice(2)]  // MM/YY
    else return null
    const dt = new Date(+yyyy, +mm - 1, +dd)
    if (dt.getMonth() !== +mm - 1 || dt.getDate() !== +dd || +yyyy < 2000) return null
    return `${yyyy}-${mm}-${dd}`
  }
  const fmt = (raw: string) => {
    const d = raw.replace(/[^\d]/g, '').slice(0, 8)
    return d.length > 4 ? `${d.slice(0, 2)}/${d.slice(2, 4)}/${d.slice(4)}` : d.length > 2 ? `${d.slice(0, 2)}/${d.slice(2)}` : d
  }
  const commit = () => {
    if (!text.trim()) { setBad(false); return onChange('') }
    const iso = parse(text); setBad(!iso)
    if (iso) { onChange(iso); setText(toText(iso)) }
  }
  return <input className={`g-in exp ${bad ? 'bad-in' : ''}`} data-nav={nav ? '' : undefined} placeholder="__/__/____" value={text}
    title="Day/Month/Year, e.g. 01/05/2028. You can type 052028 for May 2028." onFocus={e => e.target.select()}
    onChange={e => { const t = fmt(e.target.value); setText(t); const iso = t.replace(/\D/g, '').length === 8 ? parse(t) : null; if (iso) { setBad(false); onChange(iso) } }} onBlur={commit} onKeyDown={e => { if (e.key === 'Enter') commit() }} />
}

type EntryProps = {
  mode: SearchMode; onPick: (p: Product, code?: string) => void; cols: number  // empty cells after Item Name
  codeRef: RefObject<HTMLInputElement>; onNotFound?: (text: string) => void; onCreate?: (text: string) => void
  disabled?: boolean; showStock?: boolean
}

/** The yellow entry row at the bottom of a Falcon grid: Item Code (barcode) and Item Name (search). */
export function EntryRow({ mode, onPick, cols, codeRef, onNotFound, onCreate, disabled, showStock = true }: EntryProps) {
  const [code, setCode] = useState(''); const [q, setQ] = useState(''); const [res, setRes] = useState<Product[]>([])
  const [sel, setSel] = useState(0); const [open, setOpen] = useState(false); const [searched, setSearched] = useState<string | null>(null)
  const nameRef = useRef<HTMLInputElement>(null)
  const [choices, setChoices] = useState<Product[]>([])  // several items share the typed code: pick one
  useEffect(() => {
    if (!q.trim()) { setRes([]); setSearched(null); return }
    const t = setTimeout(() => api<Product[]>(`/products?q=${encodeURIComponent(q.trim())}&limit=40`).then(r => {
      const s = q.trim().toLowerCase()
      const list = mode === 'generic' ? r.filter(p => p.generic_name.toLowerCase().includes(s))
        .sort((a, b) => a.generic_name.localeCompare(b.generic_name) || a.name.localeCompare(b.name)) : r
      setRes(list.slice(0, 20)); setSel(0); setSearched(q.trim())
    }), 150)
    return () => clearTimeout(t)
  }, [q, mode])
  const [scanned, setScanned] = useState('')  // the code that was scanned, passed on with the item (a QR code can carry expiry and batch)
  const pick = (p: Product, c = scanned) => { setQ(''); setRes([]); setChoices([]); setOpen(false); setCode(''); setScanned(''); onPick(p, c || undefined) }
  // Enter or Tab in Item Code: a barcode or a short item code (for example V) brings the item straight away.
  const scan = async () => {
    const c = code.trim(); if (!c) return
    setCode('')
    const found = await api<Product[]>(`/products/code/${encodeURIComponent(c)}`)
    if (found.length === 1) return pick(found[0], c)
    if (found.length > 1) { setScanned(c); setQ(''); setChoices(found); setSel(0); setOpen(true); nameRef.current?.focus(); return }
    // no item has this code: treat what was typed as a name search
    if (!/^\d{6,}$/.test(c) && !parseGs1(c).gtin) { setQ(c); setOpen(true); nameRef.current?.focus() } else onNotFound?.(c)
  }
  const list = choices.length ? choices : res
  return <tr className="entry">
    <td><input ref={codeRef} className="g-in code" value={code} disabled={disabled} placeholder="Scan / code" autoComplete="off"
      onChange={e => setCode(e.target.value)} onKeyDown={e => {
        if (e.key === 'Enter' || (e.key === 'Tab' && !e.shiftKey && code.trim())) { e.preventDefault(); e.stopPropagation(); if (code.trim()) scan(); else nameRef.current?.focus() }
      }} /></td>
    <td className="namecell">
      <input ref={nameRef} className="g-in" value={q} disabled={disabled} autoComplete="off"
        placeholder={mode === 'generic' ? 'Type the generic (scientific) name' : 'Type the trade name'}
        onFocus={() => setOpen(true)} onBlur={() => setTimeout(() => setOpen(false), 150)}
        onChange={e => { setQ(e.target.value); setChoices([]); setOpen(true) }}
        onKeyDown={e => {
          if (e.key === 'Escape') { setOpen(false); setQ(''); setChoices([]) }
          if (e.key === 'ArrowDown') { e.preventDefault(); setSel(s => Math.min(s + 1, list.length - 1)) }
          if (e.key === 'ArrowUp') { e.preventDefault(); setSel(s => Math.max(s - 1, 0)) }
          if (e.key === 'Enter') {
            e.preventDefault(); e.stopPropagation()
            if (list[sel]) pick(list[sel]); else if (q.trim() && searched === q.trim()) { if (onCreate) onCreate(q.trim()); else onNotFound?.(q.trim()) }
          }
        }} />
      {open && (choices.length > 0 || (q.trim() !== '' && searched !== null)) && <ul className="dropdown">
        {choices.length > 0 && <li className="hint">{choices.length} items have this code. Choose one:</li>}
        {!choices.length && res.length === 0 && <li className="hint">No item matches "{searched}"{mode === 'generic' ? ' by generic name' : ''}.</li>}
        {list.map((p, i) => <li key={p.id} className={i === sel ? 'sel' : ''} onMouseDown={() => pick(p)}>
          {mode === 'generic' ? <><b>{p.generic_name}</b> <span className="muted">{p.name} {p.strength}</span></>
            : <><b>{p.name}</b> <span className="muted">{p.generic_name} {p.strength}</span></>}
          <span className={`right ${showStock && p.sellable_qty <= 0 ? 'bad-text' : ''}`}>
            {showStock ? (p.sellable_qty > 0 ? `stock ${p.sellable_qty} ${p.base_unit_name}` : p.qty_on_hand > 0 ? 'only expired stock' : 'no stock') + ' · ' : ''}
            {p.units.map(u => `${u.name} ${jod(u.sell_price_fils)}`).join(' · ')}</span>
        </li>)}
        {onCreate && !choices.length && <li className="create" onMouseDown={() => { const t = q.trim(); setQ(''); setOpen(false); onCreate(t) }}>+ Create new item "{q.trim()}"</li>}
      </ul>}
    </td>
    {Array.from({ length: cols }, (_, i) => <td key={i} />)}
  </tr>
}

/** Empty ruled rows under the lines so the grid looks like Falcon's. */
export function FillerRows({ have, cols, min = 8 }: { have: number; cols: number; min?: number }) {
  return <>{Array.from({ length: Math.max(0, min - have) }, (_, i) => <tr key={i} className="filler">{Array.from({ length: cols }, (_, j) => <td key={j} />)}</tr>)}</>
}

/** Dealer No + Dealer Name, kept in step. Typing a dealer number and Enter picks that dealer. */
export function DealerFields({ suppliers, value, onChange, inline = true, label = 'Dealer Name', none = 'Choose…' }: { suppliers: Supplier[]; value: number; onChange: (id: number) => void; inline?: boolean; label?: string; none?: string }) {
  const cur = () => dealerNo(suppliers.find(x => x.id === value))
  const [no, setNo] = useState(cur())
  useEffect(() => { setNo(cur()) }, [value, suppliers])  // eslint-disable-line react-hooks/exhaustive-deps
  const no_ = <label className="f-field"><span>Dealer No</span>
    <input className="f-short" value={no} onChange={e => setNo(e.target.value.replace(/[^\d]/g, ''))}
      onBlur={() => { const s = findDealer(suppliers, no); if (s) onChange(s.id); else if (!no.trim()) onChange(0); else setNo(cur()) }}
      onKeyDown={e => { if (e.key === 'Enter') (e.target as HTMLInputElement).blur() }} /></label>
  const name = <label className="f-field wide"><span>{label}</span>
    <select value={value} onChange={e => onChange(+e.target.value)}>
      <option value={0}>{none}</option>{suppliers.map(s => <option key={s.id} value={s.id}>{s.name}</option>)}</select></label>
  return inline ? <>{no_}{name}</> : <div className="f-stack">{no_}{name}</div>
}

/** Remark, Discount, Tax and TOTAL / NET TOTAL, with the Save button on the right. */
export function DocFooter({ remark, setRemark, discount, setDiscount, tax, total, net, children, onSave, saveLabel = <>Save <kbd>F2</kbd></>, canSave, extraLeft }: {
  remark: string; setRemark: (v: string) => void; discount?: string; setDiscount?: (v: string) => void; tax?: number
  total: number; net: number; children?: ReactNode; onSave: () => void; saveLabel?: ReactNode; canSave: boolean; extraLeft?: ReactNode
}) {
  return <div className="f-footer">
    <div className="f-footer-left">
      <label className="f-field"><span>Remark</span><input className="f-remark" value={remark} onChange={e => setRemark(e.target.value)} /></label>
      <div className="f-row">
        {setDiscount && <label className="f-field"><span>Discount</span><input className="f-short num" placeholder="0.000" value={discount} onChange={e => setDiscount(e.target.value)} /></label>}
        {tax !== undefined && <label className="f-field"><span>Tax</span><input className="f-short num" readOnly tabIndex={-1} value={jod(tax)} /></label>}
        {extraLeft}
      </div>
    </div>
    <div className="f-totals">
      <div><span>TOTAL</span><b>{jod(total)}</b></div>
      <div><span>NET TOTAL</span><b>{jod(net)}</b></div>
    </div>
    {children}
    <button className="primary big f-save" data-f2 disabled={!canSave} onClick={onSave}>{saveLabel}</button>
  </div>
}

/** Header strip: number on the left, date on the right. */
export function DocHead({ label, no, dateLabel, date, onDate, children }: { label: string; no: number | string | null; dateLabel: string; date: string; onDate?: (d: string) => void; children?: ReactNode }) {
  return <div className="f-head">
    <div className="f-no"><span>{label}</span><b>{no ?? '…'}</b></div>
    {children}
    <label className="f-field f-date"><span>{dateLabel}</span>
      <input type="date" value={date} readOnly={!onDate} tabIndex={onDate ? 0 : -1} onChange={e => onDate?.(e.target.value)} /></label>
  </div>
}
