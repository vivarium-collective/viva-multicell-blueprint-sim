"""``tri_coupled``: a Registry-visible **Composite** running all three mechanics
paradigms together, coupled into one consensus system.

CPM (voxel), vertex (polygon) and center-based (munk disc) each hold the SAME cells
(shared blueprint id). Instead of one monolithic process, this is a real
process-bigraph composite that bundles three mechanics Processes + coupling Steps
sharing stores:

* **vertex owns shape** — ``VertexBackend`` writes ``footprints``; the CPM twin
  (``CPMShapeFollowerProcess``) rasterizes them (shifted by the consensus ``offsets``)
  so its cell takes the vertex shape.
* **munk owns position** — ``TriConsensusStep`` reads all three centroids and writes the
  munk-weighted consensus as ``nudge``; ``TriMunkBackend`` springs toward it.
* **CPM owns area** — the CPM twin's occupied ``cpm_area`` is wired to the shared
  ``target_size`` store that the vertex + munk twins read.

The one-step coupling lag the monolith got from ``self._prev`` is here just the stores
holding the previous step's geometry when the Steps run. ``TriMetricsStep`` emits the
``consensus_spread`` / ``n_cells`` observables. (Overlay rendering is added by a later
step; this generator produces the live coupled bigraph.)
"""
from __future__ import annotations

from pathlib import Path

from process_bigraph.composite_generator import composite_generator

from .._workspace import workspace_root
from ..backends.tri_munk import TriMunkBackend  # noqa: F401 (registers the Process)
from ..compile.to_munk import munk_mechanics_node
from ..compile.to_vertex import vertex_mechanics_node
from ..core import register_workspace_processes
from ..mechanism.tri_consensus import TriConsensusStep, TriMetricsStep  # noqa: F401 (register)
from ..mechanism.tri_coupled import _resolve_blueprint
from ..mechanism.tri_cpm_follower import CPMShapeFollowerProcess  # noqa: F401 (register)

# A small two-type patch kept tight so the consensus coupling converges + reads
# clearly; override `blueprint` to run the composite on any other blueprint.
_PATCH = workspace_root() / "workspace" / "blueprints" / "tri_coupled_patch.yaml"


def tri_coupled_state(blueprint_src, cpm_res: int = 3, cpm_temp: float = 1.0,
                      munk_squish: float = 0.8, overlay_out: str = "tri_coupled") -> dict:
    """Assemble the tri-coupled composite's ``state`` dict: three mechanics twins +
    the consensus / metrics Steps + the shared coupling stores."""
    bp = _resolve_blueprint(blueprint_src)
    # The CPM follower's config is schema-typed "string"; pass the blueprint as YAML
    # text so a dict/Blueprint caller still round-trips (the Studio already sends text).
    if isinstance(blueprint_src, str):
        bp_text = blueprint_src
    else:
        import yaml
        bp_text = yaml.safe_dump(blueprint_src if isinstance(blueprint_src, dict) else bp.to_dict())

    # vertex twin: VertexBackend, rewired so its geometry lands in twin-specific stores
    # and it grows toward the CPM-owned target_size.
    vnode = dict(vertex_mechanics_node(bp))
    vnode["inputs"] = {"target_size": ["target_size"]}
    vnode["outputs"] = {"positions": ["vertex_positions"], "footprints": ["vertex_footprints"]}

    # munk twin: TriMunkBackend (declares the nudge port), springs toward the consensus
    # and sizes to the CPM area.
    mnode = dict(munk_mechanics_node(bp))
    mnode["address"] = "local:viva_multicell_blueprint.backends.tri_munk.TriMunkBackend"
    mnode["config"] = {**mnode["config"], "munk_squish": float(munk_squish)}
    mnode["inputs"] = {"nudge": ["nudge"], "target_size": ["target_size"]}
    mnode["outputs"] = {"positions": ["munk_positions"], "footprints": ["munk_footprints"]}

    # CPM twin: follows the vertex shape (shifted by offsets), owns area (-> target_size).
    cpm_node = {
        "_type": "process",
        "address": "local:viva_multicell_blueprint.mechanism.tri_cpm_follower.CPMShapeFollowerProcess",
        "config": {"blueprint": bp_text, "cpm_res": int(cpm_res), "cpm_temp": float(cpm_temp)},
        "inputs": {"footprints": ["vertex_footprints"], "offsets": ["offsets"]},
        "outputs": {"positions": ["cpm_positions"], "cpm_area": ["target_size"],
                    "cpm_labels": ["cpm_labels"], "cpm_to_bid": ["cpm_to_bid"]},
    }

    consensus = {
        "_type": "step", "address": "local:viva_multicell_blueprint.mechanism.tri_consensus.TriConsensusStep",
        "inputs": {"cpm_positions": ["cpm_positions"], "vertex_positions": ["vertex_positions"],
                   "munk_positions": ["munk_positions"]},
        "outputs": {"nudge": ["nudge"], "offsets": ["offsets"]},
    }
    metrics = {
        "_type": "step", "address": "local:viva_multicell_blueprint.mechanism.tri_consensus.TriMetricsStep",
        "inputs": {"cpm_positions": ["cpm_positions"], "vertex_positions": ["vertex_positions"],
                   "munk_positions": ["munk_positions"]},
        "outputs": {"consensus_spread": ["consensus_spread"], "n_cells": ["n_cells"]},
    }

    # Terminal overlay renderer: same 4-panel HTML the monolith wrote, from the stores.
    out_path = str(workspace_root() / "workspace" / "reports" / "assets"
                   / (str(overlay_out).replace("/", "_") + ".html"))
    render = {
        "_type": "step", "address": "local:viva_multicell_blueprint.mechanism.tri_render.TriRenderStep",
        "config": {"blueprint": bp_text, "cpm_res": int(cpm_res), "out_path": out_path},
        "inputs": {"cpm_labels": ["cpm_labels"], "cpm_to_bid": ["cpm_to_bid"],
                   "vertex_footprints": ["vertex_footprints"], "munk_footprints": ["munk_footprints"]},
        "outputs": {"n_frames": ["render_state"]},
    }

    return {
        # --- shared coupling + metric stores (empty-but-typed starting values) ---
        "vertex_positions": {}, "munk_positions": {}, "cpm_positions": {},
        "vertex_footprints": {}, "munk_footprints": {},
        "target_size": {}, "nudge": {}, "offsets": {},
        "cpm_labels": [], "cpm_to_bid": {},
        "consensus_spread": 0.0, "n_cells": 0, "render_state": 0,
        # --- nodes ---
        "vertex": vnode, "munk": mnode, "cpm": cpm_node,
        "consensus": consensus, "metrics": metrics, "render": render,
    }


@composite_generator(
    name="tri_coupled",
    description=(
        "All three mechanics paradigms on one shared cell set, coupled into a "
        "consensus as a real process-bigraph composite: CPM (voxel) owns area, vertex "
        "(polygon) owns shape, munk (center-based disc) owns position — three mechanics "
        "Processes wired through consensus Steps and shared stores."
    ),
    parameters={
        "blueprint": {"type": "string", "default": str(_PATCH),
                      "description": "a path to a YAML file, inline YAML text, or a dict"},
        "cpm_res": {"type": "integer", "default": 3,
                    "description": "CPM lattice resolution (voxels per µm)"},
        "cpm_temp": {"type": "number", "default": 1.0,
                     "description": "CPM Metropolis temperature (lower = crisper shape match)"},
        "munk_squish": {"type": "number", "default": 0.8,
                        "description": "center-based oblong-under-crowding (0 = rigid circle)"},
        "overlay_out": {"type": "string", "default": "tri_coupled",
                        "description": "overlay written to reports/assets/<overlay_out>.html"},
    },
    core_extensions=[register_workspace_processes],
    default_n_steps=24,
)
def tri_coupled(core=None, blueprint=None, cpm_res: int = 3, cpm_temp: float = 1.0,
                munk_squish: float = 0.8, overlay_out: str = "tri_coupled") -> dict:
    return {"state": tri_coupled_state(blueprint or str(_PATCH), cpm_res, cpm_temp,
                                       munk_squish, overlay_out)}
