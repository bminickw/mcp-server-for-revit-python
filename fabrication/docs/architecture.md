# Architecture and data model

## Components

```
┌──────────────────────┐   HTTP (localhost:4888x)   ┌──────────────────────┐
│ Revit + pyRevit      │ ◄────────────────────────── │ MCP server (main.py) │ ◄── Claude / any MCP client
│ revit_mcp/           │   /fabrication/extract/     │ tools/               │
│   fabrication.py     │                             │   fabrication_tools  │
│   fab_mapping.py     │                             └──────────┬───────────┘
└──────────────────────┘                                        │ POST /api/v1/ingest/revit  (X-API-Key)
                                                                ▼
┌──────────────────────┐   /api/v1/*  (JWT)          ┌──────────────────────┐
│ React web app        │ ──────────────────────────► │ FastAPI              │──► SQLite / PostgreSQL
│ fabrication/frontend │                             │ fabrication/backend  │
└──────────────────────┘                             └──────────────────────┘
```

The Revit side never talks to the database. It produces a JSON payload; the API owns
all business rules (material matching, workflow resolution, revisions). That keeps the
IronPython code small and lets a future C# add-in or BIMPro-style exporter reuse the
same endpoint.

## Backend layout

```
fabrication/backend/app
├── main.py                 FastAPI app, CORS, lifespan (create tables + seed)
├── core/        config.py (FAB_* env), database.py, security.py (bcrypt + JWT)
├── models/      entities.py — all SQLAlchemy tables and enums
├── schemas/     auth.py, reference.py, production.py, ingest.py (Pydantic v2)
├── services/    workflow.py (engine), ingest.py (Revit upsert), seed.py, serializers.py
└── api/         deps.py (auth/roles), auth.py, reference.py (settings), production.py, ingest.py
```

## Data model

```
User ─┐
      │ role: admin | office | shop | qc | field | viewer
MaterialType ──── WorkflowRule ──── WorkflowTemplate ──── WorkflowStage (sequence, kind, station, roles, checklist)
   (keywords)       (± Project)
Project (job_code) ── Package (sheet number, status, revision, workflow?) ── Spool ── SpoolItem (Revit element)
                                                                              ├── StageEvent  (traveler)
                                                                              ├── TimeEntry   (labor)
                                                                              ├── Cut         (one per straight)
                                                                              ├── Joint       (weld / press / ...)
                                                                              └── QCInspection
Shipment (project) ── ShipmentSpool ── Spool
ActivityLog (audit)      ParameterMapping (Revit param → field)
```

Key invariants:

- `(project, package.name)`, `(package, spool.name)` and `(spool, item.revit_unique_id)`
  are unique: Revit pushes are idempotent upserts.
- A spool's `workflow` is fixed once a `start`/`complete` event exists. Material type can
  still be corrected; the workflow is re-resolved only if no work has started.
- `current_stage_id` is `NULL` once the last stage is complete (`status = complete`).
- `Spool.status`: `not_started` (queued at `current_stage`) → `in_progress` → next stage…
  `on_hold`, `rejected` (sitting at the rework stage), `complete`, `shipped`, `received`,
  `installed`.
- Package status is derived from its spools after every action
  (`approved` → `in_progress` → `complete` → `shipped`), except `pending_approval` and
  `cancelled`, which are set explicitly.

## Workflow engine (`services/workflow.py`)

| Action | Allowed when | Effect |
|--------|--------------|--------|
| `start` | package approved, spool not on hold / finished | status `in_progress`, opens a `TimeEntry`, assigns the user if unassigned |
| `complete` | in progress (or queued) at a stage | closes timers (duration on the event), moves to next stage as `not_started`, or `complete` if last. Cut stages refuse while cuts are open (`data.force` overrides); stages with `requires_photo` need `data.photos`; QC stages need a qc/office/admin user |
| `reject` | at a stage | status `rejected`, `current_stage` = chosen rework stage (default previous) |
| `hold` / `release` | any unfinished spool | pauses / resumes; timers closed on hold |
| `skip` | at a stage | like complete without checks (for office use) |
| `note` | always | event only |

Stage `allowed_roles` restricts who can act; admin always can. Estimated hours =
Σ stage `estimated_minutes_per_unit` × quantity, where quantity depends on the stage
`unit` (`joint`, `cut`, `item`, `lf`, `spool`).

Workflow resolution for a spool: project-specific `WorkflowRule` for its material type →
global rule → the package's workflow → the template flagged `is_default`.

## API surface (all under `/api/v1`)

| Area | Endpoints |
|------|-----------|
| Auth | `POST auth/login` (form), `POST auth/login/json`, `GET auth/me`, `GET/POST users`, `PATCH users/{id}` |
| Settings | `material-types`, `workflows` (+ stages), `workflow-rules` (PUT upsert), `parameter-mappings`, `parameter-mappings/export` |
| Projects | `GET/POST projects`, `GET/PATCH projects/{id}` |
| Packages | `GET/POST packages`, `GET/PATCH packages/{id}`, `POST packages/{id}/approve`, `GET packages/{id}/spools`, `GET packages/{id}/bom` |
| Spools | `GET spools` (filters: project, package, status, stage_kind, stage_id, station, material, assignee, q, due_before), `GET/PATCH spools/{id}`, `POST spools/{id}/action`, `POST spools/bulk-action` |
| Cuts | `GET spools/{id}/cuts`, `PATCH cuts/{id}`, `GET cut-list` |
| Joints | `GET/POST spools/{id}/joints`, `POST spools/{id}/joints/generate`, `PATCH joints/{id}`, `GET joint-log` |
| QC | `POST spools/{id}/inspections` (pass completes the QC stage, fail rejects) |
| Shipping | `GET/POST shipments`, `PATCH shipments/{id}` (status transitions, add/remove spools), `GET shipments/{id}/bol` |
| Dashboard | `GET dashboard/summary?project_id=`, `GET stations` |
| Revit | `POST ingest/revit`, `POST ingest/revit/validate` (bearer office/admin **or** `X-API-Key`) |

Interactive docs: `/docs` (Swagger) and `/redoc`.

## Frontend layout

```
fabrication/frontend/src
├── api/      client.ts (fetch + token), types.ts, hooks.ts (TanStack Query)
├── lib/      auth.tsx (session + role check), format.ts
├── components/ Layout, ui (Panel, Stat, badges, StageTrack, Modal), SpoolTable, PackageTable, ActionBar (start/complete/reject/hold/QC)
└── pages/    Login, Dashboard, Projects, ProjectDetail, Packages, PackageDetail (spools + BOM),
              Spools, SpoolDetail (items / cuts / joints / QC / history), ShopFloor (station queues),
              CutList, Shipments, Settings (workflows, material types, parameter mapping, users)
```

Branding follows spatialbim.com's design tokens: navy `#0B1420` background, brand blue
`#1868B9` / `#3D98E0`, vellum text `#F2F5F9`, cyan accent `#6FE3D9`, Big Shoulders
Display for headings, Inter for body, IBM Plex Mono for codes, the blueprint grid and
"sheet label" motif. Tokens live in `src/index.css` (`@theme`).

## Deployment notes

- Set `FAB_DATABASE_URL=postgresql+psycopg://…` and install the `postgres` extra for
  production; SQLite is for development only.
- Serve `frontend/dist` from any static host (or mount it in FastAPI) and point it at
  the API; in dev Vite proxies `/api`.
- Alembic migrations are not wired yet (tables are created on startup). Add them before
  the first schema change in production.
