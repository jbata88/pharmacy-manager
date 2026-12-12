import { useEffect, useState, type Dispatch, type SetStateAction } from 'react'
import { useAuth } from '../auth'

/** Like useState, but kept on this laptop for the signed-in user, so an unsaved invoice stays on its
 *  screen when you move to another screen or the page reloads (like Falcon's open windows).
 *  Saving the invoice empties the fields, which empties the kept copy too. */
export function useDraft<T>(screen: string, field: string, init: T): [T, Dispatch<SetStateAction<T>>] {
  const { user } = useAuth()
  const key = `pm_draft:${user?.id ?? 0}:${screen}:${field}`
  const [value, setValue] = useState<T>(() => {
    try { const s = localStorage.getItem(key); return s !== null ? JSON.parse(s) as T : init } catch { return init }
  })
  useEffect(() => { try { localStorage.setItem(key, JSON.stringify(value)) } catch { /* storage full or blocked */ } }, [key, value])
  return [value, setValue]
}
