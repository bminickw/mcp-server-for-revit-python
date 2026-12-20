/**
 * Read-only preview mode.
 *
 * When the app is built with VITE_PREVIEW=1 (used for the claude.ai artifact
 * preview), window.fetch is wrapped so every /api/v1 call is answered from a
 * JSON snapshot of the demo database instead of the FastAPI server. Reads are
 * filtered client-side; writes return a friendly 403.
 */
import snapshot from './preview-data.json'
import type { Package, SpoolSummary, Stage, Workflow } from './types'

type Snap = typeof snapshot
const data: Snap = snapshot

const READ_ONLY = 'Read-only preview with demo data. Actions run against the live Spatial BIM Fabrication server, not this preview.'

function json(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } })
}

function userFromAuth(headers: Headers) {
  const auth = headers.get('Authorization') || ''
  const id = auth.replace('Bearer preview-', '')
  return data.users.find((u) => u.id === id) ?? null
}


function filterSpools(p: URLSearchParams): SpoolSummary[] {
  let rows = data.spools as SpoolSummary[]
  const pkgById = new Map((data.packages as Package[]).map((k) => [k.id, k]))
  const g = (k: string) => p.get(k)
  if (g('project_id')) rows = rows.filter((s) => s.project_id === g('project_id'))
  if (g('package_id')) rows = rows.filter((s) => s.package_id === g('package_id'))
  if (g('status')) rows = rows.filter((s) => s.status === g('status'))
  if (g('material_type_id')) rows = rows.filter((s) => s.material_type_id === g('material_type_id'))
  if (g('assigned_to_id')) rows = rows.filter((s) => s.assigned_to_id === g('assigned_to_id'))
  if (g('stage_id')) rows = rows.filter((s) => s.current_stage_id === g('stage_id'))
  if (g('station') || g('stage_kind')) {
    const stages: Stage[] = (data.workflows as Workflow[]).flatMap((w) => w.stages)
    const ids = new Set(stages.filter((st) => (!g('station') || st.station === g('station')) && (!g('stage_kind') || st.kind === g('stage_kind'))).map((st) => st.id))
    rows = rows.filter((s) => s.current_stage_id && ids.has(s.current_stage_id))
    rows = rows.filter((s) => ['approved', 'in_progress'].includes(pkgById.get(s.package_id)?.status ?? ''))
  }
  if (g('q')) {
    const q = g('q')!.toLowerCase()
    rows = rows.filter((s) => s.name.toLowerCase().includes(q) || (s.package_name ?? '').toLowerCase().includes(q) || (s.service ?? '').toLowerCase().includes(q))
  }
  return rows
}

export function installPreview() {
  const real = window.fetch.bind(window)
  window.fetch = async (input: RequestInfo | URL, init?: RequestInit): Promise<Response> => {
    const url = typeof input === 'string' ? input : input instanceof URL ? input.href : input.url
    if (!url.startsWith('/api/v1')) return real(input, init)
    const method = (init?.method ?? 'GET').toUpperCase()
    const u = new URL(url, 'http://preview.local')
    const path = u.pathname.replace('/api/v1', '')
    const p = u.searchParams
    const headers = new Headers(init?.headers as HeadersInit | undefined)

    if (method === 'POST' && path === '/auth/login/json') {
      const body = JSON.parse(String(init?.body ?? '{}'))
      const user = data.users.find((x) => x.email.toLowerCase() === String(body.email ?? '').toLowerCase().trim())
      if (!user) return json({ detail: 'Unknown demo user. Try admin@spatialbim.com, brandon@, shop@, qc@, field@ or viewer@spatialbim.com (any password).' }, 401)
      return json({ access_token: `preview-${user.id}`, token_type: 'bearer' })
    }
    if (method !== 'GET') return json({ detail: READ_ONLY }, 403)

    const me = userFromAuth(headers)
    if (!me) return json({ detail: 'Not authenticated' }, 401)

    let m: RegExpMatchArray | null
    if (path === '/auth/me') return json(me)
    if (path === '/users') return json(data.users)
    if (path === '/projects') return json(data.projects)
    if ((m = path.match(/^\/projects\/([^/]+)$/))) return json(data.projects.find((x) => x.id === m![1]) ?? { detail: 'Not found' }, 200)
    if (path === '/packages') {
      let rows = data.packages as Package[]
      if (p.get('project_id')) rows = rows.filter((k) => k.project_id === p.get('project_id'))
      if (p.get('status')) rows = rows.filter((k) => k.status === p.get('status'))
      return json(rows)
    }
    if ((m = path.match(/^\/packages\/([^/]+)\/spools$/))) return json(filterSpools(new URLSearchParams({ package_id: m[1] })))
    if ((m = path.match(/^\/packages\/([^/]+)\/bom$/))) return json((data.boms as Record<string, unknown>)[m[1]] ?? { package: '', rows: [] })
    if ((m = path.match(/^\/packages\/([^/]+)$/))) return json(data.packages.find((x) => x.id === m![1]))
    if (path === '/spools') {
      const rows = filterSpools(p)
      const limit = Number(p.get('limit') ?? 200)
      const offset = Number(p.get('offset') ?? 0)
      return json({ items: rows.slice(offset, offset + limit), total: rows.length })
    }
    if ((m = path.match(/^\/spools\/([^/]+)$/))) return json((data.spoolDetails as Record<string, unknown>)[m[1]] ?? { detail: 'Not found' })
    if (path === '/workflows') return json(data.workflows)
    if (path === '/workflow-rules') return json(data.workflowRules)
    if (path === '/material-types') return json(data.materialTypes)
    if (path === '/parameter-mappings') return json(data.parameterMappings)
    if (path === '/stations') return json(data.stations)
    if (path === '/shipments') return json(data.shipments)
    if (path === '/dashboard/summary') return json(data.dashboard)
    if (path === '/cut-list') {
      let rows = data.cutList as { is_complete: boolean }[]
      if (p.get('open_only') !== 'false') rows = rows.filter((c) => !c.is_complete)
      return json(rows)
    }
    return json({ detail: `Preview has no data for ${path}` }, 404)
  }
}

export const isPreview = import.meta.env.VITE_PREVIEW === '1'
