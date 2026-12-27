import { useState } from 'react'
import { useQuery } from '@tanstack/react-query'
import { Link } from 'react-router-dom'
import { api } from '../api/client'
import { useInvalidatingMutation, useProjects, useShipments, useSpools } from '../api/hooks'
import type { Shipment } from '../api/types'
import { Empty, ErrorNote, Modal, PageHeader, Panel } from '../components/ui'
import { useAuth } from '../lib/auth'
import { fmtDate, fmtDateTime, title } from '../lib/format'

interface Bol { shipment_number: string; bol_number?: string | null; project: string; job_code: string; ship_date?: string | null; carrier?: string | null; truck?: string | null; destination?: string | null; status: string; total_weight_lb: number; spool_count: number; lines: { package: string; spool: string; service?: string | null; level?: string | null; weight_lb?: number | null; length_ft: number; loaded_at?: string | null }[] }

export default function Shipments() {
  const { data: shipments } = useShipments()
  const { can } = useAuth()
  const [open, setOpen] = useState(false)
  const [bol, setBol] = useState<Shipment | null>(null)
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
              <button className="btn-ghost btn-sm" onClick={() => setBol(sh)}>Bill of lading</button>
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
      {bol && <BolModal shipment={bol} onClose={() => setBol(null)} />}
    </>
  )
}

function BolModal({ shipment, onClose }: { shipment: Shipment; onClose: () => void }) {
  const { data, error } = useQuery({ queryKey: ['bol', shipment.id], queryFn: () => api<Bol>(`/shipments/${shipment.id}/bol`) })
  return (
    <Modal title={`Bill of lading · ${shipment.shipment_number}`} onClose={onClose} wide>
      <ErrorNote error={error} />
      {data && (
        <div className="print-area text-sm">
          <div className="flex justify-between items-start mb-4">
            <div>
              <div className="font-display font-black text-2xl">SPATIAL BIM FABRICATION</div>
              <div className="mono text-xs tracking-widest text-vellum-dim">BILL OF LADING</div>
            </div>
            <div className="text-right mono text-xs">
              <div>Shipment <b>{data.shipment_number}</b></div>
              <div>BOL # {data.bol_number ?? '—'}</div>
              <div>Ship date {fmtDate(data.ship_date)}</div>
              <div className="uppercase">{title(data.status)}</div>
            </div>
          </div>
          <div className="grid grid-cols-2 md:grid-cols-4 gap-3 mb-4">
            <div><div className="label">Job</div>{data.job_code} · {data.project}</div>
            <div><div className="label">Destination</div>{data.destination ?? '—'}</div>
            <div><div className="label">Carrier / truck</div>{data.carrier ?? '—'} {data.truck ?? ''}</div>
            <div><div className="label">Pieces / weight</div>{data.spool_count} spools · {data.total_weight_lb} lb</div>
          </div>
          <table className="data">
            <thead><tr><th>#</th><th>Package</th><th>Spool</th><th>Service</th><th>Level</th><th className="text-right">Length (ft)</th><th className="text-right">Weight (lb)</th><th>Loaded</th><th className="w-24">Received ✓</th></tr></thead>
            <tbody>{data.lines.map((l, i) => (
              <tr key={i}><td className="mono">{i + 1}</td><td className="mono text-xs">{l.package}</td><td className="mono">{l.spool}</td><td className="text-xs">{l.service ?? '—'}</td><td className="text-xs">{l.level ?? '—'}</td>
                <td className="text-right mono">{l.length_ft}</td><td className="text-right mono">{l.weight_lb ?? '—'}</td><td className="text-xs">{fmtDateTime(l.loaded_at)}</td><td className="border-b border-line-strong"></td></tr>
            ))}</tbody>
          </table>
          <div className="grid grid-cols-3 gap-6 mt-8 text-xs">
            {['Shipped by', 'Driver', 'Received by'].map((x) => <div key={x}><div className="border-b border-vellum-mute h-8" /><div className="label mt-1">{x} · date</div></div>)}
          </div>
        </div>
      )}
      <div className="flex justify-end gap-2 mt-4 no-print"><button className="btn-ghost" onClick={onClose}>Close</button><button className="btn-primary" onClick={() => window.print()} disabled={!data}>Print</button></div>
    </Modal>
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
