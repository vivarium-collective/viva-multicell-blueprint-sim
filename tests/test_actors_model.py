import pytest

from viva_multicell_blueprint.actors import Actor


def test_actor_from_dict_round_trips():
    d = {"actor": "macrophage", "label": "Macrophage", "type_name": "M", "size": 25,
         "template": "phagocyte", "adhesion": {"self": 25, "medium": 10, "default": 20},
         "capabilities": [{"verb": "chemotaxis", "field": "virus", "strength": 5000}]}
    assert Actor.from_dict(d).to_dict() == d


def test_actor_requires_id_type_and_size():
    with pytest.raises((KeyError, TypeError, ValueError)):
        Actor.from_dict({"label": "x"})
