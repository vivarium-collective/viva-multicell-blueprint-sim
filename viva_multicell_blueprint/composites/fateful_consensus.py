"""``fateful_consensus``: the grand-unification showpiece — a tri-coupled consensus tissue
(CPM + vertex + munk) where each cell runs an ODE metabolism -> MaBoSS fate chain driven by its
CPM-owned area. Three tissue simulators + two sub-cellular simulators in one composite, with a
live mechanics -> metabolism -> fate coupling.

A real process-bigraph composite: it reuses the tri-coupled bigraph (sharing stores) and adds a
``FateDynamicsProcess`` (reads each cell's consensus shape + CPM area, runs its metabolism->fate)
plus a terminal ``FateRenderStep`` (the fate-coloured consensus overlay). The tri overlay render
is dropped — the fate render is the authoritative overlay.
"""
from __future__ import annotations

from process_bigraph.composite_generator import composite_generator

from .._workspace import workspace_root
from ..core import register_workspace_processes
from ..mechanism.fate_dynamics import FateDynamicsProcess, FateRenderStep  # noqa: F401 (register)
from .tri_coupled import tri_coupled_state

_PATCH = workspace_root() / "workspace" / "blueprints" / "tri_coupled_patch.yaml"


def fateful_consensus_state(blueprint_src, munk_squish: float = 0.8,
                            overlay_out: str = "fateful_consensus") -> dict:
    """The tri-coupled bigraph + a per-cell metabolism->fate Process + the fate overlay renderer."""
    state = tri_coupled_state(blueprint_src, munk_squish=munk_squish, overlay_out=overlay_out)
    bp_text = state["cpm"]["config"]["blueprint"]
    state.pop("render", None)   # the fate render is the authoritative overlay

    out_path = str(workspace_root() / "workspace" / "reports" / "assets"
                   / (str(overlay_out).replace("/", "_") + ".html"))
    # per-cell metabolism->fate: reads the consensus shape (vertex) + the CPM-owned area
    # (which the tri bigraph writes to the shared target_size store).
    state["fate"] = {
        "_type": "process", "address": "local:viva_multicell_blueprint.mechanism.fate_dynamics.FateDynamicsProcess",
        "config": {},
        "inputs": {"vertex_footprints": ["vertex_footprints"], "cpm_area": ["target_size"]},
        "outputs": {"mean_metabolite": ["mean_metabolite"],
                    "committed_fraction": ["committed_fraction"], "fate": ["fate_cells"]},
    }
    state["fate_render"] = {
        "_type": "step", "address": "local:viva_multicell_blueprint.mechanism.fate_dynamics.FateRenderStep",
        "config": {"blueprint": bp_text, "out_path": out_path},
        "inputs": {"vertex_footprints": ["vertex_footprints"], "fate": ["fate_cells"]},
        "outputs": {"n_frames": ["fate_render_state"]},
    }
    state["fate_cells"] = {}
    state["mean_metabolite"] = 0.0
    state["committed_fraction"] = 0.0
    state["fate_render_state"] = 0
    return state


@composite_generator(
    name="fateful_consensus",
    description=(
        "Grand unification: a tri-coupled consensus tissue (CPM owns area, vertex owns shape, "
        "munk owns position) where every cell runs an SBML-ODE metabolism whose metabolite pins a "
        "MaBoSS fate network — and each cell's CPM AREA sets its metabolic rate, so tissue "
        "mechanics drives sub-cellular fate. Three tissue + two sub-cellular simulators in one "
        "composite; writes a fate-coloured consensus flipbook to reports/assets/<overlay_out>.html."
    ),
    parameters={
        "blueprint": {"type": "string", "default": str(_PATCH),
                      "description": "a path to a YAML file, inline YAML text, or a dict"},
        "munk_squish": {"type": "number", "default": 0.8,
                        "description": "center-based oblong-under-crowding (0 = rigid circle)"},
        "overlay_out": {"type": "string", "default": "fateful_consensus",
                        "description": "consensus overlay written to reports/assets/<overlay_out>.html"},
    },
    core_extensions=[register_workspace_processes],
    default_n_steps=18,
)
def fateful_consensus(core=None, blueprint=None, munk_squish: float = 0.8,
                      overlay_out: str = "fateful_consensus") -> dict:
    return {"state": fateful_consensus_state(blueprint or str(_PATCH), munk_squish=munk_squish,
                                             overlay_out=overlay_out)}
