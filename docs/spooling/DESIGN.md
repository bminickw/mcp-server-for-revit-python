# Auto-spooling for Revit MEP Fabrication Parts

Status: first build, **not yet run against a live model**. Pure logic is
unit-tested on synthetic copper runs; the Revit adapter needs its first
live test (see "First live test" below).

## Goal

Replace BIMPro spool generation for Spatial BIM's fabrication workflow
while writing the same `M_` shared parameters, so a customer on MSuite
can still upload through BIMPro's Spool Manager. Output consumed by the
Spatial BIM Fabrication app is PDF (one 11x17 sheet per spool), with an
optional JSON sidecar carrying the same BOM / cut list / joint data.

## Decisions recorded (owner, Dec 2026)

| Topic | Decision |
|---|---|
| Relationship to BIMPro | Replaces spool generation; writes `M_` params; never creates `M_` params |
| Fab app input | PDF |
| Delivery | MCP tools through Claude during testing, then a pyRevit ribbon button |
| Elements | MEP Fabrication Parts from an ITM database |
| First material | Copper press and solder, domestic water |
| Field joints | Marked by placing a field-joint / field-weld symbol family |
| Exclusions | Hangers, flanged valves, equipment excluded entirely (they also end a spool) |
| Views | SW isometric + plan always; elevations only as needed, fixed priority; consistent slots; fit viewports |
| Tags | Numbered per spool (restart at 1); default BOM columns for now |
| Cut lengths | Taken from the model `Length` (ITM already carries takeout / insertion) |
| Stock length | Detailers break straights at 20 ft; tool never splits, only warns > 20 ft |
| Sheet | 11x17 |
| Worksharing | Model is workshared; re-runs update sheets in place and keep spool numbers |
| Later | Adding loose / random lengths to a spool; BOM column changes |

## Assumptions made (to confirm)

1. **Naming.** Sheet / package `L-01_DW-S-01-B-01`; spool
   `L-01_DCW-S-01-B-01-01` (package + two-digit sequence). DCW / DHW /
   DHWC collapse to `DW` for the package. Templates in config.
2. **`M_` names** are placeholders (`M_Spool`, `M_Package`, `M_Item`,
   `M_Joint`). Only parameters that exist are written.
3. **Press ball valves** and other non-flanged in-line valves stay in the spool.
4. **Flange / equipment boundaries** are listed in the joint schedule as
   `FIELD (flanged valve)` etc. (`include_boundary_joints`).
5. **Field-joint placement** is loose: snap to nearest joint, warn past 1 inch
   (`field_joint_strict` to reject instead).
6. **Revision behaviour:** existing item numbers are kept, new parts
   append, removed parts leave gaps; `renumber=true` gives a clean 1..N.
7. **Too-long spools:** scale drops through the standard list; below
   1/4"=1' a warning is raised; if it still does not fit the spool is
   flagged for an extra field joint. No automatic match lines yet.
8. **Insulation** is off the BOM (`include_insulation`).
9. **Joint schedule** carries blank WELDER / DATE columns for shop use.

## Architecture

```
tools/spooling_tools.py        MCP tools (thin HTTP wrappers)
        |  POST /spooling/...
revit_mcp/spooling/routes.py   pyRevit Routes endpoints (inside Revit)
revit_mcp/spooling/revit_adapter.py   Revit API read/write (IronPython only)
revit_mcp/spooling/engine.py   pure pipeline  <- unit tested on CPython
    graph.py      scope + exclusions, joints, field-joint snapping, segmentation
    naming.py     level/system codes, templates, stable spool ids
    bom.py        item numbering, BOM, cut list, joint numbering/rows
    layout.py     view choice, scale, 11x17 slots
    dimensions.py end/center/face dimension strings per view
    model.py      plain data classes shared by all layers
    config.py     defaults + spooling_config.json overlay
```

The ribbon button later is a second thin wrapper over
`revit_adapter.run_analyze/run_generate`; nothing in the engine changes.

### Pipeline

1. **Read** fabrication parts (selection expanded along connectivity,
   active view, ids, or all), connectors (origin, direction, fabrication
   connector name = joint type, connected element), field-joint symbol
   instances, existing `SB_SpoolId` / `SB_ItemNumber`, worksharing owner.
2. **Classify**: hangers, excluded categories, flanged valves (valve
   keyword + flange connector), material / service out of scope.
3. **Joints**: one edge per connected connector pair; open ends; edges
   into excluded parts become BOUNDARY.
4. **Field marks** snap to the nearest shop joint and turn it into a FIELD cut.
5. **Segment**: connected components over SHOP edges = spools.
6. **Name**: keep existing ids; otherwise next free sequence.
7. **Number** joints (J1..Jn along a deterministic traversal) and items
   (grouped identical parts, stable across runs).
8. **BOM / cut list / joint rows**.
9. **Layout**: ISO + plan, add elevations while any straight is a dot or
   >70% occluded in all chosen views; one ortho scale per sheet; slots.
10. **Dimensions**: nodes = fitting centers, straight end faces at cuts,
    fitting faces at cuts, straight/straight joints; chains merged along
    an axis; per view only in-plane chains; rows stack below / left of
    the spool; overall string when a view has >1 chain on an axis.
11. **Write** (per spool, own transaction): `SB_` + `M_` params on parts;
    sheet (create or reuse by sheet number = spool name; old views,
    tables and `SB_DIM_*` reference planes deleted); 3D iso with section
    box, non-members hidden, tags; sections for plan / elevations with
    dimensions (face references from geometry, hidden reference planes
    for fitting centers); drafting-view text tables for BOM, cut list,
    joints; viewports in slots. Optional PDF export per sheet + JSON.

### Parameters

| Parameter | On | Purpose |
|---|---|---|
| `SB_SpoolId` | parts, sheets, views | stable identity for in-place updates |
| `SB_ItemNumber` | parts | tag number, kept across runs |
| `SB_JointA`, `SB_JointB` | parts | joint id at connector 0 / 1 |
| `SB_SpoolRevision` | sheets | incremented each rebuild |
| `M_*` | parts, sheets | written only if present (MSuite compatibility) |

`SB_` parameters are created as instance project parameters through a
temporary shared-parameter file; the user's shared parameter file
setting is restored afterwards.

## Open questions for the owner

- Exact `M_` parameter list: names, categories, instance/type, which BIMPro writes back.
- Fabrication configuration name used on CLT101 / 103 / 105.
- Existing field-joint symbol family (RFA or name) or should one be built (Generic Model, face-based).
- Spool / sheet naming rule confirmation; where sector / bundle come from.
- Title block family for 11x17 spools; tag family for Fabrication Pipework; dimension type; view templates.
- Central on ACC or file-based; workset for views / sheets.
- Long spool handling: smaller scale, match lines, or force a field joint.
- Spool-map (bundle overview) sheet: still produced by Spatial Design "Export PDFs", or should this tool make it too.
- Access to CLT examples (Remote Control folder sharing or exported PDFs + screenshots + small RVT).

## First live test (recommended order)

1. Install the extension, confirm `spooling_status` reports fabrication
   parts, the field-joint family count, title blocks and tag family.
2. Select one short copper run and call `spooling_analyze` with
   `scope="selection"`. Check spool split, items, joints, chosen views,
   warnings. Iterate on `spooling_set_config` (material keywords, tag
   family, title block) without touching the model.
3. `spooling_generate` on that single spool with `export_pdf=false`.
   Inspect the sheet: section orientation (plan / elevation frames),
   crop, hidden elements, tags, dimensions. Expected rough edges on a
   first run are listed in the adapter docstring: section box transform
   convention, dimension references, reference-plane visibility.
4. Re-run `spooling_generate` unchanged; confirm the sheet is reused,
   numbers are stable, `SB_SpoolRevision` increments.
5. Move a field joint, re-run, confirm warnings and renumbering behaviour.
6. `export_pdf=true`; check PDF and JSON in `<model folder>/Spools`.

## Later work

- Ribbon button (pyRevit pushbutton) over the same adapter functions.
- Loose / random lengths added to a spool.
- Native Revit schedules instead of text tables if live-updating sheets are wanted.
- Additional materials (PVC, carbon steel welded / grooved) with their joint vocabularies.
- Spool-map / bundle overview sheet.
