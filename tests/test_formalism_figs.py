"""Curated graph_dict builders for the actor → process-bigraph formalism figures.

The builders return graph_dicts in the shape bigraph-viz's ``get_graphviz_fig`` /
``plot_rewrite`` consume — ``{'state_nodes': [...], 'process_nodes': [...]}`` with
node specs ``{'name','path','value','type'}`` augmented by the formalism markers
``site: True`` (an open hole □) and ``template: True`` (a compiler-injected
placeholder). They do not render here (that is the generator's job in Task 3).
"""
import pathlib

import yaml

from viva_multicell_blueprint.actors import load_actor
from viva_multicell_blueprint.actors.formalism_figs import (
    actor_open_bigraph,
    composite_after,
    composition_before,
    sigma_panel,
    verb_rewrite,
)

_FIXTURE = pathlib.Path(__file__).parent / "fixtures" / "influenza_sego2022.yaml"
ENV = yaml.safe_load(_FIXTURE.read_text())


def _nodes(gd):
    return list(gd.get("state_nodes", [])) + list(gd.get("process_nodes", []))


def test_epithelium_has_a_virus_hole():
    # `becomes` rate 0.2*field['virus'] references the virus field it does not author.
    gd = actor_open_bigraph(load_actor("epithelium"))
    sites = [n for n in _nodes(gd) if n.get("site")]
    assert any("virus" in str(n.get("path")) for n in sites)


def test_actor_open_bigraph_binds_its_own_type():
    gd = actor_open_bigraph(load_actor("epithelium"))
    bound = [n for n in _nodes(gd) if not n.get("site")]
    assert any(n.get("name") == "H" for n in bound), "epithelium binds its own type H"


def test_composition_before_keeps_env_holes_open():
    # virus is filled by the Sego env, not by any actor — it stays an open hole.
    gd = composition_before([load_actor("epithelium")], ENV)
    assert any(n.get("site") and "virus" in str(n.get("path")) for n in _nodes(gd))


def test_closed_composite_has_no_sites():
    gd = composite_after([load_actor("epithelium")], ENV)
    assert not [n for n in _nodes(gd) if n.get("site")]


def test_becomes_rewrite_is_a_pair():
    epi = load_actor("epithelium")
    left, right, label = verb_rewrite(epi, epi.capabilities[0])
    assert _nodes(left) and _nodes(right) and label  # H ⇒ I


def test_sigma_panel_marks_the_surface():
    gd = sigma_panel([load_actor("epithelium")], ENV)
    assert any(n.get("template") or n.get("site") for n in _nodes(gd))  # Σ is drawn


def test_sigma_panel_marks_preserved_biology_as_a_site():
    # an environment-preserved element (a field the env fills) is an open site in Σ.
    gd = sigma_panel([load_actor("epithelium")], ENV)
    assert any(n.get("site") and "fields" in str(n.get("path")) for n in _nodes(gd))
