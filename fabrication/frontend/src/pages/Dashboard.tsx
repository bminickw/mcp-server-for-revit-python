import { Link } from 'react-router-dom'
import { useDashboard } from '../api/hooks'
import { Empty, ErrorNote, PageHeader, Panel, Stat } from '../components/ui'
import { fmtDateTime, kindIcon, title } from '../lib/format'

export default function Dashboard() {
  const { data: d, error } = useDashboard()
  if (error) return <ErrorNote error={error} />
  if (!d) return null
  const maxStage = Math.max(1, ...d.by_stage.map((s) => s.count))
  return (
    <>
      <PageHeader eyebrow="SHT 00 / Shop Overview" heading="Production Dashboard">
        Live status across every job in the shop. Refreshes every 30 seconds.
      </PageHeader>
      <div className="grid grid-cols-2 md:grid-cols-4 xl:grid-cols-6 gap-3 mb-6">
        <Stat label="Pending approval" value={d.packages_pending_approval} tone={d.packages_pending_approval ? 'warn' : 'default'} to="/packages?status=pending_approval" sub="packages from Revit" />
        <Stat label="Packages in shop" value={d.packages_in_progress} tone="brand" to="/packages" />
        <Stat label="Spools in progress" value={d.spools_in_progress} tone="brand" to="/spools?status=in_progress" sub={`${d.spools_not_started} queued`} />
        <Stat label="Rejected / on hold" value={d.spools_rejected + d.spools_on_hold} tone={d.spools_rejected + d.spools_on_hold ? 'bad' : 'default'} to="/spools?status=rejected" />
        <Stat label="Complete" value={d.spools_complete} tone="ok" to="/spools?status=complete" sub={`${d.spools_shipped} shipped`} />
        <Stat label="Overdue" value={d.spools_overdue} tone={d.spools_overdue ? 'bad' : 'default'} sub={`${d.spools_due_this_week} due this week`} />
      </div>
      <div className="grid lg:grid-cols-3 gap-4">
        <Panel title="Work in process by stage">
          {d.by_stage.length === 0 ? <Empty>No spools in process</Empty> : (
            <ul className="space-y-2">
              {d.by_stage.map((s) => (
                <li key={s.stage_name}>
                  <div className="flex justify-between text-sm mb-1"><span><span className="text-brand-2 mr-2">{kindIcon[s.kind]}</span>{s.stage_name}</span><span className="mono">{s.count}</span></div>
                  <div className="h-2 bg-navy border border-line"><div className="h-full bg-brand" style={{ width: `${(100 * s.count) / maxStage}%` }} /></div>
                </li>
              ))}
            </ul>
          )}
        </Panel>
        <Panel title="Spools by material type">
          {d.by_material.length === 0 ? <Empty>No spools yet</Empty> : (
            <table className="data">
              <thead><tr><th>Material</th><th className="text-right">Total</th><th className="text-right">Done</th></tr></thead>
              <tbody>
                {d.by_material.map((m) => (
                  <tr key={m.code}>
                    <td><span className="inline-block w-2.5 h-2.5 mr-2 align-middle border border-line-strong" style={{ background: m.color ?? '#6C7A8F' }} />{m.name}</td>
                    <td className="text-right mono">{m.total}</td>
                    <td className="text-right mono text-ok">{m.complete}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
          <div className="mt-4 grid grid-cols-2 gap-3 text-sm">
            <div className="panel-strong p-3"><div className="label">Estimated hrs</div><div className="font-display text-2xl">{d.hours_estimated}</div></div>
            <div className="panel-strong p-3"><div className="label">Actual hrs</div><div className="font-display text-2xl">{d.hours_actual}</div></div>
          </div>
        </Panel>
        <Panel title="Recent activity">
          {d.recent_events.length === 0 ? <Empty>No activity yet</Empty> : (
            <ul className="space-y-2 text-sm">
              {d.recent_events.map((e) => (
                <li key={e.id} className="border-b border-line pb-2">
                  <div className="flex justify-between gap-2">
                    <Link to={`/spools/${e.spool_id}`} className="text-brand-2 hover:underline mono text-xs truncate">{title(e.action)} · {e.stage_name ?? '—'}</Link>
                    <span className="text-vellum-mute text-xs whitespace-nowrap">{fmtDateTime(e.occurred_at)}</span>
                  </div>
                  <div className="text-vellum-dim text-xs">{e.user_name}{e.notes ? ` — ${e.notes}` : ''}</div>
                </li>
              ))}
            </ul>
          )}
        </Panel>
      </div>
    </>
  )
}
