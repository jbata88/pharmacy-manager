import { useEffect, useState, type Dispatch, type SetStateAction } from 'react'
import { api, ApiError, type Product } from '../api'
import { useAuth } from '../auth'

/** Like useState, but kept on this laptop for the signed-in user, so an unsaved invoice stays on its
 *  screen when you move to another screen or the page reloads (like Falcon's open windows).
 *  Saving the invoice empties the fields, which empties the kept copy too.
 *  The key carries data_id, which changes when all data is cleared: item numbers start again then, so entries kept
 *  from before (practice sales) must not come back pointing at other items. */
export function useDraft<T>(screen: string, field: string, init: T): [T, Dispatch<SetStateAction<T>>] {
  const { user } = useAuth()
  const key = `pm_draft:${user?.id ?? 0}:${user?.data_id ? user.data_id + ':' : ''}${screen}:${field}`
  const [value, setValue] = useState<T>(() => {
    try { const s = localStorage.getItem(key); return s !== null ? JSON.parse(s) as T : init } catch { return init }
  })
  useEffect(() => { try { localStorage.setItem(key, JSON.stringify(value)) } catch { /* storage full or blocked */ } }, [key, value])
  return [value, setValue]
}

/** Forget every unsaved entry kept on this laptop (used when a screen cannot open because of one). */
export function clearDrafts() {
  try { Object.keys(localStorage).filter(k => k.startsWith('pm_draft:')).forEach(k => localStorage.removeItem(k)) } catch { /* ignore */ }
}

type Kept = { product: Product; unitId: number }
export const GONE_MSG = 'Unsaved lines were removed because their items are no longer in the system.'

/** Kept lines: fetch each item again so stock and prices are current. Returns a function that updates the lines by item
 *  (lines may have been added or deleted meanwhile): a line whose item is gone, or whose number now belongs to another
 *  item, is dropped; a line whose unit no longer exists falls back to the item's largest unit. */
export async function refreshKept<L extends Kept>(lines: L[]): Promise<{ apply: (ls: L[]) => L[]; dropped: boolean }> {
  const fresh = new Map<number, Product | null>()
  await Promise.all([...new Set(lines.map(l => l.product.id))].map(async id => {
    try { fresh.set(id, await api<Product>(`/products/${id}`)) } catch (x) { if (x instanceof ApiError && x.status === 404) fresh.set(id, null) }
  }))
  const same = (a: Product, b: Product) => a.name === b.name || a.barcodes.some(c => b.barcodes.includes(c))
  const one = (l: L): L | null => {
    const p = fresh.get(l.product.id)
    if (p === undefined) return l  // could not be fetched now: leave the line as it was
    if (p === null || !same(l.product, p) || !p.units.length) return null
    return { ...l, product: p, unitId: p.units.some(u => u.id === l.unitId) ? l.unitId : p.units[p.units.length - 1].id! }
  }
  return { apply: ls => ls.map(one).filter((l): l is L => l !== null), dropped: lines.some(l => one(l) === null) }
}
