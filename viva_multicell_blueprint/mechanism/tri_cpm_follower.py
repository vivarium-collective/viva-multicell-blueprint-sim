"""CPMShapeFollowerProcess — the CPM twin of the tri-coupled composite.

In the tri-coupled system **vertex owns shape** and **CPM owns area**: the CPM cell
does not evolve a free Potts shape, it *follows* the vertex twin. Each step this
process rasterizes the vertex footprints (shifted toward the consensus position by
``offsets``) into a fresh lattice, blends that into the running labels, steps the
``viva_cpm`` world for the membrane texture + true occupied area, relabels to stable
ids, and reports the per-cell occupied area (which drives the vertex/munk target
sizes) and the CPM centroids (which feed the position consensus).

Lifted verbatim from the monolithic ``TriCoupledProcess`` (``mechanism/tri_coupled.py``)
so the coupled system can be authored as a real process-bigraph Composite with this as
one node. The rasterize / relabel / centroid helpers stay shared with that module.

Lazy-initialized from the FIRST vertex footprints it is handed, so its integer CPM ids
track the vertex twin's blueprint ids. In the Composite the stores hand it the previous
step's vertex geometry (the one-step lag the monolith got from ``self._prev``).
"""
from __future__ import annotations

import numpy as np

from process_bigraph import Process

# Shared pure helpers (rasterize / relabel / centroids / blueprint resolve) + palette.
from .tri_coupled import (
    _labels_coms,
    _rasterize,
    _relabel_to_stable,
    _resolve_blueprint,
)


class CPMShapeFollowerProcess(Process):
    """CPM twin that follows the vertex shape and owns the area (see module docstring)."""

    config_schema = {
        "blueprint": "string",         # path / inline YAML (a dict is also accepted at runtime)
        "cpm_res": {"_type": "integer", "_default": 3},     # voxels per µm
        "cpm_temp": {"_type": "float", "_default": 1.0},
        "cpm_mcs": {"_type": "integer", "_default": 1},
        "cpm_blend": {"_type": "float", "_default": 0.9},   # fraction of lattice reseeded from vertex
    }

    def __init__(self, config=None, core=None):
        super().__init__(config, core)
        import viva_cpm.schema as cpm_schema
        self._cpm_schema = cpm_schema

        bp = _resolve_blueprint(self.config.get("blueprint"))
        self._bp_dict = {
            "domain": dict(bp.domain), "cell_types": [dict(c) for c in bp.cell_types],
            "adhesion": [dict(a) for a in (bp.adhesion or [])],
        }
        self.RES = int(self.config.get("cpm_res", 3))
        self.TEMP = float(self.config.get("cpm_temp", 1.0))
        self.MCS = int(self.config.get("cpm_mcs", 1))
        self.BLEND = float(self.config.get("cpm_blend", 0.9))

        ext = self._bp_dict["domain"]["extent_um"]
        self.W, self.H = float(ext[0]), float(ext[1])
        self.nx, self.ny = int(self.W * self.RES), int(self.H * self.RES)
        xs = (np.arange(self.nx) + 0.5) / self.RES
        ys = (np.arange(self.ny) + 0.5) / self.RES
        gx, gy = np.meshgrid(xs, ys, indexing="xy")
        self._pts = np.column_stack([gx.ravel(), gy.ravel()])

        # type name -> integer tag (declaration order), contact (J) matrix, target volume.
        self._tag_of = {t["name"]: i + 1 for i, t in enumerate(self._bp_dict["cell_types"])}
        self._contacts = []
        for a in self._bp_dict.get("adhesion", []):
            ta = 0 if a["a"] == "medium" else self._tag_of.get(a["a"])
            tb = 0 if a["b"] == "medium" else self._tag_of.get(a["b"])
            if ta is not None and tb is not None:
                self._contacts.append({"a": int(ta), "b": int(tb), "j": float(a["strength"])})
        self._tvol = float(self._bp_dict["cell_types"][0].get("target_size", 16)) * self.RES * self.RES

        # Lazy state: established from the first vertex footprints (so ids track vertex).
        self._cpm_id = None       # str(bid) -> integer cpm id
        self._cpm_to_bid = None   # integer cpm id -> str(bid)
        self._type_tag = None     # integer cpm id -> type tag
        self._cpm_labels = None   # flat (nx*ny) int64 label field
        self._nstep = 0

    def inputs(self):
        # the vertex twin's footprints + the consensus offsets that shift them.
        return {"footprints": "map[node]", "offsets": "map[list[float]]"}

    def outputs(self):
        return {
            "positions": "overwrite[map[list[float]]]",   # CPM centroid per cell
            "cpm_area": "overwrite[map[float]]",           # CPM occupied area per cell (owns AREA)
            "cpm_labels": "overwrite[list[integer]]",      # flat label field (for the overlay render)
            "cpm_to_bid": "overwrite[map[string]]",        # str(cpm int id) -> blueprint id (overlay colouring)
        }

    def _cpm_world(self, labels, seed):
        spec = {
            "potts": {"dims": [self.nx, self.ny, 1], "boundary": "noflux",
                      "neighbor_order": 2, "temperature": self.TEMP, "seed": int(seed)},
            "contact": self._contacts,
            "seed_labels": {"labels": [int(x) for x in labels],
                            "types": {int(k): int(v) for k, v in self._type_tag.items()},
                            "default_type": 0, "target_volume": float(self._tvol), "lambda_volume": 1.0},
        }
        return self._cpm_schema.load_world(spec)

    def _init_from_footprints(self, vfoot):
        bids = sorted((vfoot or {}).keys(),
                      key=lambda s: int(s) if str(s).isdigit() else s)
        self._cpm_id = {str(b): i + 1 for i, b in enumerate(bids)}
        self._cpm_to_bid = {v: k for k, v in self._cpm_id.items()}
        self._type_tag = {}
        for b in bids:
            fp = (vfoot or {}).get(b, {}) if isinstance(vfoot.get(b), dict) else {}
            self._type_tag[self._cpm_id[str(b)]] = self._tag_of.get(fp.get("type"), 1)
        self._cpm_labels = _rasterize(vfoot, self._cpm_id, self._pts, self.nx, self.ny)

    def _area_and_positions(self):
        lab = np.asarray(self._cpm_labels)
        cpm_area = {}
        for cid in np.unique(lab):
            if cid == 0:
                continue
            bid = self._cpm_to_bid.get(int(cid))
            if bid:
                cpm_area[str(bid)] = float((lab == cid).sum()) / (self.RES * self.RES)
        positions = _labels_coms(self._cpm_labels, self._pts, self._cpm_to_bid)
        return cpm_area, positions

    def update(self, inputs, interval=1):
        vfoot = inputs.get("footprints") or {}
        offsets = inputs.get("offsets") or {}
        if self._cpm_id is None:
            if not vfoot:
                # nothing to follow yet
                return {"positions": {}, "cpm_area": {}, "cpm_labels": [], "cpm_to_bid": {}}
            self._init_from_footprints(vfoot)          # first step: seed labels from vertex (no blend)
        else:
            # rasterize the vertex footprints (shifted by the consensus offsets) and
            # blend a BLEND fraction of the lattice onto the running labels.
            tgt = _rasterize(vfoot, self._cpm_id, self._pts, self.nx, self.ny, offsets)
            m = (np.random.random(self.nx * self.ny) < self.BLEND) & (tgt > 0)
            self._cpm_labels = self._cpm_labels.copy()
            self._cpm_labels[m] = tgt[m]
        try:
            w = self._cpm_world(self._cpm_labels, seed=self._nstep)
            w.step(self.MCS)
            self._cpm_labels = _relabel_to_stable(w.snapshot(), self._cpm_labels)
        except Exception:
            pass
        self._nstep += 1
        cpm_area, positions = self._area_and_positions()
        return {"positions": positions, "cpm_area": cpm_area,
                "cpm_labels": self._cpm_labels.tolist(),
                "cpm_to_bid": {str(cid): bid for cid, bid in (self._cpm_to_bid or {}).items()}}


class FreeCPMFollowerProcess(CPMShapeFollowerProcess):
    """A standalone (uncoupled) CPM: a ``CPMShapeFollowerProcess`` that self-seeds from the
    blueprint's own initial cells and then evolves as a free Potts model — nothing to follow.

    Used by the divergence composite as the "CPM · alone" arm (the monolith's ``solo='cpm'``
    mode). It takes no footprint/offset input: it synthesises disc footprints from the blueprint
    once to seed the lattice (so its ids track the blueprint ids, exactly like the coupled CPM),
    then on every later step feeds itself empty footprints — which the parent's blend leaves a
    no-op, so the lattice just relaxes under the Potts step. Same ``cpm_labels`` / ``cpm_to_bid``
    outputs as the coupled twin, so the divergence render treats both CPM panels identically.
    """

    def __init__(self, config=None, core=None):
        super().__init__(config, core)
        import math

        from viva_multicell_blueprint.compile._shared import resolve_initial_state
        from .tri_coupled import _resolve_blueprint

        bp = _resolve_blueprint(self.config.get("blueprint"))
        self._seed_foot = {}
        for cell in resolve_initial_state(bp):
            cx, cy = cell["centroid"]
            r = math.sqrt(max(float(cell.get("size", 16)), 1.0) / math.pi)
            xy = [[float(cx + r * math.cos(a)), float(cy + r * math.sin(a))]
                  for a in np.linspace(0, 2 * math.pi, 17)[:-1]]
            self._seed_foot[str(cell["id"])] = {"xy": xy, "type": cell.get("type")}

    def inputs(self):
        return {}   # standalone: nothing to follow

    def update(self, inputs, interval=1):
        seed = self._seed_foot if self._cpm_id is None else {}
        return super().update({"footprints": seed, "offsets": {}}, interval)
