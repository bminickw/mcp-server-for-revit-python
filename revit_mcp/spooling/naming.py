# -*- coding: UTF-8 -*-
"""Spool, sheet and view naming plus stable identity across re-runs."""
from __future__ import division

import re


def level_code(level_name, default="L-00"):
    """'Level 01' / 'LEVEL 1' / 'L01' -> 'L-01'. Falls back to default."""
    if not level_name:
        return default
    m = re.search(r"(\d+)", level_name)
    if not m:
        return default
    return "L-{:02d}".format(int(m.group(1)))


def system_code(service_abbrevs):
    """Collapse service abbreviations to the system family used in sheet names.

    DCW / DHW / DHWC -> DW (domestic water), matching existing sheets such
    as L-01_DW-S-01-B-01. Other abbreviations pass through; several
    different families are joined with '+'. ASSUMED rule, to confirm.
    """
    uniq = sorted(set(a for a in service_abbrevs if a))
    if not uniq:
        return "XX"
    families = []
    for abbrev in uniq:
        fam = re.sub(r"^D[CH]W.*$", "DW", abbrev)
        if fam not in families:
            families.append(fam)
    return "+".join(families)


def format_template(template, **tokens):
    """str.format with {seq:02d} support and tolerant of missing tokens."""
    class _Safe(dict):
        def __missing__(self, key):
            return "{" + key + "}"
    try:
        return template.format(**tokens)
    except (KeyError, IndexError, ValueError):
        return template.format_map(_Safe(tokens)) if hasattr(template, "format_map") else template


def sheet_name(config, level, system, sector, bundle):
    return format_template(config.sheet_name_template, level=level, system=system,
                           sector=sector, bundle=bundle)


def spool_name(config, level, service, sector, bundle, seq):
    return format_template(config.spool_name_template, level=level, service=service,
                           sector=sector, bundle=bundle, seq=seq)


def view_name(config, kind, spool, side=""):
    template = config.view_name_templates.get(kind, "{spool}-" + kind)
    return format_template(template, spool=spool, side=side)


def assign_spool_names(components, parts_by_id, config, level=None, sector="01",
                       bundle="01", existing=None):
    """Return {component_index: (spool_id, is_existing)}.

    * If every in-scope part of a component already carries the same
      existing_spool_id, that id is kept (stable numbering on re-run).
    * Mixed ids inside one component mean the detailer moved a field
      joint: the id held by the most parts wins and a warning is issued.
    * New components get the next free sequence number for their
      level/service/sector/bundle prefix.

    ``existing`` is an optional set of spool ids already in the model
    (sheets or parts) so new names never collide.
    """
    existing = set(existing or [])
    results = {}
    warnings = []
    counters = {}

    # First pass: keep existing ids
    for idx, comp in enumerate(components):
        ids = {}
        for pid in comp:
            sid = parts_by_id[pid].existing_spool_id
            if sid:
                ids[sid] = ids.get(sid, 0) + 1
        if ids:
            winner = sorted(ids.items(), key=lambda kv: (-kv[1], kv[0]))[0][0]
            if len(ids) > 1:
                warnings.append("Spool {} contains parts from {} other spool id(s): {}".format(
                    winner, len(ids) - 1, ", ".join(sorted(k for k in ids if k != winner))))
            if winner in [v[0] for v in results.values()]:
                # two components claim the same id: the later one becomes new
                warnings.append("Spool id {} is split across two runs; the smaller run gets a new id".format(winner))
                continue
            results[idx] = (winner, True)
            existing.add(winner)

    # Second pass: name new components
    for idx, comp in enumerate(components):
        if idx in results:
            continue
        services = [parts_by_id[pid].service_abbrev for pid in comp]
        service = _majority(services) or "XX"
        lvl = level or level_code(_majority([parts_by_id[pid].level_name for pid in comp]))
        prefix_key = (lvl, service, sector, bundle)
        seq = counters.get(prefix_key, 0)
        while True:
            seq += 1
            candidate = spool_name(config, lvl, service, sector, bundle, seq)
            if candidate not in existing:
                break
        counters[prefix_key] = seq
        existing.add(candidate)
        results[idx] = (candidate, False)
    return results, warnings


def _majority(values):
    counts = {}
    for v in values:
        if v:
            counts[v] = counts.get(v, 0) + 1
    if not counts:
        return ""
    return sorted(counts.items(), key=lambda kv: (-kv[1], kv[0]))[0][0]
