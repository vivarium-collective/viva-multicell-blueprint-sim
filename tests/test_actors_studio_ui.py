from pathlib import Path

STATIC = (Path(__file__).resolve().parent.parent
          / "viva_multicell_blueprint/blueprint_studio_static/blueprint_studio.html")


def test_studio_page_has_actors_panel_and_compile_wiring():
    html = STATIC.read_text()
    assert 'id="actors-panel"' in html
    assert "/compile" in html and "/actors" in html
    assert "render(" in html
