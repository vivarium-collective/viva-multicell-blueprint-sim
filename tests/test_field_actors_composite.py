"""Task 6 — actors_to_composite: actors -> blueprint -> full executable process bigraph."""
from pathlib import Path

import yaml

import viva_multicell_blueprint
from viva_multicell_blueprint.actors import actors_to_composite, blueprint_to_actors

SEGO = Path(viva_multicell_blueprint.__file__).parent / "blueprint_studio_static" / "sego_blueprint.yaml"


def _sego_env():
    return yaml.safe_load(SEGO.read_text())


def test_actors_to_composite_builds_runnable_bigraph():
    from process_bigraph import Composite
    from viva_multicell_blueprint.core import build_core

    actors = blueprint_to_actors(_sego_env())        # cells + field-actors
    comp_doc, diags = actors_to_composite(actors, _sego_env(), backend="cpm")
    assert "state" in comp_doc
    assert not [d for d in diags if d["severity"] == "error"]

    core = build_core()
    Composite({"state": comp_doc["state"]}, core=core).run(1)   # 1-step smoke
