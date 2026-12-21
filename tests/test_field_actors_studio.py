"""Piece 2 — field-actors in Blueprint Studio.

Task 1 is a behavioral backend test; the front-end tasks assert on the self-contained
blueprint_studio.html source, matching the repo convention in test_actors_studio_ui.py.
"""
from pathlib import Path

from viva_multicell_blueprint.actors.library import list_actors

HTML = (Path(__file__).resolve().parent.parent
        / "viva_multicell_blueprint/blueprint_studio_static/blueprint_studio.html").read_text()


# --- Task 1: backend ---

def test_list_actors_tags_kind():
    cat = list_actors()
    by = {s["actor"]: s for s in cat["templates"]}
    assert by["virus"]["kind"] == "field"
    assert by["epithelium"]["kind"] == "cell"   # cell template defaults to "cell"
