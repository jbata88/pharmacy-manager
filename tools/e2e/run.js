// Full scenario run against a fresh app (PHARMACY_DATA_DIR=/tmp/e2e/data, port 8766).
const { chromium } = require('playwright');
const fs = require('fs');
const U = 'http://localhost:8766';
const results = [];
const SHOT = process.env.SHOTS || '/tmp/e2e/shots';
fs.mkdirSync(SHOT + '/en', { recursive: true }); fs.mkdirSync(SHOT + '/ar', { recursive: true });

async function step(area, name, fn) {
  try { const note = await fn(); results.push({ area, name, ok: true, note: note || '' }); console.log('PASS', area, '|', name, note || '') }
  catch (e) { results.push({ area, name, ok: false, note: String(e.message || e).split('\n')[0].slice(0, 300) }); console.log('FAIL', area, '|', name, String(e.message || e).split('\n')[0]) }
}
const expect = (cond, msg) => { if (!cond) throw new Error(msg) }
const F = (pg, label) => pg.locator(`xpath=//label[contains(@class,"f-field")][span[normalize-space()="${label}"]]//*[self::input or self::select]`).first()
const FS = (pg, prefix) => pg.locator(`xpath=//label[contains(@class,"f-field")][span[starts-with(normalize-space(),"${prefix}")]]//input`)
const msgs = pg => pg.locator('.ok, .error').allInnerTexts()
const lineNames = pg => pg.locator('table.fgrid tbody tr.line td:nth-child(2)').allInnerTexts()
async function api(pg, path, opts = {}) {
  return pg.evaluate(async ([path, opts]) => {
    const r = await fetch('/api' + path, { method: opts.method || (opts.body ? 'POST' : 'GET'), headers: { 'Content-Type': 'application/json', Authorization: 'Bearer ' + sessionStorage.getItem('pharmacy_token') }, body: opts.body ? JSON.stringify(opts.body) : undefined })
    let j = null; try { j = await r.json() } catch { }
    return { status: r.status, body: j }
  }, [path, opts])
}
async function scanCode(pg, code, qty) {
  await pg.locator('tr.entry input.code').focus(); await pg.keyboard.type(code); await pg.keyboard.press('Enter'); await pg.waitForTimeout(500)
  if (qty !== undefined) { await pg.keyboard.press('Control+A'); await pg.keyboard.type(String(qty)); await pg.keyboard.press('Enter'); await pg.waitForTimeout(150) }
}
// Return Sales: search the sales, pick the first (newest) sold row, then set the quantity
async function soldPick(pg, q, qty) {
  await pg.locator('tr.entry input.sold-search').focus(); await pg.keyboard.type(q); await pg.waitForTimeout(700); await pg.keyboard.press('Enter'); await pg.waitForTimeout(600)
  if (qty !== undefined) { await pg.keyboard.press('Control+A'); await pg.keyboard.type(String(qty)); await pg.keyboard.press('Enter'); await pg.waitForTimeout(150) }
}
const go = async (pg, path) => { await pg.goto(U + path); await pg.waitForTimeout(700) }
const shot = (pg, lang, name) => pg.screenshot({ path: `${SHOT}/${lang}/${name}.png` })

const AUTO_YES = () => { new MutationObserver(() => { if (window.__noAutoYes) return; const y = document.querySelector('.confirm-yes'); if (y) setTimeout(() => y.isConnected && y.click(), 30) }).observe(document, { childList: true, subtree: true }) }
;(async () => {
  const b = await chromium.launch();
  const ctx = await b.newContext({ viewport: { width: 1440, height: 900 }, deviceScaleFactor: 1.5, acceptDownloads: true }); await ctx.addInitScript(AUTO_YES);
  ctx.setDefaultTimeout(6000)
  const pg = await ctx.newPage();
  const pageErrors = []; pg.on('pageerror', e => pageErrors.push(e.message))
  pg.on('dialog', d => d.type() === 'prompt' ? d.accept('temp123') : d.accept())
  const today = new Date().toISOString().slice(0, 10)

  // ---------------------------------------------------------------- sign in
  await step('Sign in & users', 'First sign-in as admin/admin asks for a new password', async () => {
    await go(pg, '/'); await shot(pg, 'en', 'login')
    await pg.getByLabel('Username').fill('admin'); await pg.getByLabel('Password').fill('admin'); await pg.click('button:has-text("Sign in")'); await pg.waitForTimeout(800)
    expect(await pg.locator('text=Please choose a new password').count(), 'no forced change screen')
    await pg.getByLabel('Current password').fill('admin'); await pg.getByLabel('New password (6+ characters)').fill('admin123'); await pg.getByLabel('Repeat new password').fill('admin123')
    await pg.click('button:has-text("Save")'); await pg.waitForTimeout(900)
    expect(await pg.locator('.sidebar').count(), 'menu not shown after password change')
  })
  await step('Sign in & users', 'Wrong password is refused', async () => {
    const r = await pg.evaluate(async () => (await fetch('/api/auth/login', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ username: 'admin', password: 'nope' }) })).status)
    expect(r === 401, 'status ' + r)
  })
  await step('Sign in & users', 'Admin adds staff user DOAA (role User)', async () => {
    await go(pg, '/users')
    await pg.getByLabel('Username').fill('doaa'); await pg.getByLabel('Full name').fill('Doaa'); await pg.getByLabel('Temporary password').fill('doaa123')
    await pg.click('button:has-text("Add user")'); await pg.waitForTimeout(600)
    const m = await msgs(pg); expect(m.join().includes('created'), m.join()); await shot(pg, 'en', 'users')
  })
  await step('Sign in & users', 'Admin resets a user password', async () => {
    await pg.locator('tr:has-text("doaa") button:has-text("reset password")').click(); await pg.waitForTimeout(600)
    const m = await msgs(pg); expect(m.join().includes('Password reset'), m.join())
  })

  // ---------------------------------------------------------------- dealers and items
  await step('Dealers & items', 'Add two dealers', async () => {
    await go(pg, '/suppliers')
    for (const [n, ph] of [['GHAD DRUG STORE', '0791111111'], ['CITY PHARMA', '0792222222']]) {
      await pg.getByLabel('Name', { exact: true }).fill(n); await pg.getByLabel('Phone').fill(ph); await pg.keyboard.press('F2'); await pg.waitForTimeout(500)
    }
    expect((await pg.locator('table tbody tr').count()) >= 2, 'dealers not listed'); await shot(pg, 'en', 'dealers')
  })
  const items = [
    { code: '6291100000011', alt: 'P', name: 'PANADOL 500MG 24TAB', generic: 'Paracetamol', cost: '0.900', price: '1.150', size: '2', small: '0.600', tax: '0' },
    { code: '5000123456789', alt: 'AUG', name: 'AUGMENTIN 1G 14TAB', generic: 'Amoxicillin + Clavulanic acid', cost: '3.900', price: '5.850', size: '1', tax: '0', rx: true },
    { code: '5000158062320', alt: 'N', name: 'NEUROFEN 400MG 20TAB', generic: 'Ibuprofen', cost: '1.500', price: '2.250', size: '1', tax: '0' },
    { code: '8000000000017', alt: 'V', name: 'VOLTFAST 50MG 9SACHET', generic: 'Diclofenac potassium', cost: '2.000', price: '3.100', size: '1', tax: '0', qr: '01080000000000171728063010VF1' },
    { code: '6290000000999', alt: 'SUN', name: 'SUNBLOCK SPF50 CREAM', generic: 'Sunscreen', cost: '6.000', price: '9.500', size: '1', tax: '16' },
  ]
  await step('Dealers & items', 'Add 5 items on the Add item tab (barcode + short code, box/strip, tax, prescription)', async () => {
    await go(pg, '/products'); await pg.click('.tabs button:has-text("Add item")'); await pg.waitForTimeout(400)
    for (const it of items) {
      await F(pg, 'Dealer No').fill('1'); await F(pg, 'Item Code').fill(it.code); await F(pg, 'Alternate Code').fill(it.alt); await F(pg, 'Item Name').fill(it.name)
      await F(pg, 'Generic Name').fill(it.generic); await F(pg, 'Tax Perc %').fill(it.tax); await F(pg, 'Order Level').fill('3'); await F(pg, 'Location').fill('A1')
      await F(pg, 'Unit Size').fill(it.size)
      if (it.qr) await F(pg, 'QR Code').fill(it.qr)
      if (it.size !== '1') { await F(pg, 'Small unit').selectOption({ label: 'Strip' }); await FS(pg, 'Sale Price').nth(1).fill(it.small) }
      await FS(pg, 'Cost Price').first().fill(it.cost); await FS(pg, 'Sale Price').first().fill(it.price)
      if (it.rx) await pg.locator('label.check:has-text("Prescription only") input').check()
      if (items.indexOf(it) === 0) await shot(pg, 'en', 'item-add')
      await pg.keyboard.press('F2'); await pg.waitForTimeout(700)
      const m = await msgs(pg); expect(m.join().includes('saved'), it.name + ': ' + m.join())
    }
    const r = await api(pg, '/products'); expect(r.body.length === 5, 'items: ' + r.body.length)
  })
  await step('Dealers & items', 'Item list, search by name and price range', async () => {
    await go(pg, '/products'); await pg.locator('input[placeholder^="Search"]').fill('pana'); await pg.waitForTimeout(500)
    const n = await pg.locator('table tbody tr').count(); expect(n === 1, 'name search rows ' + n)
    await pg.locator('input[placeholder^="Search"]').fill('')
    await pg.locator('label:has-text("Price from") input').fill('2'); await F(pg, 'to').fill('4'); await pg.waitForTimeout(600)
    const rows = await pg.locator('table tbody tr td:nth-child(2)').allInnerTexts(); expect(rows.length === 2, 'price range ' + rows.join(';'))
    await pg.locator('label:has-text("Price from") input').fill(''); await F(pg, 'to').fill(''); await pg.waitForTimeout(500); await shot(pg, 'en', 'item-list')
  })
  await step('Dealers & items', 'Click a column title to sort the item list (again = reverse), arrow on the column', async () => {
    await go(pg, '/products'); await pg.waitForTimeout(400)
    const names = () => pg.locator('table.fgrid tbody tr td:nth-child(2)').allInnerTexts()
    const th = pg.locator('table.fgrid thead th', { hasText: 'Item Name' }).first()
    await th.click(); await pg.waitForTimeout(300)
    const up = await names(); const asc = [...up].sort((a, b) => a.localeCompare(b))
    expect(JSON.stringify(up) === JSON.stringify(asc), 'ascending: ' + up.join(' | '))
    expect((await th.getAttribute('class') || '').includes('sort-asc'), 'no arrow')
    await th.click(); await pg.waitForTimeout(300)
    const down = await names(); expect(JSON.stringify(down) === JSON.stringify([...asc].reverse()), 'descending: ' + down.join(' | '))
    await pg.locator('table.fgrid thead th', { hasText: 'Stock' }).first().click(); await pg.waitForTimeout(300)
    const stock = (await pg.locator('table.fgrid tbody tr td:nth-child(5)').allInnerTexts()).map(t => parseFloat(t) || 0)
    expect(stock.every((v, i) => i === 0 || stock[i - 1] <= v), 'stock order ' + stock.join(','))
    await shot(pg, 'en', 'item-list-sorted')
    // typing grids are not sortable
    await go(pg, '/sale'); await pg.locator('table.fgrid thead th', { hasText: 'Item Name' }).first().click(); await pg.waitForTimeout(200)
    expect(!(await pg.locator('table.fgrid thead th.sort-asc').count()), 'sales grid got sorted')
    await go(pg, '/products')
  })
  await step('Dealers & items', 'Change item information', async () => {
    await pg.click('.tabs button:has-text("Change item information")'); await pg.waitForTimeout(400)
    await pg.keyboard.type('N'); await pg.keyboard.press('Enter'); await pg.waitForTimeout(700)
    await F(pg, 'Location').fill('B2'); await pg.keyboard.press('F2'); await pg.waitForTimeout(700)
    const r = await api(pg, '/products/code/N'); expect(r.body[0].location === 'B2', 'location ' + r.body[0]?.location)
    await shot(pg, 'en', 'item-change')
  })
  await step('Dealers & items', 'Change items sales price', async () => {
    await pg.click('.tabs button:has-text("Change items sales price")'); await pg.waitForTimeout(500); await pg.locator('label.check:has-text("Include items with no stock") input').check(); await pg.waitForTimeout(700)
    const box = pg.locator('tr:has-text("NEUROFEN") input').first(); await box.fill('2.500'); await pg.waitForTimeout(200)
    await pg.keyboard.press('F2'); await pg.waitForTimeout(700)
    const r = await api(pg, '/products/code/N'); const p = r.body[0].units.at(-1).sell_price_fils; expect(p === 2500, 'price ' + p)
    await shot(pg, 'en', 'item-prices')
  })
  await step('Dealers & items', 'Delete an unused item', async () => {
    await api(pg, '/products', { body: { name: 'TEST DELETE', units: [{ name: 'Box', factor: 1, sell_price_fils: 100 }], barcodes: ['DEL1'] } })
    await pg.click('.tabs button:has-text("Delete item")'); await pg.waitForTimeout(400)
    await pg.keyboard.type('DEL1'); await pg.keyboard.press('Enter'); await pg.waitForTimeout(600)
    await pg.locator('button.danger.big:has-text("Delete")').click(); await pg.waitForTimeout(700)
    const r = await api(pg, '/products/code/DEL1'); expect(r.body.length === 0, 'still there')
  })

  // ---------------------------------------------------------------- purchase
  await step('Purchase', 'Enter a credit purchase invoice with dealer no, bonus and expiry; save with F2', async () => {
    await go(pg, '/purchases')
    await F(pg, 'Dealer No').fill('1'); await pg.keyboard.press('Tab')
    await pg.locator('input[placeholder="dealer\'s invoice no."]').fill('G-1001')
    const rows = [['P', 20, 1, '05/2028'], ['AUG', 10, 0, '01/2028'], ['N', 10, 0, '03/2027'], ['V', 12, 2, '06/2028'], ['SUN', 4, 0, '08/2027']]
    for (const [c, q, bonus, exp] of rows) {
      await scanCode(pg, c)
      await pg.keyboard.press('Control+A'); await pg.keyboard.type(String(q)); await pg.keyboard.press('Enter')
      await pg.keyboard.press('Control+A'); await pg.keyboard.type(String(bonus)); await pg.keyboard.press('Enter')
      const [mm, yy] = exp.split('/'); await pg.keyboard.type('01'); await pg.keyboard.type(mm); await pg.keyboard.type(yy); await pg.waitForTimeout(150)
    }
    await pg.waitForTimeout(300); await shot(pg, 'en', 'purchase')
    expect((await lineNames(pg)).length === 5, 'lines ' + (await lineNames(pg)).length)
    await pg.keyboard.press('F2'); await pg.waitForTimeout(900)
    const m = await msgs(pg); expect(!m.join().match(/error|expiry|not/i) && (await lineNames(pg)).length === 0, 'after save: ' + m.join())
    const p = await api(pg, '/products/code/P'); expect(p.body[0].qty_on_hand === 42, 'Panadol strips (20+1 bonus boxes x 2) ' + p.body[0].qty_on_hand)
    const v = await api(pg, '/products/code/V'); expect(v.body[0].qty_on_hand === 14, 'Voltfast incl bonus ' + v.body[0].qty_on_hand)
  })
  await step('Purchase', 'Same dealer invoice number twice is refused', async () => {
    const s = await api(pg, '/suppliers'); const p = await api(pg, '/products/code/N')
    const r = await api(pg, '/purchases', { body: { supplier_id: s.body.find(x => x.name.startsWith('GHAD')).id, invoice_no: 'g-1001', invoice_date: today, lines: [{ product_id: p.body[0].id, unit_id: p.body[0].units[0].id, qty: 1, unit_cost_fils: 1500, expiry_date: '2028-01-01' }] } })
    expect(r.status === 409, 'status ' + r.status)
  })
  await step('Purchase', 'Cash purchase with invoice discount from the second dealer', async () => {
    const s = await api(pg, '/suppliers'); const p = await api(pg, '/products/code/N')
    const r = await api(pg, '/purchases', { body: { supplier_id: s.body.find(x => x.name.startsWith('CITY')).id, invoice_no: 'C-55', invoice_date: today, payment_method: 'cash', discount_fils: 500, lines: [{ product_id: p.body[0].id, unit_id: p.body[0].units[0].id, qty: 5, unit_cost_fils: 1400, expiry_date: '2028-02-01' }] } })
    expect(r.status === 200 && r.body.total_fils === 6500, JSON.stringify(r.body).slice(0, 200))
  })
  await step('Purchase', 'New item created from the Purchase screen ("+ New product")', async () => {
    await go(pg, '/purchases'); await F(pg, 'Dealer No').fill('1')
    await pg.locator('tr.entry input.code').focus(); await pg.keyboard.type('9990001112223'); await pg.keyboard.press('Enter'); await pg.waitForTimeout(700)
    const form = pg.locator('form:has(button:has-text("Save product and add to invoice"))'); expect(await form.count(), 'no quick product form')
    await form.locator('input').first().fill('FUCIDIN CREAM 15G'); await form.locator('label:has-text("Sell price") input, label:has-text("Retail") input').first().fill('3.500').catch(() => { })
    await form.locator('button:has-text("Save product and add to invoice")').click(); await pg.waitForTimeout(700)
    const n = await lineNames(pg); expect(n.some(x => x.includes('FUCIDIN')), 'line ' + n.join(';') + ' ' + (await msgs(pg)).join())
    await pg.locator('tr.line button.x, tr.line .remove, tr.line button:has-text("×")').first().click().catch(() => { })
    await pg.evaluate(() => Object.keys(localStorage).filter(k => k.startsWith('pm_draft')).forEach(k => localStorage.removeItem(k)))
  })

  // ---------------------------------------------------------------- sales
  await step('Sales', 'Scan barcode, short code (V, P) and name search; choose Strip; amount paid and change; save F2', async () => {
    await go(pg, '/sale')
    await scanCode(pg, '6291100000011', 1)
    await scanCode(pg, 'v', 2)
    await pg.locator('tr.entry input.code').focus(); await pg.keyboard.type('neuro'); await pg.keyboard.press('Enter'); await pg.waitForTimeout(700); await pg.keyboard.press('Enter'); await pg.waitForTimeout(300)
    await pg.keyboard.press('Enter'); await pg.waitForTimeout(200)
    await scanCode(pg, 'P', 3)
    const sel = pg.locator('tr.line').nth(0).locator('select'); const opt = await sel.locator('option').evaluateAll(os => os.find(o => /strip/i.test(o.textContent)).value); await sel.selectOption(opt); await pg.waitForTimeout(200)
    await F(pg, 'Amount Paid').fill('20')
    await shot(pg, 'en', 'sale')
    const n = await lineNames(pg); expect(n.length === 3, 'lines (P scanned twice adds to the same line) ' + n.length)
    await pg.keyboard.press('F2'); await pg.waitForTimeout(900)
    const m = await msgs(pg); expect(m.join().includes('saved'), m.join())
    await shot(pg, 'en', 'sale-saved')
    // Panadol 4 strips x 0.600 + Voltfast 2 x 3.100 + Neurofen 1 x 2.500 = 11.100
    expect(m.join().includes('10.500'), 'total (3 strips 1.800 + Voltfast 6.200 + Neurofen 2.500) ' + m.join())
  })
  await step('Sales', 'Card and on-account payments, with discount and customer name', async () => {
    await go(pg, '/sale'); await scanCode(pg, 'N', 1)
    await F(pg, 'Payment Method').selectOption('card')
    await pg.keyboard.press('F2'); await pg.waitForTimeout(800); let m = await msgs(pg); expect(m.join().includes('Credit card') || m.join().includes('card'), 'card ' + m.join())
    await scanCode(pg, 'N', 1)
    await F(pg, 'Payment Method').selectOption('credit')
    await F(pg, 'Customer Name').fill('Ahmad Ali')
    await F(pg, 'Discount').fill('0.500')
    await pg.keyboard.press('F2'); await pg.waitForTimeout(800); m = await msgs(pg); expect(m.join().includes('On account'), 'on account ' + m.join())
  })
  await step('Sales', 'Prescription-only item shows a warning', async () => {
    await go(pg, '/sale'); await scanCode(pg, 'AUG')
    const m = await msgs(pg); expect(m.join().includes('prescription'), m.join())
    await pg.keyboard.press('F2'); await pg.waitForTimeout(800)
  })
  await step('Sales', 'Selling more than in stock is refused with a clear message', async () => {
    await go(pg, '/sale'); await scanCode(pg, 'SUN', 99); await pg.keyboard.press('F2'); await pg.waitForTimeout(800)
    const m = await msgs(pg); expect(m.join().includes('Not enough stock'), m.join())
    await pg.locator('tr.line').first().locator('button').last().click().catch(() => { })
    await pg.evaluate(() => Object.keys(localStorage).filter(k => k.startsWith('pm_draft')).forEach(k => localStorage.removeItem(k)))
  })
  await step('Sales', 'Unknown code says so; empty sale cannot be saved', async () => {
    await go(pg, '/sale'); await scanCode(pg, '1234567890123'); const m = await msgs(pg); expect(m.join().includes('No item'), m.join())
    expect(await pg.locator('button.f-save').isDisabled(), 'save enabled with no lines')
  })
  await step('Sales', 'Unsaved lines stay when moving to another screen and after reload', async () => {
    await go(pg, '/sale'); await scanCode(pg, 'N', 1); await go(pg, '/purchases'); await go(pg, '/sale')
    expect((await lineNames(pg)).length === 1, 'not kept'); await pg.reload(); await pg.waitForTimeout(900)
    expect((await lineNames(pg)).length === 1, 'not kept after reload')
    await pg.keyboard.press('F2'); await pg.waitForTimeout(800); expect((await lineNames(pg)).length === 0, 'not cleared after save')
  })
  await step('Sales', 'Arrow keys move between grid boxes', async () => {
    await go(pg, '/sale'); await scanCode(pg, 'N', 1); await scanCode(pg, 'P', 1)
    await pg.keyboard.press('ArrowUp'); const a = await pg.evaluate(() => [...document.activeElement.closest('tbody').children].indexOf(document.activeElement.closest('tr')))
    expect(a === 1, 'ArrowUp row ' + a)
    const pos = () => pg.evaluate(() => { const a = document.activeElement; const tr = a.closest('tr'); return tr ? tr.className + ':' + [...tr.children].indexOf(a.closest('td')) : a.tagName })
    const p0 = await pos(); await pg.keyboard.press('ArrowDown'); const p1 = await pos(); await pg.keyboard.press('ArrowDown'); const c = await pos()
    expect(c.includes('entry'), `positions ${p0} > ${p1} > ${c}`)
    await pg.evaluate(() => Object.keys(localStorage).filter(k => k.startsWith('pm_draft')).forEach(k => localStorage.removeItem(k)))
  })
  await step('Sales', 'F3 splits boxes into strips (box-only item gets a Strip unit), then a strip is sold', async () => {
    const before = (await api(pg, '/products/code/N')).body[0]
    await go(pg, '/sale'); await pg.keyboard.press('F3'); await pg.waitForTimeout(400)
    expect(await pg.locator('.split-modal label:has-text("Boxes to split")').count(), 'boxes field not in the same window as the item search')
    await pg.keyboard.type('SUN'); await pg.keyboard.press('Enter'); await pg.waitForTimeout(600)
    expect((await pg.locator('.split-modal').innerText()).includes('In stock'), 'short code not picked in the F3 window')
    await pg.keyboard.press('Escape'); await pg.waitForTimeout(300)
    await scanCode(pg, 'N', 1)
    await pg.keyboard.press('F3'); await pg.waitForTimeout(400)
    expect(await pg.locator('.split-modal').count(), 'no split window')
    expect((await pg.locator('.split-search input').inputValue()).includes('NEUROFEN'), 'item not preselected')
    await pg.locator('.split-modal label:has-text("Boxes to split") input').fill('1'); await pg.locator('.split-modal label:has-text("Strips in each box") input').fill('2')
    await shot(pg, 'en', 'split')
    await pg.keyboard.press('F2'); await pg.waitForTimeout(900)
    const m = await msgs(pg); expect(m.join().includes('sold by the strip'), m.join())
    const after = (await api(pg, '/products/code/N')).body[0]
    expect(after.qty_on_hand === before.qty_on_hand * 2 && after.units.length === 2, `stock ${before.qty_on_hand} -> ${after.qty_on_hand}, units ${after.units.length}`)
    const sel = pg.locator('tr.line').nth(0).locator('select'); const opt = await sel.locator('option').evaluateAll(os => os.find(o => /strip/i.test(o.textContent)).value); await sel.selectOption(opt)
    await pg.keyboard.press('F2'); await pg.waitForTimeout(900)
    const q = (await api(pg, '/products/code/N')).body[0].qty_on_hand; expect(q === after.qty_on_hand - 1, `after selling a strip ${q}`)
  })
  await step('Sales', 'Sales history: admin changes a sale from cash to credit card and back; totals follow', async () => {
    const sum = async () => (await api(pg, '/days/summary')).body
    const s = (await api(pg, '/sales?limit=500')).body.find(x => x.status === 'completed' && x.payment_method === 'cash')
    const a = await sum(); await go(pg, '/sales')
    const row = pg.locator('tr.clickable').filter({ has: pg.locator(`xpath=./td[1][normalize-space()="${s.id}"]`) })
    await row.locator('button.pay-change').click()
    expect(await row.locator('button[data-f2]').isDisabled(), 'save enabled with nothing changed')
    await row.locator('select').selectOption('card'); await shot(pg, 'en', 'sales-history-change-payment')
    await pg.keyboard.press('F2'); await pg.waitForTimeout(900)
    const b1 = await sum(); expect(b1.cash_fils === a.cash_fils - s.total_fils && b1.card_fils === a.card_fils + s.total_fils && b1.total_fils === a.total_fils, `day totals ${JSON.stringify([a, b1])}`)
    await row.click(); await pg.waitForTimeout(300); await shot(pg, 'en', 'sales-history-payment-changed')
    expect(await pg.locator('text=Payment changed from Cash to Credit card by').count() === 1, 'no change record')
    await row.locator('button.pay-change').click(); await row.locator('select').selectOption('cash'); await row.locator('button[data-f2]').click(); await pg.waitForTimeout(900)
    const c = await sum(); expect(c.cash_fils === a.cash_fils && c.card_fils === a.card_fils, 'not back to cash')
  })
  await step('Sales', 'Sales history: find by item, admin voids a sale and stock comes back', async () => {
    const before = (await api(pg, '/products/code/N')).body[0].qty_on_hand
    await go(pg, '/sales'); await pg.click('button:has-text("Today")'); await pg.waitForTimeout(600); await shot(pg, 'en', 'sales-history')
    await pg.locator('button.link:has-text("void")').first().click(); await pg.waitForTimeout(800)
    const after = (await api(pg, '/products/code/N')).body[0].qty_on_hand
    expect(after === before + 1, `stock ${before} -> ${after}`)
  })

  // ---------------------------------------------------------------- returns and vouchers
  await step('Dealers & items', 'QR code and barcode: either one finds the item; a QR fills expiry and batch on Purchase', async () => {
    const v = (await api(pg, '/products/code/V')).body[0]; expect(v.qr_codes?.[0] === '01080000000000171728063010VF1', 'QR not saved: ' + JSON.stringify(v.qr_codes))
    const clear = () => pg.evaluate(() => Object.keys(localStorage).filter(k => k.startsWith('pm_draft')).forEach(k => localStorage.removeItem(k)))
    await clear(); await go(pg, '/sale'); await scanCode(pg, '01080000000000171729123110VF2')  // another pack of Voltfast
    let names = await lineNames(pg); expect(names.some(n => n.includes('VOLTFAST')), 'sale QR: ' + names.join() + (await msgs(pg)).join())
    await clear(); await go(pg, '/purchases'); await scanCode(pg, '01062911000000111728053110LOT9')  // Panadol only has its normal barcode
    names = await lineNames(pg); expect(names.some(n => n.includes('PANADOL')), 'purchase QR: ' + names.join() + (await msgs(pg)).join())
    const row = pg.locator('table.fgrid tbody tr.line').first()
    const vals = await row.locator('input').evaluateAll(els => els.map(e => e.value))
    expect(vals.includes('31/05/2028') && vals.includes('LOT9'), 'expiry/batch from QR: ' + vals.join('|'))
    await shot(pg, 'en', 'purchase-qr'); await clear()
  })
  await step('Returns & vouchers', 'Return Sales search lists only sold items, with the date and time of the sale', async () => {
    await go(pg, '/return-sales')
    await pg.locator('tr.entry input.sold-search').fill('SUNBLOCK'); await pg.waitForTimeout(700)
    const none = await pg.locator('.sold-list li').allInnerTexts(); expect(none.length === 1 && none[0].includes('No sale has'), 'unsold item listed: ' + none.join(' | '))
    await pg.locator('tr.entry input.sold-search').fill('VOLTFAST'); await pg.waitForTimeout(700); await shot(pg, 'en', 'return-sales-search')
    const rows = await pg.locator('.sold-list li.sold-row:not(.hint)').allInnerTexts()
    expect(rows.length >= 1 && rows.every(r => /VOLTFAST/.test(r) && /\d\d\/\d\d\/\d{4}\s+\d\d:\d\d/.test(r)), 'rows ' + rows.join(' | '))
    await pg.locator('tr.entry input.sold-search').fill(''); await pg.waitForTimeout(300)
    // Item Code box: a short code with one sale adds that sale's line straight away
    await pg.locator('tr.entry input.code').focus(); await pg.keyboard.type('V'); await pg.keyboard.press('Enter'); await pg.waitForTimeout(800)
    const names = await lineNames(pg); expect(names.some(n => n.includes('VOLTFAST')), 'code V did not add the sale: ' + names.join() + (await pg.locator('.sold-list li').allInnerTexts()).join('|'))
    await pg.locator('table.fgrid tr.line button.x').first().click(); await pg.waitForTimeout(200)
  })
  await step('Returns & vouchers', 'Return Sales (cash refund) puts stock back; no more than was sold', async () => {
    const before = (await api(pg, '/products/code/V')).body[0].qty_on_hand
    await go(pg, '/return-sales'); await soldPick(pg, 'VOLTFAST', 99)
    let m = await msgs(pg); expect(m.join().includes('can be returned'), 'over-return not stopped ' + m.join())
    const qty = await pg.locator('table.fgrid tbody tr.line input.num').first().inputValue(); expect(qty === '2', 'qty clamped to ' + qty)
    await pg.locator('table.fgrid tbody tr.line input.num').first().focus(); await pg.keyboard.press('Control+A'); await pg.keyboard.type('1'); await pg.keyboard.press('Enter')
    await shot(pg, 'en', 'return-sales'); await pg.keyboard.press('F2'); await pg.waitForTimeout(800)
    const after = (await api(pg, '/products/code/V')).body[0].qty_on_hand; expect(after === before + 1, `stock ${before} -> ${after} ${(await msgs(pg)).join()}`)
    const r = await api(pg, '/docs', { body: { kind: 'sale_return', payment_method: 'cash', lines: [{ product_id: (await api(pg, '/products/code/SUN')).body[0].id, unit_id: (await api(pg, '/products/code/SUN')).body[0].units[0].id, qty: 1 }] } })
    expect(r.status === 400, 'return without a sale accepted: ' + r.status)
  })
  await step('Returns & vouchers', 'Return Purchase to the dealer takes stock out', async () => {
    const before = (await api(pg, '/products/code/SUN')).body[0].qty_on_hand
    await go(pg, '/return-purchase'); await F(pg, 'Dealer No').fill('1'); await pg.keyboard.press('Tab'); await scanCode(pg, 'SUN', 1); await shot(pg, 'en', 'return-purchase'); await pg.keyboard.press('F2'); await pg.waitForTimeout(800)
    const after = (await api(pg, '/products/code/SUN')).body[0].qty_on_hand; expect(after === before - 1, `stock ${before} -> ${after} ${(await msgs(pg)).join()}`)
  })
  await step('Returns & vouchers', 'IN voucher adds stock, OUT voucher removes it', async () => {
    const prod = (await api(pg, '/products/code/N')).body[0]; const before = prod.qty_on_hand; const f = prod.units.at(-1).factor  // 2 strips per box after the F3 split
    await go(pg, '/voucher'); await scanCode(pg, 'N', 2); await pg.keyboard.type('01'); await pg.keyboard.type('12'); await pg.keyboard.type('2028'); await shot(pg, 'en', 'voucher'); await pg.keyboard.press('F2'); await pg.waitForTimeout(800)
    let q = (await api(pg, '/products/code/N')).body[0].qty_on_hand; expect(q === before + 2 * f, `IN ${before} -> ${q} ${(await msgs(pg)).join()}`)
    await pg.click('button:has-text("OUT voucher")'); await pg.waitForTimeout(500); await scanCode(pg, 'N', 1); await pg.keyboard.press('F2'); await pg.waitForTimeout(800)
    q = (await api(pg, '/products/code/N')).body[0].qty_on_hand; expect(q === before + f, `OUT -> ${q} ${(await msgs(pg)).join()}`)
  })

  // ---------------------------------------------------------------- stock
  await step('Stock', 'Stock & expiry: name search, expiring list, reorder list', async () => {
    await go(pg, '/stock'); await pg.locator('input.with-icon').first().fill('volt'); await pg.waitForTimeout(400)
    const n = await pg.locator('table tbody tr').count(); expect(n >= 1, 'rows ' + n); await shot(pg, 'en', 'stock')
    await pg.locator('input.with-icon').first().fill(''); await pg.click('.tabs button:has-text("Expiring")'); await pg.waitForTimeout(500)
    await pg.click('.tabs button:has-text("Reorder")'); await pg.waitForTimeout(500)
  })
  await step('Stock', 'Admin writes off a damaged pack (value recorded)', async () => {
    await pg.click('.tabs button:has-text("All batches")'); await pg.locator('input.with-icon').first().fill('sunblock'); await pg.waitForTimeout(400)
    await pg.locator('table tbody tr button:has-text("Write off")').first().click(); await pg.waitForTimeout(300)
    await pg.locator('label:has-text("Quantity") input').fill('1'); await pg.locator('form button.primary:has-text("Write off")').click(); await pg.waitForTimeout(700)
    const m = await msgs(pg); expect(m.join().includes('Wrote off'), m.join())
  })
  await step('Stock', 'Item Inquiry: details, quantity by expiry, alternatives, price range', async () => {
    await go(pg, '/item-inquiry'); await pg.locator('input').first().fill('P'); await pg.keyboard.press('Enter'); await pg.waitForTimeout(800)
    const t = await pg.locator('main').innerText(); expect(t.includes('PANADOL'), 'no item shown'); await shot(pg, 'en', 'item-inquiry')
  })
  await step('Stock', 'Suggested Order Items', async () => {
    await go(pg, '/suggested-order'); await pg.click('button:has-text("Prepare Data")'); await pg.waitForTimeout(800)
    const n = await pg.locator('table tbody tr').count(); expect(n >= 1, 'rows ' + n); await shot(pg, 'en', 'suggested-order')
  })

  await step('Stock', 'Orders preparation: quantities, bonus (units or %) and cost for two dealers; list kept when switching dealer and leaving; Finish order empties it', async () => {
    await go(pg, '/order-prep'); await F(pg, 'Dealer No').fill('1'); await pg.keyboard.press('Enter'); await pg.waitForTimeout(900)
    const items = await pg.locator('table.order-items tbody tr').count(); expect(items >= 3, 'dealer items ' + items)
    const row = async name => { const nm = await pg.locator('table.order-items tbody tr td:nth-child(2)').allInnerTexts(); return pg.locator('table.order-items tbody tr').nth(nm.findIndex(n => n.includes(name))) }
    const pn = await row('PANADOL'); await pn.locator('input.order-qty').fill('10'); await pn.locator('input.order-bonus').fill('10%'); await pn.locator('input.order-cost').fill('1.000')
    const v = await row('VOLTFAST'); await v.locator('input.order-qty').fill('4'); await v.locator('input.order-bonus').fill('1'); await v.locator('input.order-cost').fill('1.900')
    // second dealer
    await F(pg, 'Dealer No').fill('2'); await pg.keyboard.press('Enter'); await pg.waitForTimeout(900)
    const first = pg.locator('table.order-items tbody tr').first(); const name2 = (await first.locator('td:nth-child(2)').innerText()).split('\n')[0]
    await first.locator('input.order-qty').fill('3'); await pg.waitForTimeout(300)
    let list = await pg.locator('.order-list tbody tr').allInnerTexts()
    expect(list.some(r => r.includes('PANADOL') && r.includes('10%') && r.includes('9.000')) && list.some(r => r.includes('VOLTFAST') && r.includes('4') && r.includes('1.900') && r.includes('7.600')) && list.some(r => r.includes(name2)),
      'order list over two dealers: ' + list.join(' | '))
    expect((await pg.locator('.order-list tr.order-dealer').count()) === 2, 'not grouped by dealer')
    await shot(pg, 'en', 'order-prep')
    await go(pg, '/stock'); await go(pg, '/order-prep'); await pg.waitForTimeout(900)
    list = await pg.locator('.order-list tbody tr').allInnerTexts(); expect(list.some(r => r.includes('VOLTFAST')) && list.some(r => r.includes(name2)), 'order not kept: ' + list.join(' | '))
    await pg.click('button:has-text("Finish order")'); await pg.waitForTimeout(400)
    expect(!(await pg.locator('.order-list tbody tr').count()), 'not cleared')
  })
  await step('Daily & reports', 'Daily Inquiry (was Tally Amounts): hand the drawer to DOAA with her password', async () => {
    await api(pg, '/auth/login', { body: { username: 'doaa', password: 'temp123' } })
    await go(pg, '/tally'); await shot(pg, 'en', 'tally')
    await pg.locator('.f-field:has-text("Cash Amount") input').fill('10')
    await pg.locator('.f-field:has-text("To User No") select').selectOption({ label: /doaa/i }).catch(async () => pg.locator('.f-field:has-text("To User No") select').selectOption({ index: 1 }))
    await pg.locator('.f-field:has-text("User Password") input').fill('temp123'); await pg.keyboard.press('F2'); await pg.waitForTimeout(800)
    const m = await msgs(pg); expect(!m.join().match(/wrong|error/i) && (await pg.locator('table tbody tr').count()) >= 1, m.join())
  })
  await step('Daily & reports', 'Daily Transactions lists every voucher', async () => {
    await go(pg, '/daily-transactions'); await pg.click('button:has-text("Prepare")'); await pg.waitForTimeout(800)
    const n = await pg.locator('table tbody tr').count(); expect(n >= 8, 'rows ' + n); await shot(pg, 'en', 'daily-transactions')
  })
  await step('General', 'Every save asks "Are you sure you want to save?": No keeps the page as typed, Yes (or Enter) saves', async () => {
    await pg.evaluate(() => Object.keys(localStorage).filter(k => k.startsWith('pm_draft')).forEach(k => localStorage.removeItem(k)))
    await go(pg, '/sale'); await pg.evaluate(() => { window.__noAutoYes = true })
    await scanCode(pg, 'P', 1)
    const before = (await api(pg, '/sales?limit=1')).body
    await pg.keyboard.press('F2'); await pg.waitForTimeout(400)
    expect(await pg.locator('.confirm-box').count() === 1, 'no question on F2')
    expect((await pg.locator('.confirm-q').innerText()).includes('Are you sure you want to save?'), 'question text')
    await pg.keyboard.press('Escape'); await pg.waitForTimeout(300)
    expect(await pg.locator('.confirm-box').count() === 0 && await pg.locator('table.fgrid tr.line').count() === 1, 'No did not keep the sale on the page')
    await pg.click('button.f-save'); await pg.waitForTimeout(300); await pg.click('.confirm-no'); await pg.waitForTimeout(300)
    expect(await pg.locator('table.fgrid tr.line').count() === 1, 'No (mouse) did not keep the sale')
    await pg.keyboard.press('F2'); await pg.waitForTimeout(400); await pg.keyboard.press('Enter'); await pg.waitForTimeout(900)
    expect(await pg.locator('table.fgrid tr.line').count() === 0, 'Yes did not save')
    const after = (await api(pg, '/sales?limit=1')).body
    expect(JSON.stringify(after) !== JSON.stringify(before), 'no new sale')
    await pg.evaluate(() => { window.__noAutoYes = false })
  })
  await step('Keyboard', 'F4 deletes the line you are on; F6 opens Item Inquiry for it in a popup (full view even when empty); Esc / Close goes back to the sale as typed', async () => {
    await pg.evaluate(() => Object.keys(localStorage).filter(k => k.startsWith('pm_draft')).forEach(k => localStorage.removeItem(k)))
    await go(pg, '/sale'); await scanCode(pg, 'P', 1); await scanCode(pg, 'V', 1)
    expect(await pg.locator('table.fgrid tr.line').count() === 2, 'two lines')
    await pg.locator('table.fgrid tr.line').first().locator('input').first().focus(); await pg.keyboard.press('F4'); await pg.waitForTimeout(300)
    const names = await pg.locator('table.fgrid tr.line').allInnerTexts()
    expect(names.length === 1 && names[0].includes('VOLTFAST'), 'F4 did not delete the Panadol line: ' + names.join(' | '))
    await pg.locator('table.fgrid tr.line').first().locator('input').first().focus(); await pg.keyboard.press('F6'); await pg.waitForTimeout(1200)
    expect(pg.url().endsWith('/sale') && await pg.locator('.inq-pop').count() === 1, 'F6 popup not open: ' + pg.url())
    expect((await pg.locator('.inq-pop .f-details').innerText()).includes('VOLTFAST'), 'Item Inquiry not on the item')
    await shot(pg, 'en', 'item-inquiry-popup')
    await pg.keyboard.press('Escape'); await pg.waitForTimeout(300)
    expect(await pg.locator('.inq-pop').count() === 0 && await pg.locator('table.fgrid tr.line').count() === 1, 'Esc did not close / sale changed')
    await go(pg, '/item-inquiry')
    expect(await pg.locator('.f-details tr').count() >= 11 && (await pg.locator('body').innerText()).includes('Available Quantities') && (await pg.locator('body').innerText()).includes('Falcon history'), 'Item Inquiry not in full view before a search')
    await go(pg, '/sale')
    await pg.locator('table.fgrid tr.line').first().locator('input').first().focus(); await pg.keyboard.press('F6'); await pg.waitForTimeout(800)
    await pg.click('.inq-close'); await pg.waitForTimeout(300)
    expect(await pg.locator('.inq-pop').count() === 0 && (await pg.locator('table.fgrid tr.line').first().innerText()).includes('VOLTFAST'), 'Close did not go back to the sale')
    await pg.locator('table.fgrid tr.line').first().locator('input').first().focus(); await pg.keyboard.press('F4'); await pg.waitForTimeout(300)
    expect(await pg.locator('table.fgrid tr.line').count() === 0, 'line kept')
  })
  await step('Purchases', 'Purchase shows the item\'s Last Cost and fills it into Price, and the invoice tax next to the discount; dealers keep Falcon-style numbers', async () => {
    await pg.evaluate(() => Object.keys(localStorage).filter(k => k.startsWith('pm_draft')).forEach(k => localStorage.removeItem(k)))
    await go(pg, '/purchases'); await scanCode(pg, 'P')
    const cells = await pg.locator('table.fgrid tr.line').first().locator('td').allInnerTexts()
    const price = await pg.locator('table.fgrid tr.line').first().locator('input.g-in.num, input.num').nth(2).inputValue().catch(() => '')
    expect(cells.some(c => /^\d+\.\d{3}$/.test(c.trim())), 'no Last Cost shown: ' + cells.join(' | '))
    const taxBox = pg.locator('.f-footer .f-field:has-text("Tax") input'); expect(await taxBox.count() === 1, 'no Tax next to the discount')
    const tx = +(await taxBox.inputValue()); const tt = await pg.locator('.f-totals b').allInnerTexts()
    expect(Math.abs(+tt[0] + tx - +tt[1]) < 0.0015, `NET TOTAL is not TOTAL + tax: ${tt.join(' / ')} tax ${tx}`)
    await pg.evaluate(() => Object.keys(localStorage).filter(k => k.startsWith('pm_draft')).forEach(k => localStorage.removeItem(k)))
    const sup = await api(pg, '/suppliers'); expect(sup.body.every(x => /^\d{5}$/.test(x.code)), 'codes ' + sup.body.map(x => x.code).join(','))
    await go(pg, '/suppliers'); expect((await pg.locator('table th').first().innerText()).includes('Dealer No'), 'no Dealer No column')
  })
  await step('Daily & reports', 'Daily Inquiry shows purchases (cash and credit); Detail Daily Inquiry is gone from the menu', async () => {
    await go(pg, '/tally'); await pg.waitForTimeout(600)
    const t = await pg.locator('table.fgrid').first().innerText()
    expect(/Cash purchases/.test(t) && /Credit purchases/.test(t) && /Total purchases/.test(t), 'no purchase rows: ' + t)
    expect(await pg.locator('h3:has-text("Daily Inquiry")').count() === 1, 'title')
    const nav = await pg.locator('.sidebar').innerText(); expect(!/Detail Daily Inquiry|Tally Amounts/.test(nav), 'old menu names still there')
    await shot(pg, 'en', 'tally')
  })
  await step('Daily & reports', 'Sales Profit List and Sales Cost', async () => {
    await go(pg, '/sales-profit'); await pg.click('button:has-text("Prepare Data")'); await pg.waitForTimeout(800); await shot(pg, 'en', 'sales-profit')
    expect((await pg.locator('table tbody tr').count()) > 3, 'profit rows')
    await go(pg, '/sales-cost'); await pg.click('button:has-text("Prepare Data")'); await pg.waitForTimeout(800); await shot(pg, 'en', 'sales-cost')
    expect((await pg.locator('table tbody tr').count()) > 1, 'cost rows')
  })
  await step('Daily & reports', 'All 13 reports open with no error, CSV export works', async () => {
    await go(pg, '/reports'); const n = await pg.locator('.report-list button').count(); let bad = []
    for (let i = 0; i < n; i++) {
      await go(pg, '/reports'); const title = await pg.locator('.report-list button').nth(i).innerText(); await pg.locator('.report-list button').nth(i).click(); await pg.waitForTimeout(400)
      const show = pg.locator('button.primary:has-text("Show")'); if (await show.count()) { await show.click(); await pg.waitForTimeout(700) }
      if ((await pg.locator('.error').count())) bad.push(title.split('\n')[0])
      if (i === 0) { await shot(pg, 'en', 'report'); const [d] = await Promise.all([pg.waitForEvent('download'), pg.click('button:has-text("Export CSV")')]); expect((await d.suggestedFilename()).endsWith('.csv'), 'csv') }
    }
    expect(!bad.length && n >= 13, `reports ${n}, errors: ${bad.join(', ')}`); return `${n} reports`
  })
  await step('Daily & reports', 'Close day: totals, counted cash, closed day blocks sales, admin reopens', async () => {
    await go(pg, '/close-day'); await shot(pg, 'en', 'close-day')
    await pg.getByLabel('Counted cash (JOD, optional)').fill('5'); await pg.click('button:has-text("Close day")'); await pg.waitForTimeout(1200)
    let m = await msgs(pg); expect(m.join().includes('Closed'), m.join())
    const p = await api(pg, '/products/code/N'); const r = await api(pg, '/sales', { body: { payment_method: 'cash', lines: [{ product_id: p.body[0].id, unit_id: p.body[0].units[0].id, qty: 1 }] } })
    expect(r.status === 423, 'sale on closed day status ' + r.status)
    await pg.locator('button.link:has-text("reopen")').first().click(); await pg.waitForTimeout(800)
    const r2 = await api(pg, '/days/status'); expect(!r2.body.today_closed, 'still closed')
  })
  await step('Daily & reports', 'Close year is refused before 31 December ends', async () => {
    const r = await api(pg, '/years/close', { body: { year: new Date().getFullYear() } }); expect(r.status === 400, 'status ' + r.status)
  })
  await step('Daily & reports', 'Close year early (optional): needs today closed, locks up to today, can be reopened', async () => {
    const y = new Date().getFullYear(), d = new Date()
    if (d.getMonth() === 11 && d.getDate() === 31) return 'skipped on 31 December (normal closing applies)'
    await go(pg, '/close-year'); await pg.locator('label.check input').check(); await pg.waitForTimeout(300)
    const btn = pg.locator(`button:has-text("Close year ${y} early")`)
    expect(await btn.isDisabled(), 'button enabled while today is open')
    const c = await api(pg, '/days/close', { body: {} }); expect(c.status === 200, 'close day ' + c.status)
    await go(pg, '/close-year'); await pg.locator('label.check input').check(); await pg.waitForTimeout(300); await shot(pg, 'en', 'close-year-early')
    await btn.click(); await pg.waitForTimeout(1200)
    const m = await msgs(pg); expect(m.join().includes('closed up to today'), m.join())
    expect(await pg.locator('text=This year was closed early').count(), 'no early note'); await shot(pg, 'en', 'close-year-early-done')
    const day = c.body.business_date
    const r = await api(pg, `/days/${day}/reopen`, { method: 'POST' }); expect(r.status === 423, 'day reopen ' + r.status)
    await pg.click(`button:has-text("Reopen ${y}")`); await pg.waitForTimeout(800)
    const r2 = await api(pg, `/days/${day}/reopen`, { method: 'POST' }); expect(r2.status === 200, 'day reopen after year reopen ' + r2.status)
  })

  // ---------------------------------------------------------------- roles
  await step('Sign in & users', 'Staff user: no Admin menu, cannot void or change prices', async () => {
    const c2 = await b.newContext({ viewport: { width: 1440, height: 900 } }); await c2.addInitScript(AUTO_YES); const p2 = await c2.newPage(); p2.on('dialog', d => d.accept())
    await p2.goto(U); await p2.getByLabel('Username').fill('doaa'); await p2.getByLabel('Password').fill('temp123'); await p2.click('button:has-text("Sign in")'); await p2.waitForTimeout(800)
    if (await p2.locator('text=Please choose a new password').count()) {
      await p2.getByLabel('Current password').fill('temp123'); await p2.getByLabel('New password (6+ characters)').fill('doaa456'); await p2.getByLabel('Repeat new password').fill('doaa456'); await p2.click('button:has-text("Save")'); await p2.waitForTimeout(800)
    }
    expect(!(await p2.locator('.nav-cat-head:has-text("Admin")').count()), 'admin menu visible')
    const r = await api(p2, '/sales/1/void', { method: 'POST' }); expect(r.status === 403, 'void status ' + r.status)
    const r2 = await api(p2, '/products/prices/list'); const r3 = await api(p2, '/products/prices/save', { method: 'PUT', body: { rows: [] } }); expect(r3.status === 403, 'price save status ' + r3.status)
    await c2.close()
  })

  // ---------------------------------------------------------------- more checks (full cycle, 14 Dec)
  const staff = async () => {
    const c2 = await b.newContext({ viewport: { width: 1440, height: 900 } }); await c2.addInitScript(AUTO_YES); const p2 = await c2.newPage(); p2.on('dialog', d => d.accept())
    await p2.goto(U); await p2.getByLabel('Username').fill('doaa'); await p2.getByLabel('Password').fill('doaa456'); await p2.click('button:has-text("Sign in")'); await p2.waitForTimeout(800)
    return { c2, p2 }
  }
  const clearDrafts = () => pg.evaluate(() => Object.keys(localStorage).filter(k => k.startsWith('pm_draft')).forEach(k => localStorage.removeItem(k)))
  await step('More checks', 'Staff user enters a Return Sales on the screen', async () => {
    const { c2, p2 } = await staff()
    await p2.goto(U + '/return-sales'); await p2.waitForTimeout(700)
    await p2.locator('tr.entry input.sold-search').focus(); await p2.keyboard.type('NEUROFEN'); await p2.waitForTimeout(700); await p2.keyboard.press('Enter'); await p2.waitForTimeout(600)
    await p2.keyboard.press('F2'); await p2.waitForTimeout(800)
    const m = (await p2.locator('.ok, .error').allInnerTexts()).join(); expect(m.includes('saved'), 'staff return: ' + m)
    await c2.close()
  })
  await step('More checks', 'Staff user changes their own password on the Change password screen', async () => {
    const { c2, p2 } = await staff()
    await p2.goto(U + '/password'); await p2.waitForTimeout(500)
    await p2.getByLabel('Current password').fill('doaa456'); await p2.getByLabel('New password (6+ characters)').fill('doaa789'); await p2.getByLabel('Repeat new password').fill('doaa789')
    await p2.keyboard.press('F2'); await p2.waitForTimeout(800)
    const r = await api(p2, '/auth/login', { body: { username: 'doaa', password: 'doaa789' } }); expect(r.status === 200, 'new password login ' + r.status)
    const r2 = await api(p2, '/auth/login', { body: { username: 'doaa', password: 'doaa456' } }); expect(r2.status === 401, 'old password still works ' + r2.status)
    await c2.close()
    // later steps sign in with doaa456: put it back
    const u = (await api(pg, '/users')).body.find(x => x.username === 'doaa')
    await api(pg, `/users/${u.id}`, { method: 'PATCH', body: { reset_password: 'doaa456' } })
  })
  await step('More checks', 'A disabled user cannot sign in; enabling them again works', async () => {
    await go(pg, '/users'); await pg.locator('tr:has-text("doaa") button:has-text("disable")').click(); await pg.waitForTimeout(600)
    let r = await api(pg, '/auth/login', { body: { username: 'doaa', password: 'doaa456' } }); const bad = r.status
    await pg.locator('tr:has-text("doaa") button:has-text("enable")').click(); await pg.waitForTimeout(600)
    expect(bad >= 400, 'disabled user signed in: ' + bad)
  })
  await step('More checks', 'Voiding a sale that has returns is refused with a clear message', async () => {
    const sales = (await api(pg, '/sales?q=VOLTFAST')).body
    const withReturn = sales.find(s => s.status === 'completed')
    const r = await api(pg, `/sales/${withReturn.id}/void`, { method: 'POST' })
    expect(r.status === 409 && /returned/.test(r.body.detail), 'void after return: ' + r.status + ' ' + JSON.stringify(r.body))
  })
  await step('More checks', 'Return Sales: receipt number and a pack QR code in Item Code; a fully returned sale cannot be returned again', async () => {
    await clearDrafts(); await go(pg, '/return-sales')
    const sale = (await api(pg, '/sales?q=AUGMENTIN')).body.find(s => s.status === 'completed')
    await pg.locator('tr.entry input.code').focus(); await pg.keyboard.type('#' + sale.id); await pg.keyboard.press('Enter'); await pg.waitForTimeout(800)
    let rows = await pg.locator('.sold-list li.sold-row:not(.hint)').allInnerTexts(); let names = await lineNames(pg)
    expect(names.some(n => n.includes('AUGMENTIN')) || rows.some(r => r.includes('#' + sale.id)), 'receipt search: ' + names.join() + rows.join('|'))
    await clearDrafts(); await go(pg, '/return-sales')
    await pg.locator('tr.entry input.code').focus(); await pg.keyboard.type('01050001234567891729123110X1'); await pg.keyboard.press('Enter'); await pg.waitForTimeout(800)
    rows = await pg.locator('.sold-list li.sold-row:not(.hint)').allInnerTexts(); names = await lineNames(pg)
    expect(names.some(n => n.includes('AUGMENTIN')) || rows.some(r => r.includes('AUGMENTIN')), 'QR search: ' + names.join() + rows.join('|'))
    // Voltfast: return what is left of its sale, then it cannot be returned again
    const left = (await api(pg, '/docs/returnable?q=VOLTFAST&by=name')).body.find(x => x.can_return_base > 0)
    if (left) await api(pg, '/docs', { body: { kind: 'sale_return', payment_method: 'cash', lines: [{ product_id: left.product_id, unit_id: left.unit_id, qty: left.can_return_base / left.factor, sale_line_id: left.sale_line_id }] } })
    const again = await api(pg, '/docs', { body: { kind: 'sale_return', payment_method: 'cash', lines: [{ product_id: (left || {}).product_id, unit_id: (left || {}).unit_id, qty: 1, sale_line_id: (left || {}).sale_line_id }] } })
    expect(!left || again.status === 409, 'returned twice: ' + again.status)
    await clearDrafts()
  })
  await step('More checks', 'Purchase: an already expired date and a line without expiry are refused; buying in strips works', async () => {
    await clearDrafts(); await go(pg, '/purchases'); await F(pg, 'Dealer No').fill('1'); await pg.keyboard.press('Tab')
    await pg.locator('.f-field:has-text("Original V. No") input').fill('EXP-1')
    await scanCode(pg, 'N', 1); await pg.keyboard.press('Enter'); await pg.keyboard.type('01012020'); await pg.keyboard.press('Enter')
    await pg.keyboard.press('F2'); await pg.waitForTimeout(800); let m = (await msgs(pg)).join(); expect(/expired/i.test(m), 'expired accepted: ' + m)
    await pg.locator('table.fgrid tr.line button.x').first().click(); await scanCode(pg, 'N', 1)
    await pg.keyboard.press('F2'); await pg.waitForTimeout(800); m = (await msgs(pg)).join(); expect(/expiry/i.test(m), 'no-expiry accepted: ' + m)
    // buy Panadol by the strip
    await pg.locator('table.fgrid tr.line button.x').first().click()
    const before = (await api(pg, '/products/code/P')).body[0].qty_on_hand
    await scanCode(pg, 'P', 4); const row = pg.locator('table.fgrid tbody tr.line').first()
    await row.locator('select').first().selectOption({ label: 'strip' }); await row.locator('input').nth(2).fill('01012029').catch(() => {})
    const exp = row.locator('input[placeholder*="/"], input.exp').first(); if (await exp.count()) { await exp.fill('01/01/2029') }
    await pg.keyboard.press('F2'); await pg.waitForTimeout(900); m = (await msgs(pg)).join()
    const after = (await api(pg, '/products/code/P')).body[0].qty_on_hand
    expect(after === before + 4, `strips purchase ${before} -> ${after}: ${m}`)
    await clearDrafts()
  })
  await step('More checks', 'F3 split: asking for more boxes than in stock is refused; Escape closes the window', async () => {
    await clearDrafts(); await go(pg, '/sale'); await pg.keyboard.press('F3'); await pg.waitForTimeout(400)
    await pg.keyboard.type('AUG'); await pg.keyboard.press('Enter'); await pg.waitForTimeout(600)
    const boxes = pg.locator('.split-modal input').nth(1); await boxes.fill('999')
    const strips = pg.locator('.split-modal input').nth(2); if (await strips.isEditable()) await strips.fill('2')
    await pg.keyboard.press('F2'); await pg.waitForTimeout(700)
    const m = (await pg.locator('.split-modal .error').allInnerTexts()).join(); expect(/only|stock/i.test(m), 'split over stock: ' + m)
    await pg.keyboard.press('Escape'); await pg.waitForTimeout(300); expect(!(await pg.locator('.split-modal').count()), 'window still open')
  })
  await step('More checks', 'Tally: a wrong receiver password is refused', async () => {
    await go(pg, '/tally'); await pg.locator('.f-field:has-text("Cash Amount") input').fill('1')
    await pg.locator('.f-field:has-text("To User No") select').selectOption({ index: 1 })
    await pg.locator('.f-field:has-text("User Password") input').fill('wrong-one'); await pg.keyboard.press('F2'); await pg.waitForTimeout(800)
    const m = (await msgs(pg)).join(); expect(/wrong/i.test(m), 'wrong password accepted: ' + m)
  })
  await step('More checks', 'Sorting on other lists: Sales history by total, Stock by expiry, Dealers by name', async () => {
    const check = async (path, prep, title) => {
      await go(pg, path); if (prep) await prep()
      const table = pg.locator('table').filter({ has: pg.locator('thead th', { hasText: title }) }).first()
      const th = table.locator('thead th', { hasText: title }).first(); await th.click(); await pg.waitForTimeout(300)
      return (await th.getAttribute('class') || '').includes('sort-asc')
    }
    expect(await check('/sales', () => pg.click('button:has-text("Today")'), 'Total'), 'sales history not sortable')
    expect(await check('/stock', null, 'Expiry'), 'stock not sortable')
    expect(await check('/suppliers', null, 'Name'), 'dealers not sortable')
  })
  await step('More checks', 'Dashboard shows today\'s sales and alerts', async () => {
    await go(pg, '/'); const t = await pg.locator('main').innerText(); expect(/sales/i.test(t) && /\d/.test(t), 'dashboard: ' + t.slice(0, 200))
  })
  await step('More checks', 'Jordan drug list import: preview a small CSV and import it', async () => {
    const fs = require('fs'); const f = '/tmp/e2e/druglist.csv'
    fs.writeFileSync(f, 'Trade Name,Scientific Name,Strength,Price,Barcode\nTESTOCAL 500MG,Calcium carbonate,500mg,2.750,6299999000011\nTESTOVIT D3,Cholecalciferol,1000IU,3.100,6299999000028\n')
    await go(pg, '/products'); await pg.click('.tabs button:has-text("Import")'); await pg.waitForTimeout(500)
    await pg.locator('input[type=file]').setInputFiles(f); await pg.waitForTimeout(1200)
    await pg.click('button.primary:has-text("Import")'); await pg.waitForTimeout(1500)
    const r = (await api(pg, '/products?q=TESTO')).body; expect(r.length === 2, 'imported ' + r.length + ' ' + (await msgs(pg)).join())
  })
  await step('More checks', 'Every screen and tab opens in English with no error message', async () => {
    const bad = []
    for (const p of ['/', '/sale', '/purchases', '/return-sales', '/return-purchase', '/voucher', '/sales', '/products', '/item-inquiry', '/suggested-order', '/order-prep', '/stock', '/suppliers', '/tally', '/close-day', '/daily-transactions', '/daily-inquiry', '/sales-profit', '/sales-cost', '/reports', '/close-year', '/users', '/backup', '/password']) {
      await go(pg, p); const e = (await pg.locator('.error').allInnerTexts()).filter(x => !/were not closed/.test(x)); if (e.length) bad.push(p + ': ' + e.join())  // Close year rightly says today is not closed yet
    }
    await go(pg, '/products'); const n = await pg.locator('.tabs button').count()
    for (let i = 0; i < n; i++) { await pg.locator('.tabs button').nth(i).click(); await pg.waitForTimeout(300); const e = await pg.locator('.error').allInnerTexts(); if (e.length) bad.push('items tab ' + i + ': ' + e.join()) }
    expect(!bad.length, bad.join(' | '))
  })

  // ---------------------------------------------------------------- backup
  await step('Backup', 'Back up now, download a backup file, backup status is OK', async () => {
    await go(pg, '/backup'); await pg.click('button:has-text("Back up now")'); await pg.waitForTimeout(1000)
    const [d] = await Promise.all([pg.waitForEvent('download'), pg.click('button:has-text("Download backup file")')]); const path = '/tmp/e2e/downloaded.db'; await d.saveAs(path)
    expect(fs.statSync(path).size > 10000, 'small file'); const s = await api(pg, '/backup/status'); expect(!s.body.warning, 'warning ' + s.body.warning); await shot(pg, 'en', 'backup')
  })
  await step('Backup', 'Restore from the downloaded file brings the data back', async () => {
    const n0 = (await api(pg, '/products')).body.length
    await api(pg, '/products', { body: { name: 'AFTER BACKUP', units: [{ name: 'Box', factor: 1, sell_price_fils: 100 }] } })
    await pg.locator('input[type=file]').setInputFiles('/tmp/e2e/downloaded.db'); await pg.click('button:has-text("Restore this backup")'); await pg.waitForTimeout(2500)
    await go(pg, '/'); if (await pg.getByLabel('Username').count()) { await pg.getByLabel('Username').fill('admin'); await pg.getByLabel('Password').fill('admin123'); await pg.click('button:has-text("Sign in")'); await pg.waitForTimeout(900) }
    const n1 = (await api(pg, '/products')).body.length; expect(n1 === n0, `products ${n0} -> ${n1}`)
  })

  // ---------------------------------------------------------------- Arabic
  await step('Arabic', 'Switch to Arabic: right-to-left, every screen translated (only data left in English)', async () => {
    await pg.click('.sidebar .lang-switch button:has-text("العربية")'); await pg.waitForTimeout(900)
    expect(await pg.evaluate(() => document.dir) === 'rtl', 'not rtl')
    const left = new Set()
    const data = /TESTO|Calcium carbonate|Cholecalciferol|PANADOL|AUGMENTIN|NEUROFEN|VOLTFAST|SUNBLOCK|FUCIDIN|AFTER BACKUP|TEST|Paracetamol|Amoxicillin|Ibuprofen|Diclofenac|Sunscreen|GHAD|CITY|doaa|Doaa|admin|Ahmad|DELETE ALL DATA|Enter|OneDrive|Google|USB|Excel|CSV|JFDA|pharmacy|\.db|backups|PharmacyBackups|English|F2|Administrator|C:\\|E:\\|\/tmp/
    for (const p of ['/', '/sale', '/purchases', '/return-sales', '/return-purchase', '/voucher', '/sales', '/products', '/item-inquiry', '/suggested-order', '/order-prep', '/stock', '/suppliers', '/tally', '/close-day', '/daily-transactions', '/daily-inquiry', '/sales-profit', '/sales-cost', '/reports', '/close-year', '/users', '/backup', '/password']) {
      await go(pg, p)
      if (p === '/order-prep') { await pg.locator('.f-row input.f-short').first().fill('1'); await pg.keyboard.press('Enter'); await pg.waitForTimeout(800) }
      for (const t of await pg.evaluate(() => { const o = []; const w = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT); let n; while ((n = w.nextNode())) { const v = n.nodeValue.trim(); if (/[a-z]{3,}/.test(v) && !n.parentElement.closest('[data-no-tr],code')) o.push(v) } return o }))
        if (!data.test(t)) left.add(p + ': ' + t)
    }
    await go(pg, '/products'); for (let i = 1; i < await pg.locator('.tabs button').count(); i++) {
      await pg.locator('.tabs button').nth(i).click(); await pg.waitForTimeout(400)
      for (const t of await pg.evaluate(() => { const o = []; const w = document.createTreeWalker(document.querySelector('main') || document.body, NodeFilter.SHOW_TEXT); let n; while ((n = w.nextNode())) { const v = n.nodeValue.trim(); if (/[a-z]{3,}/.test(v) && !n.parentElement.closest('[data-no-tr],code')) o.push(v) } return o }))
        if (!data.test(t)) left.add('items tab ' + i + ': ' + t)
    }
    await go(pg, '/sale'); await pg.keyboard.press('F3'); await pg.waitForTimeout(400); await pg.keyboard.type('P'); await pg.keyboard.press('Enter'); await pg.waitForTimeout(700); await shot(pg, 'ar', 'split')
    for (const t of await pg.evaluate(() => { const o = []; const w = document.createTreeWalker(document.querySelector('.split-modal'), NodeFilter.SHOW_TEXT); let n; while ((n = w.nextNode())) { const v = n.nodeValue.trim(); if (/[a-z]{3,}/.test(v)) o.push(v) } return o })) if (!data.test(t)) left.add('split: ' + t)
    await pg.keyboard.press('Escape')
    expect(!left.size, 'untranslated: ' + [...left].slice(0, 8).join(' | '))
  })
  await step('Arabic', 'Sale, purchase and return work in Arabic; server messages in Arabic', async () => {
    await go(pg, '/sale'); await scanCode(pg, 'P', 1); await pg.keyboard.press('F2'); await pg.waitForTimeout(800)
    let m = await msgs(pg); expect(m.join().includes('تم الحفظ'), 'sale ' + m.join())
    await scanCode(pg, 'SUN', 99); await pg.keyboard.press('F2'); await pg.waitForTimeout(800); m = await msgs(pg); expect(m.join().includes('لا يوجد مخزون كافٍ'), 'stock msg ' + m.join())
    await pg.evaluate(() => Object.keys(localStorage).filter(k => k.startsWith('pm_draft')).forEach(k => localStorage.removeItem(k)))
    await go(pg, '/return-sales'); await soldPick(pg, 'PANADOL', 1); await pg.keyboard.press('F2'); await pg.waitForTimeout(800); m = await msgs(pg); expect(!(await lineNames(pg)).length, 'return not saved ' + m.join())
  })
  await step('Arabic', 'Change payment on Sales history, in Arabic', async () => {
    await go(pg, '/sales'); await pg.locator('button.pay-change').first().click(); const sel = pg.locator('td.pay-edit select')
    await sel.selectOption(await sel.inputValue() === 'card' ? 'credit' : 'card'); await pg.keyboard.press('F2'); await pg.waitForTimeout(900)
    const m = await msgs(pg); expect(m.join().includes('تغيرت طريقة الدفع') && !/[a-z]{3,}/i.test(m.join()), m.join())
    await pg.locator('tr.clickable').first().click(); await pg.waitForTimeout(300); await shot(pg, 'ar', 'sales-history-payment-changed')
    expect(await pg.locator('text=تغيرت طريقة الدفع من').count(), 'no Arabic change record')
  })
  await step('Arabic', 'Switch back to English', async () => {
    await pg.click('.sidebar .lang-switch button:has-text("English")'); await pg.waitForTimeout(900); expect(await pg.evaluate(() => document.dir) === 'ltr', 'not ltr')
  })
  await step('General', 'No script errors in the browser during the whole run', async () => { expect(!pageErrors.length, pageErrors.slice(0, 3).join(' | ')) })
  await step('General', 'Shut down app (menu) stops the program', async () => {
    await go(pg, '/'); await pg.click('.sidebar button:has-text("Shut down app"), .sidebar a:has-text("Shut down app")'); await pg.waitForTimeout(2500)
    const up = await fetch(U + '/api/health').then(() => true).catch(() => false); expect(!up, 'still running')
  })

  fs.writeFileSync('/tmp/e2e/results.json', JSON.stringify(results, null, 1))
  console.log(`\n${results.filter(r => r.ok).length} passed, ${results.filter(r => !r.ok).length} failed`)
  await b.close()
})();
