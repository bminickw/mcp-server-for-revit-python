# Revit → Spatial BIM Fabrication parameter mapping

The push reads Revit parameters by **name**, through a mapping table that lives in the
API (`Settings → Revit parameter mapping`) and is fetched by the MCP tool on every push.
If the API is unreachable, `revit_mcp/fab_mapping.py` falls back to the same defaults.

## How a mapping row works

| Field | Meaning |
|-------|---------|
| `target_field` | where the value lands: `package.*`, `spool.*`, `item.*`, or free-form `spool.attrs.<key>` / `item.attrs.<key>` |
| `source_params` | Revit parameter names tried **in order**; first one present with a non-empty value wins. Type parameters are read first and instance parameters override them |
| `category_filter` | only apply to elements of this Revit category (e.g. `Sheets`, `Pipes`, `MEP Fabrication Pipework`); blank = any |
| `transform` | `trim`, `upper`, `lower`, `number`, `feet_to_inches` (Revit stores lengths in feet), `date` |
| `is_required` | missing values are reported as warnings on the push |

Spool-level fields are taken from the first element on the spool that has them.

## Default mappings (seeded)

| Target | Revit parameters tried | Notes |
|--------|------------------------|-------|
| `spool.name` | Spool Name, SBIM_Spool, Fabrication Spool Name, MSUITE_Spool, STRATUS_Package | **required**; fabrication parts also expose the API `SpoolName` property under "Spool Name" |
| `spool.service` | Fabrication Service Abbreviation, System Abbreviation, SBIM_Service | DCW / DHW / DHWC / HHWS … |
| `spool.system` | Fabrication Service Name, Fabrication Service, System Type, System Name | |
| `spool.level` | Reference Level, Level, Schedule Level, SBIM_Level | |
| `spool.material_hint` | SBIM_Material_Type, Specification, Fabrication Specification, Material | keyword-matched to a Material Type |
| `spool.priority` | SBIM_Priority | low / normal / high / rush / hold |
| `package.name` | Sheet Number (Sheets) | the route sets this from the sheet when scope = sheet |
| `package.sheet_name` | Sheet Name (Sheets) | |
| `package.due_date` | SBIM_Due_Date, Due Date (Sheets) | |
| `item.item_number` | Item Number, Mark, SBIM_Item | the tag on the drawing |
| `item.description` | Product Entry, Fabrication Product Entry, Description, Family and Type | |
| `item.size` | Size, Product Size, Overall Size, Diameter | **required** |
| `item.length_in` | Length, Centerline Length, Overall Length | feet → inches |
| `item.cut_length_in` | Cut Length, SBIM_Cut_Length, Fabrication Cut Length | feet → inches; falls back to length |
| `item.material` | Material, Fabrication Material, Pipe Material, Segment Material | |
| `item.specification` | Specification, Fabrication Specification, Pipe Segment | |
| `item.service` | Fabrication Service Abbreviation, System Abbreviation | |
| `item.insulation` | Insulation Specification, Insulation Type, Insulation Thickness | |
| `item.weight_lb` | Weight, Fabrication Weight | |
| `item.attrs.end_prep_1/2` | SBIM_End_Prep_1/2, Connector 1/2 Type, End 1/2 | BE / PE / GRV / THD → cut list |
| `item.attrs.alias` | Alias, Fabrication Alias | |
| `item.attrs.comments` | Comments, Fabrication Notes, Notes | |
| `item.attrs.elevation` | Bottom Elevation, Bottom of Pipe, Offset | |

Always sent regardless of mapping: Revit element id and UniqueId, category, family,
type name, `is_cut_item` (fabrication `IsAStraight()` or category Pipes/Ducts), and the
number of connected connectors (→ spool `joint_count` = connected ends ÷ 2).

## Recommended shared parameters (`SBIM_*`)

The defaults work with out-of-the-box MEP Fabrication Parts parameters. To make the
push deterministic across projects, add a small shared-parameter set to the fabrication
template and map it first in the list:

| Shared parameter | On | Purpose |
|------------------|----|---------|
| `SBIM_Spool` | parts, pipes, fittings | spool name when not using Revit's fabrication spool |
| `SBIM_Material_Type` | parts (type or instance) | explicit material-type code (`CU-PRESS`, `CS-WELD`, …) so no keyword guessing |
| `SBIM_Cut_Length` | straights | fabrication cut length when it differs from centerline length |
| `SBIM_End_Prep_1`, `SBIM_End_Prep_2` | straights | BE / PE / GRV / THD / PRESS |
| `SBIM_Priority` | sheets or parts | rush / hold |
| `SBIM_Due_Date` | sheets | package due date |
| `SBIM_Item` | parts | item number if not using Revit's Item Number |

## Material type matching

Each Material Type has `match_keywords`. The spool's material hint plus its service,
system, item materials and specifications are joined into one string and the longest
matching keyword wins (`"copper press"` beats `"copper"`). Set `SBIM_Material_Type` or
pass `material_type_code` in the payload to skip matching entirely. Unmatched spools get
the default workflow and a warning on the push result.

## Payload format (`POST /api/v1/ingest/revit`)

```json
{
  "source":  {"app": "revit", "app_version": "2025", "file_name": "CLT103-PMI-10-ZZ-3D-P-00001.rvt",
              "pushed_by": "bminick", "pushed_at": "2026-01-15T10:22:00"},
  "project": {"job_code": "CLT103", "job_number": "25-1944D", "name": "Amazon CLT103 Building D"},
  "packages": [{
    "name": "L-01_DW-S-01-B-02", "sheet_number": "L-01_DW-S-01-B-02",
    "sheet_name": "LEVEL 01 DOMESTIC WATER SECTOR 01 BUNDLE 02", "level": "Level 1",
    "system": "DW", "due_date": "2026-01-22", "workflow_name": null, "package_map_url": null,
    "spools": [{
      "name": "L-01_DCW-S-01-B-02-001", "service": "DCW", "system": "Domestic Cold Water",
      "level": "Level 1", "material_type_code": null, "material_hint": "Copper Press",
      "revit_view_name": "3D View: L01_DW-SECTOR-1-BUNDLE-02", "joint_count": 6,
      "items": [{
        "revit_element_id": "812345", "revit_unique_id": "7c1b…-000c654f",
        "item_number": "1", "category": "MEP Fabrication Pipework", "description": "Pipe",
        "size": "1 1/2\"", "length_in": 61.25, "cut_length_in": 61.25,
        "material": "Copper Type L", "specification": "Copper Press", "service": "DCW",
        "quantity": 1, "is_cut_item": true, "attrs": {"end_prep_1": "PRESS", "end_prep_2": "PRESS"}
      }]
    }]
  }],
  "replace_items": true
}
```

Authentication: header `X-API-Key: <FAB_INGEST_API_KEY>` (machine push) or a bearer
token of an office/admin user. `POST /ingest/revit/validate` dry-runs the payload.

## Scopes supported by the Revit route

| `scope` | Elements | Package name |
|---------|----------|--------------|
| `sheet` + `sheet_number` | every fab element in the 3D/plan/section views placed on the sheet | the sheet number (the team's existing convention) |
| `view` (+ `view_name`) | elements visible in that view (default: active view) | view name unless `package_name` given; elements without a spool name fall into a spool named after the view |
| `selection` | current selection | `package_name` or auto |
| `model` | whole model | `package_name` or auto; useful for a first bulk load |
