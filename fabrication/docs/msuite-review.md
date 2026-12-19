# MSuite review (what we are replacing, and how)

Source: msuite.com product pages for FAB, BIM, Mechanical/Plumbing/Piping, the
"What's new in MSUITE FAB 4.0" sheet, and the team's existing BIMPro → FAB spool-upload
workflow (sheet number = package name, Project Manager, Spool Manager, Upload to FAB,
spool map PDF, Pending Approvals on fab.msuite.com).

## MSuite object model and terminology

| MSuite | Meaning | Spatial BIM Fabrication equivalent |
|--------|---------|------------------------------------|
| Job / Project | one contract, e.g. `25-1944D Amazon CLT103 Building D` | `Project` (job_code `CLT103`, job_number `25-1944D`) |
| Package | a release to the shop, named by sheet number, has a workflow and due date, uploaded spool map, sits in Pending Approvals until accepted | `Package` (name = sheet number, `pending_approval` → `approved`, `package_map_url`, `source_revision`) |
| Spool / Drawing | one fabrication drawing with its 3D/2D PDF; the unit of shop tracking | `Spool` (drawing_url, drawing_revision, items, cuts, joints) |
| Workflow | company-defined sequence of **stages**; "conditional workflows based on project specs"; stage controls decide visible data and required actions | `WorkflowTemplate` + `WorkflowStage` (kind, station, roles, required photo, checklist) resolved per spool by `WorkflowRule` (material type ± project) |
| Stage | Cut, Fit, Weld, QC, Paint, Ship, etc. with timers | `StageEvent` traveler + `TimeEntry` timers |
| Priority levels | hold vs rush | `Priority` on package and spool |
| Pending Approvals / Drawing Approval | digital approval before fabrication | `POST /packages/{id}/approve` (office role) |
| Combined BOM | grouped BOM across packages | `GET /packages/{id}/bom` (per package today; multi-package is a filter away) |
| Weld tracking, welder continuity log, joint log from BOL | per-joint records with welder and inspector | `Joint` (type, welder, fitter, WPS, inspected_by) + `GET /joint-log` |
| Rejected material reporting, bulk reject on mobile | QC failures tracked and returned to a stage | reject action with rework stage, `QCInspection` with checklist and defects, bulk-action endpoint |
| Automated timesheets / admin timer controls | passive labor capture, admins can stop timers | timers open on `start`, close on `complete` / `hold` / `reject`; rolls to `actual_hours` (admin stop-all is a TODO) |
| Productivity tracking / earned value | estimated vs actual hours by spool, crew, stage | stage `estimated_minutes_per_unit` × joints/cuts/LF → `estimated_hours`; `actual_hours`; dashboard totals |
| Shipping & delivery: shipment requests, loading, barcode labels, BOL, digital receiving | truck loads and field receipt | `Shipment` (requested → loading → shipped → received), `GET /shipments/{id}/bol` |
| Machine integrations (TigerStop, RazorGauge, Watts, HGG, PypeServer) | cut data to saws | `Cut` records and `GET /cut-list` are the data source; exports are a roadmap item |
| Digital drawings, PDF & 3D markup, attachments, photos at stages | paperless shop | `drawing_url` / `package_map_url` links today; file storage and markup are roadmap |
| Multi-shop, custom permissions by tier / user | role-based access | roles admin / office / shop / qc / field / viewer, stage `allowed_roles`; `Project.shop` field |
| Design integration (Revit, CADmep via BIMPro) | push spools, PDFs, item data from the model | pyRevit route + MCP tools + `/ingest/revit`; mappings are configurable in-app |
| Insights / Power BI exports | analytics | dashboard endpoint; all tables are plain SQL for Power BI later |

## What MSuite does that the framework deliberately leaves for later

- File storage for spool PDFs, spool maps and photos (we store URLs; a storage bucket or
  SharePoint link is the next step).
- Mobile / iPad shop app and barcode or QR scanning (the shop floor page is
  touch-friendly, and spool and package IDs are ready to be encoded in QR labels).
- Machine controller exports (TigerStop CSV is the obvious first one).
- Auto-spooling and sheet creation in Revit (that is MSUITE BIM / BIMPro territory and
  the team keeps using those tools; we only consume the result).
- Customer / GC portal (the `viewer` role and per-project visibility are the hook).

## Design decisions taken from the review

1. **Package = sheet number, exactly as typed.** Everything the team already does in
   BIMPro keys on it, and re-pushing the same sheet must update, not duplicate.
2. **Workflow is chosen by material type, overridable per project and per package.**
   MSuite's "conditional workflows based on project specs" is the feature the user asked
   for ("workflow depending on the material type"), so it is first-class, not a tag.
3. **Approval gate before the shop can touch a spool**, mirroring Pending Approvals.
4. **Every status change is an event with a user and a timer**, so earned value,
   welder continuity and rejected-work reporting fall out of one table.
5. **Parameter mapping is data, not code.** Office users edit it in Settings and the
   next Revit push uses it.
