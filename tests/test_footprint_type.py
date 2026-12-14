"""Footprints must carry the cell's type so the tri-coupled overlay (tri_render)
colours cells by type instead of falling back to grey (#999999).

tri_render._bid_type reads each cell's type from the footprint dict (fp.get("type")),
so a footprint of only {"kind","xy"} leaves every cell un-typed -> grey."""
import os
from pathlib import Path

import viva_multicell_blueprint
from viva_multicell_blueprint.core import build_core
from viva_multicell_blueprint.composites import pipeline
from process_bigraph import Composite

BP = (Path(os.path.dirname(viva_multicell_blueprint.__file__))
      / "blueprint_studio_static/sego_blueprint.yaml").read_text()


def _live_footprints(backend):
    core = build_core()
    doc = pipeline.blueprint_pipeline(core=core, backend=backend, blueprint=BP)
    comp = Composite(doc, core=core)
    comp.run(2)
    fp = comp.state.get("footprints") or {}
    return [v for v in fp.values() if isinstance(v, dict) and v.get("xy")]


def _assert_typed(backend):
    live = _live_footprints(backend)
    assert live, f"{backend}: no live footprints to check"
    untyped = [v for v in live if not v.get("type")]
    assert not untyped, f"{backend}: {len(untyped)}/{len(live)} footprints carry no type"


def test_vertex_footprints_carry_type():
    _assert_typed("vertex")


def test_cpm_footprints_carry_type():
    _assert_typed("cpm")


def test_munk_footprints_carry_type():
    _assert_typed("munk")
