import { useState } from 'react'
import { Link } from 'react-router-dom'
import { api } from '../api/client'
import { useInvalidatingMutation, useProjects, useShipments, useSpools } from '../api/hooks'
import type { Shipment } from '../api/types'
import { Empty, ErrorNote, Modal, PageHeader, Panel } from '../components/ui'
import { useAuth } from '../lib/auth'
import { fmtDate, title } from '../lib/format'

export default function Shipments() {
  const { data: shipments } = useShipments()
  const { can } = useAuth()
  const [open, setOpen] = useState(false)
  const patch = useInvalidatingMutation(({ id, body }: { id: string; body: Record<string, unknown> }) => api<Shipment>(`/shipments/${id}`, { method: 'PATCH', json: body }))
  const next: Record<Shipment['status'], { label: string; to: string } | null> = {
    requested: { label: 'Start loading', to: 'loading' }, loading: { label: 'Mark shipped', to: 'shipped' }, shipped: { label: 'Mark received', to: 'received' }, received: null,
  }
  return (
    <>
      <PageHeader eyebrow="Logistics" heading="Shipping" actions={can('shop', 'office', 'field') && <button className="btn-primary" onClick={() => setOpen(true)}>+ New shipment</button>}>
        Build a load from completed spools, print the bill of lading, and let the field mark it received.
      </PageHeader>
      <ErrorNote error={patch.error} />
      {shipments?.length === 0 && <Empty>No shipments yet</Empty>}
      <div className="space-y-3">
        {shipments?.map((sh) => (
          <Panel key={sh.id} title={<span>{sh.shipment_number} <span className="ml-3 mono text-xs uppercase text-brand-2">{title(sh.status)}</span></span>}
            actions={<div className="flex gap-2">
              <a className="btn-ghost btn-sm" href={`/api/v1/shipments/${sh.id}/bol`} target="_blank" rel="noreferrer">BOL (JSON)</a>
              {next[sh.status] && can('shop', 'office', 'field') && <button className="btn-primary btn-sm" onClick={() => patch.mutate({ id: sh.id, body: { status: next[sh.status]!.to } })}>{next[sh.status]!.label}</button>}
            </div>}>
            <div className="grid grid-cols-2 md:grid-cols-5 gap-3 text-sm mb-3">
              <div><div className="label">Ship date</div>{fmtDate(sh.ship_date)}</div><div><div className="label">Truck / carrier</div>{sh.truck ?? '—'} {sh.carrier ?? ''}</div>
              <div><div className="label">Destination</div>{sh.destination ?? '—'}</div><div><div className="label">BOL #</div>{sh.bol_number ?? '—'}</div><div><div className="label">Spools</div>{sh.spool_count}</div>
            </div>
            <div className="flex flex-wrap gap-1">{sh.spools.map((s) => <Link key={s.id} to={`/spools/${s.id}`} className="mono text-xs border border-line-strong px-2 py-0.5 hover:border-brand-2">{s.name}</Link>)}</div>
          </Panel>
        ))}
      </div>
      {open && <NewShipment onClose={() => setOpen(false)} />}
    </>
  )
}

function NewShipment({ onClose }: { onClose: () => void }) {
  const { data: projects } = useProjects()
  const [f, setF] = useState({ project_id: '', shipment_number: `SH-${new Date().toISOString().slice(2, 10).replace(/-/g, '')}-01`, truck: '', destination: '', requested_date: '' })
  const { data: ready } = useSpools({ project_id: f.project_id || undefined, status: 'complete', limit: 500 })
  const [sel, setSel] = useState<Set<string>>(new Set())
  const create = useInvalidatingMutation(() => api('/shipments', { method: 'POST', json: { ...f, requested_date: f.requested_date || null, spool_ids: [...sel] } }))
  return (
    <Modal title="New shipment" onClose={onClose} wide>
      <div className="grid grid-cols-2 md:grid-cols-4 gap-3 mb-4">
        <div><label className="label">Project</label><select className="input" value={f.project_id} onChange={(e) => { setF({ ...f, project_id: e.target.value }); setSel(new Set()) }}><option value="">—</option>{projects?.map((p) => <option key={p.id} value={p.id}>{p.job_code}</option>)}</select></div>
        <div><label className="label">Shipment #</label><input className="input" value={f.shipment_number} onChange={(e) => setF({ ...f, shipment_number: e.target.value })} /></div>
        <div><label className="label">Truck</label><input className="input" value={f.truck} onChange={(e) => setF({ ...f, truck: e.target.value })} /></div>
        <div><label className="label">Destination</label><input className="input" value={f.destination} onChange={(e) => setF({ ...f, destination: e.target.value })} /></div>
      </div>
      <div className="label">Completed spools ready to ship</div>
      {!f.project_id ? <Empty>Pick a project</Empty> : (ready?.items.length ?? 0) === 0 ? <Empty>No completed spools on this project</Empty> : (
        <div className="max-h-72 overflow-auto border border-line">
          {ready?.items.map((s) => (
            <label key={s.id} className="flex items-center gap-3 px-3 py-1.5 border-b border-line text-sm hover:bg-navy-3">
              <input type="checkbox" checked={sel.has(s.id)} onChange={() => { const n = new Set(sel); n.has(s.id) ? n.delete(s.id) : n.add(s.id); setSel(n) }} />
              <span className="mono">{s.name}</span><span className="text-xs text-vellum-mute">{s.package_name} · {s.service} · {s.weight_lb ? `${s.weight_lb} lb` : ''}</span>
            </label>
          ))}
        </div>
      )}
      <ErrorNote error={create.error} />
      <div className="flex justify-end gap-2 mt-4"><button className="btn-ghost" onClick={onClose}>Cancel</button><button className="btn-primary" disabled={!f.project_id || sel.size === 0 || create.isPending} onClick={() => create.mutate(undefined, { onSuccess: onClose })}>Create with {sel.size} spool(s)</button></div>
    </Modal>
  )
}
