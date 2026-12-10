"""Spec Propagation Map — keep the rendered map honest against the real adapters.

Two guards:

1. **Table ↔ adapters.** The knob names in ``compile/propagation.py`` must match what
   the adapters actually read — ``to_vertex._VERTEX_KNOBS`` and the ``mm.get("…")``
   calls in ``to_munk`` / ``to_cpm``. Add or remove a knob in an adapter and this
   fails until the propagation table (and thus the plugin's map) is updated.

2. **Committed JSON ↔ table.** ``spec_propagation_static/propagation.json`` (what the
   import-light plugin serves) must equal a fresh ``gen_propagation`` render.

A third block checks the plugin contract (import-light, ships its static files),
skipped where the workbench framework is absent (lean ``.[dev]`` CI).
"""
from __future__ import annotations

import importlib.util
import json
import re
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent


# --------------------------------------------------------------------------- #
# Guard 1 — the propagation table matches the adapters it describes.
# --------------------------------------------------------------------------- #
def _mm_get_keys(module) -> set[str]:
    """The literal knob names an adapter reads via ``mm.get("<knob>", …)``."""
    import inspect
    src = inspect.getsource(module)
    return set(re.findall(r'mm\.get\(\s*["\'](\w+)["\']', src))


def _table_knobs(backend: str, *, reads_mapping_only: bool = False) -> set[str]:
    from viva_multicell_blueprint.compile import propagation
    rows = propagation.KNOBS[backend]
    if reads_mapping_only:
        return {k["knob"] for k in rows if str(k.get("read", "")).startswith("mechanics_mapping")}
    return {k["knob"] for k in rows}


def test_vertex_table_matches_VERTEX_KNOBS():
    from viva_multicell_blueprint.compile import to_vertex
    assert _table_knobs("vertex") == set(to_vertex._VERTEX_KNOBS)


def test_munk_table_matches_adapter_reads():
    from viva_multicell_blueprint.compile import to_munk
    assert _table_knobs("munk", reads_mapping_only=True) == _mm_get_keys(to_munk)


def test_cpm_table_matches_adapter_reads():
    from viva_multicell_blueprint.compile import to_cpm
    assert _table_knobs("cpm", reads_mapping_only=True) == _mm_get_keys(to_cpm)


def test_uniform_config_matches_backend_config_schema():
    """The 'uniform' blueprint fields the table claims reach every backend's config
    must be real MechanicsBackend config_schema keys (minus backend_params)."""
    from viva_multicell_blueprint.compile import base, propagation
    schema_keys = set(base.MechanicsBackend.config_schema) - {"backend_params"}
    table_keys = {u["config_key"] for u in propagation.UNIFORM_CONFIG}
    assert table_keys == schema_keys


def test_coverage_counts_are_self_consistent():
    from viva_multicell_blueprint.compile import propagation
    doc = propagation.build_matrix()
    cov = doc["coverage"]
    for b in doc["backends"]:
        assert cov["mechanics_knobs"][b] == len(doc["knobs"][b])
        assert cov["raise_up_candidates"][b] == sum(1 for k in doc["knobs"][b] if k.get("raise_up"))


# --------------------------------------------------------------------------- #
# Guard 2 — the committed JSON the plugin serves is not stale.
# --------------------------------------------------------------------------- #
def test_committed_propagation_json_is_fresh():
    sys.path.insert(0, str(REPO / "scripts"))
    try:
        import gen_propagation
    finally:
        sys.path.pop(0)
    assert gen_propagation.main(["--check"]) == 0, "run: python scripts/gen_propagation.py"


# --------------------------------------------------------------------------- #
# Guard 3 — the plugin contract (needs the workbench framework).
# --------------------------------------------------------------------------- #
def _load_plugin_module():
    """Load plugin.py bypassing the heavy package __init__ (the import-light guard)."""
    path = REPO / "viva_multicell_blueprint" / "plugin.py"
    spec = importlib.util.spec_from_file_location("mcb_plugin_sp", path)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod
    spec.loader.exec_module(mod)
    return mod


def test_spec_propagation_plugin_contract():
    import pytest
    pytest.importorskip("vivarium_workbench", reason="needs the workbench framework (.[workspace] extra)")
    from vivarium_workbench.plugins.base import PluginRegistry

    mod = _load_plugin_module()
    plugin = mod.SpecPropagationPlugin()
    assert plugin.name == "spec-propagation"

    reg = PluginRegistry(plugin)
    plugin.register(reg)
    c = reg.contributions()

    # Static-only + capability-free: no capabilities, no routers.
    assert not c.capabilities
    assert not c.routers
    # Ships its static files.
    assert c.static_dir is not None and c.static_dir.is_dir()
    for f in ("spec_propagation.html", "panel.js", "plugin.json", "propagation.json"):
        assert (c.static_dir / f).is_file(), f"missing static asset: {f}"
    # One Extensions panel.
    manifest = json.loads(c.ui_manifest.read_text())
    panels = manifest.get("panels") or []
    assert len(panels) == 1 and panels[0]["title"] == "Spec Propagation Map"
