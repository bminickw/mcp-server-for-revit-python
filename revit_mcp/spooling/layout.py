# -*- coding: UTF-8 -*-
"""
Choose the views a spool needs, their scale, and where they sit on the
11x17 sheet.

Rules (owner decisions):
  * SW isometric and plan are always present.
  * Elevations are added one at a time in a fixed priority order only
    while some part is still not "shown". A part is shown when, in at
    least one chosen orthographic view, (a) its axis is not parallel to
    the view direction (a riser is a dot in plan) and (b) less than
    ``occlusion_threshold`` of its projected footprint is covered by
    parts in front of it.
  * One scale for all orthographic views on a sheet, chosen as the
    largest standard scale that fits every ortho view in its slot with a
    band left for dimensions. ISO picks its own scale.
"""
from __future__ import division

from .geometry import bbox_union, dot, is_parallel, normalize, rect_overlap_fraction, sub
from .model import ViewPlan

# Revit world: +X east, +Y north, +Z up. Elevation names are what a
# viewer standing on that side sees. "FRONT" = standing south looking north.
# right / up / view_dir are unit vectors in world coordinates.
ORTHO_FRAMES = {
    "PLAN":   {"right": (1, 0, 0),  "up": (0, 1, 0),  "view_dir": (0, 0, -1)},
    "FRONT":  {"right": (1, 0, 0),  "up": (0, 0, 1),  "view_dir": (0, 1, 0)},
    "RIGHT":  {"right": (0, 1, 0),  "up": (0, 0, 1),  "view_dir": (-1, 0, 0)},
    "BACK":   {"right": (-1, 0, 0), "up": (0, 0, 1),  "view_dir": (0, -1, 0)},
    "LEFT":   {"right": (0, -1, 0), "up": (0, 0, 1),  "view_dir": (1, 0, 0)},
    "BOTTOM": {"right": (1, 0, 0),  "up": (0, -1, 0), "view_dir": (0, 0, 1)},
}

ISO_FRAMES = {
    # eye sits to the SW and above, looking NE and down
    "SW": {"view_dir": (1, 1, -1), "up": (0, 0, 1)},
    "SE": {"view_dir": (-1, 1, -1), "up": (0, 0, 1)},
    "NE": {"view_dir": (-1, -1, -1), "up": (0, 0, 1)},
    "NW": {"view_dir": (1, -1, -1), "up": (0, 0, 1)},
}


def _frame_vectors(view_dir, up_hint):
    """Orthonormal (right, up, view_dir) from a view direction and up hint."""
    from .geometry import cross
    vd = normalize(view_dir)
    right = normalize(cross(vd, up_hint))
    if right == (0.0, 0.0, 0.0):
        right = (1.0, 0.0, 0.0)
    up = normalize(cross(right, vd))
    return right, up, vd


def project_bbox(box, right, up, view_dir):
    """Project a world bbox onto a view frame.

    Returns (xmin, ymin, xmax, ymax, depth_min) where x is along ``right``,
    y along ``up`` and depth increases away from the viewer.
    """
    (x0, y0, z0), (x1, y1, z1) = box
    corners = [(x, y, z) for x in (x0, x1) for y in (y0, y1) for z in (z0, z1)]
    xs = [dot(c, right) for c in corners]
    ys = [dot(c, up) for c in corners]
    ds = [dot(c, view_dir) for c in corners]
    return (min(xs), min(ys), max(xs), max(ys), min(ds))


def part_axis(part):
    """Unit axis of a straight (connector 0 -> 1), or None for fittings."""
    if not part.is_straight or len(part.connectors) < 2:
        return None
    a = part.connectors[0].origin
    b = part.connectors[1].origin
    return normalize(sub(b, a))


def part_shown(part, others, frame, threshold):
    """Is ``part`` adequately shown in this orthographic frame?"""
    if part.bbox is None:
        return True
    axis = part_axis(part)
    if axis is not None and is_parallel(axis, frame["view_dir"]):
        return False
    px0, py0, px1, py1, pdepth = project_bbox(part.bbox, frame["right"], frame["up"], frame["view_dir"])
    covered = 0.0
    for other in others:
        if other.element_id == part.element_id or other.bbox is None:
            continue
        ox0, oy0, ox1, oy1, odepth = project_bbox(other.bbox, frame["right"], frame["up"], frame["view_dir"])
        if odepth >= pdepth:
            continue    # other is behind or level with part
        covered += rect_overlap_fraction((px0, py0, px1, py1), (ox0, oy0, ox1, oy1))
        if covered >= threshold:
            return False
    return True


def choose_views(parts, config):
    """Return the list of ViewPlan (ISO, PLAN, then needed elevations)."""
    iso_frame = ISO_FRAMES.get(config.iso_direction, ISO_FRAMES["SW"])
    right, up, vd = _frame_vectors(iso_frame["view_dir"], iso_frame["up"])
    views = [ViewPlan("ISO", right=right, up=up, view_dir=vd)]

    plan_frame = _unit_frame(ORTHO_FRAMES["PLAN"])
    chosen_frames = [plan_frame]
    views.append(ViewPlan("PLAN", right=plan_frame["right"], up=plan_frame["up"], view_dir=plan_frame["view_dir"]))

    threshold = float(config.occlusion_threshold)
    remaining = [p for p in parts if not part_shown(p, parts, plan_frame, threshold)]
    for side in config.elevation_priority:
        if not remaining:
            break
        frame = _unit_frame(ORTHO_FRAMES[side])
        newly = [p for p in remaining if part_shown(p, parts, frame, threshold)]
        if not newly:
            continue
        chosen_frames.append(frame)
        views.append(ViewPlan("ELEV", side=side, right=frame["right"], up=frame["up"], view_dir=frame["view_dir"]))
        remaining = [p for p in remaining if p not in newly]
    return views, [p.element_id for p in remaining]


def _unit_frame(frame):
    return {"right": normalize(frame["right"]), "up": normalize(frame["up"]),
            "view_dir": normalize(frame["view_dir"])}


def view_extent_ft(bbox, view, margin_ft):
    """Paper-independent (width_ft, height_ft) of the spool in a view."""
    x0, y0, x1, y1, _ = project_bbox(bbox, view.right, view.up, view.view_dir)
    return (x1 - x0 + 2 * margin_ft, y1 - y0 + 2 * margin_ft)


def fits(extent_ft, scale, slot, dim_band_in=0.0):
    """Does an extent (ft) fit a slot (in) at 1:scale leaving dim bands?"""
    w_in = extent_ft[0] * 12.0 / scale
    h_in = extent_ft[1] * 12.0 / scale
    return w_in + 2 * dim_band_in <= slot[2] and h_in + 2 * dim_band_in <= slot[3]


def pick_scale(extents_and_slots, scales, dim_band_in):
    """Largest scale (smallest N) where every (extent, slot) pair fits.

    Returns (scale, fitted) with fitted False when even the smallest
    scale overflows; the smallest scale is returned in that case.
    """
    for scale in sorted(scales):
        if all(fits(ext, scale, slot, dim_band_in) for ext, slot in extents_and_slots):
            return scale, True
    return max(scales), False


def assign_slots(views, config):
    """Fill ViewPlan.slot. Elevations split the ELEV slot evenly."""
    elevs = [v for v in views if v.kind == "ELEV"]
    ex, ey, ew, eh = config.slot("ELEV")
    gap = 0.25
    n = len(elevs)
    for view in views:
        if view.kind == "ISO":
            view.slot = config.slot("ISO")
        elif view.kind == "PLAN":
            view.slot = config.slot("PLAN")
    if n:
        w = (ew - gap * (n - 1)) / n
        for i, view in enumerate(elevs):
            view.slot = (ex + i * (w + gap), ey, w, eh)
    return views


def plan_layout(parts, bbox, config):
    """Choose views, slots and scales. Returns (views, warnings, unshown_ids)."""
    warnings = []
    views, unshown = choose_views(parts, config)
    assign_slots(views, config)
    margin = float(config.view_margin_ft)
    band = float(config.dimension_band_in)

    ortho = [v for v in views if v.kind != "ISO"]
    pairs = [(view_extent_ft(bbox, v, margin), v.slot) for v in ortho]
    scale, ok = pick_scale(pairs, config.ortho_scales, band)
    if not ok:
        warnings.append("Spool does not fit the sheet at 1:{}; consider adding a field joint".format(scale))
    elif scale > config.min_ortho_scale:
        warnings.append("Orthographic views fell to 1:{} (smaller than preferred 1:{})".format(
            scale, config.min_ortho_scale))
    for v in ortho:
        v.scale = scale

    iso = views[0]
    iso_scale, iso_ok = pick_scale([(view_extent_ft(bbox, iso, margin), iso.slot)], config.iso_scales, 0.0)
    iso.scale = iso_scale
    if not iso_ok:
        warnings.append("Isometric does not fit its slot even at 1:{}".format(iso_scale))
    if unshown:
        warnings.append("{} part(s) could not be shown clearly in any orthographic view: {}".format(
            len(unshown), ", ".join(str(i) for i in unshown)))
    return views, warnings, unshown


def spool_bbox(parts):
    return bbox_union([p.bbox for p in parts if p.bbox])
