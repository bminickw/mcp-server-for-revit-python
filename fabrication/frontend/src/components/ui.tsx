import { useEffect, useState, type ReactNode } from 'react'
import { Link } from 'react-router-dom'
import type { PackageStatus, Priority, SpoolStatus, Stage, StageKind } from '../api/types'
import { kindIcon, packageStatusColor, priorityColor, spoolStatusColor, title } from '../lib/format'

export function PageHeader({ eyebrow, heading, actions, children }: { eyebrow?: ReactNode; heading: ReactNode; actions?: ReactNode; children?: ReactNode }) {
  return (
    <div className="flex flex-wrap items-end justify-between gap-4 mb-6">
      <div>
        {eyebrow && <div className="sheet-label mb-2"><span className="scan-target" />{eyebrow}</div>}
        <h1 className="text-3xl leading-none">{heading}</h1>
        {children && <div className="text-sm text-vellum-dim mt-2">{children}</div>}
      </div>
      {actions && <div className="flex gap-2 items-center">{actions}</div>}
    </div>
  )
}

export function Panel({ title: t, actions, children, className = '' }: { title?: ReactNode; actions?: ReactNode; children: ReactNode; className?: string }) {
  return (
    <section className={`panel ${className}`}>
      {(t || actions) && (
        <header className="flex items-center justify-between px-4 py-2.5 border-b border-line">
          <h3 className="text-sm tracking-widest text-vellum-dim">{t}</h3>
          {actions}
        </header>
      )}
      <div className="p-4 overflow-x-auto">{children}</div>
    </section>
  )
}

export function Stat({ label, value, sub, tone = 'default', to }: { label: string; value: ReactNode; sub?: ReactNode; tone?: 'default' | 'ok' | 'warn' | 'bad' | 'brand'; to?: string }) {
  const colors = { default: 'text-vellum', ok: 'text-ok', warn: 'text-warn', bad: 'text-bad', brand: 'text-brand-2' }
  const body = (
    <div className="panel px-4 py-3 h-full">
      <div className="label">{label}</div>
      <div className={`font-display text-3xl font-extrabold leading-none ${colors[tone]}`}>{value}</div>
      {sub && <div className="text-xs text-vellum-mute mt-1">{sub}</div>}
    </div>
  )
  return to ? <Link to={to} className="block hover:brightness-110">{body}</Link> : body
}

export const SpoolStatusBadge = ({ status }: { status: SpoolStatus }) => (
  <span className={`inline-block border px-2 py-0.5 mono text-[0.65rem] uppercase tracking-wider whitespace-nowrap ${spoolStatusColor[status]}`}>{title(status)}</span>
)
export const PackageStatusBadge = ({ status }: { status: PackageStatus }) => (
  <span className={`inline-block border px-2 py-0.5 mono text-[0.65rem] uppercase tracking-wider whitespace-nowrap ${packageStatusColor[status]}`}>{title(status)}</span>
)
export const PriorityTag = ({ priority }: { priority: Priority }) =>
  priority === 'normal' ? null : <span className={`mono text-[0.65rem] uppercase tracking-wider ${priorityColor[priority]}`}>{priority}</span>

export function Progress({ value, small }: { value: number; small?: boolean }) {
  return (
    <div className={`w-full bg-navy border border-line ${small ? 'h-1.5' : 'h-2.5'}`} title={`${value}%`}>
      <div className="h-full bg-brand-2" style={{ width: `${Math.min(100, Math.max(0, value))}%` }} />
    </div>
  )
}

export function StageTrack({ stages, currentId, status }: { stages: Stage[]; currentId?: string | null; status: SpoolStatus }) {
  const done = ['complete', 'shipped', 'received', 'installed'].includes(status)
  const idx = stages.findIndex((s) => s.id === currentId)
  return (
    <ol className="flex flex-wrap gap-1">
      {stages.map((s, i) => {
        const state = done || (idx >= 0 && i < idx) ? 'done' : i === idx ? (status === 'rejected' ? 'rejected' : status === 'in_progress' ? 'active' : 'next') : 'todo'
        const cls = {
          done: 'bg-ok/20 border-ok/60 text-ok', active: 'bg-brand border-brand-2 text-white', next: 'bg-brand/15 border-brand-2 text-brand-2',
          rejected: 'bg-bad/20 border-bad text-bad', todo: 'bg-navy border-line text-vellum-mute',
        }[state]
        return (
          <li key={s.id} className={`border px-2 py-1 mono text-[0.65rem] uppercase tracking-wider ${cls}`} title={`${s.name} (${s.station ?? s.kind})`}>
            <span className="mr-1">{kindIcon[s.kind as StageKind]}</span>{s.name}
          </li>
        )
      })}
    </ol>
  )
}

export function Empty({ children }: { children: ReactNode }) {
  return <div className="text-sm text-vellum-mute py-8 text-center border border-dashed border-line-strong">{children}</div>
}

export function ErrorNote({ error }: { error: unknown }) {
  if (!error) return null
  return <div className="border border-bad/50 bg-bad/10 text-bad text-sm px-3 py-2 my-2">{(error as Error).message}</div>
}

export function Modal({ title: t, onClose, children, wide }: { title: ReactNode; onClose: () => void; children: ReactNode; wide?: boolean }) {
  return (
    <div className="fixed inset-0 z-50 bg-black/60 flex items-start justify-center p-4 overflow-auto" onClick={onClose}>
      <div className={`panel-strong w-full ${wide ? 'max-w-4xl' : 'max-w-xl'} mt-10`} onClick={(e) => e.stopPropagation()}>
        <header className="flex items-center justify-between px-4 py-3 border-b border-line">
          <h3 className="text-base tracking-widest">{t}</h3>
          <button className="text-vellum-mute hover:text-vellum" onClick={onClose}>✕</button>
        </header>
        <div className="p-4 overflow-x-auto">{children}</div>
      </div>
    </div>
  )
}

/** Checkbox that flips immediately, then reverts if the save fails. */
export function AsyncCheckbox({ checked, onChange, disabled, title }: { checked: boolean; onChange: (v: boolean) => Promise<unknown>; disabled?: boolean; title?: string }) {
  const [v, setV] = useState(checked)
  const [busy, setBusy] = useState(false)
  useEffect(() => { setV(checked) }, [checked])
  return (
    <input type="checkbox" checked={v} disabled={disabled || busy} title={title}
      onChange={async (e) => { const next = e.target.checked; setV(next); setBusy(true); try { await onChange(next) } catch { setV(!next) } finally { setBusy(false) } }} />
  )
}
