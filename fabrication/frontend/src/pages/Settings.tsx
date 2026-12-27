import { useState } from 'react'
import { NavLink, Navigate, Route, Routes } from 'react-router-dom'
import { api } from '../api/client'
import { useInvalidatingMutation, useMappings, useMaterialTypes, useProjects, useRules, useUsers, useWorkflows } from '../api/hooks'
import type { MaterialType, ParameterMapping, Stage, StageKind, User, Workflow } from '../api/types'
import { AsyncCheckbox, ErrorNote, Modal, PageHeader, Panel } from '../components/ui'
import { kindIcon, title } from '../lib/format'

const tabs = [['workflows', 'Workflows'], ['materials', 'Material types'], ['mapping', 'Revit parameter mapping'], ['users', 'Users']]
const KINDS: StageKind[] = ['material', 'cut', 'prep', 'assemble', 'weld', 'qc', 'finish', 'ship', 'field']
const ROLES = ['admin', 'office', 'shop', 'qc', 'field', 'viewer']
const inv = ['workflows', 'workflow-rules', 'material-types', 'parameter-mappings', 'users', 'spools']

export default function Settings() {
  return (
    <>
      <PageHeader eyebrow="Configuration" heading="Settings">Workflows per material type, how Revit parameters map into the app, and who can do what.</PageHeader>
      <div className="flex gap-1 mb-4">{tabs.map(([k, l]) => <NavLink key={k} to={`/settings/${k}`} className={({ isActive }) => `btn btn-sm ${isActive ? 'btn-primary' : 'btn-ghost'}`}>{l}</NavLink>)}</div>
      <Routes>
        <Route index element={<Navigate to="workflows" replace />} />
        <Route path="workflows" element={<Workflows />} />
        <Route path="materials" element={<Materials />} />
        <Route path="mapping" element={<Mapping />} />
        <Route path="users" element={<Users />} />
      </Routes>
    </>
  )
}

// ---------------------------------------------------------------- workflows
function Workflows() {
  const { data: wfs } = useWorkflows()
  const { data: rules } = useRules()
  const { data: mts } = useMaterialTypes()
  const { data: projects } = useProjects()
  const [edit, setEdit] = useState<Workflow | 'new' | null>(null)
  const rule = useInvalidatingMutation((b: { material_type_id: string; workflow_id: string; project_id?: string | null }) => api('/workflow-rules', { method: 'PUT', json: b }), inv)
  const unrule = useInvalidatingMutation((id: string) => api(`/workflow-rules/${id}`, { method: 'DELETE' }), inv)
  const [ruleProject, setRuleProject] = useState('')
  return (
    <div className="grid xl:grid-cols-3 gap-4">
      <div className="xl:col-span-2 space-y-3">
        <div className="flex justify-end"><button className="btn-primary btn-sm" onClick={() => setEdit('new')}>+ New workflow</button></div>
        {wfs?.map((w) => (
          <Panel key={w.id} title={<span>{w.name}{w.is_default && <span className="ml-2 text-brand-2">· default</span>}{!w.is_active && <span className="ml-2 text-bad">· inactive</span>}</span>} actions={<button className="btn-ghost btn-sm" onClick={() => setEdit(w)}>Edit</button>}>
            <p className="text-xs text-vellum-dim mb-3">{w.description}</p>
            <ol className="flex flex-wrap gap-1">
              {w.stages.map((s) => (
                <li key={s.id} className="border border-line-strong px-2 py-1 text-xs" title={`${s.station ?? ''} · ${s.estimated_minutes_per_unit ?? '?'} min/${s.unit ?? 'spool'} · roles: ${s.allowed_roles.join(', ') || 'any'}`}>
                  <span className="text-brand-2 mr-1">{kindIcon[s.kind]}</span>{s.sequence}. {s.name}<span className="text-vellum-mute"> · {s.station}</span>
                  {s.requires_photo && ' 📷'}{s.checklist.length > 0 && <span className="text-vellum-mute"> · {s.checklist.length} checks</span>}
                </li>
              ))}
            </ol>
          </Panel>
        ))}
      </div>
      <Panel title="Material → workflow rules" actions={
        <select className="input w-40 py-0.5" value={ruleProject} onChange={(e) => setRuleProject(e.target.value)}><option value="">Global</option>{projects?.map((p) => <option key={p.id} value={p.id}>{p.job_code}</option>)}</select>}>
        <p className="text-xs text-vellum-dim mb-3">Which workflow a spool gets from its material type. Project rules override global rules.</p>
        <table className="data">
          <thead><tr><th>Material</th><th>Workflow</th></tr></thead>
          <tbody>{mts?.map((m) => {
            const r = rules?.find((x) => x.material_type_id === m.id && (ruleProject ? x.project_id === ruleProject : !x.project_id))
            const g = ruleProject ? rules?.find((x) => x.material_type_id === m.id && !x.project_id) : undefined
            return (
              <tr key={m.id}><td className="mono text-xs">{m.code}</td>
                <td><select className="input py-0.5" value={r?.workflow_id ?? ''} onChange={(e) => e.target.value ? rule.mutate({ material_type_id: m.id, workflow_id: e.target.value, project_id: ruleProject || null }) : r && unrule.mutate(r.id)}>
                  <option value="">{g ? `(global: ${g.workflow_name})` : '— default —'}</option>{wfs?.map((w) => <option key={w.id} value={w.id}>{w.name}</option>)}</select></td></tr>
            )
          })}</tbody>
        </table>
        <ErrorNote error={rule.error || unrule.error} />
      </Panel>
      {edit && <WorkflowEditor wf={edit === 'new' ? null : edit} onClose={() => setEdit(null)} />}
    </div>
  )
}

type StageDraft = Omit<Stage, 'id' | 'workflow_id'>
const blankStage = (seq: number): StageDraft => ({ sequence: seq, code: `S${seq}`, name: '', kind: 'assemble', station: '', requires_qc_signoff: false, requires_photo: false, allowed_roles: ['shop', 'office', 'admin'], estimated_minutes_per_unit: null, unit: 'spool', checklist: [] })

function WorkflowEditor({ wf, onClose }: { wf: Workflow | null; onClose: () => void }) {
  const [name, setName] = useState(wf?.name ?? '')
  const [desc, setDesc] = useState(wf?.description ?? '')
  const [isDefault, setIsDefault] = useState(wf?.is_default ?? false)
  const [active, setActive] = useState(wf?.is_active ?? true)
  const [stages, setStages] = useState<StageDraft[]>(wf ? wf.stages.map(({ id: _i, workflow_id: _w, ...s }) => s) : [blankStage(1)])
  const save = useInvalidatingMutation(() => {
    const body = { name, description: desc, is_default: isDefault, is_active: active, stages: stages.map((s, i) => ({ ...s, sequence: i + 1, code: s.code.trim().toUpperCase(), name: s.name.trim(), station: s.station?.trim() || null, estimated_minutes_per_unit: s.estimated_minutes_per_unit || null })) }
    return wf ? api(`/workflows/${wf.id}`, { method: 'PATCH', json: body }) : api('/workflows', { method: 'POST', json: body })
  }, inv)
  const upd = (i: number, patch: Partial<StageDraft>) => setStages(stages.map((s, n) => (n === i ? { ...s, ...patch } : s)))
  const move = (i: number, d: number) => { const n = [...stages]; const [x] = n.splice(i, 1); n.splice(i + d, 0, x); setStages(n) }
  return (
    <Modal title={wf ? `Edit workflow · ${wf.name}` : 'New workflow'} onClose={onClose} wide>
      <div className="grid grid-cols-2 gap-3 mb-4">
        <div><label className="label">Name</label><input className="input" value={name} onChange={(e) => setName(e.target.value)} /></div>
        <div><label className="label">Description</label><input className="input" value={desc ?? ''} onChange={(e) => setDesc(e.target.value)} /></div>
        <label className="text-sm flex items-center gap-2"><input type="checkbox" checked={isDefault} onChange={(e) => setIsDefault(e.target.checked)} />Default workflow (when no rule matches)</label>
        <label className="text-sm flex items-center gap-2"><input type="checkbox" checked={active} onChange={(e) => setActive(e.target.checked)} />Active</label>
      </div>
      <table className="data">
        <thead><tr><th>#</th><th>Code</th><th>Stage name</th><th>Kind</th><th>Station</th><th>Min / unit</th><th>Unit</th><th>Roles</th><th>Photo</th><th>Checklist (one per line)</th><th></th></tr></thead>
        <tbody>{stages.map((s, i) => (
          <tr key={i}>
            <td className="mono">{i + 1}</td>
            <td><input className="input py-0.5 w-16 mono" value={s.code} onChange={(e) => upd(i, { code: e.target.value.toUpperCase() })} /></td>
            <td><input className="input py-0.5 w-36" value={s.name} onChange={(e) => upd(i, { name: e.target.value })} /></td>
            <td><select className="input py-0.5 w-28" value={s.kind} onChange={(e) => upd(i, { kind: e.target.value as StageKind })}>{KINDS.map((k) => <option key={k}>{k}</option>)}</select></td>
            <td><input className="input py-0.5 w-32" value={s.station ?? ''} onChange={(e) => upd(i, { station: e.target.value })} /></td>
            <td><input type="number" className="input py-0.5 w-16" value={s.estimated_minutes_per_unit ?? ''} onChange={(e) => upd(i, { estimated_minutes_per_unit: e.target.value ? Number(e.target.value) : null })} /></td>
            <td><select className="input py-0.5 w-20" value={s.unit ?? 'spool'} onChange={(e) => upd(i, { unit: e.target.value })}>{['spool', 'joint', 'cut', 'item', 'lf'].map((u) => <option key={u}>{u}</option>)}</select></td>
            <td><select multiple className="input py-0.5 w-24 h-16 text-xs" value={s.allowed_roles} onChange={(e) => upd(i, { allowed_roles: [...e.target.selectedOptions].map((o) => o.value) })}>{ROLES.map((r) => <option key={r}>{r}</option>)}</select></td>
            <td><input type="checkbox" checked={s.requires_photo} onChange={(e) => upd(i, { requires_photo: e.target.checked })} /></td>
            <td><textarea className="input py-0.5 w-48 text-xs" rows={2} value={s.checklist.join('\n')} onChange={(e) => upd(i, { checklist: e.target.value.split('\n').filter(Boolean) })} /></td>
            <td className="whitespace-nowrap">
              <button className="text-vellum-mute hover:text-vellum px-1" disabled={i === 0} onClick={() => move(i, -1)}>↑</button>
              <button className="text-vellum-mute hover:text-vellum px-1" disabled={i === stages.length - 1} onClick={() => move(i, 1)}>↓</button>
              <button className="text-bad px-1" onClick={() => setStages(stages.filter((_, n) => n !== i))}>✕</button>
            </td>
          </tr>
        ))}</tbody>
      </table>
      <button className="btn-ghost btn-sm mt-2" onClick={() => setStages([...stages, blankStage(stages.length + 1)])}>+ Add stage</button>
      <ErrorNote error={save.error} />
      <div className="flex justify-end gap-2 mt-4"><button className="btn-ghost" onClick={onClose}>Cancel</button><button className="btn-primary" disabled={!name || stages.some((s) => !s.name || !s.code) || save.isPending} onClick={() => save.mutate(undefined, { onSuccess: onClose })}>Save</button></div>
    </Modal>
  )
}

// ---------------------------------------------------------------- material types
function Materials() {
  const { data: mts } = useMaterialTypes()
  const patch = useInvalidatingMutation(({ id, body }: { id: string; body: Partial<MaterialType> }) => api(`/material-types/${id}`, { method: 'PATCH', json: body }), inv)
  const [draft, setDraft] = useState({ code: '', name: '', match_keywords: '' })
  const create = useInvalidatingMutation(() => api('/material-types', { method: 'POST', json: { ...draft, match_keywords: draft.match_keywords.split(',').map((s) => s.trim()).filter(Boolean) } }), inv)
  return (
    <Panel title="Material types" actions={<span className="text-xs text-vellum-dim">Keywords are matched against the spool's material, specification, service and system text from Revit. Longest match wins.</span>}>
      <table className="data">
        <thead><tr><th>Code</th><th>Name</th><th>Default joint</th><th>Match keywords (comma separated)</th><th>Color</th><th>Active</th></tr></thead>
        <tbody>
          {mts?.map((m) => (
            <tr key={m.id}>
              <td className="mono">{m.code}</td><td><input className="input py-0.5" defaultValue={m.name} onBlur={(e) => e.target.value !== m.name && patch.mutate({ id: m.id, body: { name: e.target.value } })} /></td>
              <td className="text-xs">{title(m.default_joint_type)}</td>
              <td><input className="input py-0.5 text-xs" defaultValue={m.match_keywords.join(', ')} onBlur={(e) => patch.mutate({ id: m.id, body: { match_keywords: e.target.value.split(',').map((s) => s.trim()).filter(Boolean) } })} /></td>
              <td><input type="color" value={m.color ?? '#6C7A8F'} onChange={(e) => patch.mutate({ id: m.id, body: { color: e.target.value } })} /></td>
              <td><AsyncCheckbox checked={m.is_active} onChange={(v) => patch.mutateAsync({ id: m.id, body: { is_active: v } })} /></td>
            </tr>
          ))}
          <tr>
            <td><input className="input py-0.5 w-24 mono" placeholder="CODE" value={draft.code} onChange={(e) => setDraft({ ...draft, code: e.target.value.toUpperCase() })} /></td>
            <td><input className="input py-0.5" placeholder="Name" value={draft.name} onChange={(e) => setDraft({ ...draft, name: e.target.value })} /></td><td></td>
            <td><input className="input py-0.5 text-xs" placeholder="keyword, keyword" value={draft.match_keywords} onChange={(e) => setDraft({ ...draft, match_keywords: e.target.value })} /></td>
            <td colSpan={2}><button className="btn-primary btn-sm" disabled={!draft.code || !draft.name} onClick={() => create.mutate(undefined, { onSuccess: () => setDraft({ code: '', name: '', match_keywords: '' }) })}>Add</button></td>
          </tr>
        </tbody>
      </table>
      <ErrorNote error={patch.error || create.error} />
    </Panel>
  )
}

// ---------------------------------------------------------------- parameter mapping
const TRANSFORMS = ['', 'trim', 'upper', 'lower', 'number', 'feet_to_inches', 'date']
function Mapping() {
  const { data: maps } = useMappings()
  const patch = useInvalidatingMutation(({ id, body }: { id: string; body: Partial<ParameterMapping> }) => api(`/parameter-mappings/${id}`, { method: 'PATCH', json: body }), inv)
  const del = useInvalidatingMutation((id: string) => api(`/parameter-mappings/${id}`, { method: 'DELETE' }), inv)
  const [draft, setDraft] = useState({ target_field: '', label: '', source_params: '' })
  const create = useInvalidatingMutation(() => api('/parameter-mappings', { method: 'POST', json: { ...draft, source_params: draft.source_params.split(',').map((s) => s.trim()).filter(Boolean) } }), inv)
  const groups = ['package', 'spool', 'item']
  return (
    <div className="space-y-4">
      <div className="panel p-4 text-sm text-vellum-dim">
        <p>Each row maps a field in this app (<span className="mono text-vellum">target</span>) to one or more Revit parameter names, tried in order; the first parameter that exists with a value is used. Targets under <span className="mono text-vellum">item.attrs.*</span> are kept as extra data. The Revit push tool reads this table live, so changing it here changes the next push.</p>
        <p className="mt-2">Transforms: <span className="mono text-vellum">feet_to_inches</span> converts Revit's internal feet; <span className="mono text-vellum">date</span> parses a date string; <span className="mono text-vellum">number</span> parses a numeric string.</p>
      </div>
      {groups.map((g) => (
        <Panel key={g} title={`${g} fields`}>
          <table className="data">
            <thead><tr><th>Target field</th><th>Label</th><th>Revit parameters (in priority order, comma separated)</th><th>Category filter</th><th>Transform</th><th>Req.</th><th>Active</th><th></th></tr></thead>
            <tbody>{maps?.filter((m) => m.target_field.startsWith(g + '.')).map((m) => (
              <tr key={m.id}>
                <td className="mono text-xs text-brand-2">{m.target_field}</td>
                <td><input className="input py-0.5 w-36" defaultValue={m.label} onBlur={(e) => e.target.value !== m.label && patch.mutate({ id: m.id, body: { label: e.target.value } })} /></td>
                <td><input className="input py-0.5 text-xs" defaultValue={m.source_params.join(', ')} onBlur={(e) => patch.mutate({ id: m.id, body: { source_params: e.target.value.split(',').map((s) => s.trim()).filter(Boolean) } })} /></td>
                <td><input className="input py-0.5 w-36 text-xs" defaultValue={m.category_filter ?? ''} placeholder="any" onBlur={(e) => (e.target.value || null) !== (m.category_filter ?? null) && patch.mutate({ id: m.id, body: { category_filter: e.target.value || null } })} /></td>
                <td><select className="input py-0.5 w-32 text-xs" value={m.transform ?? ''} onChange={(e) => patch.mutate({ id: m.id, body: { transform: e.target.value || null } })}>{TRANSFORMS.map((t) => <option key={t} value={t}>{t || '—'}</option>)}</select></td>
                <td><AsyncCheckbox checked={m.is_required} onChange={(v) => patch.mutateAsync({ id: m.id, body: { is_required: v } })} /></td>
                <td><AsyncCheckbox checked={m.is_active} onChange={(v) => patch.mutateAsync({ id: m.id, body: { is_active: v } })} /></td>
                <td><button className="text-bad" onClick={() => del.mutate(m.id)}>✕</button></td>
              </tr>
            ))}</tbody>
          </table>
        </Panel>
      ))}
      <Panel title="Add mapping">
        <div className="flex gap-3 items-end">
          <div><label className="label">Target (e.g. item.attrs.heat_number)</label><input className="input w-64 mono" value={draft.target_field} onChange={(e) => setDraft({ ...draft, target_field: e.target.value })} /></div>
          <div><label className="label">Label</label><input className="input w-48" value={draft.label} onChange={(e) => setDraft({ ...draft, label: e.target.value })} /></div>
          <div className="flex-1"><label className="label">Revit parameters</label><input className="input" value={draft.source_params} onChange={(e) => setDraft({ ...draft, source_params: e.target.value })} /></div>
          <button className="btn-primary" disabled={!draft.target_field || !draft.label} onClick={() => create.mutate(undefined, { onSuccess: () => setDraft({ target_field: '', label: '', source_params: '' }) })}>Add</button>
        </div>
        <ErrorNote error={patch.error || create.error || del.error} />
      </Panel>
    </div>
  )
}

// ---------------------------------------------------------------- users
function Users() {
  const { data: users } = useUsers()
  const patch = useInvalidatingMutation(({ id, body }: { id: string; body: Partial<User> & { password?: string } }) => api(`/users/${id}`, { method: 'PATCH', json: body }), inv)
  const [draft, setDraft] = useState({ email: '', full_name: '', password: '', role: 'shop', badge_id: '' })
  const create = useInvalidatingMutation(() => api('/users', { method: 'POST', json: draft }), inv)
  const [pw, setPw] = useState<User | null>(null)
  const [newPw, setNewPw] = useState('')
  return (
    <Panel title="Users">
      {pw && (
        <Modal title={`Set password · ${pw.full_name}`} onClose={() => { setPw(null); setNewPw('') }}>
          <label className="label">New password</label>
          <input className="input" type="password" value={newPw} onChange={(e) => setNewPw(e.target.value)} autoFocus />
          <div className="flex justify-end gap-2 mt-4"><button className="btn-ghost" onClick={() => { setPw(null); setNewPw('') }}>Cancel</button>
            <button className="btn-primary" disabled={newPw.length < 4 || patch.isPending} onClick={() => patch.mutate({ id: pw.id, body: { password: newPw } }, { onSuccess: () => { setPw(null); setNewPw('') } })}>Save</button></div>
        </Modal>
      )}
      <p className="text-xs text-vellum-dim mb-3">Roles: <b>admin</b> everything · <b>office</b> projects, approvals, settings · <b>shop</b> start/complete stages, cuts, joints · <b>qc</b> inspections and sign-off · <b>field</b> receiving · <b>viewer</b> read-only (for customer visibility later).</p>
      <table className="data">
        <thead><tr><th>Name</th><th>Email</th><th>Role</th><th>Badge</th><th>Active</th><th>Last login</th></tr></thead>
        <tbody>
          {users?.map((u) => (
            <tr key={u.id}><td>{u.full_name}</td><td className="text-xs">{u.email}</td>
              <td><select className="input py-0.5 w-28" value={u.role} onChange={(e) => patch.mutate({ id: u.id, body: { role: e.target.value as User['role'] } })}>{ROLES.map((r) => <option key={r}>{r}</option>)}</select></td>
              <td><input className="input py-0.5 w-24 mono" defaultValue={u.badge_id ?? ''} onBlur={(e) => (e.target.value || null) !== (u.badge_id ?? null) && patch.mutate({ id: u.id, body: { badge_id: e.target.value || null } })} /></td>
              <td><AsyncCheckbox checked={u.is_active} onChange={(v) => patch.mutateAsync({ id: u.id, body: { is_active: v } })} /></td>
              <td className="text-xs text-vellum-mute whitespace-nowrap">{u.last_login_at ? new Date(u.last_login_at).toLocaleString() : '—'}
                <button className="ml-3 text-brand-2 hover:underline" onClick={() => setPw(u)}>Set password</button></td></tr>
          ))}
          <tr>
            <td><input className="input py-0.5" placeholder="Full name" value={draft.full_name} onChange={(e) => setDraft({ ...draft, full_name: e.target.value })} /></td>
            <td><input className="input py-0.5" placeholder="email" value={draft.email} onChange={(e) => setDraft({ ...draft, email: e.target.value })} /></td>
            <td><select className="input py-0.5 w-28" value={draft.role} onChange={(e) => setDraft({ ...draft, role: e.target.value })}>{ROLES.map((r) => <option key={r}>{r}</option>)}</select></td>
            <td><input className="input py-0.5 w-24" placeholder="badge" value={draft.badge_id} onChange={(e) => setDraft({ ...draft, badge_id: e.target.value })} /></td>
            <td colSpan={2}><div className="flex gap-2"><input className="input py-0.5 w-32" type="password" placeholder="password" value={draft.password} onChange={(e) => setDraft({ ...draft, password: e.target.value })} /><button className="btn-primary btn-sm" disabled={!draft.email || !draft.full_name || !draft.password} onClick={() => create.mutate(undefined, { onSuccess: () => setDraft({ email: '', full_name: '', password: '', role: 'shop', badge_id: '' }) })}>Add</button></div></td>
          </tr>
        </tbody>
      </table>
      <ErrorNote error={patch.error || create.error} />
    </Panel>
  )
}
