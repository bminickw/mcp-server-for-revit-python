import { Link } from 'react-router-dom'
import type { Package } from '../api/types'
import { approvePackage, useInvalidatingMutation } from '../api/hooks'
import { useAuth } from '../lib/auth'
import { fmtDate } from '../lib/format'
import { Empty, PackageStatusBadge, PriorityTag, Progress } from './ui'

export default function PackageTable({ packages, showProject }: { packages: Package[]; showProject?: boolean }) {
  const { can } = useAuth()
  const approve = useInvalidatingMutation((id: string) => approvePackage(id))
  if (packages.length === 0) return <Empty>No packages</Empty>
  return (
    <table className="data">
      <thead>
        <tr>
          <th>Package / sheet</th>{showProject && <th>Job</th>}<th>System</th><th>Level</th><th>Status</th><th>Due</th><th>Spools</th><th className="w-40">Progress</th><th>Rev</th><th></th>
        </tr>
      </thead>
      <tbody>
        {packages.map((p) => (
          <tr key={p.id}>
            <td>
              <Link to={`/packages/${p.id}`} className="mono text-brand-2 hover:underline">{p.name}</Link>
              <div className="text-xs text-vellum-mute truncate max-w-xs">{p.sheet_name}</div>
            </td>
            {showProject && <td className="mono text-xs">{p.project_job_code}</td>}
            <td className="mono text-xs">{p.system ?? '—'}</td>
            <td className="text-xs">{p.level ?? '—'}</td>
            <td><PackageStatusBadge status={p.status} /> <PriorityTag priority={p.priority} /></td>
            <td className="text-xs whitespace-nowrap">{fmtDate(p.due_date)}</td>
            <td className="mono text-xs">{p.spools_complete}/{p.spool_count}{p.spools_rejected ? <span className="text-bad"> · {p.spools_rejected} rej</span> : null}</td>
            <td><Progress value={p.percent_complete} small /></td>
            <td className="mono text-xs text-vellum-mute">r{p.source_revision}</td>
            <td className="text-right">
              {p.status === 'pending_approval' && can('office') && (
                <button className="btn-ok btn-sm" disabled={approve.isPending} onClick={() => approve.mutate(p.id)}>Approve</button>
              )}
            </td>
          </tr>
        ))}
      </tbody>
    </table>
  )
}
