"""TriConsensusStep — the position consensus of the tri-coupled composite.

**munk owns position**: each cell's position is a munk-weighted average of its CPM,
vertex and munk centroids. This Step computes that consensus and the two signals the
twins consume from it:

* ``nudge``  — the consensus position; munk springs toward it each step.
* ``offsets`` — ``consensus − vertex position``; the CPM twin shifts the vertex footprints
  by this before rasterizing, so the CPM shape is laid down AT the consensus.

Pure function of the three position maps — lifted from ``TriCoupledProcess.update`` so the
coupled system can be a real Composite with the consensus as an explicit node. In the
Composite the stores hand it the previous step's centroids (the one-step lag the monolith
got from ``self._prev``).
"""
from __future__ import annotations

import numpy as np

from process_bigraph import Step

from ..compile.base import sorted_cell_ids
from .tri_coupled import W_CPM, W_MUNK, W_VERTEX


def _posmap(m):
    """Normalise a positions store to ``{str(id): [x, y]}`` floats."""
    return {str(c): [float(p[0]), float(p[1])]
            for c, p in (m or {}).items() if p is not None and len(p) >= 2}


class TriConsensusStep(Step):
    """Three-way munk-weighted position consensus → nudge + offsets (see module docstring)."""

    config_schema = {}

    def inputs(self):
        return {
            "cpm_positions": "map[list[float]]",
            "vertex_positions": "map[list[float]]",
            "munk_positions": "map[list[float]]",
        }

    def outputs(self):
        return {
            "nudge": "overwrite[map[list[float]]]",     # consensus position (munk springs to it)
            "offsets": "overwrite[map[list[float]]]",   # consensus − vertex (shifts the CPM raster)
        }

    def update(self, inputs):
        cp = _posmap(inputs.get("cpm_positions"))
        vp = _posmap(inputs.get("vertex_positions"))
        mp = _posmap(inputs.get("munk_positions"))
        consensus = {}
        for bid in sorted_cell_ids(set(mp) | set(vp) | set(cp)):   # a set of str ids iterates differently per process
            acc, wsum = np.zeros(2), 0.0
            for src, wt in ((mp, W_MUNK), (vp, W_VERTEX), (cp, W_CPM)):
                if bid in src:
                    acc += wt * np.asarray(src[bid], float)
                    wsum += wt
            if wsum > 0:
                consensus[bid] = (acc / wsum).tolist()
        offsets = {bid: [consensus[bid][0] - vp[bid][0], consensus[bid][1] - vp[bid][1]]
                   for bid in consensus if bid in vp}
        return {"nudge": consensus, "offsets": offsets}


class TriMetricsStep(Step):
    """The tri-coupled composite's observables, from the three position maps:

    * ``consensus_spread`` — mean over cells of the max pairwise distance between the
      cell's CPM, vertex and munk centroids (how far the three paradigms still disagree;
      falls as they converge). Lifted from ``TriCoupledProcess._spread``.
    * ``n_cells`` — number of cells present in all three paradigms.
    """

    config_schema = {}

    def inputs(self):
        return {
            "cpm_positions": "map[list[float]]",
            "vertex_positions": "map[list[float]]",
            "munk_positions": "map[list[float]]",
        }

    def outputs(self):
        return {"consensus_spread": "overwrite[float]", "n_cells": "overwrite[integer]"}

    def update(self, inputs):
        import math

        cp = _posmap(inputs.get("cpm_positions"))
        vp = _posmap(inputs.get("vertex_positions"))
        mp = _posmap(inputs.get("munk_positions"))
        ks = set(cp) & set(vp) & set(mp)
        if not ks:
            return {"consensus_spread": 0.0, "n_cells": len(cp or vp or mp)}
        vals = []
        for k in sorted_cell_ids(ks):    # the mean's summation order must not follow the per-process hash order
            ps = [cp[k], vp[k], mp[k]]
            vals.append(max(math.hypot(a[0] - b[0], a[1] - b[1]) for a in ps for b in ps))
        return {"consensus_spread": float(np.mean(vals)), "n_cells": len(ks)}
