"""Blueprint Studio as a first-class vivarium-workbench plugin.

Blueprint Studio is a self-contained page (``blueprint_studio_static/blueprint_studio.html``)
for filling in a backend-neutral blueprint, picking a mechanics engine (CPM / vertex /
center-based / particle), and running it — results land in the workbench Simulations DB.
This module contributes it to the workbench as a rail EXTENSIONS panel plus one
capability-gated run route, replacing the old ``workbench_viewers.get_viewers`` launcher
(an Explore-tab card anchored to a specific study) and its reliance on the core
``/api/composite-test-run`` endpoint.

IMPORT-LIGHT CONTRACT (load-bearing): this module imports ONLY stdlib, ``fastapi``, and
``vivarium_workbench.plugins``. It must NOT import heavy siblings (``.composites``,
``.compile``, the engines) nor trigger the package ``__init__`` (which eagerly imports the
skimage/CPM/tyssue stack). That is what lets the workbench load the plugin without the
simulator's full runtime, and lets the repo's tests load this file directly via
``importlib`` without the engine stack. Keep the router defined inline here — importing a
sibling module (e.g. ``from viva_multicell_blueprint.api import router``) would fire the
heavy package ``__init__`` and break both.
"""
from __future__ import annotations

from typing import Any, Optional

from fastapi import APIRouter, Depends
from fastapi.responses import JSONResponse

from vivarium_workbench.plugins import WorkbenchPlugin
from vivarium_workbench.plugins.access import PluginAccess, plugin_access

PLUGIN_NAME = "blueprint-studio"

router = APIRouter()


@router.post("/run")
def run(body: dict, access: PluginAccess = Depends(plugin_access(PLUGIN_NAME))) -> Any:
    """Run a composite for Blueprint Studio — the capability-gated replacement for the
    core ``/api/composite-test-run`` endpoint.

    Served at ``/api/plugins/blueprint-studio/run``. Forwards to ``access.registry.run``,
    which exists ONLY because this plugin declared the ``registry:run`` capability; the
    accessor is a thin wrapper over the same ``cli_runs.run_composite`` seam the core
    endpoint uses. Body: ``{composite|id, overrides?, steps?, emit_paths?, label?}``.
    """
    composite = str(body.get("composite") or body.get("id") or "").strip()
    if not composite:
        return JSONResponse({"error": "a composite id is required"}, status_code=400)
    overrides: Optional[dict] = body.get("overrides") or None
    steps = int(body.get("steps") or 5)
    emit_paths = body.get("emit_paths")  # the Studio sends a list; forward as-is (or None)

    registry = getattr(access, "registry", None)
    runner = getattr(registry, "run", None)
    if runner is None:
        # The plugin is not enabled with registry:run — gated out by the contract.
        return JSONResponse(
            {"error": "this plugin is not granted the registry:run capability"},
            status_code=403,
        )
    try:
        return runner(composite, params=overrides, steps=steps, emit_paths=emit_paths)
    except Exception as exc:  # run_composite failures surface as RuntimeError
        return JSONResponse({"error": str(exc)}, status_code=500)


@router.post("/spec")
def spec(body: dict, access: PluginAccess = Depends(plugin_access(PLUGIN_NAME))) -> Any:
    """Build the process-bigraph composite *document* for a composite + overrides
    WITHOUT running it — the exact spec a run is built from, for reproducibility.

    Served at ``/api/plugins/blueprint-studio/spec``. Body: ``{composite|id, overrides?}``,
    the same ``composite``/``overrides`` the ``/run`` route takes (so a saved run's
    ``spec_id`` + ``config`` reproduce its document exactly). Resolves the composite
    id to its ``@composite_generator`` and invokes it with the overrides it declares;
    the generator returns the ``{"state": ...}`` document (node specs + initial state)
    that a run is built from. No simulation runs here — only the document is assembled.

    The engine imports happen INSIDE this handler, never at module load, so the
    import-light contract (see the module docstring) holds: the heavy package
    ``__init__`` fires only when a spec is actually requested.
    """
    composite = str(body.get("composite") or body.get("id") or "").strip()
    if not composite:
        return JSONResponse({"error": "a composite id is required"}, status_code=400)
    # The id names a module to import, so confine it to this package's composites.
    if not composite.startswith("viva_multicell_blueprint.composites.") or ".." in composite:
        return JSONResponse(
            {"error": "composite must be a viva_multicell_blueprint.composites.* generator"},
            status_code=400,
        )
    overrides = dict(body.get("overrides") or {})
    try:
        import importlib
        import inspect
        import json as _json

        module_path, fn_name = composite.rsplit(".", 1)
        generator = getattr(importlib.import_module(module_path), fn_name, None)
        if not callable(generator):
            return JSONResponse(
                {"error": f"{composite!r} is not a composite generator"}, status_code=400
            )
        sig = inspect.signature(generator)
        kwargs = {k: v for k, v in overrides.items() if k in sig.parameters}
        if "core" in sig.parameters:
            from .core import build_core

            kwargs["core"] = build_core()
        document = generator(**kwargs)
        # Round-trip through json(default=str) so Paths / engine objects serialize.
        safe = _json.loads(_json.dumps(document, default=str))
        return {"composite": composite, "document": safe}
    except Exception as exc:
        return JSONResponse({"error": f"{type(exc).__name__}: {exc}"}, status_code=400)


def _unsafe_id(actor_id: Any) -> bool:
    """True if an actor id could escape the actors dir (``save_actor`` writes ``{id}.yaml``)."""
    s = str(actor_id)
    return (not s) or "/" in s or "\\" in s or ".." in s


@router.get("/actors")
def list_actors_route() -> Any:
    """Starter templates + workspace-library actors (summaries)."""
    from viva_multicell_blueprint import actors  # lazy: keep module scope import-light

    return actors.list_actors()


@router.get("/actors/{actor_id}")
def get_actor_route(actor_id: str) -> Any:
    from viva_multicell_blueprint import actors

    try:
        return actors.load_actor(actor_id).to_dict()
    except KeyError as exc:
        return JSONResponse({"error": str(exc.args[0]) if exc.args else "not found"}, status_code=404)


@router.post("/actors/{actor_id}")
def save_actor_route(actor_id: str, body: dict) -> Any:
    """Save an actor to the workspace library. Both the URL id and the body's ``actor`` id
    are validated — ``save_actor`` names the file from the body's id."""
    from viva_multicell_blueprint import actors

    if _unsafe_id(actor_id) or _unsafe_id(body.get("actor", "")):
        return JSONResponse({"error": "invalid actor id"}, status_code=400)
    try:
        actor = actors.Actor.from_dict(body)
    except KeyError as exc:
        return JSONResponse({"error": str(exc.args[0])}, status_code=400)
    return {"saved": str(actors.save_actor(actor))}


@router.post("/compile")
def compile_route(body: dict) -> Any:
    """Compile actors + environment to a flat_v1 blueprint YAML plus diagnostics."""
    import yaml

    from viva_multicell_blueprint import actors

    try:
        parsed = [actors.Actor.from_dict(a) for a in body.get("actors") or []]
        result = actors.actors_to_blueprint(parsed, body.get("environment"))
    except (KeyError, TypeError, ValueError, AttributeError) as exc:
        msg = str(exc.args[0]) if isinstance(exc, KeyError) and exc.args else str(exc)
        return JSONResponse({"error": msg}, status_code=400)
    return {"yaml": yaml.safe_dump(result.blueprint, sort_keys=False),
            "diagnostics": result.diagnostics}


@router.post("/lift")
def lift_route(body: dict) -> Any:
    """Reverse-lift a blueprint's cell roster into editable actors (prefill)."""
    from viva_multicell_blueprint import actors

    try:
        lifted = actors.blueprint_to_actors(body.get("blueprint") or body.get("environment"))
    except (KeyError, TypeError, ValueError, AttributeError) as exc:
        msg = str(exc.args[0]) if isinstance(exc, KeyError) and exc.args else str(exc)
        return JSONResponse({"error": msg}, status_code=400)
    return {"actors": [a.to_dict() for a in lifted]}


class BlueprintStudioPlugin(WorkbenchPlugin):
    """Contributes Blueprint Studio to the workbench: a rail EXTENSIONS panel and a
    capability-gated run route."""

    name = PLUGIN_NAME

    def register(self, reg) -> None:
        reg.capabilities(["registry:run", "runs.db:read"])
        reg.static_dir("blueprint_studio_static")
        reg.ui("blueprint_studio_static/plugin.json")
        reg.api_router(router)
        # The run route starts a simulation — keep it off the in-app AI agent's tool surface.
        reg.ai_excluded(["/run"])


SPEC_PROPAGATION_NAME = "spec-propagation"


class SpecPropagationPlugin(WorkbenchPlugin):
    """Contributes the Spec Propagation Map — an Extensions panel that shows how a
    backend-neutral blueprint's settings reach each mechanics backend (CPM / munk /
    vertex), which ``mechanics_mapping`` knobs each adapter exposes, and which
    hardcoded process parameters are candidates to raise up into the spec.

    STATIC-ONLY and capability-free: the panel iframes ``spec_propagation.html``,
    which fetches the committed ``propagation.json`` from this plugin's own static
    dir. The map is regenerated from the real adapters by ``scripts/gen_propagation.py``
    and policed by ``tests/test_spec_propagation.py``, so nothing is computed at
    request time and this module stays import-light (no engine stack, no routes)."""

    name = SPEC_PROPAGATION_NAME

    def register(self, reg) -> None:
        reg.static_dir("spec_propagation_static")
        reg.ui("spec_propagation_static/plugin.json")
