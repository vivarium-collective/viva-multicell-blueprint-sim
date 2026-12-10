"""Blueprint Studio workbench plugin — the cross-repo proof of the plugin-capabilities contract.

``plugin.py`` is import-light by design: the package ``__init__`` eagerly imports the
engine stack (skimage/CPM/tyssue), so these tests load ``plugin.py`` directly via
``importlib.util.spec_from_file_location`` to bypass the package ``__init__``. That
only works because ``plugin.py`` imports nothing from its heavy siblings — loading it
here is itself the import-light guard.
"""
from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path

import pytest

# plugin.py imports the workbench plugin contract (vivarium_workbench) and FastAPI —
# the workspace framework, which the simulator is import-light against and does NOT
# depend on at runtime (it lives in the optional `[workspace]` extra, not `[dev]`).
# Skip this module where the framework is absent (the lean default CI that installs
# only `.[dev]`); it runs wherever the framework is present (`.[workspace]`, a dev
# machine, or the vivarium-workbench repo's own suite, which gates the same contract).
pytest.importorskip("vivarium_workbench", reason="needs the workbench framework (.[workspace] extra)")
pytest.importorskip("fastapi", reason="plugin router needs FastAPI (installed with the workbench)")

PLUGIN_PY = Path(__file__).resolve().parent.parent / "viva_multicell_blueprint" / "plugin.py"


def _load_plugin_module():
    spec = importlib.util.spec_from_file_location("bp_plugin", PLUGIN_PY)
    mod = importlib.util.module_from_spec(spec)
    # Register before exec so WorkbenchPlugin.package_dir() (inspect.getfile on the
    # concrete class) can resolve this module's __file__.
    sys.modules[spec.name] = mod
    spec.loader.exec_module(mod)  # import-light: fails here if plugin.py pulls the engine stack
    return mod


def _contributions():
    from vivarium_workbench.plugins.base import PluginRegistry

    mod = _load_plugin_module()
    plugin = mod.BlueprintStudioPlugin()
    reg = PluginRegistry(plugin)
    plugin.register(reg)
    return plugin, reg.contributions()


def test_plugin_is_import_light():
    # Loading the module must not require the heavy engine stack.
    mod = _load_plugin_module()
    assert hasattr(mod, "BlueprintStudioPlugin")


def test_register_declares_exactly_the_two_capabilities():
    _plugin, c = _contributions()
    assert sorted(c.capabilities) == sorted(["registry:run", "runs.db:read"])


def test_plugin_name_is_blueprint_studio():
    plugin, _c = _contributions()
    assert plugin.name == "blueprint-studio"


def test_ui_manifest_has_one_blueprint_studio_panel():
    _plugin, c = _contributions()
    assert c.ui_manifest is not None and c.ui_manifest.is_file()
    manifest = json.loads(c.ui_manifest.read_text())
    panels = manifest.get("panels") or []
    assert len(panels) == 1
    assert panels[0]["title"] == "Blueprint Studio"


def test_static_dir_ships_the_studio_html():
    _plugin, c = _contributions()
    assert c.static_dir is not None and c.static_dir.is_dir()
    assert (c.static_dir / "blueprint_studio.html").is_file()


def test_ai_excluded_lists_the_run_route():
    _plugin, c = _contributions()
    assert "/run" in c.ai_excluded


def test_router_exposes_the_run_route():
    _plugin, c = _contributions()
    paths = {r.path for router in c.routers for r in router.routes}
    assert "/run" in paths


def test_run_handler_threads_steps_and_emit_paths(tmp_path, monkeypatch):
    """The /run handler must forward the UI's steps + emit_paths to access.registry.run
    (not silently default to steps=5 / no emit_paths, which produced empty 5-step runs)."""
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    from vivarium_workbench.api.deps import get_workspace
    from vivarium_workbench.plugins.access import _RegistryRun

    captured = {}

    def fake_run(self, composite, params=None, *, steps=5, emit_paths=None):
        captured.update(composite=composite, params=params, steps=steps, emit_paths=emit_paths)
        return {"run_id": "r-test"}

    monkeypatch.setattr(_RegistryRun, "run", fake_run)

    mod = _load_plugin_module()
    app = FastAPI()
    app.state.plugin_capabilities = {"blueprint-studio": ["registry:run", "runs.db:read"]}
    app.dependency_overrides[get_workspace] = lambda: tmp_path
    app.include_router(mod.router, prefix="/api/plugins/blueprint-studio")

    r = TestClient(app).post(
        "/api/plugins/blueprint-studio/run",
        json={"composite": "c1", "steps": 60, "overrides": {"a": 1}, "emit_paths": ["x/y"]},
    )
    assert r.status_code == 200, r.text
    assert captured["composite"] == "c1"
    assert captured["params"] == {"a": 1}
    assert captured["steps"] == 60
    assert captured["emit_paths"] == ["x/y"]


def test_run_route_is_gated_by_registry_run_capability(tmp_path):
    """Served through plugin_access: without registry:run there is no access.registry.run."""
    from vivarium_workbench.plugins.access import PluginAccess

    ctx = {"run": None, "study": None, "investigation": None}
    ro = PluginAccess(tmp_path, ["runs.db:read"], ctx)
    assert not hasattr(ro, "registry")  # no registry capability at all → no accessor

    rw = PluginAccess(tmp_path, ["registry:run", "runs.db:read"], ctx)
    assert hasattr(rw, "registry") and hasattr(rw.registry, "run")


def test_router_exposes_the_spec_route():
    _plugin, c = _contributions()
    paths = {r.path for router in c.routers for r in router.routes}
    assert "/spec" in paths


def _spec_client(tmp_path):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    from vivarium_workbench.api.deps import get_workspace

    mod = _load_plugin_module()
    app = FastAPI()
    app.state.plugin_capabilities = {"blueprint-studio": ["registry:run", "runs.db:read"]}
    app.dependency_overrides[get_workspace] = lambda: tmp_path
    app.include_router(mod.router, prefix="/api/plugins/blueprint-studio")
    return TestClient(app)


def test_spec_route_requires_a_composite_id(tmp_path):
    r = _spec_client(tmp_path).post("/api/plugins/blueprint-studio/spec", json={})
    assert r.status_code == 400
    assert "composite" in r.json().get("error", "").lower()


def test_spec_route_rejects_a_composite_outside_the_package(tmp_path):
    """The id names a module to import, so it is confined to this package's
    composites — an arbitrary dotted path is refused before any import happens
    (so this guard also keeps the route from importing the engine stack)."""
    r = _spec_client(tmp_path).post(
        "/api/plugins/blueprint-studio/spec", json={"composite": "os.system"}
    )
    assert r.status_code == 400
    assert "viva_multicell_blueprint.composites" in r.json().get("error", "")
