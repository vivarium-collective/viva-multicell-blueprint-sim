"""Task 1 — the `kind` discriminator on Actor (field-actors foundation)."""
from viva_multicell_blueprint.actors.model import Actor


def test_kind_defaults_to_cell():
    a = Actor.from_dict({"actor": "m", "type_name": "M", "size": 25})
    assert a.kind == "cell"


def test_field_actor_roundtrips_kind():
    d = {"actor": "virus", "kind": "field", "type_name": "virus", "label": "Virus",
         "capabilities": [{"verb": "diffuses", "D": 0.1, "dt": 0.2, "substeps": 5},
                          {"verb": "decays", "rate": 0.001}]}
    assert Actor.from_dict(d).to_dict() == d


def test_cell_to_dict_omits_kind():
    a = Actor.from_dict({"actor": "m", "type_name": "M", "size": 25})
    assert "kind" not in a.to_dict()
