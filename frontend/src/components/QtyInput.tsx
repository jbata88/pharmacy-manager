import { useEffect, useState } from 'react'

/** A whole-number box you can type into freely (clear it, type 25). Arrow keys still work.
 *  The number is passed on as soon as it is valid; on leaving the box an empty or too-small entry goes back to the last valid number. */
export default function QtyInput({ value, onChange, min = 1, max, className = 'qty', autoFocus, ...rest }:
  { value: number; onChange: (n: number) => void; min?: number; max?: number; className?: string; autoFocus?: boolean; 'aria-label'?: string }) {
  const [text, setText] = useState(String(value))
  useEffect(() => { if (Number(text) !== value) setText(String(value)) }, [value]) // eslint-disable-line react-hooks/exhaustive-deps
  const commit = (t: string) => {
    const n = Number(t)
    if (t !== '' && Number.isInteger(n) && n >= min && (max === undefined || n <= max)) onChange(n)
  }
  const step = (d: number) => {
    const n = Math.max(min, (Number(text) || value) + d)
    const v = max !== undefined ? Math.min(max, n) : n
    setText(String(v)); onChange(v)
  }
  return <input {...rest} className={className} type="text" inputMode="numeric" autoComplete="off" value={text} autoFocus={autoFocus}
    onFocus={e => e.target.select()}
    onChange={e => { const t = e.target.value.split(/[.,]/)[0].replace(/[^\d]/g, ''); setText(t); commit(t) }}
    onKeyDown={e => { if (e.key === 'ArrowUp') { e.preventDefault(); step(1) } if (e.key === 'ArrowDown') { e.preventDefault(); step(-1) } }}
    onBlur={() => { const n = Number(text); if (text === '' || n < min || (max !== undefined && n > max)) setText(String(value)) }} />
}
