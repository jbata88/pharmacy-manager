// English / Arabic switch.
// The screens are written in English. In Arabic mode, a watcher translates every piece of text
// on the page (and placeholders, tooltips and pop-up questions) from the list in ar.ts, and the
// page is laid out right-to-left. Item names and other data are not in the list, so they stay as typed.
import ar from './ar'

export type Lang = 'en' | 'ar'
const KEY = 'pharmacy_lang'

export function getLang(): Lang {
  try { return localStorage.getItem(KEY) === 'ar' ? 'ar' : 'en' } catch { return 'en' }
}

export function setLang(lang: Lang) {
  try { localStorage.setItem(KEY, lang) } catch { /* private mode */ }
  window.location.reload()
}

const norm = (s: string) => s.replace(/\s+/g, ' ').trim()

// Longer pieces first, so "Net Sales" wins over "Sales" inside a sentence.
const fragments = Object.keys(ar).filter(k => k.length >= 8 && /[a-z]/.test(k)).sort((a, b) => b.length - a.length)
const escapeRe = (s: string) => s.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')
const fragmentRe = fragments.length
  ? new RegExp('(^|[^A-Za-z])(' + fragments.map(escapeRe).join('|') + ')(?![A-Za-z])', 'g') : null

// Messages built with names or numbers inside, mostly from the server.
type Rule = [RegExp, (m: RegExpMatchArray) => string | null]
const units = (s: string) => s.replace(/\b[Bb]ox\b/g, 'علبة').replace(/\b[Ss]trip\b/g, 'شريط')
const DAYS: Record<string, string> = { Sun: 'الأحد', Mon: 'الاثنين', Tue: 'الثلاثاء', Wed: 'الأربعاء', Thu: 'الخميس', Fri: 'الجمعة', Sat: 'السبت' }
const trOrNull = (s: string) => { const r = tr(s); return r === s ? null : r }
const rules: Rule[] = [
  [/^(.+): (\d{4}-\d\d-\d\d) to (\d{4}-\d\d-\d\d)$/, m => { const a = trOrNull(m[1]); return a && `${a}: ${m[2]} إلى ${m[3]}` }],
  [/^(.+): Opened (\d+) box\(es\) into strips \(1 box = (\d+) strips\)\.( It can now be sold by the strip\.)?$/,
    m => `${m[1]}: تم فتح ${m[2]} علبة إلى أشرطة (العلبة = ${m[3]} أشرطة).${m[4] ? ' يمكن الآن بيعه بالشريط.' : ''}`],
  [/^Only (\d+) box\(es\) of (.+) in stock$/, m => `يوجد ${m[1]} علبة فقط من ${m[2]} في المخزون`],
  [/^(.+) already has (\d+) strips in a box$/, m => `${m[1]} فيه ${m[2]} أشرطة في العلبة مسبقاً`],
  [/^(.+) is already sold by the strip$/, m => `${m[1]} يباع بالشريط أصلاً`],
  [/^(\d+) box = (\d+) strips$/, m => `${m[1]} علبة = ${m[2]} شريط`],
  [/^· (cash|card|credit)$/, m => `· ${tr(m[1])}`],
  [/^(Sun|Mon|Tue|Wed|Thu|Fri|Sat), (\d+) (Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec) (\d{4})(, [\d:]+)?$/,
    m => `${DAYS[m[1]]}، ${m[2]} ${tr(m[3])} ${m[4]}${m[5] ? '،' + m[5].slice(1) : ''}`],
  [/^(\S+) \(today\)$/, m => `${m[1]} (اليوم)`],
  [/^((box|strip|Box|Strip) [\d.]+)( · (box|strip|Box|Strip) [\d.]+)*$/, m => units(m[0])],
  [/^Suggested order = average daily sales over the last (\d+) days × (\d+) days \+ reorder level − stock, in the smallest unit\. Expired stock is not counted\.$/,
    m => `الطلب المقترح = معدل البيع اليومي خلال آخر ${m[1]} يوم × ${m[2]} يوم + حد إعادة الطلب − المخزون، بالوحدة الصغرى. لا يُحسب المخزون المنتهي.`],
  [/^No sale has "(.+)"\. Only items that were sold can be returned\.$/s, m => `لا توجد عملية بيع لـ "${m[1]}". لا يُقبل إرجاع إلا لصنف تم بيعه.`],
  [/^sold ([\d/]+ [\d:]+) · ([\d.]+) (\S+)( · ([\d.]+) returned before)?$/, m => `بيع ${m[1]} · ${m[2]} ${units(m[3])}${m[4] ? ` · أُرجع منه ${m[5]} سابقاً` : ''}`],
  [/^Payment changed from (.+) to (.+) by (.+) on ([\d/]+ [\d:]+)$/s, m => `تغيرت طريقة الدفع من ${tr(m[1])} إلى ${tr(m[2])} بواسطة ${m[3]} بتاريخ ${m[4]}`],
  [/^Sale #(\d+): payment changed to (.+)\.$/, m => `الفاتورة رقم ${m[1]}: تغيرت طريقة الدفع إلى ${tr(m[2])}.`],
  [/^(.+) has purchases, stock or Falcon history, which must stay in the records and reports\. Deactivate the supplier instead: it will no longer appear when entering purchases\.$/s,
    m => `${m[1]} له مشتريات أو مخزون أو سجل في فالكون، ويجب أن تبقى في السجلات والتقارير. أوقف المورد بدلاً من حذفه: لن يظهر بعدها عند إدخال المشتريات.`],
  [/^The list shows the newest (\d+) of (\d+) sales\. The totals above count all of them\.$/, m => `تعرض القائمة أحدث ${m[1]} من ${m[2]} فاتورة. المجاميع أعلاه تشملها كلها.`],
  [/^(.+) has no price: type it in the Price box$/s, m => `${m[1]} ليس له سعر: اكتبه في خانة السعر`],
  [/^(.+) has no price: ask an admin to set it$/s, m => `${m[1]} ليس له سعر: اطلب من المدير تحديده`],
  [/^receipt #(\d+)$/, m => `إيصال #${m[1]}`],
  [/^Only (\d+) (\S+) of (.+) from receipt #(\d+) can be returned$/s, m => `يمكن إرجاع ${m[1]} ${units(m[2])} فقط من ${m[3]} من الإيصال #${m[4]}`],
  [/^(.+) from receipt #(\d+) was already returned$/s, m => `${m[1]} من الإيصال #${m[2]} أُرجع بالكامل مسبقاً`],
  [/^(.+): choose the sale it was sold in$/s, m => `${m[1]}: اختر عملية البيع التي بيع فيها`],
  [/^only (\d+) (\S+) of (.+) from sale #(\d+) can still be returned$/s, m => `يمكن إرجاع ${m[1]} ${units(m[2])} فقط من ${m[3]} من الإيصال #${m[4]}`],
  [/^(.+) is not in sale #(\d+)$/s, m => `${m[1]} غير موجود في الإيصال #${m[2]}`],
  [/^Items from this sale were returned \(Return Sales\), so it cannot be voided$/, () => 'أُرجعت أصناف من هذا البيع (مرتجع مبيعات)، لذلك لا يمكن إلغاؤه'],
  [/^Order list: (.+)$/s, m => `قائمة الطلبية: ${m[1]}`],
  [/^(\d+) of (\d+) items$/, m => `${m[1]} من ${m[2]} صنف`],
  [/^(\d+) items$/, m => `${m[1]} صنف`],
  [/^([\d.]+) (box|strip|Box|Strip)$/, m => `${m[1]} ${units(m[2])}`],
  [/^\((\d+) items\)$/, m => `(${m[1]} صنف)`],
  [/^(\d+) items, (\d+) dealers$/, m => `${m[1]} صنف، ${m[2]} مورد`],
  [/^Order finished \((\d+) items\)\.$/, m => `انتهت الطلبية (${m[1]} صنف).`],
  [/^Current Working Date is (\S+)$/, m => `تاريخ العمل الحالي ${m[1]}`],
  [/^(\d+) invoices?$/, m => `${m[1]} فاتورة`],
  [/^Falcon (Sales Voucher|Purchase Voucher|Return Sales Voucher|Return Purchase Voucher|IN VOUCHER|OUT VOUCHER)$/, m => `فالكون - ${tr(m[1])}`],
  [/^latest (\d+) of (\d+) lines$/, m => `آخر ${m[1]} من ${m[2]} سطر`],
  [/^(\d+) lines$/, m => `${m[1]} سطر`],
  [/^Falcon user (.+)$/, m => `مستخدم فالكون ${m[1]}`],
  [/^Falcon profit is ESTIMATED: each Falcon sale is costed at the item's last Falcon purchase price before the sale \(before tax, bonus lowers it\); (\d+) lines used the item's current cost because it had no earlier Falcon purchase; (\d+) lines had no cost at all and are left out\.$/,
    m => `ربح فالكون تقديري: كل بيع في فالكون محسوب بآخر سعر شراء للصنف في فالكون قبل البيع (قبل الضريبة، والبونص يخفضه)؛ ${m[1]} سطراً استخدمت الكلفة الحالية للصنف لعدم وجود شراء سابق في فالكون؛ ${m[2]} سطراً بلا كلفة ولم تُحسب.`],
  [/^Line (\d+): (.*)$/s, m => `السطر ${m[1]}: ${tr(m[2])}`],
  [/^Not enough stock of (.+?)( with expiry ([\d/]+))?: (\S+) (\S+) (in stock|left that is not expired), (\S+) needed$/s,
    m => `لا يوجد مخزون كافٍ من ${m[1]}${m[3] ? ` بتاريخ انتهاء ${m[3]}` : ''}: المتوفر ${m[4]} ${units(m[5])}، والمطلوب ${m[7]}`],
  [/^The day (\S+) is closed\. An admin can reopen it from Close day\.$/, m => `اليوم ${m[1]} مغلق. يستطيع المدير إعادة فتحه من إغلاق اليوم.`],
  [/^The year (\d+) is closed\. An admin can reopen it from Close year\.$/, m => `السنة ${m[1]} مغلقة. يستطيع المدير إعادة فتحها من إغلاق السنة.`],
  [/^The year (\d+) is closed\. Reopen the year first\.$/, m => `السنة ${m[1]} مغلقة. أعد فتح السنة أولاً.`],
  [/^The year (\d+) is closed; this invoice date cannot be used\.$/, m => `السنة ${m[1]} مغلقة؛ لا يمكن استخدام تاريخ الفاتورة هذا.`],
  [/^(\S+) is already closed$/, m => `${m[1]} مغلق مسبقاً`],
  [/^(\S+) is not closed$/, m => `${m[1]} غير مغلق`],
  [/^Wrong password for (.+)$/, m => `كلمة مرور خاطئة للمستخدم ${m[1]}`],
  [/^(.+) is already expired \((.+)\)$/, m => `${m[1]} منتهي الصلاحية (${m[2]})`],
  [/^(.+) is inactive$/, m => `${m[1]} غير فعال`],
  [/^(.+) still has (\S+) (\S+) in stock\. Remove the stock first \(OUT voucher or write-off\), then delete it\.$/s,
    m => `${m[1]} لا يزال لديه ${m[2]} ${units(m[3])} في المخزون. أخرج المخزون أولاً (سند إخراج أو إتلاف) ثم احذفه.`],
  [/^A supplier called (.+) already exists$/, m => `يوجد مورد باسم ${m[1]} مسبقاً`],
  [/^(.+) has (\d+) purchase invoice\(s\), which must stay in the records and reports\. Deactivate the supplier instead: it will no longer appear when entering purchases\.$/s,
    m => `${m[1]} لديه ${m[2]} فاتورة مشتريات يجب أن تبقى في السجلات والتقارير. أوقف المورد بدلاً من ذلك: لن يظهر عند إدخال المشتريات.`],
  [/^Invoice (.+) from this supplier was already entered on (\S+) \(purchase #(\d+)\)$/,
    m => `الفاتورة ${m[1]} من هذا المورد أُدخلت مسبقاً بتاريخ ${m[2]} (مشتريات رقم ${m[3]})`],
  [/^Barcode (.+) already belongs to another product$/, m => `الباركود ${m[1]} يخص صنفاً آخر`],
  [/^Batch (.+) would go below zero$/, m => `التشغيلة ${m[1]} ستصبح أقل من صفر`],
  [/^Only (\S+) in this batch$/, m => `يوجد ${m[1]} فقط في هذه التشغيلة`],
  [/^Payment method must be one of: (.+)$/, m => `يجب أن تكون طريقة الدفع إحدى: ${m[1]}`],
  [/^Unit '(.+)' is used in past invoices and cannot be removed$/, m => `الوحدة '${m[1]}' مستخدمة في فواتير سابقة ولا يمكن حذفها`],
  [/^Unit '(.+)' is used in past invoices; its size cannot change$/, m => `الوحدة '${m[1]}' مستخدمة في فواتير سابقة؛ لا يمكن تغيير حجمها`],
  [/^Stock is counted in '(.+)', so it must stay the unit with size 1$/, m => `المخزون محسوب بـ '${m[1]}'، لذا يجب أن تبقى الوحدة بحجم 1`],
  [/^Backup failed: (.+)$/s, m => `فشل النسخ الاحتياطي: ${m[1]}`],
  [/^Cannot write to (.+): (.+)\. Is the drive plugged in\?$/s, m => `تعذرت الكتابة إلى ${m[1]}: ${m[2]}. هل الفلاشة موصولة؟`],
  [/^Could not copy to (.+): (.+)$/s, m => `تعذر النسخ إلى ${m[1]}: ${m[2]}`],
  [/^Close these days first \(Close day screen\): (.+)$/s, m => `أغلق هذه الأيام أولاً (شاشة إغلاق اليوم): ${m[1]}`],
  [/^(\d+) can be closed after its last day ends: close 31 December (\d+) first\.$/, m => `يمكن إغلاق ${m[1]} بعد انتهاء آخر يوم فيها: أغلق 31 كانون الأول ${m[2]} أولاً.`],
  [/^This file could not be read as Excel or CSV: (.+)$/s, m => `تعذرت قراءة هذا الملف كـ Excel أو CSV: ${m[1]}`],
  [/^Type (.+) to confirm$/, m => `اكتب ${m[1]} للتأكيد`],
  [/^(Voided sales|Return sales|Purchases|Return purchases) \((\d+)\)$/, m => `${tr(m[1])} (${m[2]})`],
  [/^Already expired \((\d+) batches\)$/, m => `منتهي الصلاحية (${m[1]} تشغيلة)`],
  [/^Expiring in (\S+) days \((\d+) batches\)$/, m => `ينتهي خلال ${m[1]} يوم (${m[2]} تشغيلة)`],
  [/^All write-offs (\S+) to (\S+)$/, m => `كل الإتلافات من ${m[1]} إلى ${m[2]}`],
  [/^Items to reorder \((\d+)\)$/, m => `أصناف لإعادة الطلب (${m[1]})`],
  [/^Sold, last (\d+) days$/, m => `المباع، آخر ${m[1]} يوم`],
  [/^Suggested order \(covers (\d+) days\)$/, m => `الطلب المقترح (يغطي ${m[1]} يوم)`],
  [/^Top (\d+) by sales$/, m => `أعلى ${m[1]} حسب المبيعات`],
  [/^Top (\d+) by gross profit$/, m => `أعلى ${m[1]} حسب الربح الإجمالي`],
  [/^Price changes \((\d+)\)$/, m => `تغييرات الأسعار (${m[1]})`],
  [/^Items bought from more than one supplier \((\d+)\)$/, m => `أصناف اشتُريت من أكثر من مورد (${m[1]})`],
  [/^In stock, sold (.+) in the last (\d+) days \((\d+) items\)$/, m => `في المخزون، بيع منها ${m[1].replace('nothing', 'لا شيء').replace(' or less', ' أو أقل')} خلال آخر ${m[2]} يوم (${m[3]} صنف)`],
]

const cache = new Map<string, string | null>()

/** Translate one piece of text; returns it unchanged when there is no Arabic for it. */
export function tr(text: string): string {
  if (!text) return text
  const key = norm(text)
  if (!key || !/[A-Za-z]/.test(key)) return text
  let hit = cache.get(key)
  if (hit === undefined) {
    hit = ar[key] ?? null
    if (hit == null) {
      for (const [re, f] of rules) { const m = key.match(re); if (m) { hit = f(m); if (hit != null) break } }
    }
    if (hit == null && fragmentRe && key.length >= 8) {
      const out = key.replace(fragmentRe, (_all, pre: string, frag: string) => pre + ar[frag])
      if (out !== key) hit = units(out)
    }
    cache.set(key, hit)
  }
  if (hit == null) return text
  const lead = text.match(/^\s*/)![0], trail = text.match(/\s*$/)![0]
  return lead + hit + trail
}

/** For text that never reaches the page as-is (CSV headers, file names): Arabic when Arabic is on. */
export function t(text: string): string { return getLang() === 'ar' ? tr(text) : text }

const ATTRS = ['placeholder', 'title', 'aria-label']
const SKIP = new Set(['SCRIPT', 'STYLE', 'TEXTAREA', 'CODE', 'PRE'])

function translateNode(node: Node) {
  if (node.nodeType === Node.TEXT_NODE) {
    const p = node.parentElement
    if (!p || SKIP.has(p.tagName) || p.closest('[data-no-tr]')) return
    const v = node.nodeValue || ''
    const n = tr(v)
    if (n !== v) node.nodeValue = n
    return
  }
  if (node.nodeType !== Node.ELEMENT_NODE) return
  const el = node as Element
  if (SKIP.has(el.tagName) || el.hasAttribute('data-no-tr')) return
  for (const a of ATTRS) {
    const v = el.getAttribute(a)
    if (v) { const n = tr(v); if (n !== v) el.setAttribute(a, n) }
  }
  if (el instanceof HTMLInputElement && (el.type === 'button' || el.type === 'submit') && el.value) {
    const n = tr(el.value); if (n !== el.value) el.value = n
  }
  for (let c = el.firstChild; c; c = c.nextSibling) translateNode(c)
}

/** Call once before the app starts. Does nothing in English. */
export function startI18n() {
  const lang = getLang()
  document.documentElement.lang = lang
  document.documentElement.dir = lang === 'ar' ? 'rtl' : 'ltr'
  if (lang !== 'ar') return
  document.title = tr(document.title)
  const nativeConfirm = window.confirm.bind(window), nativeAlert = window.alert.bind(window), nativePrompt = window.prompt.bind(window)
  const trMsg = (m?: unknown) => (m == null ? '' : String(m).split('\n').map(tr).join('\n'))
  window.confirm = (m?: string) => nativeConfirm(trMsg(m))
  window.alert = (m?: unknown) => nativeAlert(trMsg(m))
  window.prompt = (m?: string, d?: string) => nativePrompt(trMsg(m), d)
  const obs = new MutationObserver(list => {
    for (const r of list) {
      if (r.type === 'characterData') translateNode(r.target)
      else if (r.type === 'attributes') translateNode(r.target)
      else r.addedNodes.forEach(translateNode)
    }
  })
  obs.observe(document.body, { subtree: true, childList: true, characterData: true, attributes: true, attributeFilter: ATTRS })
  translateNode(document.body)
}
