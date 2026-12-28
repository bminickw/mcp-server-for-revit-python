import { useState } from 'react'
import type { SpoolDetail, SpoolSummary, Stage } from '../api/types'
import { recordInspection, spoolAction, useInvalidatingMutation } from '../api/hooks'
import { useAuth } from '../lib/auth'
import { ErrorNote, Modal } from './ui'

/** Start / Complete / Reject / Hold buttons for a spool, shared by the spool page and the shop floor. */
export default function ActionBar({ spool, stages, compact }: { spool: SpoolSummary | SpoolDetail; stages?: Stage[]; compact?: boolean }) {
  const { can, user } = useAuth()
  const [modal, setModal] = useState<null | 'reject' | 'hold' | 'note' | 'qc'>(null)
  const act = useInvalidatingMutation((b: { action: string; notes?: string; stage_id?: string | null; data?: Record<string, unknown> }) => spoolAction(spool.id, b))
  if (!can('shop', 'qc', 'office', 'field')) return null
  const finished = ['complete', 'shipped', 'received', 'installed'].includes(spool.status)
  const isQc = spool.current_stage_kind === 'qc'
  const qcUser = user?.role === 'qc' || user?.role === 'office' || user?.role === 'admin'
  const sz = compact ? 'btn-sm' : ''
  return (
    <div className="flex flex-wrap gap-1.5 items-center">
      {!finished && spool.status !== 'on_hold' && spool.status !== 'in_progress' && (
        <button className={`btn-primary ${sz}`} onClick={() => act.mutate({ action: 'start' })} disabled={act.isPending}>▶ Start</button>
      )}
      {!finished && spool.status === 'in_progress' && !isQc && (
        <button className={`btn-ok ${sz}`} onClick={() => act.mutate({ action: 'complete' })} disabled={act.isPending}>✓ Complete</button>
      )}
      {!finished && isQc && qcUser && <button className={`btn-ok ${sz}`} onClick={() => setModal('qc')}>◉ Inspect</button>}
      {!finished && spool.status !== 'on_hold' && <button className={`btn-bad ${sz}`} onClick={() => setModal('reject')}>↩ Reject</button>}
      {!finished && spool.status !== 'on_hold' && <button className={`btn-warn ${sz}`} onClick={() => setModal('hold')}>‖ Hold</button>}
      {spool.status === 'on_hold' && <button className={`btn-warn ${sz}`} onClick={() => act.mutate({ action: 'release' })}>Release hold</button>}
      {spool.status === 'complete' && !compact && can('qc', 'office') && stages && stages.length > 0 && <button className={`btn-bad ${sz}`} onClick={() => setModal('reject')}>↩ Reopen for rework</button>}
      {!compact && <button className={`btn-ghost ${sz}`} onClick={() => setModal('note')}>Note</button>}
      <ErrorNote error={act.error} />
      {modal && modal !== 'qc' && (
        <ReasonModal kind={modal} stages={modal === 'reject' ? stages : undefined} currentId={spool.current_stage_id} onClose={() => setModal(null)}
          onSubmit={(notes, stage_id) => { act.mutate({ action: modal, notes, stage_id }); setModal(null) }} />
      )}
      {modal === 'qc' && <QcModal spool={spool} stages={stages ?? []} onClose={() => setModal(null)} />}
    </div>
  )
}

function ReasonModal({ kind, stages, currentId, onClose, onSubmit }: { kind: 'reject' | 'hold' | 'note'; stages?: Stage[]; currentId?: string | null; onClose: () => void; onSubmit: (notes: string, stageId?: string | null) => void }) {
  const [notes, setNotes] = useState('')
  const idx = stages?.findIndex((s) => s.id === currentId) ?? -1
  const [stageId, setStageId] = useState<string>(idx > 0 && stages ? stages[idx - 1].id : idx < 0 && stages?.length ? stages[stages.length - 1].id : '')
  const titles = { reject: idx < 0 ? 'Reopen finished spool for rework' : 'Reject spool / send back for rework', hold: 'Put spool on hold', note: 'Add a note' }
  return (
    <Modal title={titles[kind]} onClose={onClose}>
      {kind === 'reject' && stages && stages.length > 0 && (
        <div className="mb-3"><label className="label">Send back to stage</label>
          <select className="input" value={stageId} onChange={(e) => setStageId(e.target.value)}>
            {stages.filter((_, i) => idx < 0 || i <= idx).map((s) => <option key={s.id} value={s.id}>{s.sequence}. {s.name}</option>)}
          </select></div>
      )}
      <label className="label">{kind === 'note' ? 'Note' : 'Reason'}</label>
      <textarea className="input" rows={3} value={notes} onChange={(e) => setNotes(e.target.value)} autoFocus />
      <div className="flex justify-end gap-2 mt-4"><button className="btn-ghost" onClick={onClose}>Cancel</button>
        <button className={kind === 'reject' ? 'btn-bad' : 'btn-primary'} onClick={() => onSubmit(notes, stageId || null)} disabled={kind !== 'note' && !notes}>Confirm</button></div>
    </Modal>
  )
}

function QcModal({ spool, stages, onClose }: { spool: SpoolSummary; stages: Stage[]; onClose: () => void }) {
  const stage = stages.find((s) => s.id === spool.current_stage_id)
  const [checks, setChecks] = useState<Record<string, boolean>>(Object.fromEntries((stage?.checklist ?? []).map((c) => [c, true])))
  const [defects, setDefects] = useState('')
  const idx = stages.findIndex((s) => s.id === spool.current_stage_id)
  const [rework, setRework] = useState(idx > 0 ? stages[idx - 1].id : '')
  const insp = useInvalidatingMutation((result: 'pass' | 'fail') => recordInspection(spool.id, {
    result, defects, checklist: Object.entries(checks).map(([item, ok]) => ({ item, ok })), rework_stage_id: result === 'fail' ? rework || null : null,
  }))
  const allOk = Object.values(checks).every(Boolean)
  return (
    <Modal title={`QC inspection · ${spool.name}`} onClose={onClose}>
      {stage?.checklist.length ? (
        <ul className="space-y-2 mb-4">{stage.checklist.map((c) => (
          <li key={c}><label className="flex items-center gap-3 text-sm"><input type="checkbox" checked={checks[c]} onChange={(e) => setChecks({ ...checks, [c]: e.target.checked })} />{c}</label></li>
        ))}</ul>
      ) : <p className="text-sm text-vellum-mute mb-3">No checklist configured for this stage.</p>}
      <label className="label">Defects / notes</label>
      <textarea className="input" rows={3} value={defects} onChange={(e) => setDefects(e.target.value)} />
      <div className="mt-3"><label className="label">If failed, rework at</label>
        <select className="input" value={rework} onChange={(e) => setRework(e.target.value)}>{stages.filter((_, i) => i <= idx).map((s) => <option key={s.id} value={s.id}>{s.sequence}. {s.name}</option>)}</select></div>
      <ErrorNote error={insp.error} />
      <div className="flex justify-end gap-2 mt-4">
        <button className="btn-ghost" onClick={onClose}>Cancel</button>
        <button className="btn-bad" onClick={() => insp.mutate('fail', { onSuccess: onClose })} disabled={insp.isPending}>✕ Fail</button>
        <button className="btn-ok" onClick={() => insp.mutate('pass', { onSuccess: onClose })} disabled={insp.isPending || !allOk} title={allOk ? '' : 'All checklist items must pass'}>✓ Pass</button>
      </div>
    </Modal>
  )
}
