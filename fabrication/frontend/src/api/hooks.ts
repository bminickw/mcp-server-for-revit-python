import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { api, qs } from './client'
import type {
  Cut, Dashboard, Joint, MaterialType, Package, Page, ParameterMapping, Project, Shipment,
  SpoolDetail, SpoolSummary, Station, User, Workflow, WorkflowRule,
} from './types'

export const useDashboard = (projectId?: string) =>
  useQuery({ queryKey: ['dashboard', projectId], queryFn: () => api<Dashboard>(`/dashboard/summary${qs({ project_id: projectId })}`), refetchInterval: 30_000 })
export const useProjects = () => useQuery({ queryKey: ['projects'], queryFn: () => api<Project[]>('/projects') })
export const useProject = (id?: string) => useQuery({ queryKey: ['projects', id], queryFn: () => api<Project>(`/projects/${id}`), enabled: !!id })
export const usePackages = (params: Record<string, string | undefined> = {}) =>
  useQuery({ queryKey: ['packages', params], queryFn: () => api<Package[]>(`/packages${qs(params)}`) })
export const usePackage = (id?: string) => useQuery({ queryKey: ['packages', id], queryFn: () => api<Package>(`/packages/${id}`), enabled: !!id })
export const useSpools = (params: Record<string, string | number | undefined> = {}, refetch = false) =>
  useQuery({ queryKey: ['spools', params], queryFn: () => api<Page<SpoolSummary>>(`/spools${qs(params)}`), refetchInterval: refetch ? 15_000 : false })
export const useSpool = (id?: string) => useQuery({ queryKey: ['spools', id], queryFn: () => api<SpoolDetail>(`/spools/${id}`), enabled: !!id })
export const useWorkflows = () => useQuery({ queryKey: ['workflows'], queryFn: () => api<Workflow[]>('/workflows') })
export const useRules = () => useQuery({ queryKey: ['workflow-rules'], queryFn: () => api<WorkflowRule[]>('/workflow-rules') })
export const useMaterialTypes = () => useQuery({ queryKey: ['material-types'], queryFn: () => api<MaterialType[]>('/material-types') })
export const useMappings = () => useQuery({ queryKey: ['parameter-mappings'], queryFn: () => api<ParameterMapping[]>('/parameter-mappings') })
export const useUsers = () => useQuery({ queryKey: ['users'], queryFn: () => api<User[]>('/users') })
export const useStations = () => useQuery({ queryKey: ['stations'], queryFn: () => api<Station[]>('/stations'), refetchInterval: 15_000 })
export const useShipments = (params: Record<string, string | undefined> = {}) =>
  useQuery({ queryKey: ['shipments', params], queryFn: () => api<Shipment[]>(`/shipments${qs(params)}`) })
export const useCutList = (params: Record<string, string | undefined> = {}) =>
  useQuery({ queryKey: ['cut-list', params], queryFn: () => api<Cut[]>(`/cut-list${qs(params)}`) })
export const useBom = (packageId?: string) =>
  useQuery({ queryKey: ['bom', packageId], queryFn: () => api<{ package: string; rows: BomRow[] }>(`/packages/${packageId}/bom`), enabled: !!packageId })
export interface BomRow { description: string; size: string; material: string; quantity: number; length_in: number; length_ft: number; spools: string[] }

/** Generic mutation that invalidates everything production-related afterwards. */
export function useInvalidatingMutation<TVars, TOut = unknown>(fn: (v: TVars) => Promise<TOut>, keys: string[] = ['spools', 'packages', 'projects', 'dashboard', 'stations', 'shipments', 'cut-list']) {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: fn,
    onSuccess: () => keys.forEach((k) => qc.invalidateQueries({ queryKey: [k] })),
  })
}

export const spoolAction = (id: string, body: { action: string; notes?: string; stage_id?: string | null; data?: Record<string, unknown> }) =>
  api<SpoolDetail>(`/spools/${id}/action`, { method: 'POST', json: body })
export const updateCut = (id: string, body: Partial<Cut>) => api<Cut>(`/cuts/${id}`, { method: 'PATCH', json: body })
export const updateJoint = (id: string, body: Partial<Joint>) => api<Joint>(`/joints/${id}`, { method: 'PATCH', json: body })
export const generateJoints = (spoolId: string) => api<Joint[]>(`/spools/${spoolId}/joints/generate`, { method: 'POST' })
export const recordInspection = (spoolId: string, body: { result: string; defects?: string; checklist: { item: string; ok: boolean }[]; rework_stage_id?: string | null }) =>
  api<SpoolDetail>(`/spools/${spoolId}/inspections`, { method: 'POST', json: body })
export const approvePackage = (id: string) => api<Package>(`/packages/${id}/approve`, { method: 'POST' })
export const patchPackage = (id: string, body: Partial<Package>) => api<Package>(`/packages/${id}`, { method: 'PATCH', json: body })
export const patchSpool = (id: string, body: Record<string, unknown>) => api<SpoolDetail>(`/spools/${id}`, { method: 'PATCH', json: body })
