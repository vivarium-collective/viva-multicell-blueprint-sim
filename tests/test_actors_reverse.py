"""Reverse-lift (blueprint -> actors) and round-trip fidelity."""
from pathlib import Path

import yaml

import viva_multicell_blueprint
from viva_multicell_blueprint.actors import actors_to_blueprint, blueprint_to_actors

SEGO = Path(viva_multicell_blueprint.__file__).parent / "blueprint_studio_static" / "sego_blueprint.yaml"


def _ct(bp):
    return {(c["name"], c.get("target_size")) for c in bp.get("cell_types", [])}


def _rules(bp):
    return {tuple(sorted(r.items())) for r in bp.get("rules", [])}


def _adh(bp):
    return {(frozenset((r["a"], r["b"])), r["strength"]) for r in bp.get("adhesion", [])}


def test_blueprint_to_actors_derives_capabilities_and_adhesion():
    bp = {
        "domain": {"extent_um": [20, 20], "grid_resolution_um": 1, "boundary": "noflux"},
        "cell_types": [{"name": "H", "target_size": 25}, {"name": "I", "target_size": 25}],
        "adhesion": [{"a": "H", "b": "H", "strength": 5}, {"a": "H", "b": "medium", "strength": 20}],
        "rules": [
            {"type": "transition", "from": "H", "to": "I", "rate_expr": "0.1"},
            {"type": "kill", "killer": "I", "target": "H", "to": "D", "rate_expr": "0.2"},
        ],
        "fields": [{"name": "ifn", "D": 0.1, "decay": 0.01, "secretion": [{"type": "I", "rate": 0.5}]}],
    }
    by = {a.type_name: a for a in blueprint_to_actors(bp) if a.kind == "cell"}
    assert set(by) == {"H", "I"}
    assert by["H"].adhesion == {"H": 5, "medium": 20}
    assert {"verb": "becomes", "to": "I", "rate_expr": "0.1"} in by["H"].capabilities
    assert {"verb": "secretes", "field": "ifn", "rate": 0.5} in by["I"].capabilities
    assert {"verb": "kills", "target": "H", "to": "D", "rate_expr": "0.2"} in by["I"].capabilities


def test_recruitment_inflow_lifts_to_recruited_capability():
    bp = {
        "domain": {"extent_um": [20, 20], "grid_resolution_um": 1, "boundary": "noflux"},
        "cell_types": [{"name": "CD8", "target_size": 25}],
        "immune": {"types": {"cd8_inflow": "CD8"}},
    }
    (cd8,) = blueprint_to_actors(bp)
    assert {"verb": "recruited", "lineage": "cd8"} in cd8.capabilities


def test_sego_roundtrips_through_lift_and_compile():
    bp0 = yaml.safe_load(SEGO.read_text())
    res = actors_to_blueprint(blueprint_to_actors(bp0), bp0)
    bp1 = res.blueprint
    assert [d for d in res.diagnostics if d["severity"] == "error"] == []
    assert _ct(bp1) == _ct(bp0)          # full roster, latent pools + fate states included
    assert _rules(bp1) == _rules(bp0)    # resistance/allee/recovery preserved, kill/transition regenerated
    assert _adh(bp1) == _adh(bp0)        # adhesion (incl. medium) regenerated identically
    assert bp1.get("domain") == bp0.get("domain")
    assert bp1.get("immune") == bp0.get("immune")
    assert bp1.get("initial_state") == bp0.get("initial_state")
    assert bp1.get("systemic_ode") == bp0.get("systemic_ode")
    assert "actor_latent" not in yaml.safe_dump(bp1)   # no non-schema marker leaks into the blueprint
