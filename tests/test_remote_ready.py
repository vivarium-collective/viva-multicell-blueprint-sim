"""A compiled document must be safe to submit to a service, and carry plain data.

A service runs a document its submitter wrote, so nothing in it may choose where a renderer writes or
which file a blueprint is read from, and a compiled scene must be JSON (it used to hold live objects).
"""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from viva_multicell_blueprint._workspace import assets_dir, assets_path, blueprint_file, safe_asset_name

yaml = pytest.importorskip("yaml")

HOSTILE = ["../../escape.html", "../escape.html", "/tmp/escaped.html", "a/../../b.html", "..", "", "x\x00y.html"]


@pytest.fixture(autouse=True)
def _workspace(tmp_path, monkeypatch):
    """A scratch working directory is the workspace root (no workspace.yaml: it falls back to the cwd)."""
    monkeypatch.delenv("WORKSPACE_DIR", raising=False)
    monkeypatch.chdir(tmp_path)
    return tmp_path


def _inside(path: Path) -> bool:
    return path.resolve().is_relative_to(assets_dir().resolve())


@pytest.mark.parametrize("configured", HOSTILE)
def test_assets_path_never_leaves_the_assets_directory(configured):
    assert _inside(assets_path(configured, "default.html"))


def test_assets_path_keeps_a_path_inside_the_assets_directory():
    """The Studio writes under ``_studio_runs/``; that stays, and the default applies when nothing is set."""
    inside = assets_dir() / "_studio_runs" / "run.html"
    assert assets_path(str(inside), "d.html") == inside.resolve()
    assert assets_path(None, "d.html") == assets_dir() / "d.html"


@pytest.mark.parametrize("name", ["../../x", "/abs/y", "a b/c", "...", ".hidden", ""])
def test_safe_asset_name_is_a_bare_name(name):
    out = safe_asset_name(name, "fallback")
    assert out and "/" not in out and not out.startswith(".")


def test_blueprint_file_tells_a_path_from_inline_yaml(tmp_path):
    named = tmp_path / "bp.yaml"
    named.write_text("domain: {}\n")
    assert blueprint_file(str(named)) == named
    assert blueprint_file("a: 1\nb: 2\n") is None            # inline YAML
    assert blueprint_file("x" * 600) is None                  # too long to be a path
    assert blueprint_file("y" * 300) is None                  # longer than a file name: no OSError
    assert blueprint_file("a\x00b") is None                   # not a file name: no ValueError


BP = {
    "domain": {"extent_um": [20, 20], "grid_resolution_um": 1},
    "cell_types": [{"name": "H", "target_size": 25}],
    "initial_state": {"cells": [{"id": "1", "type": "H", "centroid": [10, 10], "size": 25}]},
}


def _renderers():
    from viva_multicell_blueprint.mechanism.divergence_render import DivergenceRenderStep
    from viva_multicell_blueprint.mechanism.fate_dynamics import FateRenderStep
    from viva_multicell_blueprint.mechanism.particle_confinement import ParticleRenderStep
    from viva_multicell_blueprint.mechanism.tri_render import TriRenderStep
    from viva_multicell_blueprint.recording import SpatialVideoStep

    return [
        (TriRenderStep, {"blueprint": BP}),
        (DivergenceRenderStep, {"blueprint": BP}),
        (FateRenderStep, {"blueprint": BP}),
        (ParticleRenderStep, {"blueprint": BP}),
        (SpatialVideoStep, {}),
    ]


@pytest.mark.parametrize("configured", [h for h in HOSTILE if h and "\x00" not in h])
def test_every_renderer_writes_only_under_the_assets_directory(configured):
    from viva_multicell_blueprint.core import build_core

    core = build_core()
    for cls, config in _renderers():
        step = cls({**config, "out_path": configured}, core=core)
        assert _inside(step._out), f"{cls.__name__} would write {step._out}"


@pytest.mark.parametrize("hostile", ["../../escape", "/tmp/escape", "a/../../b", "..", "x\x00y"])
def test_overlay_out_of_each_process_stays_under_the_assets_directory(hostile):
    """Built, not just the helper called: the three processes that name their file from ``overlay_out``."""
    pytest.importorskip("viva_cpm", reason="needs the mechanics engines")
    pytest.importorskip("tyssue", reason="vertex mechanics needs tyssue")
    from viva_multicell_blueprint.core import build_core
    from viva_multicell_blueprint.mechanism.bounded_particles import BoundedParticlesProcess
    from viva_multicell_blueprint.mechanism.fateful_tissue import FatefulTissueProcess
    from viva_multicell_blueprint.mechanism.heterotypic_regions import HeterotypicRegionsProcess

    core = build_core()
    for cls in (BoundedParticlesProcess, FatefulTissueProcess):
        process = cls({"blueprint": BP, "backend": "vertex", "overlay_out": hostile}, core=core)
        assert _inside(process._out), f"{cls.__name__} would write {process._out}"
    regions = HeterotypicRegionsProcess({"blueprint": BP, "overlay_out": hostile}, core=core)
    assert _inside(regions._out), f"HeterotypicRegionsProcess would write {regions._out}"


def test_a_symlink_inside_the_assets_directory_cannot_lead_a_write_out_of_it(tmp_path):
    outside = tmp_path.parent / "outside_target.html"
    assets = assets_dir()
    assets.mkdir(parents=True)
    link = assets / "link.html"
    link.symlink_to(outside)
    try:
        with pytest.raises(ValueError, match="leaves"):
            assets_path("link.html", "default.html")
        loop = assets / "loop.html"
        loop.symlink_to(loop)
        with pytest.raises(ValueError, match="unusable"):
            assets_path("loop.html", "default.html")
    finally:
        link.unlink()


def test_the_studio_directory_is_the_one_the_step_accepts(tmp_path, monkeypatch):
    """The compiler names ``_studio_runs/<name>.html``; a step must write exactly that file, in the workspace
    the document is run in, not the one that was current when the module was first imported."""
    from viva_multicell_blueprint.compile import _shared

    other = tmp_path / "other"
    other.mkdir()
    monkeypatch.chdir(other)
    named = _shared._studio_runs() / "myrun.html"
    assert named.resolve().is_relative_to((other / "workspace" / "reports" / "assets").resolve())
    assert assets_path(str(named), "default.html") == named.resolve()


def _scene_and_registry():
    from viva_multicell_blueprint.model_format.registry import ModelSpec, Registry, Transport
    from viva_multicell_blueprint.model_format.scene import CellSpec, Scene

    net = {"species": {"A": 4.0, "B": 4.0, "C": 0.0}, "reactions": [{"subs": ["A", "B"], "prds": ["C"], "kf": 0.05, "kb": 0.5}]}
    scene = Scene(cells={"c1": CellSpec("metabolic", [10.0, 10.0], {"A": 2.0}), "c2": CellSpec("metabolic", [20.0, 10.0])},
                  domain={"extent_um": [40, 20]})
    registry = Registry({"metabolic": ModelSpec("ode", dict(net), membrane={"C": Transport("cross", 0.1)})})
    return scene, registry


def test_scene_registry_and_field_round_trip_through_plain_data():
    from viva_multicell_blueprint.model_format.extracellular import FieldExtracellular
    from viva_multicell_blueprint.model_format.registry import Registry
    from viva_multicell_blueprint.model_format.scene import Scene

    scene, registry = _scene_and_registry()
    assert Scene.from_dict(json.loads(json.dumps(scene.to_dict()))) == scene
    again = Registry.from_dict(json.loads(json.dumps(registry.to_dict())))
    assert again.get("metabolic") == registry.get("metabolic")
    field = FieldExtracellular(shape=(8, 16), species=("C",), diffusion=0.2, decay=0.02, extent=(40, 20))
    clone = FieldExtracellular.from_config(json.loads(json.dumps(field.to_config())))
    assert (clone.shape, clone.diffusion, clone.decay, clone.extent, set(clone.grids)) == (
        field.shape, field.diffusion, field.decay, field.extent, set(field.grids))


def test_a_prebuilt_field_keeps_its_concentrations_and_serialises_numpy_values():
    import numpy as np

    from viva_multicell_blueprint.model_format.extracellular import FieldExtracellular

    field = FieldExtracellular(shape=(np.int64(8), np.int64(16)), species=("C", "D"), diffusion=np.float64(0.2),
                               decay=np.float32(0.5), extent=(np.float64(40), np.float64(20)))
    field.grids["C"][:] = 7.0
    config = json.loads(json.dumps(field.to_config()))        # numpy scalars must not break JSON
    assert "D" not in config.get("grids", {})                  # an all-zero species adds nothing
    clone = FieldExtracellular.from_config(config)
    assert float(clone.grids["C"].sum()) == pytest.approx(7.0 * 8 * 16)
    assert float(clone.grids["D"].sum()) == 0.0


def test_a_compiled_scene_is_json_and_a_composite_runs_from_the_json():
    """compile_scene used to put live Scene/Registry/field objects in the document, which could not be exported."""
    pytest.importorskip("viva_cpm", reason="needs the mechanics engines")
    pytest.importorskip("tyssue", reason="vertex mechanics needs tyssue")
    from process_bigraph import Composite

    from viva_multicell_blueprint.core import build_core
    from viva_multicell_blueprint.model_format.compile import compile_scene

    scene, registry = _scene_and_registry()
    doc = compile_scene(scene, registry, mechanics="vertex")
    round_tripped = json.loads(json.dumps(doc))
    assert round_tripped == doc
    composite = Composite({"state": round_tripped["state"]}, core=build_core())
    composite.run(2)
    assert composite.state["n_cells"] == 2
