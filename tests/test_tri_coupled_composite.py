"""tri_coupled is now a REAL process-bigraph Composite, not one monolithic process.

Asserts the generator emits a multi-node document (three mechanics twins + the
consensus/metrics Steps wired through shared stores) and that the composite builds +
steps: the coupling flows (CPM area -> target_size, consensus -> nudge/offsets) and
the observables are produced. Faithful re-expression of the old TriCoupledProcess.
"""
from __future__ import annotations

import pytest

pytest.importorskip("viva_cpm", reason="tri-coupled needs the mechanics engines")
pytest.importorskip("tyssue", reason="vertex twin needs tyssue")
yaml = pytest.importorskip("yaml")

from process_bigraph import Composite  # noqa: E402

from viva_multicell_blueprint.composites.tri_coupled import tri_coupled_state  # noqa: E402
from viva_multicell_blueprint.core import build_core  # noqa: E402

BP_TEXT = yaml.safe_dump({
    "domain": {"extent_um": [25, 25], "grid_resolution_um": 1},
    "cell_types": [{"name": "H", "target_size": 25}],
    "adhesion": [{"a": "H", "b": "H", "strength": 5}, {"a": "H", "b": "medium", "strength": 25}],
    "initial_state": {"cells": [
        {"id": str(i * 3 + j + 1), "type": "H", "centroid": [6 + j * 6, 6 + i * 6], "size": 25}
        for i in range(3) for j in range(3)]},
})


def test_document_is_a_multi_node_composite_not_one_process():
    state = tri_coupled_state(BP_TEXT)
    nodes = {k: v for k, v in state.items() if isinstance(v, dict) and v.get("_type") in ("process", "step")}
    # three mechanics twins + consensus/metrics/render steps — a real bigraph, not one wrapper node
    assert set(nodes) == {"vertex", "munk", "cpm", "consensus", "metrics", "render"}
    assert nodes["vertex"]["address"] == "local:viva_multicell_blueprint.backends.vertex_backend.VertexBackend"
    assert nodes["munk"]["address"] == "local:viva_multicell_blueprint.backends.tri_munk.TriMunkBackend"
    assert nodes["cpm"]["address"] == "local:viva_multicell_blueprint.mechanism.tri_cpm_follower.CPMShapeFollowerProcess"
    assert nodes["consensus"]["address"] == "local:viva_multicell_blueprint.mechanism.tri_consensus.TriConsensusStep"
    # CPM owns area: its cpm_area output feeds the shared target_size store the twins read
    assert nodes["cpm"]["outputs"]["cpm_area"] == ["target_size"]
    assert nodes["vertex"]["inputs"]["target_size"] == ["target_size"]
    assert nodes["munk"]["inputs"]["nudge"] == ["nudge"]


def test_composite_builds_and_couples_over_steps():
    comp = Composite({"state": tri_coupled_state(BP_TEXT)}, core=build_core())
    comp.run(1)  # step 1: twins emit their initial geometry
    comp.run(1)  # step 2: CPM follower has vertex footprints -> area flows to target_size
    assert comp.state["n_cells"] == 9
    for store in ("vertex_positions", "munk_positions", "cpm_positions"):
        assert len(comp.state[store]) == 9          # all three paradigms track the cells
    assert len(comp.state["target_size"]) == 9       # CPM area reached the shared size store
    assert isinstance(comp.state["consensus_spread"], float)


def test_render_step_writes_the_overlay_html():
    pytest.importorskip("matplotlib", reason="overlay render needs matplotlib")
    pytest.importorskip("PIL", reason="overlay render needs Pillow")
    from viva_multicell_blueprint._workspace import workspace_root

    out = workspace_root() / "workspace" / "reports" / "assets" / "_test_tri_overlay.html"
    if out.exists():
        out.unlink()
    comp = Composite({"state": tri_coupled_state(BP_TEXT, overlay_out="_test_tri_overlay")},
                     core=build_core())
    try:
        comp.run(1)
        comp.run(1)  # CPM twin initialised -> renderer has a frame with labels
        comp.run(1)
        assert out.exists(), "RenderStep did not write the overlay HTML"
        html = out.read_text(encoding="utf-8")
        assert "Tri-coupled composite" in html          # the overlay page, faithfully
        assert "Coupled overlay" in html                # the four-panel layout
        assert comp.state["render_state"] >= 1           # at least one frame rendered
    finally:
        if out.exists():
            out.unlink()
