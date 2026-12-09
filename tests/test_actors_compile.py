from viva_multicell_blueprint.actors import Actor
from viva_multicell_blueprint.actors.compile import actors_to_blueprint

ENV = {
    "domain": {"extent_um": [100, 100], "grid_resolution_um": 1},
    "fields": [{"name": "virus", "D": 1, "decay": 0.1}],
    "initial_state": {"cells": []},
}


def _a(**kw):
    kw.setdefault("actor", "m")
    kw.setdefault("type_name", "M")
    kw.setdefault("size", 25)
    return Actor.from_dict(kw)


def test_identity_and_kills_emit_cell_type_and_killer_rule():
    r = actors_to_blueprint([_a(capabilities=[{"verb": "kills", "target": "I", "rate_expr": "k"}])], ENV)
    assert {"name": "M", "target_size": 25} in r.blueprint["cell_types"]
    kill = [x for x in r.blueprint["rules"] if x["type"] == "kill"][0]
    assert kill["killer"] == "M" and kill["target"] == "I" and kill["to"] == "D"


def test_becomes_emits_transition_rule():
    r = actors_to_blueprint([_a(type_name="H", capabilities=[{"verb": "becomes", "to": "I", "rate_expr": "beta*V"}])], ENV)
    assert {"type": "transition", "from": "H", "to": "I", "rate_expr": "beta*V"} in r.blueprint["rules"]


def test_chemotaxis_appends_to_existing_field_preserving_definition():
    r = actors_to_blueprint([_a(capabilities=[{"verb": "chemotaxis", "field": "virus", "strength": 5000}])], ENV)
    virus = [f for f in r.blueprint["fields"] if f["name"] == "virus"][0]
    assert virus["D"] == 1 and virus["decay"] == 0.1
    assert {"type": "M", "strength": 5000} in virus["chemotaxis"]


def test_secretes_and_consumes_use_rate():
    r = actors_to_blueprint([_a(capabilities=[
        {"verb": "secretes", "field": "virus", "rate": 2},
        {"verb": "consumes", "field": "virus", "rate": 3}])], ENV)
    virus = r.blueprint["fields"][0]
    assert {"type": "M", "rate": 2} in virus["secretion"]
    assert {"type": "M", "rate": 3} in virus["uptake"]


def test_adhesion_keywords_expand_and_dedupe():
    actors = [_a(adhesion={"self": 5, "medium": 25, "H": 12}),
              _a(actor="h", type_name="H", adhesion={"M": 12, "default": 30})]
    r = actors_to_blueprint(actors, ENV)
    rows = {frozenset((e["a"], e["b"])): e["strength"] for e in r.blueprint["adhesion"]}
    assert len(rows) == len(r.blueprint["adhesion"])
    assert rows[frozenset(("M",))] == 5
    assert rows[frozenset(("M", "medium"))] == 25
    assert rows[frozenset(("M", "H"))] == 12      # explicit beats default
    assert rows[frozenset(("H", "M"))] == 12
    assert not [d for d in r.diagnostics if d["severity"] == "error"]


def test_recruited_without_lineage_is_a_diagnostic():
    r = actors_to_blueprint([_a(capabilities=[{"verb": "recruited", "x": 1}])], ENV)
    assert any("lineage" in d["message"] for d in r.diagnostics)
    assert "immune" not in r.blueprint


def test_compile_is_idempotent():
    a = [_a(capabilities=[{"verb": "chemotaxis", "field": "virus", "strength": 5000},
                          {"verb": "kills", "target": "I", "rate_expr": "k"}], adhesion={"self": 5})]
    once = actors_to_blueprint(a, ENV).blueprint
    twice = actors_to_blueprint(a, once).blueprint
    assert twice["fields"] == once["fields"] and twice["adhesion"] == once["adhesion"]
    assert twice["rules"] == once["rules"] and twice["cell_types"] == once["cell_types"]


def test_adhesion_conflict_is_a_diagnostic_not_a_crash():
    actors = [_a(adhesion={"H": 20}), _a(actor="h", type_name="H", adhesion={"M": 15})]
    r = actors_to_blueprint(actors, ENV)
    assert any("adhesion" in d["path"] and d["severity"] == "error" for d in r.diagnostics)
    from viva_multicell_blueprint.compile.adhesion import to_cpm_contact
    to_cpm_contact(r.blueprint["adhesion"])  # compiled table is clean


def test_placement_type_without_actor_is_a_diagnostic():
    env = {**ENV, "initial_state": {"cells": [{"id": 1, "type": "GHOST", "centroid": [0, 0]}]}}
    r = actors_to_blueprint([_a()], env)
    assert any("GHOST" in d["message"] for d in r.diagnostics)


def test_dangling_field_reference_is_a_diagnostic():
    r = actors_to_blueprint([_a(capabilities=[{"verb": "secretes", "field": "NOPE", "rate": 1}])], ENV)
    assert any("NOPE" in d["message"] for d in r.diagnostics)


def test_compiled_blueprint_validates():
    r = actors_to_blueprint([_a(type_name="H", capabilities=[{"verb": "becomes", "to": "I", "rate_expr": "beta*V"}])], ENV)
    assert [d for d in r.diagnostics if d["severity"] == "error"] == []


def test_recruited_emits_immune_types_and_injects_ode():
    r = actors_to_blueprint([Actor.from_dict({"actor": "m", "type_name": "M", "size": 25,
        "capabilities": [{"verb": "recruited", "lineage": "macrophage"}]})], ENV)
    assert r.blueprint["immune"]["types"]["macrophage_inflow"] == "M"
    assert r.blueprint["systemic_ode"]["params"]
    assert any("systemic_ode" in d["message"].lower() for d in r.diagnostics)
    assert any(b.get("type") == "M" for b in r.blueprint["initial_state"].get("extra_blocks", []))


def test_recruited_unknown_lineage_is_a_diagnostic():
    r = actors_to_blueprint([Actor.from_dict({"actor": "x", "type_name": "X", "size": 25,
        "capabilities": [{"verb": "recruited", "lineage": "eosinophil"}]})], ENV)
    assert any("eosinophil" in d["message"] or "lineage" in d["message"] for d in r.diagnostics)


def test_recruited_keeps_existing_systemic_ode():
    env = {**ENV, "systemic_ode": {"params": {"sentinel": 1}}}
    r = actors_to_blueprint([Actor.from_dict({"actor": "m", "type_name": "M", "size": 25,
        "capabilities": [{"verb": "recruited", "lineage": "macrophage"}]})], env)
    assert r.blueprint["systemic_ode"]["params"] == {"sentinel": 1}
