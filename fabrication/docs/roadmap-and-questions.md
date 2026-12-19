# Roadmap and open questions

## What exists today (framework v0.1)

- API with auth, roles, projects, packages, spools, items, workflow engine, cuts, joints,
  QC inspections, shipments / BOL, dashboard, settings (material types, workflows,
  rules, parameter mappings, users), Revit ingest. 11 API tests.
- Web app branded for Spatial BIM: dashboard, projects, packages (approval), package
  detail with BOM, spool detail (traveler), shop floor station queues, cut list,
  shipping, settings.
- Revit: pyRevit route that extracts mapped parameters by sheet / view / selection /
  model, MCP tools to extract and push, pure-Python mapping engine with tests.

## Questions for Brandon

1. **Spool name source.** Are spools in your models Revit fabrication spools
   (`FabricationPart.SpoolName`), a BIMPro/MSuite parameter, or your own shared
   parameter? The default tries `Spool Name` → `SBIM_Spool` → `Fabrication Spool Name`
   → `MSUITE_Spool`. Tell me the exact parameter name and I will put it first.
2. **Material / workflow decision.** Is the material type reliably in `Specification`
   (e.g. "Copper Press", "Sch 40 Weld") or should we add `SBIM_Material_Type`? Please
   list the real spec names from the fabrication configuration so the keywords match.
3. **Stations.** What are the physical work cells in the shop (saw names, bench count,
   weld bays, paint)? The seeded stations are placeholders.
4. **Workflows per material.** The seeded templates are: Copper Press/Solder, Carbon
   Steel Weld, Grooved/Threaded, Cast Iron No-Hub, PVC/CPVC, Hanger Assemblies. Which
   are right, which are missing (stainless orbital? duct? medical gas with brazing
   certs?), and which stages need a photo or a QC checklist?
5. **Joints.** Do you want joints created from Revit connectors automatically (current
   behavior counts them; the shop generates numbered joints on demand), or do you number
   joints on the spool sheet (weld map) and want that pushed from the model?
6. **Drawings.** Where should spool PDFs and spool maps live (SharePoint / Dropbox /
   the API's own storage)? Today the app links to a URL per spool / package.
7. **Estimating.** Do you have labor units per joint / per cut you want seeded for
   earned-value tracking, or should we derive them from actuals after a few weeks?
8. **Customer visibility.** For the later "users can log in and see status" step: is
   that per project (a GC sees only their job), and do they need drawings or only
   status?
9. **Hosting.** Internal server, Azure, or a small VPS? That decides PostgreSQL vs
   SQLite and how the Revit push authenticates (API key per user vs shared).
10. **Shipping.** Do you ship by package, by truck with mixed packages, or both? The
    shipment model allows mixed packages on one project today.

## Next steps (proposed order)

1. Confirm parameter names against a real model: run `list_fabrication_parameters` in
   the open job and adjust Settings → Revit parameter mapping; push one sheet with
   `dry_run=True`.
2. Real material types, stations and workflows from the shop.
3. Alembic migrations + PostgreSQL + a deploy (Docker compose for API + static web).
4. File attachments: spool PDF / spool map upload on push (the BIMPro export folder
   already produces them), photos at stages, QC photos.
5. Shop-floor hardening: badge login (badge_id exists), kiosk mode per station, QR
   labels per spool, bulk start/complete.
6. Labor: admin stop-all-timers, daily timesheet export, cost codes per stage.
7. Reports: welder continuity, rejected work, BOL PDF, package status PDF for PMs,
   Power BI-friendly views.
8. Machine export: TigerStop / cut-list CSV from `/cut-list`.
9. pyRevit ribbon button ("Push to Spatial Fab") so pushing does not require the MCP
   client; it can call the same route and POST with `httpx`-free IronPython code.
10. Customer portal scope and per-project visibility.
