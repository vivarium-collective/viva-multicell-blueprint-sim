"""Acceptance golden: a Sego-like actor set compiles to a valid blueprint that
actually BUILDS, with recruitment (latent pools + immune + systemic ODE) wired."""
from viva_multicell_blueprint.actors import Actor, actors_to_blueprint
from viva_multicell_blueprint.blueprint.model import Blueprint
from viva_multicell_blueprint.compile._shared import build_mechanism_state, resolve_initial_state

SEGO_ENV = {
    "domain": {"extent_um": [60, 60], "grid_resolution_um": 1, "boundary": "noflux"},
    "fields": [{"name": "virus", "D": 1.0, "decay": 0.1}],
    # kind=blocks is REQUIRED: _generate_blocks only instantiates extra_blocks
    # (the recruited latent pools) for generative blocks, not an authoritative cells list.
    "initial_state": {
        "kind": "blocks",
        "block": {"type": "H", "shape": [6, 6], "spacing": 6.0, "origin": [10.0, 10.0], "size": 25.0},
        "infected_seed": {"type": "I", "fraction": 0.1, "seed": 1},
    },
}

SEGO_LIKE_ACTORS = [
    Actor.from_dict({"actor": "h", "type_name": "H", "size": 25, "capabilities": [
        {"verb": "becomes", "to": "I", "rate_expr": "0.2 * field['virus']"}]}),
    Actor.from_dict({"actor": "i", "type_name": "I", "size": 25, "capabilities": [
        {"verb": "becomes", "to": "D", "rate_expr": "0.05"},
        {"verb": "secretes", "field": "virus", "rate": 1.0}]}),
    Actor.from_dict({"actor": "d", "type_name": "D", "size": 10}),
    Actor.from_dict({"actor": "m", "type_name": "M", "size": 25, "capabilities": [
        {"verb": "chemotaxis", "field": "virus", "strength": 5000},
        {"verb": "kills", "target": "I", "rate_expr": "0.3"},
        {"verb": "recruited", "lineage": "macrophage"}]}),
    Actor.from_dict({"actor": "nk", "type_name": "NK", "size": 25, "capabilities": [
        {"verb": "kills", "target": "I", "rate_expr": "0.2"},
        {"verb": "recruited", "lineage": "nk"}]}),
    Actor.from_dict({"actor": "cd8", "type_name": "CD8", "size": 25, "capabilities": [
        {"verb": "kills", "target": "I", "rate_expr": "0.4"},
        {"verb": "recruited", "lineage": "cd8"}]}),
]


def test_sego_like_actors_compile_validate_and_build():
    r = actors_to_blueprint(SEGO_LIKE_ACTORS, SEGO_ENV)
    assert [d for d in r.diagnostics if d["severity"] == "error"] == []
    bp = Blueprint.from_dict(r.blueprint)
    state = build_mechanism_state(bp)
    assert "immune" in state and "systemic_ode" in state

    # latent pools are real: scaffolded extra_blocks present, schema-legal (no
    # non-schema marker key), tolerated, and instantiated
    extras = r.blueprint["initial_state"]["extra_blocks"]
    assert {b["type"] for b in extras} == {"M", "NK", "CD8"}
    assert all("actor_latent" not in b for b in extras)
    cells = resolve_initial_state(bp)
    n_main = 36
    latent = cells[n_main:]
    assert len(latent) == sum(b["shape"][0] * b["shape"][1] for b in extras) > 0
    assert {c["type"] for c in latent} == {"M", "NK", "CD8"}
    assert [c["id"] for c in cells] == list(range(1, len(cells) + 1))
    assert sum(c["type"] == "I" for c in cells[:n_main]) >= 1   # infected seed in main block only


def test_sego_like_blueprint_compiles_to_cpm_document():
    from viva_multicell_blueprint.compile import compile as compile_blueprint
    bp = Blueprint.from_dict(actors_to_blueprint(SEGO_LIKE_ACTORS, SEGO_ENV).blueprint)
    doc = compile_blueprint(bp, backend="cpm")
    assert "state" in doc
