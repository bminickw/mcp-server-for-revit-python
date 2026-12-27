import { useState } from 'react'
import { updateCut, useCutList, useInvalidatingMutation, useProjects } from '../api/hooks'
import { Link } from 'react-router-dom'
import { AsyncCheckbox, Empty, ErrorNote, PageHeader, Panel } from '../components/ui'
import { useAuth } from '../lib/auth'
import { inchesToFtIn } from '../lib/format'

export default function CutList() {
  const [project, setProject] = useState('')
  const [openOnly, setOpenOnly] = useState(true)
  const { data: projects } = useProjects()
  const { data: cuts } = useCutList({ project_id: project || undefined, open_only: String(openOnly) })
  const { can } = useAuth()
  const cut = useInvalidatingMutation(({ id, done }: { id: string; done: boolean }) => updateCut(id, { is_complete: done }))
  const groups = new Map<string, NonNullable<typeof cuts>>()
  cuts?.forEach((c) => { const k = `${c.material ?? '—'} · ${c.size ?? '—'}`; groups.set(k, [...(groups.get(k) ?? []), c]) })
  return (
    <>
      <PageHeader eyebrow="Saw station" heading="Cut List">Every open cut on approved spools that are at or before their cut stage, grouped by material and size for nesting.</PageHeader>
      <div className="flex gap-3 mb-4 items-center">
        <select className="input w-64" value={project} onChange={(e) => setProject(e.target.value)}><option value="">All projects</option>{projects?.map((p) => <option key={p.id} value={p.id}>{p.job_code} · {p.name}</option>)}</select>
        <label className="text-sm flex items-center gap-2"><input type="checkbox" checked={openOnly} onChange={(e) => setOpenOnly(e.target.checked)} />Open cuts only</label>
        <span className="mono text-xs text-vellum-mute">{cuts?.length ?? 0} cuts</span>
      </div>
      <ErrorNote error={cut.error} />
      {groups.size === 0 && <Empty>No cuts waiting</Empty>}
      <div className="space-y-4">
        {[...groups.entries()].map(([k, rows]) => (
          <Panel key={k} title={`${k} · ${rows.length} cuts · ${(rows.reduce((a, c) => a + (c.cut_length_in ?? 0), 0) / 12).toFixed(1)} ft`}>
            <table className="data">
              <thead><tr><th>Done</th><th>Cut length</th><th>Spool</th><th>Cut #</th><th>End 1</th><th>End 2</th><th>Heat #</th></tr></thead>
              <tbody>{rows.map((c) => (
                <tr key={c.id} className={c.is_complete ? 'opacity-50' : ''}>
                  <td><AsyncCheckbox checked={c.is_complete} disabled={!can('shop', 'office')} onChange={(v) => cut.mutateAsync({ id: c.id, done: v })} /></td>
                  <td className="mono font-semibold">{inchesToFtIn(c.cut_length_in)} <span className="text-vellum-mute font-normal">({c.cut_length_in?.toFixed(2)}")</span></td>
                  <td className="mono text-xs whitespace-nowrap"><Link className="text-brand-2 hover:underline" to={`/spools/${c.spool_id}`}>{c.spool_name ?? c.spool_id.slice(0, 8)}</Link>{c.package_name && <div className="text-vellum-mute">{c.package_name}</div>}</td>
                  <td className="mono">{c.cut_number}</td><td className="mono text-xs">{c.end_prep_1 ?? '—'}</td><td className="mono text-xs">{c.end_prep_2 ?? '—'}</td><td className="mono text-xs">{c.heat_number ?? '—'}</td>
                </tr>
              ))}</tbody>
            </table>
          </Panel>
        ))}
      </div>
    </>
  )
}
