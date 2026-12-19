import { useState } from 'react'
import { Link } from 'react-router-dom'
import { useSpools, useStations, useWorkflows } from '../api/hooks'
import ActionBar from '../components/ActionBar'
import { Empty, PageHeader, PriorityTag, SpoolStatusBadge } from '../components/ui'
import { fmtDate, inchesToFtIn, kindIcon } from '../lib/format'

/** Station view: pick a work cell, see its queue in priority / due order, start and complete work. */
export default function ShopFloor() {
  const { data: stations } = useStations()
  const [station, setStation] = useState<string>('')
  const { data: spools } = useSpools({ station: station || undefined, limit: 300 }, true)
  const { data: workflows } = useWorkflows()
  const stageMap = new Map((workflows ?? []).flatMap((w) => w.stages.map((s) => [s.id, w.stages] as const)))
  const queue = (spools?.items ?? []).filter((s) => station ? !['complete', 'shipped', 'received', 'installed'].includes(s.status) : false)
  return (
    <>
      <PageHeader eyebrow="Work cells" heading="Shop Floor">Pick your station. The queue shows only the work waiting at that station, rush and overdue first.</PageHeader>
      <div className="flex flex-wrap gap-2 mb-6">
        {stations?.map((st) => (
          <button key={st.station} onClick={() => setStation(st.station)}
            className={`panel px-4 py-3 text-left min-w-36 hover:border-brand-2 ${station === st.station ? 'border-brand-2 bg-brand/10' : ''}`}>
            <div className="text-xs text-brand-2">{st.kinds.map((k) => kindIcon[k]).join(' ')}</div>
            <div className="font-display font-bold text-lg leading-none">{st.station}</div>
            <div className={`mono text-xs mt-1 ${st.queue ? 'text-warn' : 'text-vellum-mute'}`}>{st.queue} in queue</div>
          </button>
        ))}
      </div>
      {!station ? <Empty>Select a station above</Empty> : queue.length === 0 ? <Empty>Nothing waiting at {station}</Empty> : (
        <div className="grid md:grid-cols-2 xl:grid-cols-3 gap-3">
          {queue.map((s) => (
            <div key={s.id} className={`panel p-4 ${s.status === 'in_progress' ? 'border-brand-2' : s.status === 'rejected' ? 'border-bad/60' : ''}`}>
              <div className="flex justify-between items-start gap-2">
                <div>
                  <Link to={`/spools/${s.id}`} className="mono text-brand-2 hover:underline font-semibold">{s.name}</Link>
                  <div className="text-xs text-vellum-dim">{s.package_name} · {s.project_job_code}</div>
                </div>
                <div className="text-right"><SpoolStatusBadge status={s.status} /><div><PriorityTag priority={s.priority} /></div></div>
              </div>
              <div className="grid grid-cols-3 gap-2 text-xs mt-3 text-vellum-dim">
                <div><div className="label">Stage</div>{s.current_stage_name}</div>
                <div><div className="label">Material</div>{s.material_type_code ?? '—'}</div>
                <div><div className="label">Due</div>{fmtDate(s.due_date)}</div>
                <div><div className="label">Items</div>{s.item_count}</div>
                <div><div className="label">Joints</div>{s.joint_count}</div>
                <div><div className="label">Length</div>{inchesToFtIn(s.total_length_in)}</div>
              </div>
              {s.assigned_to_name && <div className="text-xs text-vellum-mute mt-2">with {s.assigned_to_name}</div>}
              <div className="mt-3"><ActionBar spool={s} stages={s.current_stage_id ? stageMap.get(s.current_stage_id) : undefined} compact /></div>
            </div>
          ))}
        </div>
      )}
    </>
  )
}
