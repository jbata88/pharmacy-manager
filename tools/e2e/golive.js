// Extra scenarios from the check before go-live. Run after run.js, on the same data (start the app again first).
const { chromium } = require('playwright');
const U = process.env.APP || 'http://localhost:8766';
let ok = 0, bad = 0;
const expect = (c, m) => { if (!c) throw new Error(m) }
const step = async (name, fn) => { try { await fn(); ok++; console.log('PASS', name) } catch (e) { bad++; console.log('FAIL', name, String(e.message || e).split('\n')[0]) } }
const F = (pg, label) => pg.locator(`xpath=//label[contains(@class,"f-field")][span[normalize-space()="${label}"]]//*[self::input or self::select]`).first()
const AUTO_YES = () => { new MutationObserver(() => { const y = document.querySelector('.confirm-yes'); if (y) setTimeout(() => y.isConnected && y.click(), 30) }).observe(document, { childList: true, subtree: true }) }
;(async () => {
  const b = await chromium.launch(); const ctx = await b.newContext({ viewport: { width: 1440, height: 900 } }); await ctx.addInitScript(AUTO_YES); ctx.setDefaultTimeout(5000)
  const pg = await ctx.newPage(); pg.on('dialog', d => d.accept())
  const go = async p => { await pg.goto(U + p); await pg.waitForTimeout(600) }
  const msgs = async () => (await pg.locator('.ok, .error').allInnerTexts()).join(' | ')
  const lines = () => pg.locator('table.fgrid tbody tr.line').count()
  const api = (path, body, method) => pg.evaluate(async ([p, body, method]) => { const r = await fetch('/api' + p, { method: method || (body ? 'POST' : 'GET'), headers: { 'Content-Type': 'application/json', Authorization: 'Bearer ' + sessionStorage.getItem('pharmacy_token') }, body: body ? JSON.stringify(body) : undefined }); return { status: r.status, body: await r.json().catch(() => null) } }, [path, body, method])
  const draft = (screen, field, v) => pg.evaluate(async ([s, f, v]) => { const r = await fetch('/api/auth/me', { headers: { Authorization: 'Bearer ' + sessionStorage.getItem('pharmacy_token') } }); const u = await r.json(); localStorage.setItem(`pm_draft:${u.id}:${u.data_id ? u.data_id + ':' : ''}${s}:${f}`, JSON.stringify(v)) }, [screen, field, v])
  const clear = () => pg.evaluate(() => Object.keys(localStorage).filter(k => k.startsWith('pm_draft')).forEach(k => localStorage.removeItem(k)))
  const scan = async c => { await pg.locator('tr.entry input.code').focus(); await pg.keyboard.type(c); await pg.keyboard.press('Enter'); await pg.waitForTimeout(500) }
  await go('/'); await pg.getByLabel('Username').fill('admin'); await pg.getByLabel('Password').fill('admin123'); await pg.click('button:has-text("Sign in")'); await pg.waitForTimeout(800)
  const today = await pg.evaluate(() => { const d = new Date(); return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}` })
  const mk = async (name, code, units, extra = {}) => (await api('/products', { name, base_unit_name: units[0].name, units, barcodes: [code], tax_rate_bp: 0, ...extra })).body
  const tag = String(Date.now()).slice(-6)
  const two = await mk('TWOUNIT ' + tag, 'TU' + tag, [{ name: 'strip', factor: 1, sell_price_fils: 500 }, { name: 'box', factor: 3, sell_price_fils: 1500 }], { cost_price_fils: 200 })
  const free = await mk('NOPRICE ' + tag, 'NP' + tag, [{ name: 'box', factor: 1, sell_price_fils: 0 }])
  for (const p of [two, free]) await api('/stock/opening', { product_id: p.id, batch_no: '', expiry_date: '2029-01-01', base_qty: 50, cost_per_base_fils: 200 })

  await step('Kept lines of another item or a missing unit do not break the screens', async () => {
    for (const [path, scr] of [['/sale', 'sale'], ['/purchases', 'purchase'], ['/return-purchase', 'purchase_return'], ['/voucher', 'voucher']]) {
      const l = (p, unitId) => ({ product: p, unitId, qty: 1, bonus: 0, discount: '', cost: '1', batch: '', expiry: '', price: '', disc: '', batchId: 999999, batches: [] })
      const oldUnit = { ...two, units: [...two.units, { id: 999999, name: 'box', factor: 9, sell_price_fils: 1 }] }
      await draft(scr, 'lines', [l({ ...two, name: 'PRACTICE ITEM', barcodes: ['zz'] }, two.units[0].id), l(oldUnit, 999999), l({ ...two, id: 99999999 }, two.units[0].id)])
      await go(path); await pg.waitForTimeout(400)
      expect(await lines() === 1, `${path}: ${await lines()} lines`); expect((await msgs()).includes('no longer in the system'), path + ' no message ' + await msgs()); await clear()
    }
  })
  await step('A screen that cannot be drawn offers a way out', async () => {
    await draft('sale', 'lines', [{ broken: 1 }]); await go('/sale'); expect(await pg.locator('text=This screen could not be shown').count(), 'no message')
    await pg.click('button:has-text("Clear unsaved entries")'); await pg.waitForTimeout(900); expect(await pg.locator('tr.entry').count() === 1, 'sale not back')
  })
  await step('Purchase date starts on today, and is today again after a save', async () => {
    await draft('purchase', 'invDate', '2026-12-01'); await draft('purchase', 'lines', []); await go('/purchases')
    const date = () => pg.locator('.f-date input').inputValue()
    expect(await date() === today, 'stale date ' + await date())
    await F(pg, 'Dealer No').fill('1'); await pg.keyboard.press('Tab'); await scan('TU' + tag); await pg.locator('input.exp').first().fill('012029'); await pg.locator('input.exp').first().blur()
    const cost = pg.locator('tr.line td:nth-child(9) input'); expect(await cost.inputValue() === '0.600', 'box cost ' + await cost.inputValue())
    await pg.locator('tr.line select').first().selectOption(String(two.units.find(u => u.name === 'strip').id)); expect(await cost.inputValue() === '0.200', 'strip cost ' + await cost.inputValue())
    await F(pg, 'Payment Method').selectOption('cash'); await pg.locator('.f-date input').fill(today.slice(0, 5) === '2027-' ? '2027-01-01' : '2026-12-30')
    await pg.keyboard.press('F2'); await pg.waitForTimeout(900)
    expect((await msgs()).includes('saved'), await msgs()); expect(await date() === today, 'date kept'); expect(await F(pg, 'Payment Method').inputValue() === 'credit', 'payment kept')
  })
  await step('Save pressed twice while the first is on its way saves once', async () => {
    await clear(); await go('/sale'); const n = (await api('/sales/totals')).body.count
    await pg.route('**/api/sales', async r => { if (r.request().method() === 'POST') await new Promise(x => setTimeout(x, 900)); await r.continue() })
    await scan('TU' + tag); await pg.keyboard.press('F2'); await pg.waitForTimeout(250); await pg.keyboard.press('F2'); await pg.waitForTimeout(2200); await pg.unroute('**/api/sales')
    expect((await api('/sales/totals')).body.count === n + 1, 'saved ' + ((await api('/sales/totals')).body.count - n))
  })
  await step('An item with no price is marked; a discount never lands on a free line', async () => {
    await clear(); await go('/sale'); await scan('TU' + tag); await scan('NP' + tag); expect((await msgs()).includes('has no price'), await msgs()); expect(await pg.locator('tr.line .tag:has-text("no price")').count() === 1, 'no tag')
    await F(pg, 'Discount').fill('0.101'); await pg.keyboard.press('F2'); await pg.waitForTimeout(900); expect((await msgs()).includes('saved: 1.399'), await msgs())
  })
  await step('A QR code scanned into the Qty box keeps its batch letters', async () => {
    const gtin = '0' + ('6291' + tag + '012').slice(0, 13); const qr = '01' + gtin + '17290131' + '10AB7X'
    await mk('QRITEM ' + tag, gtin.slice(1), [{ name: 'box', factor: 1, sell_price_fils: 900 }]); await clear(); await go('/purchases'); await scan('TU' + tag)
    await pg.locator('tr.line [data-nav]').first().focus(); await pg.keyboard.type(qr); await pg.keyboard.press('Enter'); await pg.waitForTimeout(700)
    expect(await lines() === 2, 'lines ' + await lines()); expect(await pg.locator('tr.line').nth(1).locator('td:nth-child(7) input').inputValue() === 'AB7X', 'batch'); await clear()
  })
  await step('Suppliers: a refused save keeps what was typed; delete and deactivate both offered', async () => {
    await go('/suppliers'); await pg.getByLabel('Dealer No').fill('1'); await pg.getByLabel('Name', { exact: true }).fill('NEW ONE ' + tag); await pg.keyboard.press('F2'); await pg.waitForTimeout(600)
    expect((await msgs()).includes('already used'), await msgs()); expect(await pg.getByLabel('Name', { exact: true }).inputValue() === 'NEW ONE ' + tag, 'cleared')
    await pg.getByLabel('Dealer No').fill(''); await pg.keyboard.press('F2'); await pg.waitForTimeout(600); const row = pg.locator(`tr:has-text("NEW ONE ${tag}")`)
    expect(await row.locator('button:has-text("deactivate")').count() === 1 && await row.locator('button:has-text("delete")').count() === 1, 'buttons')
  })
  await step('Item card: Dealer No is the dealer number; a code with a space stays whole', async () => {
    const s = (await api('/suppliers', { code: '3' + tag, name: 'DEALER ' + tag, phone: '', notes: '', active: true })).body
    const p = await mk('SPACED ' + tag, 'S' + tag, [{ name: 'box', factor: 1, sell_price_fils: 100 }], { barcodes: ['S' + tag, 'A ' + tag] })
    await go(`/products?tab=change&id=${p.id}`); await F(pg, 'Dealer No').fill('3' + tag); await pg.keyboard.press('Tab'); await F(pg, 'Alternate Code').fill(`A ${tag}, B${tag} C${tag}`); await pg.keyboard.press('F2'); await pg.waitForTimeout(700)
    const q = (await api('/products/' + p.id)).body; expect(q.supplier_id === s.id, 'dealer ' + q.supplier_id); expect(q.barcodes.join() === `S${tag},A ${tag},B${tag},C${tag}`, q.barcodes.join())
  })
  await step('Sales history totals come from all sales', async () => { await go('/sales'); await pg.waitForTimeout(400); const t = (await api(`/sales/totals?date_from=${today}&date_to=${today}`)).body; expect(await pg.locator(`text=${t.count} sales`).count(), 'count') })
  await step('App not running: a clear message, entries kept', async () => {
    await clear(); await go('/sale'); await scan('TU' + tag); await pg.route('**/api/sales', r => r.request().method() === 'POST' ? r.abort() : r.continue()); await pg.keyboard.press('F2'); await pg.waitForTimeout(600); await pg.unroute('**/api/sales')
    expect((await msgs()).includes('not answering'), await msgs()); expect(await lines() === 1, 'line lost'); await clear()
  })
  await step('Every report opens without an error', async () => {
    await go('/reports'); const n = await pg.locator('.report-list button').count(); const errs = []
    for (let i = 0; i < n; i++) { await go('/reports'); await pg.locator('.report-list button').nth(i).click(); await pg.waitForTimeout(300); const s = pg.locator('button.primary:has-text("Show")'); if (await s.count()) { await s.click(); await pg.waitForTimeout(400) } const e = await pg.locator('.error').allInnerTexts(); if (e.length) errs.push(e.join()) }
    expect(!errs.length && n >= 13, n + ' ' + [...new Set(errs)].join(' | '))
  })
  console.log(`\n${ok} passed, ${bad} failed`); await b.close()
})()
