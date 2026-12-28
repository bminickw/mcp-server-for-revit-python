# Spatial BIM Fabrication

Internal shop-production tracking for Spatial BIM: push spools from Revit, release
packages to the shop, track material pull, cuts, assembly / welding and QC through a
workflow chosen by material type, then ship and receive in the field. Modeled on the
parts of MSUITE FAB the team already uses (jobs, packages named by sheet number,
spools, custom workflows and stages, pending approvals, joint logs, BOL).

```
Revit (pyRevit Routes)  ──extract──►  MCP tool / push script  ──POST /api/v1/ingest/revit──►  FastAPI  ◄──  React web app
   revit_mcp/fabrication.py           tools/fabrication_tools.py                             fabrication/backend      fabrication/frontend
```

| Part | Stack | Folder |
|------|-------|--------|
| API + workflow engine | Python 3.11+, FastAPI, SQLAlchemy 2, SQLite (dev) / PostgreSQL (prod), JWT | `fabrication/backend` |
| Web app | React 19, TypeScript, Vite, Tailwind 4, TanStack Query | `fabrication/frontend` |
| Revit extraction | pyRevit Routes module (IronPython) + pure-Python mapping engine | `revit_mcp/fabrication.py`, `revit_mcp/fab_mapping.py` |
| MCP tools | `push_to_spatial_fab`, `extract_fabrication_data`, `list_fabrication_parameters`, `list_fabrication_sheets` | `tools/fabrication_tools.py` |

Docs: [MSuite review](docs/msuite-review.md) · [Architecture & data model](docs/architecture.md) ·
[Revit parameter mapping](docs/revit-parameter-mapping.md) · [Roadmap & open questions](docs/roadmap-and-questions.md)

## Quick start (dev)

**One click:** double-click `fabrication/start.bat` on Windows (or run `fabrication/start.sh`
on macOS / Linux). It creates a Python environment, installs packages, starts the API and
the web app, and opens http://localhost:5173. Needs Python 3.11+ and Node.js 20+ installed.

Manual steps:

```bash
# 1. API  (http://127.0.0.1:8000, docs at /docs)
cd fabrication/backend
uv pip install -e ".[test]"          # or: pip install -e ".[test]"
cp .env.example .env                 # set FAB_SECRET_KEY, FAB_INGEST_API_KEY
uvicorn app.main:app --reload

# 2. Web app  (http://localhost:5173, proxies /api to the API)
cd fabrication/frontend
npm install
npm run dev

# 3. Revit side: the pyRevit extension picks up revit_mcp/fabrication.py on reload.
#    Point the MCP server at the API:
export SBFAB_API_URL=http://127.0.0.1:8000
export SBFAB_API_KEY=dev-ingest-key   # must equal FAB_INGEST_API_KEY
```

On first start the API creates the schema, seeds material types, workflow templates,
default parameter mappings, an admin user and (when `FAB_SEED_DEMO=true`) a small demo
job so the screens are not empty.

Demo logins (password = part before the @ for demo users, `admin` for admin):

| Email | Role | Can |
|-------|------|-----|
| admin@spatialbim.com | admin | everything |
| brandon@spatialbim.com | office | projects, approve packages, settings |
| shop@spatialbim.com | shop | start / complete stages, cuts, joints |
| qc@spatialbim.com | qc | inspections, QC sign-off, reject |
| field@spatialbim.com | field | receive shipments |
| viewer@spatialbim.com | viewer | read-only (future customer visibility) |

Change `FAB_ADMIN_EMAIL` / `FAB_ADMIN_PASSWORD` and set `FAB_SEED_DEMO=false` before
anyone else uses it.

## Pushing from Revit

With Revit open on the job model and the MCP server connected:

```
push_to_spatial_fab(scope="sheet", sheet_number="L-01_DW-S-01-B-02")
```

What happens:

1. The MCP tool fetches the current parameter mappings from the API.
2. The pyRevit route collects every fabrication part / pipe / fitting / hanger visible
   in the views placed on that sheet, reads the mapped parameters, groups elements by
   spool name and counts connected connectors for the joint count.
3. The payload is POSTed to `/api/v1/ingest/revit`. The project is matched by job code
   (parsed from the file name, `CLT103-PMI-...rvt` → `CLT103`), the package by sheet
   number, spools by name, items by Revit UniqueId, so re-pushing a revised sheet
   updates in place and bumps the package revision without losing shop history.
4. Each spool gets a material type (keyword match on spec / material / service) and
   from that a workflow (project rule → global rule → package workflow → default).
5. The package appears under **Packages → pending approval**. An office user approves
   it and the spools drop into the first stage's station queue on the Shop Floor page.

`extract_fabrication_data(...)` returns the payload without pushing, and
`list_fabrication_parameters()` shows what parameters exist on the elements in the
active view so you can tune the mapping in Settings.

## Read-only preview build (phone / artifact)

`npm run build:preview` in `fabrication/frontend` builds the web app against a JSON
snapshot of the demo database (`src/api/preview-data.json`, regenerated with
`python scripts/snapshot_preview_data.py src/api/preview-data.json` while the API runs)
instead of a live server. Reads work, writes show a read-only notice. This is what the
claude.ai artifact preview is built from; it is not a deployment.

## Running the tests

Browser smoke test (walks every page and action as admin, shop, QC and viewer, on desktop and phone):
start the API with a fresh demo database and the Vite dev server, then run
`node e2e/smoke.cjs` from `fabrication/frontend`. It prints one line per step and a list of
console errors and failed requests at the end. `node e2e/scenarios.cjs` covers the deeper flows
(Revit push and re-push, reopen for rework, cancel package, shop-floor QC, field receiving).

Randomized API stress test: `python tests/stress_api.py 1 400` from `fabrication/backend` runs
400 random actions as random roles and checks the data invariants (package status derived from
spools, station queues, dashboard counts, no 500s) after every 25 steps.


```bash
cd fabrication/backend && python -m pytest -q          # API + workflow engine (11 tests)
uv run python -m pytest tests/unit -q                  # repo unit tests incl. mapping engine + MCP tools
cd fabrication/frontend && npm run typecheck && npm run build
```
