export type Role = 'admin' | 'office' | 'shop' | 'qc' | 'field' | 'viewer'
export type SpoolStatus = 'not_started' | 'in_progress' | 'on_hold' | 'rejected' | 'complete' | 'shipped' | 'received' | 'installed'
export type PackageStatus = 'pending_approval' | 'approved' | 'in_progress' | 'complete' | 'shipped' | 'cancelled'
export type Priority = 'low' | 'normal' | 'high' | 'rush' | 'hold'
export type StageKind = 'approval' | 'material' | 'cut' | 'prep' | 'assemble' | 'weld' | 'qc' | 'finish' | 'ship' | 'field'
export type Action = 'start' | 'complete' | 'reject' | 'hold' | 'release' | 'skip' | 'note'

export interface User { id: string; email: string; full_name: string; role: Role; is_active: boolean; badge_id?: string | null; last_login_at?: string | null }

export interface Project {
  id: string; job_code: string; job_number?: string | null; name: string; customer?: string | null; location?: string | null
  status: 'active' | 'on_hold' | 'complete' | 'archived'; revit_file?: string | null; shop?: string | null; notes?: string | null
  created_at: string; package_count: number; spool_count: number; spools_complete: number; percent_complete: number
}

export interface Package {
  id: string; project_id: string; project_job_code?: string | null; project_name?: string | null
  name: string; sheet_number?: string | null; sheet_name?: string | null; level?: string | null; area?: string | null; system?: string | null
  status: PackageStatus; priority: Priority; due_date?: string | null; need_by_date?: string | null; workflow_id?: string | null
  package_map_url?: string | null; notes?: string | null; approved_at?: string | null; source_revision: number
  created_at: string; updated_at: string
  spool_count: number; spools_complete: number; spools_in_progress: number; spools_rejected: number; percent_complete: number
}

export interface Stage {
  id: string; workflow_id: string; sequence: number; code: string; name: string; kind: StageKind; station?: string | null
  requires_qc_signoff: boolean; requires_photo: boolean; allowed_roles: string[]
  estimated_minutes_per_unit?: number | null; unit?: string | null; checklist: string[]
}
export interface Workflow { id: string; name: string; description?: string | null; is_default: boolean; is_active: boolean; stages: Stage[] }
export interface WorkflowRule { id: string; material_type_id: string; project_id?: string | null; workflow_id: string; material_type_code?: string; workflow_name?: string }
export interface MaterialType {
  id: string; code: string; name: string; description?: string | null; default_joint_type: string; match_keywords: string[]
  color?: string | null; is_active: boolean; sort_order: number
}
export interface ParameterMapping {
  id: string; target_field: string; label: string; source_params: string[]; category_filter?: string | null
  transform?: string | null; is_required: boolean; is_active: boolean; sort_order: number; notes?: string | null
}

export interface SpoolSummary {
  id: string; package_id: string; package_name?: string | null; project_id?: string | null; project_job_code?: string | null
  name: string; description?: string | null; service?: string | null; system?: string | null; level?: string | null
  material_type_id?: string | null; material_type_code?: string | null; workflow_id?: string | null; workflow_name?: string | null
  current_stage_id?: string | null; current_stage_name?: string | null; current_stage_kind?: StageKind | null
  status: SpoolStatus; priority: Priority; due_date?: string | null; assigned_to_id?: string | null; assigned_to_name?: string | null
  drawing_url?: string | null; drawing_revision: number; total_length_in?: number | null; weight_lb?: number | null
  joint_count: number; item_count: number; estimated_hours?: number | null; actual_hours: number; percent_complete: number; updated_at: string
}
export interface SpoolItem {
  id: string; item_number?: string | null; category?: string | null; family?: string | null; type_name?: string | null
  description?: string | null; size?: string | null; length_in?: number | null; cut_length_in?: number | null; material?: string | null
  specification?: string | null; service?: string | null; insulation?: string | null; weight_lb?: number | null; quantity: number
  is_cut_item: boolean; attrs: Record<string, unknown>; revit_element_id?: string | null
}
export interface StageEvent {
  id: string; stage_id?: string | null; stage_name?: string | null; action: Action; user_name?: string | null
  notes?: string | null; duration_minutes?: number | null; data: Record<string, unknown>; occurred_at: string
}
export interface Cut {
  id: string; item_id?: string | null; cut_number: number; size?: string | null; cut_length_in?: number | null; material?: string | null
  end_prep_1?: string | null; end_prep_2?: string | null; heat_number?: string | null; machine?: string | null
  is_complete: boolean; cut_by_id?: string | null; cut_at?: string | null; spool_id: string; spool_name?: string | null; package_name?: string | null
}
export interface Joint {
  id: string; joint_number: string; joint_type: string; size?: string | null; status: 'pending' | 'complete' | 'inspected' | 'rejected'
  fitter_id?: string | null; welder_id?: string | null; welder_name?: string | null; weld_procedure?: string | null
  completed_at?: string | null; inspected_at?: string | null; notes?: string | null
}
export interface Inspection {
  id: string; result: 'pass' | 'fail' | 'conditional'; inspector_name?: string | null; checklist: { item: string; ok: boolean; note?: string }[]
  defects?: string | null; inspected_at: string
}
export interface SpoolDetail extends SpoolSummary {
  revit_view_name?: string | null; revit_sheet_number?: string | null; attrs: Record<string, unknown>
  stages: Stage[]; items: SpoolItem[]; events: StageEvent[]; cuts: Cut[]; joints: Joint[]; inspections: Inspection[]
}

export interface Shipment {
  id: string; project_id: string; shipment_number: string; status: 'requested' | 'loading' | 'shipped' | 'received'
  requested_date?: string | null; ship_date?: string | null; carrier?: string | null; truck?: string | null; destination?: string | null
  bol_number?: string | null; notes?: string | null; received_at?: string | null; spool_count: number; spools: SpoolSummary[]
}

export interface Dashboard {
  projects_active: number; packages_pending_approval: number; packages_in_progress: number
  spools_total: number; spools_not_started: number; spools_in_progress: number; spools_complete: number; spools_rejected: number
  spools_on_hold: number; spools_shipped: number; spools_due_this_week: number; spools_overdue: number
  hours_estimated: number; hours_actual: number
  by_stage: { stage_name: string; kind: StageKind; count: number }[]
  by_material: { code: string; name: string; color?: string | null; total: number; complete: number }[]
  recent_events: (StageEvent & { spool_id: string })[]
}
export interface Station { station: string; kinds: StageKind[]; queue: number }
export interface Page<T> { items: T[]; total: number }
