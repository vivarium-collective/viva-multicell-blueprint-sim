"""fateful_consensus is now a REAL process-bigraph Composite.

It reuses the tri-coupled bigraph (sharing stores) and adds a FateDynamicsProcess (per-cell
metabolism->fate driven by the CPM-owned area) + a terminal FateRenderStep, instead of one
monolithic FatefulConsensusProcess node.
"""
from __future__ import annotations

import pytest

pytest.importorskip("viva_cpm", reason="needs the mechanics engines")
pytest.importorskip("tyssue", reason="vertex twin needs tyssue")
yaml = pytest.importorskip("yaml")

from process_bigraph import Composite  # noqa: E402

from viva_multicell_blueprint.composites.fateful_consensus import fateful_consensus_state  # noqa: E402
from viva_multicell_blueprint.core import build_core  # noqa: E402

BP_TEXT = yaml.safe_dump({
    "domain": {"extent_um": [25, 25], "grid_resolution_um": 1},
    "cell_types": [{"name": "H", "target_size": 25}],
    "adhesion": [{"a": "H", "b": "H", "strength": 5}, {"a": "H", "b": "medium", "strength": 25}],
    "initial_state": {"cells": [
        {"id": str(i * 3 + j + 1), "type": "H", "centroid": [6 + j * 6, 6 + i * 6], "size": 25}
        for i in range(3) for j in range(3)]},
})


def _require_coupled():
    from viva_multicell_blueprint.mechanism.fate_dynamics import _new_coupled
    try:
        _new_coupled()
    except Exception as e:  # pragma: no cover - env-dependent
        pytest.skip(f"coupled metabolism/fate deps unavailable: {e}")


def test_document_reuses_the_tri_bigraph_and_adds_the_fate_layer():
    state = fateful_consensus_state(BP_TEXT)
    nodes = {k: v for k, v in state.items() if isinstance(v, dict) and v.get("_type") in ("process", "step")}
    assert set(nodes) == {"vertex", "munk", "cpm", "consensus", "metrics", "fate", "fate_render"}
    assert "render" not in nodes          # the fate render is the authoritative overlay
    assert nodes["fate"]["address"] == "local:viva_multicell_blueprint.mechanism.fate_dynamics.FateDynamicsProcess"
    # the mechanics->metabolism coupling: CPM-owned area (the shared target_size store) drives fate
    assert nodes["fate"]["inputs"]["cpm_area"] == ["target_size"]
    assert nodes["fate"]["inputs"]["vertex_footprints"] == ["vertex_footprints"]


def test_composite_runs_the_metabolism_fate_chain():
    _require_coupled()
    comp = Composite({"state": fateful_consensus_state(BP_TEXT)}, core=build_core())
    comp.run(1)
    comp.run(1)  # consensus geometry available -> fate chain runs per cell
    assert comp.state["n_cells"] == 9
    assert isinstance(comp.state["mean_metabolite"], float)
    assert 0.0 <= comp.state["committed_fraction"] <= 1.0
    assert len(comp.state["fate_cells"]) == 9


def test_fate_render_writes_the_overlay():
    _require_coupled()
    pytest.importorskip("matplotlib", reason="overlay render needs matplotlib")
    pytest.importorskip("PIL", reason="overlay render needs Pillow")
    from viva_multicell_blueprint._workspace import workspace_root

    out = workspace_root() / "workspace" / "reports" / "assets" / "_test_fateful.html"
    if out.exists():
        out.unlink()
    comp = Composite({"state": fateful_consensus_state(BP_TEXT, overlay_out="_test_fateful")},
                     core=build_core())
    try:
        for _ in range(3):
            comp.run(1)
        assert out.exists(), "FateRenderStep did not write the overlay"
        assert "Fateful consensus" in out.read_text(encoding="utf-8")
        assert comp.state["fate_render_state"] >= 1
    finally:
        if out.exists():
            out.unlink()
