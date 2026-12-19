import { useSearchParams } from 'react-router-dom'
import { usePackages, useProjects } from '../api/hooks'
import PackageTable from '../components/PackageTable'
import { ErrorNote, PageHeader, Panel } from '../components/ui'

const statuses = ['', 'pending_approval', 'approved', 'in_progress', 'complete', 'shipped', 'cancelled']

export default function Packages() {
  const [sp, setSp] = useSearchParams()
  const status = sp.get('status') ?? ''
  const project = sp.get('project_id') ?? ''
  const { data, error } = usePackages({ status: status || undefined, project_id: project || undefined })
  const { data: projects } = useProjects()
  const set = (k: string, v: string) => { const n = new URLSearchParams(sp); v ? n.set(k, v) : n.delete(k); setSp(n) }
  return (
    <>
      <PageHeader eyebrow="Releases" heading="Packages">
        A package is one Revit sheet pushed to the shop. Approve it to release its spools into their workflows.
      </PageHeader>
      <div className="flex gap-3 mb-4">
        <select className="input w-56" value={project} onChange={(e) => set('project_id', e.target.value)}>
          <option value="">All projects</option>{projects?.map((p) => <option key={p.id} value={p.id}>{p.job_code} · {p.name}</option>)}
        </select>
        <select className="input w-48" value={status} onChange={(e) => set('status', e.target.value)}>
          {statuses.map((s) => <option key={s} value={s}>{s ? s.replace('_', ' ') : 'All statuses'}</option>)}
        </select>
      </div>
      <ErrorNote error={error} />
      <Panel><PackageTable packages={data ?? []} showProject /></Panel>
    </>
  )
}
