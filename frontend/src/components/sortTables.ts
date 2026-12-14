/* Click a column title in a list or report table to sort by it; click again to switch between
 * ascending and descending. Works on every table of the app except the typing grids (Sales, Purchase,
 * returns, vouchers) and statement-style tables (inquiry summaries), so no page needs its own code.
 *
 * Rows are reordered in the page itself. When the screen redraws the table (new search results, a row
 * opened or changed), the chosen order is applied again. A detail row that opens under a row (one cell
 * across the whole width) stays under its row. Totals in the table footer stay at the bottom. */

type State = { col: number; dir: 1 | -1; obs: MutationObserver }
const states = new WeakMap<HTMLTableElement, State>()
const collator = new Intl.Collator(['ar', 'en'], { numeric: true, sensitivity: 'base' })

/** Tables that can be sorted: a header row and data rows; not a typing grid or a statement. */
function sortable(table: HTMLTableElement): boolean {
  if (!table.tHead || !table.tBodies[0] || table.classList.contains('inner') || table.classList.contains('no-sort')) return false
  if (table.querySelector('tbody tr.entry, tbody tr.line, tbody tr.f-group, tbody tr.f-rule, tbody tr[class*="f-"]')) return false
  if (table.closest('.f-details')) return false
  return table.tHead.rows.length === 1
}

/** Column index of a header cell, counting colspans. */
function colOf(th: HTMLTableCellElement): number {
  let i = 0
  for (const c of Array.from(th.parentElement!.children) as HTMLTableCellElement[]) { if (c === th) return i; i += c.colSpan || 1 }
  return i
}

function cellAt(row: HTMLTableRowElement, col: number): HTMLTableCellElement | null {
  let i = 0
  for (const c of Array.from(row.cells)) { if (i === col) return c; i += c.colSpan || 1; if (i > col) return null }
  return null
}

/** A sort key for the text of a cell: a date, a number, or text (Arabic and English, numbers inside in order). */
function keyOf(text: string): { n?: number; s: string } {
  const t = text.trim()
  if (!t || t === '—' || t === '-') return { s: '' }
  const d = t.match(/^(\d{1,2})\/(\d{1,2})\/(\d{4})(?:[ ,]+(\d{1,2}):(\d{2})(?::(\d{2}))?\s*(AM|PM|ص|م)?)?/)
  if (d) {
    let h = +(d[4] ?? 0); const pm = d[7] === 'PM' || d[7] === 'م'; if (pm && h < 12) h += 12; if ((d[7] === 'AM' || d[7] === 'ص') && h === 12) h = 0
    return { n: Date.UTC(+d[3], +d[2] - 1, +d[1], h, +(d[5] ?? 0), +(d[6] ?? 0)), s: t }
  }
  const iso = t.match(/^(\d{4})-(\d{2})-(\d{2})/)
  if (iso) return { n: Date.UTC(+iso[1], +iso[2] - 1, +iso[3]), s: t }
  const num = t.replace(/,/g, '').match(/^[#(]?\s*(-?\d+(?:\.\d+)?)/)
  if (num && /^[#(]?\s*-?[\d.,]+\)?(\s|$)/.test(t)) return { n: parseFloat(num[1]) * (t.startsWith('(') ? -1 : 1), s: t }
  return { s: t }
}

function compare(a: string, b: string): number {
  const x = keyOf(a), y = keyOf(b)
  if (!x.s || !y.s) return x.s ? -1 : y.s ? 1 : 0  // empty cells last
  if (x.n !== undefined && y.n !== undefined) return x.n - y.n
  if (x.n !== undefined) return -1
  if (y.n !== undefined) return 1
  return collator.compare(x.s, y.s)
}

function apply(table: HTMLTableElement) {
  const st = states.get(table); if (!st) return
  const body = table.tBodies[0]; if (!body) return
  // group each row with the detail rows under it
  const groups: HTMLTableRowElement[][] = []
  for (const r of Array.from(body.rows)) {
    const detail = r.cells.length === 1 && (r.cells[0].colSpan || 1) > 1
    if (detail && groups.length) groups[groups.length - 1].push(r); else groups.push([r])
  }
  const text = (g: HTMLTableRowElement[]) => cellAt(g[0], st.col)?.innerText ?? ''
  const sorted = groups.map((g, i) => ({ g, i })).sort((a, b) => st.dir * compare(text(a.g), text(b.g)) || a.i - b.i).map(x => x.g)
  const now = Array.from(body.rows), want = sorted.flat()
  if (now.length === want.length && now.every((r, i) => r === want[i])) return
  st.obs.disconnect()
  for (const r of want) body.appendChild(r)
  st.obs.observe(body, { childList: true, subtree: true, characterData: true })
}

function mark(table: HTMLTableElement) {
  const st = states.get(table)
  for (const th of Array.from(table.tHead!.rows[0].cells)) {
    th.classList.remove('sort-asc', 'sort-desc')
    if (st && colOf(th) === st.col) th.classList.add(st.dir === 1 ? 'sort-asc' : 'sort-desc')
  }
}

export function startSortableTables() {
  // show which titles can be clicked
  document.addEventListener('mouseover', e => {
    const th = (e.target as HTMLElement).closest?.('thead th') as HTMLTableCellElement | null
    const table = th?.closest('table') as HTMLTableElement | null
    if (table && !table.dataset.sortChecked) { table.dataset.sortChecked = '1'; if (sortable(table)) table.classList.add('sortable') }
  })
  document.addEventListener('click', e => {
    const th = (e.target as HTMLElement).closest?.('thead th') as HTMLTableCellElement | null
    if (!th || !th.innerText.trim() || (e.target as HTMLElement).closest('input, select, button, a')) return
    const table = th.closest('table') as HTMLTableElement
    if (!sortable(table)) return
    table.classList.add('sortable')
    const col = colOf(th)
    let st = states.get(table)
    if (!st) {
      let pending = 0
      const obs = new MutationObserver(() => { cancelAnimationFrame(pending); pending = requestAnimationFrame(() => apply(table)) })
      st = { col, dir: 1, obs }
      states.set(table, st)
    } else st = Object.assign(st, { col, dir: st.col === col ? (-st.dir as 1 | -1) : 1 })
    mark(table)
    apply(table)
  })
}
