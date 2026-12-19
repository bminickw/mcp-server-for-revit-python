import { Link } from 'react-router-dom'
import type { SpoolSummary } from '../api/types'
import { fmtDate, inchesToFtIn, kindIcon } from '../lib/format'
import { Empty, PriorityTag, Progress, SpoolStatusBadge } from './ui'

export default function SpoolTable({ spools, showPackage = true, selectable, selected, onToggle }: {
  spools: SpoolSummary[]; showPackage?: boolean; selectable?: boolean; selected?: Set<string>; onToggle?: (id: string) => void
}) {
  if (spools.length === 0) return <Empty>No spools</Empty>
  return (
    <table className="data">
      <thead>
        <tr>
          {selectable && <th></th>}
          <th>Spool</th>{showPackage && <th>Package</th>}<th>Service</th><th>Material</th><th>Stage</th><th>Status</th><th>Due</th><th>Items</th><th>Jts</th><th>Length</th><th>Hrs est/act</th><th className="w-28">%</th>
        </tr>
      </thead>
      <tbody>
        {spools.map((s) => (
          <tr key={s.id}>
            {selectable && <td><input type="checkbox" checked={selected?.has(s.id) ?? false} onChange={() => onToggle?.(s.id)} /></td>}
            <td>
              <Link to={`/spools/${s.id}`} className="mono text-brand-2 hover:underline whitespace-nowrap">{s.name}</Link>
              <PriorityTag priority={s.priority} />
            </td>
            {showPackage && <td className="mono text-xs"><Link to={`/packages/${s.package_id}`} className="hover:underline">{s.package_name}</Link><div className="text-vellum-mute">{s.project_job_code}</div></td>}
            <td className="mono text-xs">{s.service ?? '—'}</td>
            <td className="mono text-xs">{s.material_type_code ?? <span className="text-warn">unassigned</span>}</td>
            <td className="text-xs whitespace-nowrap">{s.current_stage_name ? <><span className="text-brand-2 mr-1">{s.current_stage_kind && kindIcon[s.current_stage_kind]}</span>{s.current_stage_name}</> : '—'}</td>
            <td><SpoolStatusBadge status={s.status} /></td>
            <td className="text-xs whitespace-nowrap">{fmtDate(s.due_date)}</td>
            <td className="mono text-xs">{s.item_count}</td>
            <td className="mono text-xs">{s.joint_count}</td>
            <td className="mono text-xs whitespace-nowrap">{inchesToFtIn(s.total_length_in)}</td>
            <td className="mono text-xs">{s.estimated_hours ?? '—'} / {s.actual_hours}</td>
            <td><Progress value={s.percent_complete} small /></td>
          </tr>
        ))}
      </tbody>
    </table>
  )
}
