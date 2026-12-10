"""TriConsensusStep — the position consensus of the tri-coupled composite.

A munk-weighted average of the CPM / vertex / munk centroids per cell → the ``nudge``
munk springs toward and the ``offsets`` that shift the vertex footprints before the CPM
rasterizes them. Pure function of the three position maps; tested against hand-computed
values (the weights are W_MUNK=0.6, W_VERTEX=0.25, W_CPM=0.15).
"""
from __future__ import annotations

import pytest

pytest.importorskip("process_bigraph")

from viva_multicell_blueprint.mechanism.tri_consensus import TriConsensusStep  # noqa: E402


def _step():
    from viva_multicell_blueprint.core import build_core
    return TriConsensusStep({}, core=build_core())


def test_ports_declared():
    s = _step()
    assert set(s.inputs()) == {"cpm_positions", "vertex_positions", "munk_positions"}
    assert set(s.outputs()) == {"nudge", "offsets"}


def test_weighted_consensus_and_offsets():
    s = _step()
    out = s.update({
        "cpm_positions": {"1": [0.0, 0.0]},
        "vertex_positions": {"1": [10.0, 0.0]},
        "munk_positions": {"1": [5.0, 0.0]},
    })
    # 0.6*5 + 0.25*10 + 0.15*0 = 5.5
    assert out["nudge"]["1"] == pytest.approx([5.5, 0.0])
    # offset = consensus - vertex = 5.5 - 10 = -4.5
    assert out["offsets"]["1"] == pytest.approx([-4.5, 0.0])


def test_partial_cells_use_available_sources_only():
    s = _step()
    # cell "2" is only in munk + cpm → weighted by just those two (renormalised)
    out = s.update({
        "cpm_positions": {"2": [0.0, 0.0]},
        "vertex_positions": {},
        "munk_positions": {"2": [10.0, 0.0]},
    })
    # (0.6*10 + 0.15*0) / (0.6 + 0.15) = 6/0.75 = 8.0
    assert out["nudge"]["2"] == pytest.approx([8.0, 0.0])
    # no vertex position for "2" → no offset entry
    assert "2" not in out["offsets"]
