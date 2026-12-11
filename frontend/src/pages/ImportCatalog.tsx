import { useState } from 'react'
import { Link } from 'react-router-dom'
import { api, jod } from '../api'
import UnitSelect from '../components/UnitSelect'

type Sample = { row: number; name: string; generic_name: string; strength: string; form: string; pack: string; price_fils: number; barcodes: string[]; note: string }
type Result = { rows: number; added: number; matched: number; filled: number; prices_updated: number; duplicates_in_file: number
  no_price: number; barcode_conflicts: number; samples: { added: Sample[]; matched: Sample[]; skipped: Sample[] } }
type Preview = { header_row: number; headers: string[]; mapping: Record<string, number>; fields: { key: string; label: string }[]
  first_rows: string[][]; top_rows: string[][]; result: Result }

const toB64 = (f: File) => new Promise<string>((ok, bad) => {
  const r = new FileReader(); r.onerror = () => bad(new Error('Could not read the file'))
  r.onload = () => ok(String(r.result).split(',')[1] ?? ''); r.readAsDataURL(f)
})

export default function ImportCatalog() {
  const [file, setFile] = useState<{ name: string; b64: string } | null>(null); const [builtin, setBuiltin] = useState(false)
  const [source, setSource] = useState('catalog'); const [tax, setTax] = useState('0'); const [unit, setUnit] = useState('box')
  const [fill, setFill] = useState(true); const [updatePrices, setUpdatePrices] = useState(false); const [skipNoPrice, setSkipNoPrice] = useState(false)
  const [headerRow, setHeaderRow] = useState<number | null>(null); const [mapping, setMapping] = useState<Record<string, number> | null>(null)
  const [preview, setPreview] = useState<Preview | null>(null); const [done, setDone] = useState<Result | null>(null)
  const [err, setErr] = useState(''); const [busy, setBusy] = useState(false)

  const body = (over: { builtin?: boolean; file?: typeof file; headerRow?: number | null; mapping?: Record<string, number> | null } = {}) => {
    const useBuiltin = over.builtin ?? builtin; const f = over.file !== undefined ? over.file : file
    return { builtin: useBuiltin, filename: f?.name ?? '', data_b64: useBuiltin ? '' : f?.b64 ?? '',
      header_row: over.headerRow !== undefined ? over.headerRow : headerRow, mapping: over.mapping !== undefined ? over.mapping : mapping,
      source: useBuiltin ? 'jordan-list' : source, tax_rate_bp: Math.round((parseFloat(tax) || 0) * 100), unit_name: unit || 'box',
      fill_blanks: fill, update_prices: updatePrices, skip_without_price: skipNoPrice }
  }
  const run = async (fn: () => Promise<void>) => { setErr(''); setBusy(true); try { await fn() } catch (x) { setErr((x as Error).message) } finally { setBusy(false) } }
  const doPreview = (over: Parameters<typeof body>[0] = {}) => run(async () => {
    setDone(null)
    const p = await api<Preview>('/catalog/preview', { body: body(over) })
    setPreview(p); setHeaderRow(p.header_row); setMapping(p.mapping)
  })
  const doImport = () => run(async () => {
    if (!preview) return
    if (!window.confirm(`Add ${preview.result.added} products (with no stock) to your product list?\n\nA backup of your data is saved first.`)) return
    const p = await api<Preview>('/catalog/import', { body: body() })
    setDone(p.result); setPreview(null)
  })
  const chooseBuiltin = () => { setBuiltin(true); setFile(null); setHeaderRow(null); setMapping(null); doPreview({ builtin: true, file: null, headerRow: null, mapping: null }) }
  const chooseFile = async (f: File | undefined) => {
    if (!f) return
    const nf = { name: f.name, b64: await toB64(f) }
    setBuiltin(false); setFile(nf); setHeaderRow(null); setMapping(null); doPreview({ builtin: false, file: nf, headerRow: null, mapping: null })
  }
  const setField = (key: string, col: string) => {
    const m = { ...(mapping ?? {}) }; if (col === '') delete m[key]; else m[key] = +col
    setMapping(m); doPreview({ mapping: m })
  }
  const r = preview?.result

  return (
    <div>
      <h2>Import drug list</h2>
      <p className="muted">Adds products to your list <b>with no stock</b>. Products you already have are never overwritten: a product with the same barcode, or the same trade name, strength and form, is left as it is (only its empty fields can be filled in). Nothing is deleted. A backup is saved before each import.</p>

      <div className="card">
        <h3>1. Choose the list</h3>
        <div className="row">
          <button className={builtin ? 'primary' : ''} disabled={busy} onClick={chooseBuiltin}>Jordan drug list (comes with the app)</button>
          <span className="muted">or a file (Excel or CSV), for example a list exported from Falcon:</span>
          <input type="file" accept=".xlsx,.xls,.csv,.txt" onChange={e => chooseFile(e.target.files?.[0])} />
        </div>
        <p className="muted small">The Jordan list has about 10,800 registered products and packs from the JFDA (registered medicines, June 2026). About 7,500 have a public price, mostly from the JFDA price search of November 2026; the rest have no price yet. About 5,200 have a barcode. Check prices on the shelf before selling.</p>
        <div className="row">
          {!builtin && <label>Imported as<input value={source} onChange={e => setSource(e.target.value)} placeholder="catalog, falcon…" /></label>}
          <label>Unit name for the price<UnitSelect value={unit} onChange={setUnit} /></label>
          <label>Tax % (included in price)<input value={tax} onChange={e => setTax(e.target.value)} /></label>
        </div>
        <div className="row">
          <label className="check"><input type="checkbox" checked={fill} onChange={e => setFill(e.target.checked)} /> Fill in empty fields of products I already have (scientific name, strength, form, manufacturer, a missing barcode, a zero price)</label>
        </div>
        <div className="row">
          <label className="check"><input type="checkbox" checked={updatePrices} onChange={e => setUpdatePrices(e.target.checked)} /> Also replace the prices of products I already have</label>
          <label className="check"><input type="checkbox" checked={skipNoPrice} onChange={e => setSkipNoPrice(e.target.checked)} /> Skip products that have no price</label>
        </div>
        {(builtin || file) && <button disabled={busy} onClick={() => doPreview()}>Check again with these options</button>}
      </div>

      {busy && <p className="muted">Reading the list…</p>}
      {err && <div className="error">{err}</div>}

      {preview && !builtin && <div className="card">
        <h3>2. Check the columns</h3>
        <label>Header row
          <select value={preview.header_row} onChange={e => { const h = +e.target.value; setHeaderRow(h); setMapping(null); doPreview({ headerRow: h, mapping: null }) }}>
            {preview.top_rows.map((row, i) => <option key={i} value={i}>Row {i + 1}: {row.filter(Boolean).slice(0, 4).join(' | ').slice(0, 80)}</option>)}
            {preview.top_rows.length <= preview.header_row && <option value={preview.header_row}>Row {preview.header_row + 1}</option>}
          </select>
        </label>
        <div className="grid">
          {preview.fields.map(f => <label key={f.key}>{f.label}
            <select value={preview.mapping[f.key] ?? ''} onChange={e => setField(f.key, e.target.value)}>
              <option value="">(not in file)</option>
              {preview.headers.map((h, i) => <option key={i} value={i}>{h || `Column ${i + 1}`}</option>)}
            </select></label>)}
        </div>
        <div className="scroll-x"><table><thead><tr>{preview.headers.map((h, i) => <th key={i}>{h}</th>)}</tr></thead>
          <tbody>{preview.first_rows.map((row, i) => <tr key={i}>{row.map((c, j) => <td key={j}>{c}</td>)}</tr>)}</tbody></table></div>
      </div>}

      {preview && r && <div className="card">
        <h3>{builtin ? '2' : '3'}. What will happen</h3>
        <div className="tiles">
          <div className="tile"><div className="muted">Rows in the list</div><b>{r.rows}</b></div>
          <div className="tile"><div className="muted">New products to add</div><b>{r.added}</b></div>
          <div className="tile"><div className="muted">Already in your list (kept)</div><b>{r.matched}</b></div>
          <div className="tile"><div className="muted">Of those, empty fields filled</div><b>{r.filled}</b></div>
          {updatePrices && <div className="tile"><div className="muted">Prices replaced</div><b>{r.prices_updated}</b></div>}
          <div className="tile"><div className="muted">New without a price</div><b>{r.no_price}</b></div>
          <div className="tile"><div className="muted">Repeated rows skipped</div><b>{r.duplicates_in_file}</b></div>
        </div>
        {r.barcode_conflicts > 0 && <p className="warn-text">{r.barcode_conflicts} barcodes in the list already belong to a different product; they were not added.</p>}
        <SampleTable title="Examples of new products" rows={r.samples.added} />
        <SampleTable title="Examples already in your list" rows={r.samples.matched} />
        <SampleTable title="Examples skipped" rows={r.samples.skipped} />
        <button className="primary" disabled={busy || r.added + r.filled + r.prices_updated === 0} onClick={doImport}>Import</button>
      </div>}

      {done && <div className="card">
        <h3>Done</h3>
        <p className="ok">{done.added} products added with no stock. {done.matched} were already in your list{done.filled ? ` (${done.filled} had empty fields filled in)` : ''}{done.prices_updated ? `, ${done.prices_updated} prices replaced` : ''}.</p>
        <p><Link to="/products">Go to Products</Link></p>
      </div>}
    </div>
  )
}

function SampleTable({ title, rows }: { title: string; rows: Sample[] }) {
  if (!rows.length) return null
  return <>
    <h4>{title}</h4>
    <div className="scroll-x"><table><thead><tr><th>Row</th><th>Name</th><th>Scientific name</th><th>Strength</th><th>Form</th><th>Pack</th><th className="num">Price</th><th>Barcode</th><th>Note</th></tr></thead>
      <tbody>{rows.map(s => <tr key={s.row}><td>{s.row}</td><td>{s.name}</td><td>{s.generic_name}</td><td>{s.strength}</td><td>{s.form}</td><td>{s.pack}</td>
        <td className="num">{s.price_fils ? jod(s.price_fils) : '—'}</td><td>{s.barcodes.join(' ')}</td><td>{s.note}</td></tr>)}</tbody></table></div>
  </>
}
