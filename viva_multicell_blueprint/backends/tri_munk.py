"""TriMunkBackend — the munk twin of the tri-coupled composite.

The center-based backend used inside the tri-coupled system: identical to
:class:`MunkBackend` but it declares an extra ``nudge`` input port (the consensus
position each cell springs toward) so the composite can wire the
:class:`~viva_multicell_blueprint.mechanism.tri_consensus.TriConsensusStep` output
to it. The stock ``MunkBackend.update`` already consumes ``inputs["nudge"]`` via
``_apply_nudge`` — in the monolith that value was pushed in by hand; here it arrives
through a declared port + store wire.

It also lifts the two coupling knobs the monolith set on the live instance
(``_nudge_gain`` = how hard munk springs toward the consensus, ``_squish`` =
oblong-under-crowding) into config, so the composite can set them declaratively.
"""
from __future__ import annotations

from .munk_backend import MunkBackend


class TriMunkBackend(MunkBackend):
    """MunkBackend + a declared ``nudge`` input + config-set coupling knobs (see module docstring)."""

    def __init__(self, config=None, core=None):
        super().__init__(config, core)
        cfg = dict(config or {})
        # Match the monolith's TriCoupledProcess defaults (set on the live instance there).
        self._nudge_gain = float(cfg.get("nudge_gain", 1.5))
        self._squish = float(cfg.get("munk_squish", 0.8))

    def inputs(self):
        ports = dict(super().inputs())
        ports["nudge"] = "map[list[float]]"   # consensus position munk springs toward
        return ports
