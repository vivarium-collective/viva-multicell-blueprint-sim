"""divergence_compare is now a REAL process-bigraph Composite.

Four sub-sims off one blueprint into separate (namespaced) stores — CPM / vertex / munk
each ALONE plus the full tri-coupled consensus — read by a 3x2 render + a drift metric,
instead of one monolithic DivergenceCompareProcess node.
"""
from __future__ import annotations

import pytest

pytest.importorskip("viva_cpm", reason="needs the mechanics engines")
pytest.importorskip("tyssue", reason="vertex twin needs tyssue")
yaml = pytest.importorskip("yaml")

from process_bigraph import Composite  # noqa: E402

from viva_multicell_blueprint.composites.divergence_compare import divergence_compare_state  # noqa: E402
from viva_multicell_blueprint.core import build_core  # noqa: E402

BP_TEXT = yaml.safe_dump({
    "domain": {"extent_um": [25, 25], "grid_resolution_um": 1},
    "cell_types": [{"name": "H", "target_size": 25}],
    "adhesion": [{"a": "H", "b": "H", "strength": 5}, {"a": "H", "b": "medium", "strength": 25}],
    "initial_state": {"cells": [
        {"id": str(i * 3 + j + 1), "type": "H", "centroid": [6 + j * 6, 6 + i * 6], "size": 25}
        for i in range(3) for j in range(3)]},
})


def test_document_is_four_sub_sims_not_one_process():
    state = divergence_compare_state(BP_TEXT)
    nodes = {k: v for k, v in state.items() if isinstance(v, dict) and v.get("_type") in ("process", "step")}
    assert set(nodes) == {
        "solo_cpm", "solo_vertex", "solo_munk",             # three standalone paradigms
        "tri_vertex", "tri_munk", "tri_cpm", "tri_consensus",  # the coupled sub-sim (namespaced)
        "divergence_render", "divergence_metrics",          # compare + readout
    }
    assert nodes["solo_cpm"]["address"] == "local:viva_multicell_blueprint.mechanism.tri_cpm_follower.FreeCPMFollowerProcess"
    # the coupled arm's stores are namespaced so they don't collide with the solo arms
    assert nodes["tri_cpm"]["outputs"]["cpm_labels"] == ["tri_cpm_labels"]
    assert nodes["solo_cpm"]["outputs"]["cpm_labels"] == ["solo_cpm_labels"]
    # the render reads BOTH the standalone and coupled CPM fields
    assert nodes["divergence_render"]["inputs"]["solo_cpm_labels"] == ["solo_cpm_labels"]
    assert nodes["divergence_render"]["inputs"]["tri_cpm_labels"] == ["tri_cpm_labels"]


def test_composite_runs_all_four_and_reports_drift():
    comp = Composite({"state": divergence_compare_state(BP_TEXT)}, core=build_core())
    comp.run(1)  # solo arms + mechanics emit; solo CPM self-seeds immediately
    comp.run(1)  # coupled CPM has initialised through the store lag
    assert comp.state["n_cells"] == 9
    assert len(comp.state["solo_cpm_positions"]) == 9
    assert len(comp.state["tri_cpm_positions"]) == 9
    assert isinstance(comp.state["cpm_vs_coupled_drift"], float)


def test_render_writes_the_3x2_overlay_once_per_step():
    pytest.importorskip("matplotlib", reason="overlay render needs matplotlib")
    pytest.importorskip("PIL", reason="overlay render needs Pillow")
    from viva_multicell_blueprint._workspace import workspace_root

    out = workspace_root() / "workspace" / "reports" / "assets" / "_test_divergence.html"
    if out.exists():
        out.unlink()
    comp = Composite({"state": divergence_compare_state(BP_TEXT, overlay_out="_test_divergence")},
                     core=build_core())
    try:
        for _ in range(4):
            comp.run(1)
        assert out.exists(), "DivergenceRenderStep did not write the overlay"
        assert "four ways" in out.read_text(encoding="utf-8")
        assert comp.state["render_state"] >= 3   # a frame accumulated each step, not deduped away
    finally:
        if out.exists():
            out.unlink()
