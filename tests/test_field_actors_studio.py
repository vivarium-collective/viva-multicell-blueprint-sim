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


# --- Task 2: Fields subsection + field cards ---

def test_field_verbs_defined_and_in_schema():
    assert "FIELD_VERBS" in HTML
    for v in ("diffuses", "decays"):
        assert f"{v}:" in HTML       # CAP_SCHEMA entry


def test_renderActors_branches_on_kind_with_fields_group():
    assert "fieldCardHtml" in HTML and "cellCardHtml" in HTML   # kind-branched render
    assert 'a.kind==="field"' in HTML
    assert 'groupHeader("Cells"' in HTML and 'groupHeader("Fields"' in HTML


# --- Task 3: picker groups by kind ---

def test_picker_groups_by_kind():
    assert "optgroup" in HTML
    assert 'label="Fields"' in HTML and 'label="Cells"' in HTML


# --- Task 4: field rename/delete cascade ---

def test_field_rename_cascade_present():
    assert "renameFieldRefs" in HTML        # cell caps' `field` param follows a field rename
    assert "f.name" in HTML                 # renameInBlueprint rewrites the field's name


def test_field_delete_warns_on_dangling_reference():
    assert "still referenced by" in HTML    # field delete warns, does not silently dangle


# --- Task 5: authors badge + coupled-by line ---

def test_field_card_shows_authors_badge_and_coupled_by():
    assert "authors" in HTML        # the Compile-override badge
    assert "coupled by" in HTML     # derived coupling summary


# --- Final review fix: fparam must not coerce an emptied input to 0 ---

def test_fparam_ignores_empty_input():
    # Clearing a D/dt/substeps/rate box must leave the param unchanged, not write 0.
    assert 'raw===""' in HTML
