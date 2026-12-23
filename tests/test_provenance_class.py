"""Provenance classifier π for the actor → blueprint assumption surface (spec §5.4).

Each emitted blueprint element is classed by who *filled* it (not who declared it):
actor-regenerated vs environment-preserved vs composition vs substrate vs
compile-injected default. The assumption surface Σ is the environment/compile_default
part — what the model leans on but does not itself author.
"""
import pathlib

import yaml

from viva_multicell_blueprint.actors import actors_to_blueprint, load_actor
from viva_multicell_blueprint.actors.provenance_class import (
    assumption_surface,
    classify_blueprint,
)

_FIXTURE = pathlib.Path(__file__).parent / "fixtures" / "atlas_1_epithelium.yaml"
ENV = yaml.safe_load(_FIXTURE.read_text())


def _full_cast():
    return [load_actor(a) for a in ("epithelium", "phagocyte", "cytotoxic_lymphocyte")]


def _compiled():
    cast = _full_cast()
    bp = actors_to_blueprint(cast, ENV).blueprint
    return bp, classify_blueprint(cast, ENV, bp)


def test_actor_authored_kill_rule_is_actor():
    bp, cls = _compiled()
    kill_idx = [i for i, r in enumerate(bp["rules"]) if r.get("type") == "kill"]
    assert kill_idx, "the atlas cast's phagocyte/lymphocyte author kill rules"
    for i in kill_idx:
        assert cls[f"rules/{i}"] == "actor"


def test_preserved_resistance_rule_is_environment():
    # resistance is a Sego rule the actor roster does not own — preserved, so Σ.
    bp, cls = _compiled()
    res_idx = [i for i, r in enumerate(bp["rules"]) if r.get("type") == "resistance"]
    assert res_idx, "resistance is a preserved environment rule in the atlas env"
    for i in res_idx:
        assert cls[f"rules/{i}"] == "environment"


def test_preserved_field_pde_is_environment():
    # No field-actor authors `virus`, so its PDE is environment-preserved.
    bp, cls = _compiled()
    assert cls["fields/virus/pde"] == "environment"


def test_initial_state_is_composition():
    bp, cls = _compiled()
    assert cls["initial_state"] == "composition"


def test_recruit_inflow_is_actor():
    # phagocyte/lymphocyte `recruited` authors the immune `*_inflow` wiring.
    bp, cls = _compiled()
    inflow = list(bp["immune"]["types"])
    assert inflow, "the atlas cast recruits macrophage + cd8 lineages"
    for key in inflow:
        assert cls[f"immune/types/{key}"] == "actor"


def test_sigma_is_nonempty_and_includes_preserved_biology():
    bp, cls = _compiled()
    sigma = assumption_surface(cls)
    assert sigma, "atlas studies lean on preserved Sego biology — Σ must be non-empty"
    assert any(p.startswith("fields/") for p in sigma), "preserved fields belong to Σ"
