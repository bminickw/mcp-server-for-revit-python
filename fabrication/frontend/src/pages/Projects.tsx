import { useState } from 'react'
import { Link } from 'react-router-dom'
import { useQueryClient } from '@tanstack/react-query'
import { api } from '../api/client'
import { useProjects } from '../api/hooks'
import { Empty, ErrorNote, Modal, PageHeader, Progress } from '../components/ui'
import { useAuth } from '../lib/auth'
import { title } from '../lib/format'

export default function Projects() {
  const { data, error } = useProjects()
  const { can } = useAuth()
  const [open, setOpen] = useState(false)
  return (
    <>
      <PageHeader eyebrow="Jobs" heading="Projects" actions={can('office') && <button className="btn-primary" onClick={() => setOpen(true)}>+ New project</button>}>
        One project per job code. Revit pushes create projects automatically from the model's job code.
      </PageHeader>
      <ErrorNote error={error} />
      {data && data.length === 0 && <Empty>No projects yet. Push a package from Revit or create one.</Empty>}
      <div className="grid md:grid-cols-2 xl:grid-cols-3 gap-4">
        {data?.map((p) => (
          <Link key={p.id} to={`/projects/${p.id}`} className="panel p-4 hover:border-brand-2 transition-colors block">
            <div className="flex justify-between items-start gap-2">
              <div>
                <div className="mono text-xs text-brand-2 tracking-widest">{p.job_code}{p.job_number ? ` · ${p.job_number}` : ''}</div>
                <div className="font-display text-xl font-bold leading-tight mt-1">{p.name}</div>
                <div className="text-xs text-vellum-dim">{p.customer ?? '—'}</div>
              </div>
              <span className="mono text-[0.65rem] uppercase tracking-wider text-vellum-mute">{title(p.status)}</span>
            </div>
            <div className="mt-4 flex justify-between text-xs text-vellum-dim mb-1">
              <span>{p.package_count} packages · {p.spool_count} spools</span><span className="mono">{p.percent_complete}%</span>
            </div>
            <Progress value={p.percent_complete} small />
          </Link>
        ))}
      </div>
      {open && <NewProject onClose={() => setOpen(false)} />}
    </>
  )
}

function NewProject({ onClose }: { onClose: () => void }) {
  const qc = useQueryClient()
  const [f, setF] = useState({ job_code: '', job_number: '', name: '', customer: '', location: '' })
  const [err, setErr] = useState<unknown>(null)
  const submit = async () => {
    try { await api('/projects', { method: 'POST', json: f }); qc.invalidateQueries({ queryKey: ['projects'] }); onClose() } catch (e) { setErr(e) }
  }
  const field = (k: keyof typeof f, label: string) => (
    <div><label className="label">{label}</label><input className="input" value={f[k]} onChange={(e) => setF({ ...f, [k]: e.target.value })} /></div>
  )
  return (
    <Modal title="New project" onClose={onClose}>
      <div className="grid grid-cols-2 gap-3">
        {field('job_code', 'Job code (matches Revit file, e.g. CLT103)')}{field('job_number', 'Job number')}
        <div className="col-span-2">{field('name', 'Project name')}</div>
        {field('customer', 'Customer / contractor')}{field('location', 'Location')}
      </div>
      <ErrorNote error={err} />
      <div className="flex justify-end gap-2 mt-4"><button className="btn-ghost" onClick={onClose}>Cancel</button><button className="btn-primary" onClick={submit} disabled={!f.job_code || !f.name}>Create</button></div>
    </Modal>
  )
}
