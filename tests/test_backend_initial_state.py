"""MechanicsBackend.initial_state() seeds the cohort into the top-level stores
at Composite construction, so a built composite shows the placed cells without a
run (process-bigraph calls each edge's initial_state() and merges it, #200)."""
from pathlib import Path

from viva_multicell_blueprint.core import build_core
from viva_multicell_blueprint.composites import pipeline
from process_bigraph import Composite

BP = (Path(__file__).resolve().parent.parent
      / "viva_multicell_blueprint/blueprint_studio_static/sego_blueprint.yaml").read_text()


def _build(backend="cpm"):
    core = build_core()
    doc = pipeline.blueprint_pipeline(core=core, backend=backend, blueprint=BP)
    return Composite(doc, core=core)


def test_constructed_composite_materializes_cohort_without_run():
    st = _build("cpm").state
    pos = st.get("positions", {})
    assert len(pos) > 0, "positions should be seeded from config.initial_state at construction"
    assert len(st.get("sizes", {})) == len(pos)      # sizes seeded for the same cells
    assert all(len(v) >= 2 for v in pos.values())    # centroids are 2-vectors
    # types/alive are intentionally NOT seeded (would fire rules before fields exist)
    assert not st.get("types")


def test_run_still_works_after_seeding():
    # Seeding geometry must not change run behaviour: a run that worked before must
    # still complete (rules stay inert at t=0 because types is unseeded).
    comp = _build("cpm")
    comp.run(1)
    assert len(comp.state.get("positions", {})) > 0  # cohort present after a step


def test_backend_initial_state_matches_config_cells():
    comp = _build("cpm")
    st = comp.state
    cells = comp.state["mechanics"]["config"]["initial_state"]
    assert len(st["positions"]) == len(cells)
    ids = {str(c["id"]) for c in cells}
    assert set(st["positions"]) == ids
