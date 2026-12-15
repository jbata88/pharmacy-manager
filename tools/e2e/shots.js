// Guide screenshots in one language, on the data left by run.js.  node shots.js en|ar
const { chromium } = require('playwright');
const lang = process.argv[2] || 'en';
const U = 'http://localhost:8766';
const OUT = `/tmp/e2e/guide/${lang}`; require('fs').mkdirSync(OUT, { recursive: true });
;(async () => {
  const b = await chromium.launch();
  const ctx = await b.newContext({ viewport: { width: 1366, height: 820 }, deviceScaleFactor: 2 }); ctx.setDefaultTimeout(6000)
  await ctx.addInitScript(l => localStorage.setItem('pharmacy_lang', l), lang)
  const pg = await ctx.newPage(); pg.on('dialog', d => d.dismiss())
  const shot = async (name, full) => { await pg.waitForTimeout(500); await pg.screenshot({ path: `${OUT}/${name}.png`, fullPage: !!full }) }
  const go = async p => { await pg.goto(U + p); await pg.waitForTimeout(800) }
  const clearDrafts = () => pg.evaluate(() => Object.keys(localStorage).filter(k => k.startsWith('pm_draft')).forEach(k => localStorage.removeItem(k)))
  const scan = async (c, q) => { await pg.locator('tr.entry input.code').focus(); await pg.keyboard.type(c); await pg.keyboard.press('Enter'); await pg.waitForTimeout(500); if (q) { await pg.keyboard.press('Control+A'); await pg.keyboard.type(String(q)); await pg.keyboard.press('Enter') } }
  await go('/'); await shot('login')
  await pg.locator('input').nth(0).fill('admin'); await pg.locator('input[type=password]').fill('admin123'); await pg.click('button.primary'); await pg.waitForTimeout(900)
  await shot('dashboard')
  // menu open on a category
  await pg.locator('.nav-cat-head').nth(1).click(); await shot('menu')
  await clearDrafts()
  await go('/sale'); await scan('P', 2); await scan('V', 1); await pg.locator('tr.entry input.code').focus(); await pg.keyboard.type('neuro'); await pg.keyboard.press('Enter'); await pg.waitForTimeout(700); await shot('sale-search')
  await pg.keyboard.press('Enter'); await pg.waitForTimeout(300); await pg.keyboard.press('Enter')
  await pg.locator('.f-footer input').nth(2).fill('20').catch(() => {}); await shot('sale')
  await clearDrafts()
  await go('/purchases'); await pg.locator('.f-row input.f-short').first().fill('1'); await pg.keyboard.press('Tab'); await pg.locator('input[placeholder]').nth(0).fill('G-2002').catch(() => {})
  await scan('AUG', 5); await pg.keyboard.press('Control+A'); await pg.keyboard.type('1'); await pg.keyboard.press('Enter'); await pg.keyboard.type('01092028'); await pg.keyboard.press('Enter')
  await scan('SUN', 3); await pg.keyboard.press('Enter'); await pg.keyboard.type('01042028'); await pg.keyboard.press('Enter'); await shot('purchase')
  await clearDrafts()
  await go('/purchases'); await scan('01062911000000111728053110LOT9'); await pg.waitForTimeout(500); await shot('purchase-qr'); await clearDrafts()
  await go('/return-sales'); await pg.locator('tr.entry input.sold-search').focus(); await pg.keyboard.type('PANADOL'); await pg.waitForTimeout(900); await shot('return-sales-search')
  await pg.keyboard.press('Enter'); await pg.waitForTimeout(700); await pg.locator('tr.entry input.sold-search').focus(); await pg.keyboard.type('NEUROFEN'); await pg.waitForTimeout(900); await pg.keyboard.press('Enter'); await pg.waitForTimeout(700); await shot('return-sales'); await clearDrafts()
  await go('/return-purchase'); await pg.locator('.f-row input.f-short').first().fill('1'); await pg.keyboard.press('Tab'); await scan('N', 1); await shot('return-purchase'); await clearDrafts()
  await go('/voucher'); await scan('N', 1); await shot('voucher'); await clearDrafts()
  await go('/sales'); await pg.locator('.row button, .filters button').filter({ hasText: lang === 'ar' ? 'اليوم' : 'Today' }).first().click().catch(() => {}); await pg.waitForTimeout(600); await shot('sales-history')
  await go('/products'); await pg.locator('table.fgrid thead th').nth(1).click(); await pg.waitForTimeout(300); await shot('item-list')
  const tab = i => pg.locator('.tabs button').nth(i)
  await tab(1).click(); await pg.waitForTimeout(500); await shot('item-add', true)
  await tab(2).click(); await pg.waitForTimeout(400); await pg.keyboard.type('V'); await pg.keyboard.press('Enter'); await pg.waitForTimeout(700); await shot('item-change')
  await tab(4).click(); await pg.waitForTimeout(800); await shot('item-prices')
  await go('/item-inquiry'); await pg.locator('main input').first().fill('P'); await pg.keyboard.press('Enter'); await pg.waitForTimeout(900); await shot('item-inquiry')
  await go('/suggested-order'); await pg.locator('button.primary').first().click(); await pg.waitForTimeout(900); await shot('suggested-order')
  await go('/order-prep'); await pg.locator('.f-row input.f-short').first().fill('1'); await pg.keyboard.press('Enter'); await pg.waitForTimeout(900)
  { const rows = pg.locator('table.order-items tbody tr'); const nm = await rows.locator('td:nth-child(2)').allInnerTexts()
    await rows.nth(nm.findIndex(n => n.includes('PANADOL'))).locator('input.order-qty').fill('10'); const sb = rows.nth(nm.findIndex(n => n.includes('SUNBLOCK'))); await sb.locator('input.order-qty').fill('6'); await sb.locator('input.order-bonus').fill('1'); await sb.locator('input.order-cost').fill('5.750') }
  await pg.locator('.f-row input.f-short').first().fill('2'); await pg.keyboard.press('Enter'); await pg.waitForTimeout(900); await pg.locator('table.order-items tbody tr input.order-qty').first().fill('2')
  await pg.waitForTimeout(400); await shot('order-prep', true); await clearDrafts()
  await go('/stock'); await pg.locator('input.with-icon').first().fill(lang === 'ar' ? 'pana' : 'pana'); await pg.waitForTimeout(500); await shot('stock')
  await go('/suppliers'); await shot('dealers')
  await go('/tally'); await shot('tally')
  await go('/close-day'); await shot('close-day', true)
  await go('/daily-transactions'); await pg.locator('button.primary').first().click(); await pg.waitForTimeout(900); await shot('daily-transactions')
  await go('/daily-inquiry'); await pg.locator('button.primary').first().click(); await pg.waitForTimeout(900); await shot('daily-inquiry')
  await go('/sales-profit'); await pg.locator('button.primary').first().click(); await pg.waitForTimeout(900); await shot('sales-profit')
  await go('/sales-cost'); await pg.locator('button.primary').first().click(); await pg.waitForTimeout(900); await shot('sales-cost')
  await go('/reports'); await shot('reports')
  await pg.locator('.report-list button').first().click(); await pg.waitForTimeout(400); await pg.locator('button.primary').first().click().catch(() => {}); await pg.waitForTimeout(800); await shot('report')
  await go('/users'); await shot('users')
  await go('/backup'); await shot('backup', true)
  await go('/close-year'); await shot('close-year')
  await clearDrafts(); await b.close()
})();
