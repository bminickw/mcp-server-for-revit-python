import { useParams } from 'react-router-dom'
import { useDashboard, usePackages, useProject } from '../api/hooks'
import { PageHeader, Panel, Stat } from '../components/ui'
import PackageTable from '../components/PackageTable'

export default function ProjectDetail() {
  const { id } = useParams()
  const { data: p } = useProject(id)
  const { data: pkgs } = usePackages({ project_id: id })
  const { data: d } = useDashboard(id)
  if (!p) return null
  return (
    <>
      <PageHeader eyebrow={`Job ${p.job_code}${p.job_number ? ` · ${p.job_number}` : ''}`} heading={p.name}>
        {p.customer ?? ''}{p.location ? ` · ${p.location}` : ''}{p.revit_file ? <span className="mono text-xs ml-2 text-vellum-mute">{p.revit_file}</span> : null}
      </PageHeader>
      {d && (
        <div className="grid grid-cols-2 md:grid-cols-5 gap-3 mb-6">
          <Stat label="Packages" value={p.package_count} sub={`${d.packages_pending_approval} pending approval`} />
          <Stat label="Spools" value={p.spool_count} sub={`${d.spools_in_progress} in progress`} tone="brand" />
          <Stat label="Complete" value={`${p.percent_complete}%`} tone="ok" sub={`${p.spools_complete} spools`} />
          <Stat label="Rejected" value={d.spools_rejected} tone={d.spools_rejected ? 'bad' : 'default'} />
          <Stat label="Hours est / act" value={`${d.hours_estimated} / ${d.hours_actual}`} />
        </div>
      )}
      <Panel title="Packages"><PackageTable packages={pkgs ?? []} /></Panel>
    </>
  )
}
