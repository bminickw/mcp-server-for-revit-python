import { useState } from 'react'
import { Link, useParams } from 'react-router-dom'
import { approvePackage, patchPackage, useBom, useInvalidatingMutation, usePackage, useSpools, useWorkflows } from '../api/hooks'
import SpoolTable from '../components/SpoolTable'
import { ErrorNote, PackageStatusBadge, PageHeader, Panel, Stat } from '../components/ui'
import { useAuth } from '../lib/auth'
import { fmtDate, fmtDateTime } from '../lib/format'

export default function PackageDetail() {
  const { id } = useParams()
  const { can } = useAuth()
  const { data: p, error } = usePackage(id)
  const { data: spools } = useSpools({ package_id: id, limit: 500 })
  const { data: bom } = useBom(id)
  const { data: workflows } = useWorkflows()
  const [tab, setTab] = useState<'spools' | 'bom'>('spools')
  const approve = useInvalidatingMutation((pid: string) => approvePackage(pid))
  const patch = useInvalidatingMutation((body: Record<string, unknown>) => patchPackage(id!, body))
  if (error) return <ErrorNote error={error} />
  if (!p) return null
  return (
    <>
      <PageHeader eyebrow={<Link to={`/projects/${p.project_id}`} className="hover:underline">{p.project_job_code} · {p.project_name}</Link>} heading={p.name}
        actions={<>
          {p.package_map_url && <a className="btn-ghost" href={p.package_map_url} target="_blank" rel="noreferrer">Package map</a>}
          {p.status === 'pending_approval' && can('office') && <button className="btn-ok" onClick={() => approve.mutate(p.id)} disabled={approve.isPending}>Approve for fabrication</button>}
          {can('office') && !['shipped', 'cancelled'].includes(p.status) && <button className="btn-ghost" onClick={() => window.confirm(`Cancel package ${p.name}? Its spools leave the shop queues.`) && patch.mutate({ status: 'cancelled' })} disabled={patch.isPending}>Cancel package</button>}
          {can('office') && p.status === 'cancelled' && <button className="btn-primary" onClick={() => patch.mutate({ status: 'approved' })} disabled={patch.isPending}>Reinstate</button>}
        </>}>
        {p.sheet_name} · <PackageStatusBadge status={p.status} /> · pushed from Revit rev {p.source_revision}{p.approved_at ? ` · approved ${fmtDateTime(p.approved_at)}` : ''}
      </PageHeader>
      <ErrorNote error={approve.error || patch.error} />
      <div className="grid grid-cols-2 md:grid-cols-6 gap-3 mb-6">
        <Stat label="Spools" value={p.spool_count} />
        <Stat label="In progress" value={p.spools_in_progress} tone="brand" />
        <Stat label="Complete" value={p.spools_complete} tone="ok" />
        <Stat label="Rejected" value={p.spools_rejected} tone={p.spools_rejected ? 'bad' : 'default'} />
        <Stat label="Due" value={fmtDate(p.due_date)} />
        <Stat label="Progress" value={`${p.percent_complete}%`} />
      </div>
      {can('office') && (
        <div className="panel p-3 mb-4 flex flex-wrap gap-3 items-end text-sm">
          <div><label className="label">Priority</label>
            <select className="input w-32" value={p.priority} onChange={(e) => patch.mutate({ priority: e.target.value })}>
              {['low', 'normal', 'high', 'rush', 'hold'].map((x) => <option key={x}>{x}</option>)}</select></div>
          <div><label className="label">Due date</label><input type="date" className="input w-40" value={p.due_date ?? ''} onChange={(e) => patch.mutate({ due_date: e.target.value || null })} /></div>
          <div><label className="label">Package workflow (fallback)</label>
            <select className="input w-56" value={p.workflow_id ?? ''} onChange={(e) => patch.mutate({ workflow_id: e.target.value || null })}>
              <option value="">By material rules</option>{workflows?.map((w) => <option key={w.id} value={w.id}>{w.name}</option>)}</select></div>
          <div className="flex-1"><label className="label">Package map URL</label><input className="input" defaultValue={p.package_map_url ?? ''} onBlur={(e) => e.target.value !== (p.package_map_url ?? '') && patch.mutate({ package_map_url: e.target.value || null })} placeholder="Link to the sheet / spool map PDF" /></div>
        </div>
      )}
      <div className="flex gap-1 mb-2">
        {(['spools', 'bom'] as const).map((t) => <button key={t} className={`btn-sm btn ${tab === t ? 'btn-primary' : 'btn-ghost'}`} onClick={() => setTab(t)}>{t === 'bom' ? 'Bill of materials' : 'Spools'}</button>)}
      </div>
      {tab === 'spools' ? (
        <Panel><SpoolTable spools={spools?.items ?? []} showPackage={false} /></Panel>
      ) : (
        <Panel title={`Combined BOM · ${bom?.rows.length ?? 0} lines`}>
          <table className="data">
            <thead><tr><th>Description</th><th>Size</th><th>Material / spec</th><th className="text-right">Qty</th><th className="text-right">Length (ft)</th><th>Spools</th></tr></thead>
            <tbody>{bom?.rows.map((r, i) => (
              <tr key={i}><td>{r.description}</td><td className="mono">{r.size}</td><td className="text-xs">{r.material}</td><td className="text-right mono">{r.quantity}</td><td className="text-right mono">{r.length_ft || '—'}</td><td className="text-xs text-vellum-mute">{r.spools.join(', ')}</td></tr>
            ))}</tbody>
          </table>
        </Panel>
      )}
    </>
  )
}
