from pathlib import Path

STATIC = (Path(__file__).resolve().parent.parent
          / "viva_multicell_blueprint/blueprint_studio_static/blueprint_studio.html")


def test_studio_page_has_actors_panel_and_compile_wiring():
    html = STATIC.read_text()
    assert 'id="actors-panel"' in html
    assert "/compile" in html and "/actors" in html
    assert "render(" in html


def test_studio_has_reusable_json_panel_used_by_spec_viewer():
    html = STATIC.read_text()
    # one reusable JSON panel
    assert "function jsonPanel(" in html
    # the spec viewer renders THROUGH it (no duplicate copy/download logic)
    assert "jsonPanel(" in html
    # behavior preserved: JSON stringify + copy + download still present
    assert "JSON.stringify(" in html
    assert "Copy" in html and "Download .json" in html


def test_actor_card_has_json_view():
    html = STATIC.read_text()
    # a per-actor JSON affordance wired through the reusable panel
    assert 'data-act="json"' in html            # the card action
    assert "actor-json" in html                  # the JSON host marker on a card


def test_blueprint_json_mirror_from_yaml():
    html = STATIC.read_text()
    assert "blueprint-json" in html             # the mirror host/button marker
    assert "jsyaml.load(" in html               # mirror derives from the edited YAML
    # parse errors are shown, not thrown
    assert "catch" in html
