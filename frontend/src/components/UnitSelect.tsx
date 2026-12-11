/** Units are Box or Strip. An older product with another unit name keeps it until changed. */
export const UNITS = ['box', 'strip']

export default function UnitSelect({ value, onChange, className }: { value: string; onChange: (v: string) => void; className?: string }) {
  const opts = value && !UNITS.includes(value) ? [...UNITS, value] : UNITS
  return (
    <select className={className} value={value || 'box'} onChange={e => onChange(e.target.value)}>
      {opts.map(u => <option key={u} value={u}>{u.charAt(0).toUpperCase() + u.slice(1)}</option>)}
    </select>
  )
}
