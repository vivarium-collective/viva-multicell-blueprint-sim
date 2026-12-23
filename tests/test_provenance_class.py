"""Provenance classifier π for the actor → blueprint assumption surface (spec §5.4).

Each emitted blueprint element is classed by who *filled* it (not who declared it):
actor-regenerated vs environment-preserved vs composition vs substrate vs
compile-injected default. The assumption surface Σ is the environment/compile_default
part — what the model leans on but does not itself author.

The fixture is the real Sego start-from environment (`influenza_sego2022.yaml`) the
atlas studies compose onto. Because Sego already wires recruitment and the systemic
ODE, those are *preserved* (environment) — the §5.4 "provenance follows the filler"
point: a hole an actor declares but the environment fills is classed by the filler.
"""
import pathlib

import yaml

from viva_multicell_blueprint.actors import Actor, actors_to_blueprint, load_actor
from viva_multicell_blueprint.actors.provenance_class import (
    assumption_surface,
    classify_blueprint,
)

_FIXTURE = pathlib.Path(__file__).parent / "fixtures" / "influenza_sego2022.yaml"
SEGO = yaml.safe_load(_FIXTURE.read_text())


def _full_cast():
    return [load_actor(a) for a in ("epithelium", "phagocyte", "cytotoxic_lymphocyte")]


def _compiled(env=None):
    cast = _full_cast()
    bp = actors_to_blueprint(cast, env or SEGO).blueprint
    return bp, classify_blueprint(cast, env or SEGO, bp)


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
    assert res_idx, "resistance is a preserved environment rule in the Sego env"
    for i in res_idx:
        assert cls[f"rules/{i}"] == "environment"


def test_preserved_field_pde_is_environment():
    # No field-actor authors `virus`, so its PDE is environment-preserved.
    bp, cls = _compiled()
    assert cls["fields/virus/pde"] == "environment"


def test_initial_state_is_composition():
    bp, cls = _compiled()
    assert cls["initial_state"] == "composition"


def test_sego_preserved_inflow_is_environment():
    # §5.4 canonical case: `recruited` declares an inflow, but Sego's immune wiring
    # already fills it, so provenance follows the filler → environment, not actor.
    bp, cls = _compiled()
    inflow = [k for k in bp["immune"]["types"] if k.endswith("_inflow")]
    assert inflow, "the Sego env wires macrophage/cd8 recruitment"
    for key in inflow:
        assert cls[f"immune/types/{key}"] == "environment"


def test_recruit_inflow_is_actor_when_env_is_silent():
    # The other direction of the filler rule: compose a recruiter onto a bare env
    # that does NOT wire the lineage — now the actor fills the inflow (actor) and the
    # compiler injects the default latent pool + systemic ODE (compile_default).
    bare_env = {
        "domain": {"extent_um": [50, 50], "grid_resolution_um": 1},
        "initial_state": {"cells": []},
    }
    phago = load_actor("phagocyte")
    bp = actors_to_blueprint([phago], bare_env).blueprint
    cls = classify_blueprint([phago], bare_env, bp)
    inflow = [k for k in bp["immune"]["types"] if k.endswith("_inflow")]
    assert inflow and all(cls[f"immune/types/{k}"] == "actor" for k in inflow)
    assert cls.get("systemic_ode") == "compile_default", "injected default ODE is compile_default"


def test_field_authored_by_a_field_actor_is_actor():
    # §5.4 field direction: a field a field-actor authors leaves Σ and becomes actor
    # (field and PDE both). This backs study 5 (authoring `signal` as a field-actor);
    # mirrors the recruit case, which the Sego env fills (environment) above.
    bare_env = {
        "domain": {"extent_um": [40, 40], "grid_resolution_um": 1},
        "initial_state": {"cells": []},
    }
    cast = [load_actor("epithelium"), load_actor("chemokine")]
    bp = actors_to_blueprint(cast, bare_env).blueprint
    cls = classify_blueprint(cast, bare_env, bp)
    assert cls["fields/chemokine"] == "actor", "a field-actor authors its field"
    assert cls["fields/chemokine/pde"] == "actor", "...and its PDE"
    assert "fields/chemokine" not in assumption_surface(cls), "an authored field leaves Σ"


def test_sigma_is_nonempty_and_includes_preserved_biology():
    bp, cls = _compiled()
    sigma = assumption_surface(cls)
    assert sigma, "atlas studies lean on preserved Sego biology — Σ must be non-empty"
    assert any(p.startswith("fields/") for p in sigma), "preserved fields belong to Σ"
