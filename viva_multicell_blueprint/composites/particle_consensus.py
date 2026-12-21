"""``particle_consensus``: Smoldyn particles confined inside a tri-coupled consensus tissue —
molecules bounded by a boundary three tissue simulators agree on (vertex shape, munk position,
CPM area).

A real process-bigraph composite: it reuses the tri-coupled bigraph (vertex / munk / CPM +
consensus / metrics nodes sharing stores) and adds the subcellular layer on top — a
``ParticleConfinementProcess`` that reads the consensus boundary (vertex footprints) and runs an
A+B<->C Smoldyn sim confined inside each cell, plus a terminal ``ParticleRenderStep`` that draws
the three mechanics paradigms + the Smoldyn-in-consensus panel. (The tri overlay render is
dropped — the particle render is the authoritative overlay here.)
"""
from __future__ import annotations

from process_bigraph.composite_generator import composite_generator

from .._workspace import workspace_root
from ..core import register_workspace_processes
from ..mechanism.particle_confinement import (  # noqa: F401 (register the Process/Step)
    ParticleConfinementProcess,
    ParticleRenderStep,
)
from .tri_coupled import tri_coupled_state

_PATCH = workspace_root() / "workspace" / "blueprints" / "tri_coupled_patch.yaml"


def particle_consensus_state(blueprint_src, cpm_res: int = 3, cpm_temp: float = 1.0,
                             munk_squish: float = 0.8, seed_per_cell: int = 50,
                             overlay_out: str = "particle_consensus") -> dict:
    """The tri-coupled bigraph + a confined-Smoldyn Process + a particle overlay renderer."""
    state = tri_coupled_state(blueprint_src, cpm_res, cpm_temp, munk_squish, overlay_out)
    bp_text = state["cpm"]["config"]["blueprint"]   # the YAML text tri_coupled_state normalised
    state.pop("render", None)                        # the particle render replaces the tri overlay

    out_path = str(workspace_root() / "workspace" / "reports" / "assets"
                   / (str(overlay_out).replace("/", "_") + ".html"))
    # confined-Smoldyn Process: reads the consensus boundary, writes molecule positions + metrics
    state["particles"] = {
        "_type": "process", "address": "local:viva_multicell_blueprint.mechanism.particle_confinement.ParticleConfinementProcess",
        "config": {"seed_per_cell": int(seed_per_cell)},
        "inputs": {"vertex_footprints": ["vertex_footprints"]},
        "outputs": {"n_particles": ["n_particles"], "confined_fraction": ["confined_fraction"],
                    "particles": ["particles_xy"]},
    }
    # terminal overlay renderer: three mechanics panels + the Smoldyn-in-consensus panel
    state["particle_render"] = {
        "_type": "step", "address": "local:viva_multicell_blueprint.mechanism.particle_confinement.ParticleRenderStep",
        "config": {"blueprint": bp_text, "cpm_res": int(cpm_res), "out_path": out_path},
        "inputs": {"cpm_labels": ["cpm_labels"], "cpm_to_bid": ["cpm_to_bid"],
                   "vertex_footprints": ["vertex_footprints"], "munk_footprints": ["munk_footprints"],
                   "particles": ["particles_xy"]},
        "outputs": {"n_frames": ["particle_render_state"]},
    }
    # data stores the particle layer reads/writes
    state["particles_xy"] = {}
    state["n_particles"] = 0
    state["confined_fraction"] = 1.0
    state["particle_render_state"] = 0
    return state


@composite_generator(
    name="particle_consensus",
    description=(
        "Smoldyn particles confined inside a tri-coupled consensus tissue, as a real "
        "process-bigraph composite: the vertex/munk/CPM consensus nodes share stores with a "
        "ParticleConfinementProcess that runs an A+B<->C sim inside each cell, bounded by a "
        "boundary three simulators agree on (vertex shape, munk position, CPM area). Writes a "
        "flipbook to reports/assets/<overlay_out>.html."
    ),
    parameters={
        "blueprint": {"type": "string", "default": str(_PATCH),
                      "description": "a path to a YAML file, inline YAML text, or a dict"},
        "seed_per_cell": {"type": "integer", "default": 50,
                          "description": "molecules (A+B) seeded per cell"},
        "munk_squish": {"type": "number", "default": 0.8,
                        "description": "center-based oblong-under-crowding"},
        "overlay_out": {"type": "string", "default": "particle_consensus",
                        "description": "flipbook written to reports/assets/<overlay_out>.html"},
    },
    core_extensions=[register_workspace_processes],
    default_n_steps=16,
)
def particle_consensus(core=None, blueprint=None, seed_per_cell: int = 50, munk_squish: float = 0.8,
                       overlay_out: str = "particle_consensus") -> dict:
    return {"state": particle_consensus_state(blueprint or str(_PATCH), munk_squish=munk_squish,
                                              seed_per_cell=seed_per_cell, overlay_out=overlay_out)}
