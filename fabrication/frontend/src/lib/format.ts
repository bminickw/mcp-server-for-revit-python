import type { PackageStatus, Priority, SpoolStatus, StageKind } from '../api/types'

export const fmtDate = (d?: string | null) => (d ? new Date(d.length <= 10 ? d + 'T00:00:00' : d).toLocaleDateString() : '—')
export const fmtDateTime = (d?: string | null) => (d ? new Date(d).toLocaleString([], { dateStyle: 'short', timeStyle: 'short' }) : '—')
export const fmtNum = (n?: number | null, digits = 1) => (n === null || n === undefined ? '—' : n.toFixed(digits))
export const inchesToFtIn = (inches?: number | null) => {
  if (inches === null || inches === undefined) return '—'
  const ft = Math.floor(inches / 12)
  const rem = inches - ft * 12
  return `${ft}'-${rem.toFixed(2).replace(/\.?0+$/, '')}"`
}
export const title = (s?: string | null) => (s ? s.replace(/_/g, ' ').replace(/\b\w/g, (c) => c.toUpperCase()) : '')

export const spoolStatusColor: Record<SpoolStatus, string> = {
  not_started: 'bg-vellum-mute/20 text-vellum-dim border-vellum-mute/40',
  in_progress: 'bg-brand/20 text-brand-2 border-brand/50',
  on_hold: 'bg-warn/15 text-warn border-warn/50',
  rejected: 'bg-bad/15 text-bad border-bad/50',
  complete: 'bg-ok/15 text-ok border-ok/50',
  shipped: 'bg-cyan/15 text-cyan border-cyan/50',
  received: 'bg-cyan/15 text-cyan border-cyan/50',
  installed: 'bg-cyan/15 text-cyan border-cyan/50',
}
export const packageStatusColor: Record<PackageStatus, string> = {
  pending_approval: 'bg-warn/15 text-warn border-warn/50',
  approved: 'bg-brand/20 text-brand-2 border-brand/50',
  in_progress: 'bg-brand/20 text-brand-2 border-brand/50',
  complete: 'bg-ok/15 text-ok border-ok/50',
  shipped: 'bg-cyan/15 text-cyan border-cyan/50',
  cancelled: 'bg-vellum-mute/20 text-vellum-dim border-vellum-mute/40',
}
export const priorityColor: Record<Priority, string> = {
  low: 'text-vellum-mute', normal: 'text-vellum-dim', high: 'text-warn', rush: 'text-bad font-bold', hold: 'text-warn',
}
export const kindIcon: Record<StageKind, string> = {
  approval: '✓', material: '▤', cut: '✂', prep: '◎', assemble: '⚙', weld: '⚡', qc: '◉', finish: '◆', ship: '▶', field: '⌂',
}
