"""CPMShapeFollowerProcess — the CPM twin of the tri-coupled composite.

The CPM shape FOLLOWS the vertex twin: each step it rasterizes the vertex
footprints (shifted toward the consensus by ``offsets``) into the lattice, steps
the viva_cpm world, and reports per-cell area + centroids. Extracted verbatim from
the monolithic ``TriCoupledProcess`` so the coupled composite can wire it as a
real node. These tests drive it in isolation with synthetic vertex footprints.
"""
from __future__ import annotations

import pytest

pytest.importorskip("viva_cpm", reason="CPM follower needs the viva_cpm engine")
np = pytest.importorskip("numpy")

from viva_multicell_blueprint.mechanism.tri_cpm_follower import CPMShapeFollowerProcess  # noqa: E402

# A tiny two-cell blueprint on a small patch — enough to rasterize + step.
BP = {
    "domain": {"extent_um": [20, 20], "grid_resolution_um": 1},
    "cell_types": [{"name": "H", "target_size": 25}],
    "adhesion": [{"a": "H", "b": "H", "strength": 5}, {"a": "H", "b": "medium", "strength": 25}],
    "initial_state": {"cells": []},
}


def _square(cx, cy, r, cell_type="H"):
    """A square footprint (polygon) centred at (cx, cy)."""
    return {"kind": "polygon", "type": cell_type,
            "xy": [[cx - r, cy - r], [cx + r, cy - r], [cx + r, cy + r], [cx - r, cy + r]]}


def _proc():
    from viva_multicell_blueprint.core import build_core
    return CPMShapeFollowerProcess(
        {"blueprint": BP, "cpm_res": 3, "cpm_mcs": 1, "cpm_blend": 0.9}, core=build_core())


def test_ports_declared():
    p = _proc()
    assert set(p.inputs()) == {"footprints", "offsets"}
    assert set(p.outputs()) == {"positions", "cpm_area", "cpm_labels", "cpm_to_bid"}


def test_first_update_lazily_initializes_from_footprints():
    p = _proc()
    foot = {"1": _square(6, 6, 2.5), "2": _square(13, 13, 2.5)}
    out = p.update({"footprints": foot, "offsets": {}}, 1.0)
    # both cells get a centroid near their footprint centre and a positive area
    assert set(out["positions"]) == {"1", "2"}
    assert abs(out["positions"]["1"][0] - 6) < 3 and abs(out["positions"]["1"][1] - 6) < 3
    assert out["cpm_area"]["1"] > 0 and out["cpm_area"]["2"] > 0
    assert len(out["cpm_labels"]) == p.nx * p.ny


def test_empty_footprints_before_init_is_a_noop():
    p = _proc()
    out = p.update({"footprints": {}, "offsets": {}}, 1.0)
    assert out["positions"] == {} and out["cpm_area"] == {} and out["cpm_labels"] == []


def test_ids_stay_stable_across_steps_and_follow_offsets():
    p = _proc()
    foot = {"1": _square(6, 6, 2.5), "2": _square(13, 13, 2.5)}
    p.update({"footprints": foot, "offsets": {}}, 1.0)
    # shift cell 1's footprint right, and nudge it further via offsets
    foot2 = {"1": _square(8, 6, 2.5), "2": _square(13, 13, 2.5)}
    out2 = p.update({"footprints": foot2, "offsets": {"1": [1.0, 0.0]}}, 1.0)
    assert set(out2["positions"]) == {"1", "2"}       # same cell ids, not relabelled away
    # cell 1 moved to the right of where it started
    assert out2["positions"]["1"][0] > 6
