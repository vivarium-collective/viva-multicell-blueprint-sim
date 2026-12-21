"""Task 4 — reverse-lift blueprint fields into field-actors."""
from viva_multicell_blueprint.actors.compile import actors_to_blueprint
from viva_multicell_blueprint.actors.reverse import blueprint_to_actors

ENV = {"fields": [{"name": "virus", "D": 0.18, "decay": 2.9e-4,
                   "dynamics": {"dt": 0.2, "substeps": 5}}]}


def test_fields_lift_to_field_actors():
    acts = blueprint_to_actors(ENV)
    virus = next(a for a in acts if a.kind == "field" and a.type_name == "virus")
    caps = {c["verb"]: c for c in virus.capabilities}
    assert caps["diffuses"]["D"] == 0.18 and caps["diffuses"]["substeps"] == 5
    assert caps["diffuses"]["dt"] == 0.2
    assert caps["decays"]["rate"] == 2.9e-4


def test_field_roundtrip_through_blueprint():
    acts = blueprint_to_actors(ENV)
    f = {x["name"]: x for x in actors_to_blueprint(acts, {}).blueprint["fields"]}["virus"]
    assert f["D"] == 0.18 and f["decay"] == 2.9e-4
    assert f["dynamics"] == {"dt": 0.2, "substeps": 5}
