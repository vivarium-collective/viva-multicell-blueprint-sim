"""particle_consensus is now a REAL process-bigraph Composite.

It reuses the tri-coupled bigraph (vertex/munk/CPM + consensus/metrics nodes sharing
stores) and adds a ParticleConfinementProcess + a terminal ParticleRenderStep — the
subcellular Smoldyn layer bounded by the consensus boundary — instead of one monolithic
ParticleConsensusProcess node.
"""
from __future__ import annotations

import pytest

pytest.importorskip("viva_cpm", reason="needs the mechanics engines")
pytest.importorskip("tyssue", reason="vertex twin needs tyssue")
yaml = pytest.importorskip("yaml")

from process_bigraph import Composite  # noqa: E402

from viva_multicell_blueprint.composites.particle_consensus import particle_consensus_state  # noqa: E402
from viva_multicell_blueprint.core import build_core  # noqa: E402

BP_TEXT = yaml.safe_dump({
    "domain": {"extent_um": [25, 25], "grid_resolution_um": 1},
    "cell_types": [{"name": "H", "target_size": 25}],
    "adhesion": [{"a": "H", "b": "H", "strength": 5}, {"a": "H", "b": "medium", "strength": 25}],
    "initial_state": {"cells": [
        {"id": str(i * 3 + j + 1), "type": "H", "centroid": [6 + j * 6, 6 + i * 6], "size": 25}
        for i in range(3) for j in range(3)]},
})


def test_document_reuses_the_tri_bigraph_and_adds_the_particle_layer():
    state = particle_consensus_state(BP_TEXT)
    nodes = {k: v for k, v in state.items() if isinstance(v, dict) and v.get("_type") in ("process", "step")}
    # the tri mechanics/consensus nodes + the subcellular particle layer; tri overlay dropped
    assert set(nodes) == {"vertex", "munk", "cpm", "consensus", "metrics",
                          "particles", "particle_render"}
    assert "render" not in nodes          # the particle render is the authoritative overlay
    assert nodes["particles"]["address"] == "local:viva_multicell_blueprint.mechanism.particle_confinement.ParticleConfinementProcess"
    # the confining boundary IS the consensus boundary (the vertex footprints)
    assert nodes["particles"]["inputs"]["vertex_footprints"] == ["vertex_footprints"]
    assert nodes["particles"]["outputs"]["particles"] == ["particles_xy"]
    assert nodes["particle_render"]["inputs"]["particles"] == ["particles_xy"]


def test_composite_runs_the_confined_smoldyn_layer():
    from viva_multicell_blueprint.particles import SmoldynRunner

    comp = Composite({"state": particle_consensus_state(BP_TEXT, seed_per_cell=30)},
                     core=build_core())
    comp.run(1)  # mechanics emit geometry
    comp.run(1)  # consensus boundary available -> particles seed + advance
    assert comp.state["n_cells"] == 9
    assert 0.0 <= comp.state["confined_fraction"] <= 1.0
    if SmoldynRunner(spec=None).available():      # Smoldyn is optional in the env
        assert comp.state["n_particles"] > 0
        assert len(comp.state["particles_xy"]) == 9


def test_particle_render_writes_the_overlay():
    pytest.importorskip("matplotlib", reason="overlay render needs matplotlib")
    pytest.importorskip("PIL", reason="overlay render needs Pillow")
    from viva_multicell_blueprint._workspace import workspace_root

    out = workspace_root() / "workspace" / "reports" / "assets" / "_test_particle.html"
    if out.exists():
        out.unlink()
    comp = Composite({"state": particle_consensus_state(BP_TEXT, overlay_out="_test_particle")},
                     core=build_core())
    try:
        for _ in range(3):
            comp.run(1)
        assert out.exists(), "ParticleRenderStep did not write the overlay"
        html = out.read_text(encoding="utf-8")
        assert "Smoldyn particles in a consensus tissue" in html
        assert comp.state["particle_render_state"] >= 1
    finally:
        if out.exists():
            out.unlink()
