"""Task 2 & 3 — field-actors author the blueprint `fields:` + stability diagnostics."""
from viva_multicell_blueprint.actors.model import Actor
from viva_multicell_blueprint.actors.compile import actors_to_blueprint


def _fields(bp):
    return {x["name"]: x for x in bp["fields"]}


# --- Task 2: authoring ---

def test_field_actor_authors_pde_params():
    virus = Actor.from_dict({"actor": "virus", "kind": "field", "type_name": "virus",
        "capabilities": [{"verb": "diffuses", "D": 0.18, "dt": 0.2, "substeps": 5},
                         {"verb": "decays", "rate": 2.9e-4}]})
    bp = actors_to_blueprint([virus], {}).blueprint
    f = _fields(bp)["virus"]
    assert f["D"] == 0.18 and f["decay"] == 2.9e-4
    assert f["dynamics"] == {"dt": 0.2, "substeps": 5}


def test_cell_coupling_attaches_to_actor_authored_field():
    virus = Actor.from_dict({"actor": "virus", "kind": "field", "type_name": "virus",
        "capabilities": [{"verb": "diffuses", "D": 0.18, "dt": 0.2, "substeps": 5}]})
    mac = Actor.from_dict({"actor": "m", "type_name": "M", "size": 25,
        "capabilities": [{"verb": "secretes", "field": "virus", "rate": 0.3}]})
    f = _fields(actors_to_blueprint([virus, mac], {}).blueprint)["virus"]
    assert {"type": "M", "rate": 0.3} in f["secretion"]


def test_field_actor_overrides_env_field_keeps_coupling():
    env = {"fields": [{"name": "virus", "D": 1.0, "decay": 1.0, "dynamics": {"dt": 1.0, "substeps": 1}}]}
    virus = Actor.from_dict({"actor": "virus", "kind": "field", "type_name": "virus",
        "capabilities": [{"verb": "diffuses", "D": 0.18, "dt": 0.2, "substeps": 5},
                         {"verb": "decays", "rate": 2.9e-4}]})
    mac = Actor.from_dict({"actor": "m", "type_name": "M", "size": 25,
        "capabilities": [{"verb": "consumes", "field": "virus", "rate": 0.1}]})
    f = _fields(actors_to_blueprint([virus, mac], env).blueprint)["virus"]
    assert f["D"] == 0.18 and {"type": "M", "rate": 0.1} in f["uptake"]


def test_env_field_without_actor_is_preserved():
    env = {"fields": [{"name": "ifn", "D": 7.8, "decay": 0.078, "dynamics": {"dt": 0.025, "substeps": 40}}]}
    bp = actors_to_blueprint([], env).blueprint
    assert _fields(bp)["ifn"]["D"] == 7.8


def test_duplicate_field_actor_errors_and_last_wins():
    mk = lambda D: Actor.from_dict({"actor": "virus", "kind": "field", "type_name": "virus",
        "capabilities": [{"verb": "diffuses", "D": D, "dt": 0.2, "substeps": 5}]})
    r = actors_to_blueprint([mk(0.10), mk(0.20)], {})
    assert any(d["severity"] == "error" and "virus" in d["message"] for d in r.diagnostics)
    # last-wins: the second field-actor's params are the ones authored
    assert _fields(r.blueprint)["virus"]["D"] == 0.20


# --- Task 3: stability diagnostics ---

def test_unstable_substeps_diagnoses_not_raises():
    bad = Actor.from_dict({"actor": "virus", "kind": "field", "type_name": "virus",
        "capabilities": [{"verb": "diffuses", "D": 0.18, "dt": 0.2, "substeps": 3}]})  # 0.6 != 1
    diags = actors_to_blueprint([bad], {}).diagnostics          # must not raise
    assert any(d["severity"] == "error" and "virus" in d["message"] for d in diags)


def test_stable_field_no_stability_diag():
    ok = Actor.from_dict({"actor": "virus", "kind": "field", "type_name": "virus",
        "capabilities": [{"verb": "diffuses", "D": 0.18, "dt": 0.2, "substeps": 5}]})
    diags = actors_to_blueprint([ok], {}).diagnostics
    assert not any("stab" in d["message"].lower() or "unstable" in d["message"].lower() for d in diags)
