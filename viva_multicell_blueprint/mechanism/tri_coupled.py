"""Shared, backend-neutral helpers for the tri-coupled composite family.

Blueprint resolution, the geometry emit/position helpers, the vertex->CPM polygon
rasterizer, stable CPM relabelling, and per-cell centroid extraction — plus the
three-way consensus weights. These were extracted from the former monolithic
``TriCoupledProcess`` (retired in favour of the ``tri_coupled`` process-bigraph
composite) and are shared by that composite's nodes (CPMShapeFollowerProcess,
TriConsensusStep, the renderers) and by the particle / divergence / fateful
composites built on it.
"""
from __future__ import annotations

import numpy as np
from matplotlib.path import Path as MplPath

from ..blueprint.model import Blueprint

# position is a three-way consensus; munk OWNS position so it dominates the average.
W_MUNK, W_VERTEX, W_CPM = 0.6, 0.25, 0.15


def _resolve_blueprint(src):
    """Resolve the blueprint config to a Blueprint: a Blueprint, a dict, a path to a
    YAML file, or INLINE YAML text (what the Blueprint Studio posts from its editor)."""
    if isinstance(src, Blueprint):
        return src
    if isinstance(src, dict):
        return Blueprint.from_dict(src)
    import yaml
    from pathlib import Path
    text = str(src)
    p = Path(text)
    if len(text) < 512 and p.exists():          # a path (guard against huge inline text)
        return Blueprint.load(p)
    doc = yaml.safe_load(text)                   # inline YAML
    if not isinstance(doc, dict):
        raise ValueError("blueprint must be a path, inline YAML mapping, or dict")
    return Blueprint.from_dict(doc)


def _emit(inst):
    try:
        return inst._emit() or {}
    except Exception:
        return {}


def _pos(geom, b):
    return {str(c): [float(p[0]), float(p[1])]
            for c, p in (geom.get(b, {}).get("positions", {}) or {}).items()}


def _rasterize(vfoot, cpm_id, pts, nx, ny, offsets=None):
    desired = np.zeros(nx * ny, dtype=np.int64)
    best = np.full(nx * ny, 1e18)
    for bid, fp in (vfoot or {}).items():
        cid = cpm_id.get(str(bid))
        if cid is None or not isinstance(fp, dict):
            continue
        xy = fp.get("xy") or []
        if len(xy) < 3:
            continue
        poly = np.array(xy, float)
        if offsets and str(bid) in offsets:
            poly = poly + np.asarray(offsets[str(bid)], float)
        inside = MplPath(poly).contains_points(pts)
        if not inside.any():
            continue
        cx, cy = poly[:, 0].mean(), poly[:, 1].mean()
        d = (pts[:, 0] - cx) ** 2 + (pts[:, 1] - cy) ** 2
        take = inside & (d < best)
        desired[take] = cid
        best[take] = d[take]
    return desired


def _relabel_to_stable(snap, seed_lab):
    snap = np.asarray(snap, dtype=np.int64)
    seed_lab = np.asarray(seed_lab, dtype=np.int64)
    out = np.zeros_like(snap)
    for sid in np.unique(snap):
        if sid == 0:
            continue
        mask = snap == sid
        vals, counts = np.unique(seed_lab[mask], return_counts=True)
        nz = [(int(c), int(v)) for v, c in zip(vals, counts) if v != 0]
        out[mask] = (max(nz)[1] if nz else int(sid))
    return out


def _labels_coms(labels, pts, cpm_to_bid):
    lab = np.asarray(labels)
    out = {}
    for cid in np.unique(lab):
        if cid == 0:
            continue
        m = lab == cid
        bid = cpm_to_bid.get(int(cid))
        if bid:
            out[bid] = [float(pts[m, 0].mean()), float(pts[m, 1].mean())]
    return out
