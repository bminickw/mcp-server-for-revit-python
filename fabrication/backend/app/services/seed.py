"""Reference data and (optional) demo data.

Workflow templates and material types here are a starting point that
mirrors a typical mechanical / plumbing shop.  They are all editable in
the Settings UI; nothing is hard-coded elsewhere."""

from __future__ import annotations

from datetime import date, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..core.config import get_settings
from ..core.security import hash_password
from ..models import (
    JointType,
    MaterialType,
    ParameterMapping,
    StageKind,
    User,
    UserRole,
    WorkflowRule,
    WorkflowStage,
    WorkflowTemplate,
)

SHOP = ["shop", "office", "admin"]
QC = ["qc", "office", "admin"]
FIELD = ["field", "office", "admin"]

# code, name, default joint, keywords, color
MATERIAL_TYPES = [
    ("CU-PRESS", "Copper - Press", JointType.press,
     ["copper press", "propress", "press", "cu press"], "#B87333"),
    ("CU-SOLDER", "Copper - Solder / Braze", JointType.solder,
     ["copper", "cu", "type l", "type k", "type m", "solder", "braze"], "#D08A4E"),
    ("CS-WELD", "Carbon Steel - Welded", JointType.butt_weld,
     ["weld", "butt weld", "bw", "a53", "a106", "sch 40 weld", "schedule 40 weld", "carbon steel"], "#6C7A8F"),
    ("CS-GRV", "Carbon Steel - Grooved", JointType.groove,
     ["groove", "grooved", "victaulic", "roll groove", "cut groove"], "#8696AA"),
    ("CS-THD", "Carbon Steel - Threaded", JointType.thread,
     ["thread", "threaded", "npt", "black iron", "malleable"], "#9AA8BA"),
    ("SS-WELD", "Stainless Steel - Welded", JointType.butt_weld,
     ["stainless", "ss", "304", "316", "orbital"], "#A9B6C7"),
    ("SS-PRESS", "Stainless Steel - Press", JointType.press,
     ["stainless press", "ss press"], "#C3CDD9"),
    ("CI-NH", "Cast Iron - No-Hub", JointType.no_hub,
     ["cast iron", "no-hub", "no hub", "nh", "service weight", "dwv ci"], "#3C4858"),
    ("PVC", "PVC / CPVC - Solvent Weld", JointType.solvent,
     ["pvc", "cpvc", "solvent", "dwv pvc", "schedule 40 pvc", "sch 80 pvc"], "#E8ECF1"),
    ("HDPE", "HDPE - Fusion", JointType.fusion,
     ["hdpe", "fusion", "polyethylene", "butt fusion"], "#1F2A3C"),
    ("PEX", "PEX / Pro-Press Poly", JointType.press,
     ["pex", "uponor", "wirsbo"], "#5A6B82"),
    ("HGR", "Hangers & Supports", JointType.other,
     ["hanger", "support", "trapeze", "strut", "unistrut"], "#6FE3D9"),
]

# name, description, default?, stages[(code, name, kind, station, roles, min/unit, unit, requires_qc, requires_photo, checklist)]
WORKFLOWS = [
    ("Copper Press / Solder", "Domestic water, copper press or solder. Cut, assemble, QC, ship.", True, [
        ("PULL", "Material Pull", StageKind.material, "Material", SHOP, 5, "item", False, False, []),
        ("CUT", "Cut", StageKind.cut, "Saw 1", SHOP, 4, "cut", False, False, []),
        ("ASSY", "Assemble", StageKind.assemble, "Bench", SHOP, 8, "joint", False, False, []),
        ("QC", "Quality Control", StageKind.qc, "QC", QC, 2, "joint", True, False,
         ["Joints fully pressed / soldered", "Dimensions match spool drawing", "Tag / label applied",
          "Ends capped", "No visible damage"]),
        ("SHIP", "Ready to Ship", StageKind.ship, "Shipping", SHOP, 3, "spool", False, False, []),
    ]),
    ("Carbon Steel Weld", "Welded steel pipe. Cut and bevel, fit-up, weld, weld QC, paint, ship.", False, [
        ("PULL", "Material Pull", StageKind.material, "Material", SHOP, 5, "item", False, False, []),
        ("CUT", "Cut & Bevel", StageKind.cut, "Plasma / Band Saw", SHOP, 8, "cut", False, False, []),
        ("FIT", "Fit-Up", StageKind.assemble, "Fitting Table", SHOP, 20, "joint", False, False, []),
        ("WELD", "Weld", StageKind.weld, "Weld Bay", SHOP, 35, "joint", False, False, []),
        ("QC", "Weld Inspection", StageKind.qc, "QC", QC, 5, "joint", True, True,
         ["Visual weld inspection (no undercut / porosity)", "Weld map matches joint log",
          "Welder ID stamped", "Dimensions match spool drawing", "Flange bolt holes straddle centerline"]),
        ("PAINT", "Paint / Coat", StageKind.finish, "Paint Booth", SHOP, 10, "spool", False, False, []),
        ("SHIP", "Ready to Ship", StageKind.ship, "Shipping", SHOP, 3, "spool", False, False, []),
    ]),
    ("Grooved / Threaded", "Grooved or threaded steel. Cut, groove or thread, assemble, QC, ship.", False, [
        ("PULL", "Material Pull", StageKind.material, "Material", SHOP, 5, "item", False, False, []),
        ("CUT", "Cut", StageKind.cut, "Band Saw", SHOP, 5, "cut", False, False, []),
        ("PREP", "Groove / Thread", StageKind.prep, "Groover / Threader", SHOP, 6, "cut", False, False, []),
        ("ASSY", "Assemble", StageKind.assemble, "Bench", SHOP, 10, "joint", False, False, []),
        ("QC", "Quality Control", StageKind.qc, "QC", QC, 2, "joint", True, False,
         ["Coupling bolts torqued / pads touching", "Threads doped and tight", "Dimensions match spool drawing",
          "Tag / label applied"]),
        ("SHIP", "Ready to Ship", StageKind.ship, "Shipping", SHOP, 3, "spool", False, False, []),
    ]),
    ("Cast Iron No-Hub", "DWV cast iron. Cut, assemble with no-hub couplings, QC, ship.", False, [
        ("CUT", "Cut", StageKind.cut, "Snap Cutter", SHOP, 4, "cut", False, False, []),
        ("ASSY", "Assemble", StageKind.assemble, "Bench", SHOP, 6, "joint", False, False, []),
        ("QC", "Quality Control", StageKind.qc, "QC", QC, 2, "joint", True, False,
         ["Couplings torqued to spec", "Slope / orientation per drawing", "Tag / label applied"]),
        ("SHIP", "Ready to Ship", StageKind.ship, "Shipping", SHOP, 3, "spool", False, False, []),
    ]),
    ("PVC / CPVC Solvent Weld", "Plastic pipe. Cut, solvent weld, cure, QC, ship.", False, [
        ("CUT", "Cut", StageKind.cut, "Saw 2", SHOP, 3, "cut", False, False, []),
        ("ASSY", "Solvent Weld", StageKind.assemble, "Bench", SHOP, 5, "joint", False, False, []),
        ("CURE", "Cure", StageKind.finish, "Rack", SHOP, 1, "spool", False, False, []),
        ("QC", "Quality Control", StageKind.qc, "QC", QC, 1, "joint", True, False,
         ["Primer and cement witness marks", "Full insertion on all joints", "Tag / label applied"]),
        ("SHIP", "Ready to Ship", StageKind.ship, "Shipping", SHOP, 3, "spool", False, False, []),
    ]),
    ("Hanger Assemblies", "Hanger and trapeze kits. Cut strut / rod, assemble, ship.", False, [
        ("CUT", "Cut Strut & Rod", StageKind.cut, "Strut Saw", SHOP, 3, "cut", False, False, []),
        ("ASSY", "Assemble Kit", StageKind.assemble, "Bench", SHOP, 4, "item", False, False, []),
        ("SHIP", "Ready to Ship", StageKind.ship, "Shipping", SHOP, 2, "spool", False, False, []),
    ]),
]

# material code -> workflow name (global rules)
RULES = {
    "CU-PRESS": "Copper Press / Solder",
    "CU-SOLDER": "Copper Press / Solder",
    "CS-WELD": "Carbon Steel Weld",
    "SS-WELD": "Carbon Steel Weld",
    "CS-GRV": "Grooved / Threaded",
    "CS-THD": "Grooved / Threaded",
    "SS-PRESS": "Copper Press / Solder",
    "CI-NH": "Cast Iron No-Hub",
    "PVC": "PVC / CPVC Solvent Weld",
    "HDPE": "Carbon Steel Weld",
    "PEX": "Copper Press / Solder",
    "HGR": "Hanger Assemblies",
}

# target, label, source params (first match wins), category filter, transform, required
PARAMETER_MAPPINGS = [
    # spool level (read from the first element on the spool, or the view/sheet)
    ("spool.name", "Spool Name", ["Spool Name", "SBIM_Spool", "Fabrication Spool Name", "MSUITE_Spool", "STRATUS_Package"], None, "trim", True),
    ("spool.service", "Service Abbreviation", ["Fabrication Service Abbreviation", "System Abbreviation", "SBIM_Service"], None, "upper", False),
    ("spool.system", "System / Service Name", ["Fabrication Service Name", "Fabrication Service", "System Type", "System Name"], None, "trim", False),
    ("spool.level", "Level", ["Reference Level", "Level", "Schedule Level", "SBIM_Level"], None, "trim", False),
    ("spool.material_hint", "Material Type Hint", ["SBIM_Material_Type", "Specification", "Fabrication Specification", "Material"], None, "trim", False),
    ("spool.priority", "Priority", ["SBIM_Priority"], None, "lower", False),
    # package level
    ("package.name", "Package / Sheet Number", ["Sheet Number"], "Sheets", "trim", True),
    ("package.sheet_name", "Sheet Name", ["Sheet Name"], "Sheets", "trim", False),
    ("package.due_date", "Package Due Date", ["SBIM_Due_Date", "Due Date"], "Sheets", "date", False),
    # item level
    ("item.item_number", "Item Number (tag)", ["Item Number", "Mark", "SBIM_Item"], None, "trim", False),
    ("item.description", "Description", ["Product Entry", "Fabrication Product Entry", "Description", "Family and Type"], None, "trim", False),
    ("item.size", "Size", ["Size", "Product Size", "Overall Size", "Diameter"], None, "trim", True),
    ("item.length_in", "Length (in)", ["Length", "Centerline Length", "Overall Length"], None, "feet_to_inches", False),
    ("item.cut_length_in", "Cut Length (in)", ["Cut Length", "SBIM_Cut_Length", "Fabrication Cut Length"], None, "feet_to_inches", False),
    ("item.material", "Material", ["Material", "Fabrication Material", "Pipe Material", "Segment Material"], None, "trim", False),
    ("item.specification", "Specification", ["Specification", "Fabrication Specification", "Pipe Segment"], None, "trim", False),
    ("item.service", "Item Service", ["Fabrication Service Abbreviation", "System Abbreviation"], None, "upper", False),
    ("item.insulation", "Insulation", ["Insulation Specification", "Insulation Type", "Insulation Thickness"], None, "trim", False),
    ("item.weight_lb", "Weight (lb)", ["Weight", "Fabrication Weight"], None, "number", False),
    ("item.attrs.end_prep_1", "End Prep 1", ["SBIM_End_Prep_1", "Connector 1 Type", "End 1"], None, "trim", False),
    ("item.attrs.end_prep_2", "End Prep 2", ["SBIM_End_Prep_2", "Connector 2 Type", "End 2"], None, "trim", False),
    ("item.attrs.alias", "Alias / Short Description", ["Alias", "Fabrication Alias"], None, "trim", False),
    ("item.attrs.comments", "Comments", ["Comments", "Fabrication Notes", "Notes"], None, "trim", False),
    ("item.attrs.elevation", "Bottom Elevation", ["Bottom Elevation", "Bottom of Pipe", "Offset"], None, "trim", False),
]


def seed_reference(db: Session) -> None:
    settings = get_settings()

    if db.scalars(select(User).where(User.email == settings.admin_email)).first() is None:
        db.add(User(email=settings.admin_email, full_name="Administrator",
                    hashed_password=hash_password(settings.admin_password), role=UserRole.admin))

    mts = {}
    for i, (code, name, jt, kws, color) in enumerate(MATERIAL_TYPES):
        mt = db.scalars(select(MaterialType).where(MaterialType.code == code)).first()
        if mt is None:
            mt = MaterialType(code=code, name=name, default_joint_type=jt, match_keywords=kws,
                              color=color, sort_order=(i + 1) * 10)
            db.add(mt)
        mts[code] = mt

    wfs = {}
    for name, desc, is_default, stages in WORKFLOWS:
        w = db.scalars(select(WorkflowTemplate).where(WorkflowTemplate.name == name)).first()
        if w is None:
            w = WorkflowTemplate(name=name, description=desc, is_default=is_default)
            db.add(w)
            for seq, (code, sname, kind, station, roles, mins, unit, rq, rp, checklist) in enumerate(stages, 1):
                w.stages.append(WorkflowStage(
                    sequence=seq, code=code, name=sname, kind=kind, station=station,
                    allowed_roles=roles, estimated_minutes_per_unit=mins, unit=unit,
                    requires_qc_signoff=rq, requires_photo=rp, checklist=checklist,
                ))
        wfs[name] = w
    db.flush()

    for code, wname in RULES.items():
        mt, w = mts[code], wfs[wname]
        exists = db.scalars(select(WorkflowRule).where(
            WorkflowRule.material_type_id == mt.id, WorkflowRule.project_id.is_(None))).first()
        if exists is None:
            db.add(WorkflowRule(material_type_id=mt.id, workflow_id=w.id))

    if db.scalars(select(ParameterMapping)).first() is None:
        for i, (target, label, sources, cat, transform, required) in enumerate(PARAMETER_MAPPINGS):
            db.add(ParameterMapping(target_field=target, label=label, source_params=sources,
                                    category_filter=cat, transform=transform, is_required=required,
                                    sort_order=(i + 1) * 10))
    db.commit()


def seed_demo(db: Session) -> None:
    """A small demo job so the UI is not empty on first run."""
    from ..schemas.ingest import (IngestItem, IngestPackage, IngestProject, IngestSource,
                                  IngestSpool, RevitIngestPayload)
    from .ingest import ingest_revit
    from .workflow import apply_action, approve_package
    from ..models import Package, Project, StageEventAction

    if db.scalars(select(Project).where(Project.job_code == "DEMO101")).first() is not None:
        return

    demo_users = [
        ("brandon@spatialbim.com", "Brandon (Office)", UserRole.office, "office"),
        ("shop@spatialbim.com", "Shop Floor", UserRole.shop, "shop"),
        ("qc@spatialbim.com", "QC Inspector", UserRole.qc, "qc"),
        ("field@spatialbim.com", "Field Crew", UserRole.field, "field"),
        ("viewer@spatialbim.com", "Customer Viewer", UserRole.viewer, "viewer"),
    ]
    users = {}
    for email, name, role, pw in demo_users:
        u = db.scalars(select(User).where(User.email == email)).first()
        if u is None:
            u = User(email=email, full_name=name, hashed_password=hash_password(pw), role=role)
            db.add(u)
        users[role] = u
    db.flush()

    def cu_items(prefix, n):
        items = []
        for i in range(1, n + 1):
            if i % 3 == 0:
                items.append(IngestItem(revit_unique_id=f"{prefix}-{i}", item_number=str(i),
                                        category="MEP Fabrication Pipework", description="90 Elbow Press",
                                        size='1 1/2"', material="Copper Type L", specification="Copper Press",
                                        service="DCW", joint_count=2))
            else:
                items.append(IngestItem(revit_unique_id=f"{prefix}-{i}", item_number=str(i),
                                        category="MEP Fabrication Pipework", description="Pipe",
                                        size='1 1/2"', length_in=round(38.5 + i * 7.25, 2),
                                        material="Copper Type L", specification="Copper Press", service="DCW"))
        return items

    def cs_items(prefix, n):
        items = []
        for i in range(1, n + 1):
            if i % 2 == 0:
                items.append(IngestItem(revit_unique_id=f"{prefix}-{i}", item_number=str(i),
                                        category="MEP Fabrication Pipework", description="90 LR Elbow BW",
                                        size='4"', material="Carbon Steel A234 WPB", specification="Sch 40 Weld",
                                        service="HHWS", joint_count=2, weight_lb=9.5))
            else:
                items.append(IngestItem(revit_unique_id=f"{prefix}-{i}", item_number=str(i),
                                        category="MEP Fabrication Pipework", description="Pipe BE",
                                        size='4"', length_in=round(60 + i * 11.3, 2),
                                        material="Carbon Steel A53 Gr B", specification="Sch 40 Weld",
                                        service="HHWS", weight_lb=round(10.8 * (60 + i * 11.3) / 12, 1),
                                        attrs={"end_prep_1": "BE", "end_prep_2": "BE"}))
        return items

    today = date.today()
    payload = RevitIngestPayload(
        source=IngestSource(file_name="DEMO101-SB-00-ZZ-3D-P-00001.rvt", pushed_by="seed"),
        project=IngestProject(job_code="DEMO101", job_number="26-0001", name="Demo Medical Office Building",
                              customer="Demo Mechanical Contractor"),
        packages=[
            IngestPackage(name="L-01_DW-S-01-B-01", sheet_name="LEVEL 01 DOMESTIC WATER SECTOR 01 BUNDLE 01",
                          level="Level 1", area="Sector 1", system="DW", due_date=today + timedelta(days=7),
                          spools=[
                              IngestSpool(name="L-01_DCW-S-01-B-01-001", service="DCW", system="Domestic Cold Water",
                                          revit_view_name="3D View: L01_DW-SECTOR-1-BUNDLE-01", items=cu_items("a", 7)),
                              IngestSpool(name="L-01_DHW-S-01-B-01-002", service="DHW", system="Domestic Hot Water",
                                          items=cu_items("b", 5)),
                              IngestSpool(name="L-01_DHWC-S-01-B-01-003", service="DHWC", system="Domestic Hot Water Circ",
                                          items=cu_items("c", 4)),
                          ]),
            IngestPackage(name="L-02_DW-S-01-B-02", sheet_name="LEVEL 02 DOMESTIC WATER SECTOR 01 BUNDLE 02",
                          level="Level 2", area="Sector 1", system="DW", due_date=today + timedelta(days=12),
                          spools=[
                              IngestSpool(name="L-02_DCW-S-01-B-02-001", service="DCW", system="Domestic Cold Water",
                                          items=cu_items("d", 6)),
                              IngestSpool(name="L-02_DHW-S-01-B-02-002", service="DHW", system="Domestic Hot Water",
                                          items=cu_items("e", 6)),
                          ]),
            IngestPackage(name="L-01_HHW-S-02-B-01", sheet_name="LEVEL 01 HEATING HOT WATER SECTOR 02 BUNDLE 01",
                          level="Level 1", area="Sector 2", system="HHW", due_date=today + timedelta(days=3),
                          spools=[
                              IngestSpool(name="L-01_HHWS-S-02-B-01-001", service="HHWS", system="Heating Hot Water Supply",
                                          items=cs_items("f", 6), priority="high"),
                              IngestSpool(name="L-01_HHWR-S-02-B-01-002", service="HHWR", system="Heating Hot Water Return",
                                          items=cs_items("g", 5)),
                          ]),
        ],
    )
    ingest_revit(db, payload, users[UserRole.office])

    # move a few spools along so the dashboard has something to show
    project = db.scalars(select(Project).where(Project.job_code == "DEMO101")).first()
    pkgs = {p.name: p for p in project.packages}
    office, shop, qc = users[UserRole.office], users[UserRole.shop], users[UserRole.qc]

    approve_package(db, pkgs["L-01_DW-S-01-B-01"], office)
    approve_package(db, pkgs["L-01_HHW-S-02-B-01"], office)
    db.flush()

    s = {sp.name: sp for p in project.packages for sp in p.spools}
    # spool 1: through pull + cut, in assembly
    sp = s["L-01_DCW-S-01-B-01-001"]
    for _ in range(2):
        apply_action(db, sp, shop, StageEventAction.start)
        for c in sp.cuts:
            c.is_complete = True
        apply_action(db, sp, shop, StageEventAction.complete)
    apply_action(db, sp, shop, StageEventAction.start, notes="Pressing joints")
    # spool 2: complete all the way
    sp = s["L-01_DHW-S-01-B-01-002"]
    for stage in list(sp.workflow.stages):
        actor = qc if stage.kind == StageKind.qc else shop
        apply_action(db, sp, actor, StageEventAction.start)
        for c in sp.cuts:
            c.is_complete = True
        apply_action(db, sp, actor, StageEventAction.complete)
    # steel spool: rejected at weld inspection
    sp = s["L-01_HHWS-S-02-B-01-001"]
    for stage in list(sp.workflow.stages)[:4]:
        apply_action(db, sp, shop, StageEventAction.start)
        for c in sp.cuts:
            c.is_complete = True
        apply_action(db, sp, shop, StageEventAction.complete)
    apply_action(db, sp, qc, StageEventAction.start)
    apply_action(db, sp, qc, StageEventAction.reject, notes="Porosity on joint 3, re-weld",
                 target_stage_id=[st for st in sp.workflow.stages if st.code == "WELD"][0].id)
    sp = s["L-01_HHWR-S-02-B-01-002"]
    apply_action(db, sp, shop, StageEventAction.start)
    db.commit()
