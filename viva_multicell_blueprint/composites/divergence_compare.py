"""``divergence_compare``: one blueprint run four ways — CPM alone, vertex alone,
center-based alone, and the tri-coupled consensus — as a real process-bigraph composite.

Four sub-sims share the one blueprint but run into separate (namespaced) stores:
  * ``solo_cpm``  — ``FreeCPMFollowerProcess`` (standalone free Potts, self-seeded)
  * ``solo_vertex`` / ``solo_munk`` — the vertex / munk backends stepped uncoupled
  * the full tri-coupled bigraph, its nodes + stores prefixed ``tri_``

A terminal :class:`DivergenceRenderStep` reads all four and draws the 3x2 standalone-vs-coupled
overlay; :class:`DivergenceMetricsStep` reports the CPM-alone vs CPM-coupled drift. So the spec
viewer shows the four sub-sims as real nodes, not one opaque DivergenceCompareProcess.
"""
from __future__ import annotations

from process_bigraph.composite_generator import composite_generator

from .._workspace import workspace_root
from ..compile.to_munk import munk_mechanics_node
from ..compile.to_vertex import vertex_mechanics_node
from ..core import register_workspace_processes
from ..mechanism.divergence_render import (  # noqa: F401 (register the Steps)
    DivergenceMetricsStep,
    DivergenceRenderStep,
)
from ..mechanism.tri_coupled import _resolve_blueprint
from ..mechanism.tri_cpm_follower import FreeCPMFollowerProcess  # noqa: F401 (register)
from .tri_coupled import tri_coupled_state

_PATCH = workspace_root() / "workspace" / "blueprints" / "tri_coupled_patch.yaml"


def _namespace(state: dict, prefix: str) -> dict:
    """Return ``state`` with every node key, store key, and wiring path prefixed — so a whole
    sub-composite can be embedded beside others without store collisions."""
    is_node = lambda v: isinstance(v, dict) and v.get("_type") in ("process", "step")
    out: dict = {}
    for k, v in state.items():
        if is_node(v):
            n = dict(v)
            for d in ("inputs", "outputs"):
                n[d] = {p: [prefix + path[0], *path[1:]] for p, path in (v.get(d) or {}).items()}
            out[prefix + k] = n
        else:
            out[prefix + k] = v
    return out


def divergence_compare_state(blueprint_src, cpm_res: int = 3, cpm_temp: float = 1.0,
                             munk_squish: float = 0.8, overlay_out: str = "divergence_compare",
                             render_every: int = 1) -> dict:
    bp = _resolve_blueprint(blueprint_src)

    # --- the coupled sub-sim: the tri bigraph, namespaced tri_* (drop its metrics + overlay) ---
    tri = tri_coupled_state(blueprint_src, cpm_res, cpm_temp, munk_squish, overlay_out)
    bp_text = tri["cpm"]["config"]["blueprint"]
    for n in ("metrics", "render"):
        tri.pop(n, None)
    for s in ("consensus_spread", "n_cells", "render_state"):
        tri.pop(s, None)
    state = _namespace(tri, "tri_")

    # --- the three standalone sub-sims, each into its own stores ---
    vnode = dict(vertex_mechanics_node(bp))
    vnode["inputs"] = {}
    vnode["outputs"] = {"positions": ["solo_vertex_positions"], "footprints": ["solo_vertex_footprints"]}
    mnode = dict(munk_mechanics_node(bp))
    mnode["inputs"] = {}
    mnode["outputs"] = {"positions": ["solo_munk_positions"], "footprints": ["solo_munk_footprints"]}
    cnode = {
        "_type": "process", "address": "local:viva_multicell_blueprint.mechanism.tri_cpm_follower.FreeCPMFollowerProcess",
        "config": {"blueprint": bp_text, "cpm_res": int(cpm_res), "cpm_temp": float(cpm_temp)},
        "inputs": {},
        "outputs": {"positions": ["solo_cpm_positions"], "cpm_area": ["solo_cpm_area"],
                    "cpm_labels": ["solo_cpm_labels"], "cpm_to_bid": ["solo_cpm_to_bid"]},
    }
    state.update({"solo_vertex": vnode, "solo_munk": mnode, "solo_cpm": cnode})
    state.update({
        "solo_vertex_positions": {}, "solo_vertex_footprints": {},
        "solo_munk_positions": {}, "solo_munk_footprints": {},
        "solo_cpm_positions": {}, "solo_cpm_area": {}, "solo_cpm_labels": [], "solo_cpm_to_bid": {},
    })

    # --- terminal compare nodes ---
    out_path = str(workspace_root() / "workspace" / "reports" / "assets"
                   / (str(overlay_out).replace("/", "_") + ".html"))
    state["divergence_render"] = {
        "_type": "step", "address": "local:viva_multicell_blueprint.mechanism.divergence_render.DivergenceRenderStep",
        "config": {"blueprint": bp_text, "cpm_res": int(cpm_res), "out_path": out_path,
                   "render_every": int(render_every)},
        "inputs": {
            "solo_cpm_labels": ["solo_cpm_labels"], "solo_cpm_to_bid": ["solo_cpm_to_bid"],
            "solo_vertex_footprints": ["solo_vertex_footprints"],
            "solo_munk_footprints": ["solo_munk_footprints"],
            "tri_cpm_labels": ["tri_cpm_labels"], "tri_cpm_to_bid": ["tri_cpm_to_bid"],
            "tri_vertex_footprints": ["tri_vertex_footprints"],
            "tri_munk_footprints": ["tri_munk_footprints"],
        },
        "outputs": {"n_frames": ["render_state"]},
    }
    state["divergence_metrics"] = {
        "_type": "step", "address": "local:viva_multicell_blueprint.mechanism.divergence_render.DivergenceMetricsStep",
        "inputs": {"solo_cpm_positions": ["solo_cpm_positions"],
                   "tri_cpm_positions": ["tri_cpm_positions"]},
        "outputs": {"cpm_vs_coupled_drift": ["cpm_vs_coupled_drift"], "n_cells": ["n_cells"]},
    }
    state.update({"render_state": 0, "cpm_vs_coupled_drift": 0.0, "n_cells": 0})
    return state


@composite_generator(
    name="divergence_compare",
    description=(
        "One blueprint run four ways from the same init, as a real process-bigraph composite: "
        "CPM, vertex and center-based each ALONE (top row) vs the tri-coupled consensus (bottom "
        "row), four sub-sims into namespaced stores + a 3x2 render showing how the paradigms "
        "diverge. Writes a flipbook + GIF to reports/assets/<overlay_out>.html."
    ),
    parameters={
        "blueprint": {"type": "string", "default": str(_PATCH),
                      "description": "a path to a YAML file, inline YAML text, or a dict"},
        "cpm_res": {"type": "integer", "default": 3,
                    "description": "CPM lattice resolution (voxels per µm)"},
        "cpm_temp": {"type": "number", "default": 1.0, "description": "CPM Metropolis temperature"},
        "munk_squish": {"type": "number", "default": 0.8,
                        "description": "center-based oblong-under-crowding"},
        "overlay_out": {"type": "string", "default": "divergence_compare",
                        "description": "flipbook written to reports/assets/<overlay_out>.html"},
        "render_every": {"type": "integer", "default": 1,
                         "description": "keep only every Nth step in the gif (long runs stay small)"},
    },
    core_extensions=[register_workspace_processes],
    default_n_steps=16,
)
def divergence_compare(core=None, blueprint=None, cpm_res: int = 3, cpm_temp: float = 1.0,
                       munk_squish: float = 0.8, overlay_out: str = "divergence_compare",
                       render_every: int = 1) -> dict:
    return {"state": divergence_compare_state(blueprint or str(_PATCH), cpm_res, cpm_temp,
                                              munk_squish, overlay_out, render_every)}
