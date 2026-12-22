"""The provenance-audit invariant: every section of the compiled model must trace
to an actor, the composition, or the installed substrate — nothing may be the
model's own biological assumption. `assumption_surface` classifies each section;
its `.surface` is the set of env-preserved / compile-default biology that is NOT
actor-derived (the gap we are closing)."""
import pathlib

import yaml

from viva_multicell_blueprint.actors import actors_to_blueprint, blueprint_to_actors
from viva_multicell_blueprint.actors.model import Actor
from viva_multicell_blueprint.actors.provenance import assumption_surface

SEGO = (pathlib.Path(__file__).resolve().parent.parent
        / "viva_multicell_blueprint/blueprint_studio_static/sego_blueprint.yaml")


def _sego_bp() -> dict:
    return yaml.safe_load(SEGO.read_text())


def _minimal_cast() -> list[Actor]:
    """A field-actor + two cells with only actor-authored capabilities — the cast
    alone fully determines the model, so its assumption surface must be empty."""
    signal = Actor.from_dict({
        "actor": "signal", "type_name": "signal", "kind": "field",
        "capabilities": [
            {"verb": "diffuses", "D": 0.1, "dt": 0.2, "substeps": 5},
            {"verb": "decays", "rate": 0.01},
        ],
    })
    source = Actor.from_dict({
        "actor": "source", "type_name": "A", "size": 25,
        "capabilities": [
            {"verb": "secretes", "field": "signal", "rate": 0.5},
            {"verb": "becomes", "to": "B", "rate_expr": "0.1"},
        ],
    })
    responder = Actor.from_dict({"actor": "responder", "type_name": "B", "size": 25})
    return [signal, source, responder]


def test_minimal_all_actor_cast_is_pure():
    surf = assumption_surface(_minimal_cast(), {})
    # cells, the field (field-actor), its coupling and the transition rule are all actor-derived
    assert any(i.provenance == "actor" for i in surf.items)
    # ...and NOTHING is env-preserved or compile-defaulted: an empty assumption surface
    assert surf.is_pure, [(i.path, i.detail) for i in surf.surface]


def test_sego_env_exposes_the_assumption_surface():
    actors = blueprint_to_actors(_sego_bp())
    surf = assumption_surface(actors, _sego_bp())
    assert not surf.is_pure
    rule_kinds = {i.path.split(":")[-1] for i in surf.surface if i.path.startswith("rules")}
    # all rule dynamics now derive from the cast: kill/transition via caps,
    # allee/recovery via becomes+kind, resistance via senses -> none on the surface.
    assert not rule_kinds, rule_kinds
    # recruitment economics (systemic_ode) is what remains on the surface
    assert any(i.path == "systemic_ode" for i in surf.surface)


def test_becomes_kind_authors_allee_and_recovery_rule_types():
    # a `becomes` capability with a density-dependent kind authors that rule type
    dies = Actor.from_dict({"actor": "epi", "type_name": "H", "size": 25,
        "capabilities": [{"verb": "becomes", "to": "D", "rate_expr": "0.1", "kind": "allee"}]})
    heals = Actor.from_dict({"actor": "dead", "type_name": "D", "size": 25,
        "capabilities": [{"verb": "becomes", "to": "H", "rate_expr": "0.2", "kind": "recovery"}]})
    bp = actors_to_blueprint([dies, heals], {}).blueprint
    triples = {(r["type"], r.get("from"), r.get("to")) for r in bp.get("rules") or []}
    assert ("allee", "H", "D") in triples, triples
    assert ("recovery", "D", "H") in triples, triples


def test_reverse_round_trips_allee_recovery_into_becomes_kind():
    actors = blueprint_to_actors(_sego_bp())
    kinds = {(c.get("kind"), a.type_name, c.get("to"))
             for a in actors for c in (a.capabilities or []) if c.get("verb") == "becomes"}
    assert ("allee", "H", "D") in kinds, kinds
    assert ("recovery", "D", "H") in kinds, kinds


def test_senses_authors_a_single_deduped_resistance_rule():
    # every cell senses the same scalar; compile dedups into ONE resistance rule
    cells = [Actor.from_dict({"actor": f"c{n}", "type_name": n, "size": 25,
        "capabilities": [{"verb": "senses", "scalar": "resist",
                          "rate_expr": "hill(field['ifn'], 0.5)"}]})
        for n in ("H", "I", "D")]
    bp = actors_to_blueprint(cells, {}).blueprint
    res = [r for r in bp.get("rules") or [] if r.get("type") == "resistance"]
    assert len(res) == 1, res
    assert res[0]["scalar"] == "resist"


def test_senses_scalar_conflict_is_a_diagnostic():
    # two cells define the same scalar two different ways -> compile error, not a silent pick
    a = Actor.from_dict({"actor": "a", "type_name": "H", "size": 25,
        "capabilities": [{"verb": "senses", "scalar": "resist", "rate_expr": "hill(field['ifn'], 0.5)"}]})
    b = Actor.from_dict({"actor": "b", "type_name": "I", "size": 25,
        "capabilities": [{"verb": "senses", "scalar": "resist", "rate_expr": "hill(field['ifn'], 0.9)"}]})
    res = actors_to_blueprint([a, b], {})
    assert any(d["severity"] == "error" and "resist" in d["message"] for d in res.diagnostics), \
        res.diagnostics


def test_reverse_round_trips_resistance_into_senses_on_every_cell():
    actors = blueprint_to_actors(_sego_bp())
    cells = [a for a in actors if getattr(a, "kind", "cell") != "field"]
    assert cells
    for a in cells:
        scalars = {c.get("scalar") for c in (a.capabilities or []) if c.get("verb") == "senses"}
        assert "resist" in scalars, (a.type_name, a.capabilities)


def test_becomes_without_kind_still_authors_a_plain_transition():
    a = Actor.from_dict({"actor": "epi", "type_name": "H", "size": 25,
        "capabilities": [{"verb": "becomes", "to": "I", "rate_expr": "0.3"}]})
    bp = actors_to_blueprint([a], {}).blueprint
    triples = {(r["type"], r.get("from"), r.get("to")) for r in bp.get("rules") or []}
    assert ("transition", "H", "I") in triples, triples


def test_reversed_fields_are_actor_derived_not_surface():
    actors = blueprint_to_actors(_sego_bp())   # emits virus/ifn/chemokine/il10 as kind=field
    surf = assumption_surface(actors, _sego_bp())
    field_items = [i for i in surf.items if i.path.startswith("fields/")]
    assert field_items
    assert all(i.provenance == "actor" for i in field_items), [(i.path, i.provenance) for i in field_items]


def test_env_field_without_a_field_actor_is_on_the_surface():
    # a cell-only cast that senses a field the ENVIRONMENT defines: no field-actor
    # authors that field, so its PDE is an environment-preserved assumption.
    cell = Actor.from_dict({
        "actor": "crawler", "type_name": "A", "size": 25,
        "capabilities": [{"verb": "chemotaxis", "field": "signal", "strength": 10}],
    })
    env = {"domain": {"extent_um": [40, 40], "grid": [40, 40]},
           "fields": [{"name": "signal", "D": 0.1, "decay": 0.0,
                       "dynamics": {"dt": 1.0, "substeps": 1}}]}
    surf = assumption_surface([cell], env)
    assert any(i.path == "fields/signal" and i.provenance == "environment" for i in surf.items), \
        [(i.path, i.provenance) for i in surf.items]


def test_composition_and_substrate_are_not_assumptions():
    actors = blueprint_to_actors(_sego_bp())
    surf = assumption_surface(actors, _sego_bp())
    # domain + initial_state are composition (legitimate), never on the surface
    for p in ("domain", "initial_state"):
        matches = [i for i in surf.items if i.path == p]
        assert matches and all(i.provenance == "composition" for i in matches), (p, matches)
    assert all(i.provenance != "environment" for i in surf.items if i.path in ("domain", "initial_state"))
