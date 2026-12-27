import { useState } from 'react'
import { Link, useParams } from 'react-router-dom'
import { generateJoints, patchSpool, updateCut, updateJoint, useInvalidatingMutation, useMaterialTypes, useSpool, useWorkflows } from '../api/hooks'
import ActionBar from '../components/ActionBar'
import { AsyncCheckbox, ErrorNote, PageHeader, Panel, SpoolStatusBadge, StageTrack, Stat } from '../components/ui'
import { useAuth } from '../lib/auth'
import { fmtDate, fmtDateTime, inchesToFtIn, title } from '../lib/format'

export default function SpoolDetail() {
  const { id } = useParams()
  const { can } = useAuth()
  const { data: s, error } = useSpool(id)
  const { data: workflows } = useWorkflows()
  const { data: mts } = useMaterialTypes()
  const [tab, setTab] = useState<'items' | 'cuts' | 'joints' | 'qc' | 'history'>('items')
  const cut = useInvalidatingMutation(({ cid, body }: { cid: string; body: Record<string, unknown> }) => updateCut(cid, body))
  const joint = useInvalidatingMutation(({ jid, body }: { jid: string; body: Record<string, unknown> }) => updateJoint(jid, body))
  const gen = useInvalidatingMutation(() => generateJoints(id!))
  const patch = useInvalidatingMutation((body: Record<string, unknown>) => patchSpool(id!, body))
  if (error) return <ErrorNote error={error} />
  if (!s) return null
  const started = s.events.some((e) => e.action === 'start' || e.action === 'complete')
  const tabs = [['items', `Items (${s.items.length})`], ['cuts', `Cuts (${s.cuts.filter((c) => c.is_complete).length}/${s.cuts.length})`], ['joints', `Joints (${s.joints.length})`], ['qc', `QC (${s.inspections.length})`], ['history', `History (${s.events.length})`]] as const
  return (
    <>
      <PageHeader eyebrow={<><Link to={`/packages/${s.package_id}`} className="hover:underline">{s.package_name}</Link> · {s.project_job_code}</>} heading={s.name}
        actions={s.drawing_url ? <a className="btn-ghost" href={s.drawing_url} target="_blank" rel="noreferrer">Drawing rev {s.drawing_revision}</a> : null}>
        <SpoolStatusBadge status={s.status} /> {s.system ?? ''} · {s.service ?? ''} · {s.level ?? ''}{s.revit_view_name ? <span className="mono text-xs ml-2 text-vellum-mute">{s.revit_view_name}</span> : null}
      </PageHeader>
      <div className="panel p-4 mb-4">
        <div className="flex flex-wrap items-center justify-between gap-4">
          <div>
            <div className="label">Workflow · {s.workflow_name ?? 'none'}</div>
            <StageTrack stages={s.stages} currentId={s.current_stage_id} status={s.status} />
          </div>
          <ActionBar spool={s} stages={s.stages} />
        </div>
      </div>
      <div className="grid grid-cols-2 md:grid-cols-6 gap-3 mb-4">
        <Stat label="Current stage" value={<span className="text-xl">{s.current_stage_name ?? (s.status === 'complete' ? 'Done' : '—')}</span>} sub={s.assigned_to_name ? `with ${s.assigned_to_name}` : undefined} />
        <Stat label="Material" value={<span className="text-xl">{s.material_type_code ?? '—'}</span>} />
        <Stat label="Due" value={<span className="text-xl">{fmtDate(s.due_date)}</span>} sub={s.priority !== 'normal' ? s.priority : undefined} />
        <Stat label="Length" value={<span className="text-xl">{inchesToFtIn(s.total_length_in)}</span>} sub={s.weight_lb ? `${s.weight_lb} lb` : undefined} />
        <Stat label="Joints" value={s.joint_count} />
        <Stat label="Hours est / act" value={<span className="text-xl">{s.estimated_hours ?? '—'} / {s.actual_hours}</span>} />
      </div>
      {can('office') && (
        <div className="panel p-3 mb-4 flex flex-wrap gap-3 items-end text-sm">
          <div><label className="label">Material type</label>
            <select className="input w-56" value={s.material_type_id ?? ''} onChange={(e) => patch.mutate({ material_type_id: e.target.value || null })}>
              <option value="">—</option>{mts?.map((m) => <option key={m.id} value={m.id}>{m.code} · {m.name}</option>)}</select></div>
          <div><label className="label">Workflow {started && '(locked: work started)'}</label>
            <select className="input w-56" value={s.workflow_id ?? ''} disabled={started} onChange={(e) => e.target.value && patch.mutate({ workflow_id: e.target.value })}>
              <option value="">—</option>{workflows?.map((w) => <option key={w.id} value={w.id}>{w.name}</option>)}</select></div>
          <div><label className="label">Priority</label>
            <select className="input w-32" value={s.priority} onChange={(e) => patch.mutate({ priority: e.target.value })}>{['low', 'normal', 'high', 'rush', 'hold'].map((x) => <option key={x}>{x}</option>)}</select></div>
          <div><label className="label">Due</label><input type="date" className="input w-40" value={s.due_date ?? ''} onChange={(e) => patch.mutate({ due_date: e.target.value || null })} /></div>
          <div><label className="label">Est. hours</label><input type="number" step="0.25" className="input w-24" defaultValue={s.estimated_hours ?? ''} onBlur={(e) => patch.mutate({ estimated_hours: e.target.value ? Number(e.target.value) : null })} /></div>
          <ErrorNote error={patch.error} />
        </div>
      )}
      <div className="flex gap-1 mb-2">{tabs.map(([k, l]) => <button key={k} className={`btn btn-sm ${tab === k ? 'btn-primary' : 'btn-ghost'}`} onClick={() => setTab(k)}>{l}</button>)}</div>
      <Panel>
        {tab === 'items' && (
          <table className="data">
            <thead><tr><th>#</th><th>Description</th><th>Size</th><th>Length</th><th>Material</th><th>Spec</th><th>Insul.</th><th>Qty</th><th>Cut</th><th>Revit ID</th></tr></thead>
            <tbody>{s.items.map((i) => (
              <tr key={i.id}><td className="mono">{i.item_number ?? '—'}</td><td>{i.description ?? i.family ?? '—'}<div className="text-xs text-vellum-mute">{i.category}</div></td>
                <td className="mono">{i.size ?? '—'}</td><td className="mono">{inchesToFtIn(i.length_in)}</td><td className="text-xs">{i.material ?? '—'}</td><td className="text-xs">{i.specification ?? '—'}</td>
                <td className="text-xs">{i.insulation ?? '—'}</td><td className="mono">{i.quantity}</td><td>{i.is_cut_item ? '✂' : ''}</td><td className="mono text-xs text-vellum-mute">{i.revit_element_id ?? '—'}</td></tr>
            ))}</tbody>
          </table>
        )}
        {tab === 'cuts' && (
          <>
          <ErrorNote error={cut.error} />
          <table className="data">
            <thead><tr><th>Done</th><th>Cut #</th><th>Size</th><th>Cut length</th><th>Material</th><th>End 1</th><th>End 2</th><th>Heat #</th><th>Machine</th><th>Cut at</th></tr></thead>
            <tbody>{s.cuts.map((c) => (
              <tr key={c.id} className={c.is_complete ? 'opacity-60' : ''}>
                <td><AsyncCheckbox checked={c.is_complete} disabled={!can('shop', 'office')} onChange={(v) => cut.mutateAsync({ cid: c.id, body: { is_complete: v } })} /></td>
                <td className="mono">{c.cut_number}</td><td className="mono">{c.size}</td><td className="mono font-semibold">{inchesToFtIn(c.cut_length_in)} <span className="text-vellum-mute font-normal">({c.cut_length_in?.toFixed(2)}")</span></td>
                <td className="text-xs">{c.material}</td><td className="mono text-xs">{c.end_prep_1 ?? '—'}</td><td className="mono text-xs">{c.end_prep_2 ?? '—'}</td>
                <td><input className="input py-0.5 w-28" defaultValue={c.heat_number ?? ''} onBlur={(e) => e.target.value !== (c.heat_number ?? '') && cut.mutate({ cid: c.id, body: { heat_number: e.target.value } })} /></td>
                <td><input className="input py-0.5 w-28" defaultValue={c.machine ?? ''} onBlur={(e) => e.target.value !== (c.machine ?? '') && cut.mutate({ cid: c.id, body: { machine: e.target.value } })} /></td>
                <td className="text-xs text-vellum-mute">{fmtDateTime(c.cut_at)}</td></tr>
            ))}</tbody>
          </table>
          </>
        )}
        {tab === 'joints' && (
          <>
            {s.joints.length < s.joint_count && can('shop', 'office') && <button className="btn-ghost btn-sm mb-3" onClick={() => gen.mutate(undefined)}>Generate {s.joint_count - s.joints.length} joint(s) from count</button>}
            <table className="data">
              <thead><tr><th>Joint</th><th>Type</th><th>Size</th><th>Status</th><th>Welder / fitter</th><th>WPS</th><th>Completed</th><th>Inspected</th><th></th></tr></thead>
              <tbody>{s.joints.map((j) => (
                <tr key={j.id}><td className="mono">{j.joint_number}</td><td className="text-xs">{title(j.joint_type)}</td><td className="mono">{j.size ?? '—'}</td>
                  <td className="mono text-xs uppercase">{j.status}</td><td className="text-xs">{j.welder_name ?? '—'}</td><td className="mono text-xs">{j.weld_procedure ?? '—'}</td>
                  <td className="text-xs">{fmtDateTime(j.completed_at)}</td><td className="text-xs">{fmtDateTime(j.inspected_at)}</td>
                  <td className="text-right whitespace-nowrap">
                    {j.status === 'pending' && can('shop', 'office') && <button className="btn-ok btn-sm" onClick={() => joint.mutate({ jid: j.id, body: { status: 'complete' } })}>Done</button>}
                    {j.status === 'complete' && can('qc', 'office') && <button className="btn-primary btn-sm" onClick={() => joint.mutate({ jid: j.id, body: { status: 'inspected' } })}>Inspect</button>}
                  </td></tr>
              ))}</tbody>
            </table>
            <ErrorNote error={joint.error} />
          </>
        )}
        {tab === 'qc' && (
          <table className="data">
            <thead><tr><th>When</th><th>Result</th><th>Inspector</th><th>Checklist</th><th>Defects</th></tr></thead>
            <tbody>{s.inspections.map((i) => (
              <tr key={i.id}><td className="text-xs">{fmtDateTime(i.inspected_at)}</td><td className={`mono uppercase ${i.result === 'pass' ? 'text-ok' : 'text-bad'}`}>{i.result}</td><td className="text-xs">{i.inspector_name}</td>
                <td className="text-xs">{i.checklist.map((c, n) => <div key={n}>{c.ok ? '✓' : '✕'} {c.item}</div>)}</td><td className="text-xs">{i.defects}</td></tr>
            ))}</tbody>
          </table>
        )}
        {tab === 'history' && (
          <ol className="space-y-2 text-sm">
            {[...s.events].reverse().map((e) => (
              <li key={e.id} className="flex gap-3 border-b border-line pb-2">
                <span className="mono text-xs text-vellum-mute w-36 shrink-0">{fmtDateTime(e.occurred_at)}</span>
                <span className={`mono text-xs uppercase w-20 shrink-0 ${e.action === 'reject' ? 'text-bad' : e.action === 'complete' ? 'text-ok' : 'text-brand-2'}`}>{e.action}</span>
                <span className="w-40 shrink-0">{e.stage_name ?? '—'}</span>
                <span className="text-vellum-dim">{e.user_name}{e.notes ? ` — ${e.notes}` : ''}{e.duration_minutes != null ? ` (${e.duration_minutes} min)` : ''}</span>
              </li>
            ))}
          </ol>
        )}
      </Panel>
    </>
  )
}
