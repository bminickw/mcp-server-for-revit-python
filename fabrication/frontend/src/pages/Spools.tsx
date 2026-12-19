import { useSearchParams } from 'react-router-dom'
import { useMaterialTypes, useProjects, useSpools } from '../api/hooks'
import SpoolTable from '../components/SpoolTable'
import { ErrorNote, PageHeader, Panel } from '../components/ui'

const statuses = ['', 'not_started', 'in_progress', 'on_hold', 'rejected', 'complete', 'shipped', 'received']

export default function Spools() {
  const [sp, setSp] = useSearchParams()
  const params = { project_id: sp.get('project_id') ?? undefined, status: sp.get('status') ?? undefined, material_type_id: sp.get('material_type_id') ?? undefined, q: sp.get('q') ?? undefined, limit: 500 }
  const { data, error } = useSpools(params)
  const { data: projects } = useProjects()
  const { data: mts } = useMaterialTypes()
  const set = (k: string, v: string) => { const n = new URLSearchParams(sp); v ? n.set(k, v) : n.delete(k); setSp(n) }
  return (
    <>
      <PageHeader eyebrow="Drawings" heading="Spools">{data ? `${data.total} spools` : ''}</PageHeader>
      <div className="flex flex-wrap gap-3 mb-4">
        <input className="input w-64" placeholder="Search spool / package / service…" defaultValue={sp.get('q') ?? ''} onKeyDown={(e) => e.key === 'Enter' && set('q', (e.target as HTMLInputElement).value)} />
        <select className="input w-56" value={sp.get('project_id') ?? ''} onChange={(e) => set('project_id', e.target.value)}>
          <option value="">All projects</option>{projects?.map((p) => <option key={p.id} value={p.id}>{p.job_code} · {p.name}</option>)}</select>
        <select className="input w-44" value={sp.get('status') ?? ''} onChange={(e) => set('status', e.target.value)}>
          {statuses.map((s) => <option key={s} value={s}>{s ? s.replace('_', ' ') : 'All statuses'}</option>)}</select>
        <select className="input w-56" value={sp.get('material_type_id') ?? ''} onChange={(e) => set('material_type_id', e.target.value)}>
          <option value="">All materials</option>{mts?.map((m) => <option key={m.id} value={m.id}>{m.code} · {m.name}</option>)}</select>
      </div>
      <ErrorNote error={error} />
      <Panel><SpoolTable spools={data?.items ?? []} /></Panel>
    </>
  )
}
