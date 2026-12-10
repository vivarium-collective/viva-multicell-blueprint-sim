"""Authoritative map of how a backend-neutral blueprint propagates down to each
mechanics backend's process config — the data behind the Spec Propagation Map
workbench plugin, and the thing its drift test holds honest against the adapters.

Two propagation layers (see :mod:`..compile.base`, the ``MechanicsBackend`` seam):

* **Layer A — shared mechanism.** ``rules`` / ``fields`` / ``immune`` / ``systemic_ode``
  / ``subcellular`` become their OWN composite nodes, identical for every backend,
  and reach the mechanics node only through the ``INPUT_PORTS`` snapshot each step
  (fates, field_grid, divisions, deaths, activations, and the runtime actuators
  target_size / motility / adhesion). They do not vary by backend.

* **Layer B — the mechanics node.** ``compile/to_cpm.py``, ``to_munk.py`` and
  ``to_vertex.py`` each read the blueprint and emit ONE ``MechanicsBackend`` node.
  Its ``config_schema`` is uniform (``initial_state`` / ``cell_types`` / ``adhesion``
  / ``domain`` / ``backend_params``); the divergence lives entirely inside
  ``backend_params``, which each adapter assembles differently.

This module encodes Layer B — the uniform config, the per-backend ``adhesion``
lowering + ``chemotaxis`` + immune handling, and every ``mechanics_mapping`` knob
each adapter exposes with its default and default source. The companion test
(``tests/test_spec_propagation.py``) re-extracts the knob names from the adapter
source and fails if this table drifts, so the plugin never shows a stale map.

Keep this module import-light at MODULE scope (pure data + stdlib only). It still
triggers the package ``__init__`` when imported, so the workbench plugin does NOT
import it — it serves the generated ``spec_propagation_static/propagation.json``
instead (see ``scripts/gen_propagation.py``). The generator and the test, which run
in the full simulator env, are its only importers.
"""
from __future__ import annotations

from typing import Any

BACKENDS = ("cpm", "munk", "vertex")

BACKEND_LABELS = {
    "cpm": "CPM (viva-cpm, lattice)",
    "munk": "center-based (viva-munk, pymunk)",
    "vertex": "vertex (vivarium-tyssue)",
}

# ---------------------------------------------------------------------------
# Layer A — shared-mechanism spec sections (same node for every backend).
# ---------------------------------------------------------------------------
SHARED_SECTIONS: list[dict[str, Any]] = [
    {"section": "rules", "node": "RulesProcess",
     "reaches_backend_via": ["fates", "divisions", "deaths"],
     "notes": "Fate/lineage rules; emitted to the backend each step as port snapshots."},
    {"section": "fields", "node": "FieldProcess",
     "reaches_backend_via": ["field_grid"],
     "notes": "Diffusion/reaction of chemical fields. The per-field CHEMOTAXIS slice "
              "is ALSO lowered into the mechanics node (see chemotaxis row below)."},
    {"section": "immune", "node": "ImmuneRecruitmentProcess",
     "reaches_backend_via": ["activations"],
     "notes": "Recruitment = activating a pre-placed latent pool via the activations "
              "port; all three backends honour it. Vertex needs EXTRA adapter config "
              "for how immune cells are represented on the sheet (see immune row)."},
    {"section": "systemic_ode", "node": "SystemicODE",
     "reaches_backend_via": [],
     "notes": "Whole-cohort ODE; couples through shared stores, not the mechanics node."},
    {"section": "subcellular", "node": "subcellular layer",
     "reaches_backend_via": ["target_size", "motility", "adhesion"],
     "notes": "Per-cell RUNTIME actuators on the backend input ports (distinct from the "
              "init-time config keys of the same name)."},
]

# ---------------------------------------------------------------------------
# Layer B — uniform mechanics-node config (byte-identical across backends).
# ---------------------------------------------------------------------------
UNIFORM_CONFIG: list[dict[str, Any]] = [
    {"field": "initial_state", "config_key": "initial_state",
     "notes": "Resolved to cell nodes via _shared.resolve_initial_state for all three."},
    {"field": "cell_types", "config_key": "cell_types", "notes": "Passed through verbatim."},
    {"field": "domain", "config_key": "domain", "notes": "Passed through verbatim."},
    {"field": "adhesion", "config_key": "adhesion",
     "notes": "Raw matrix is passed through on config; ALSO lowered per backend (see "
              "adhesion-lowering + the munk force knobs)."},
]

# Per-backend handling of adhesion lowering, chemotaxis, and immune representation.
# propagated: does the adapter act on this blueprint section for this backend?
STRUCTURAL: list[dict[str, Any]] = [
    {"aspect": "adhesion lowering", "blueprint": "adhesion",
     "cpm": {"propagated": True, "how": "to_cpm_contact -> backend_params.contact (J matrix)"},
     "munk": {"propagated": True, "how": "raw matrix + adhesion_range/adhesion_velocity_scale knobs "
                                         "(no dedicated lowering fn; backend makes pairwise forces)"},
     "vertex": {"propagated": True, "how": "to_vertex_tension(scale=tension_scale) -> "
                                           "backend_params.tension_by_pair"}},
    {"aspect": "chemotaxis", "blueprint": "fields[].chemotaxis",
     "cpm": {"propagated": True, "how": "_shared._chemotaxis_fields -> backend_params.fields"},
     "munk": {"propagated": True, "how": "_shared._chemotaxis_fields -> backend_params.fields"},
     "vertex": {"propagated": True, "how": "_vertex_chemotaxis -> backend_params.chemotaxis "
                                           "(local flattener; reads strength|lambda + optional type)"}},
    {"aspect": "immune representation", "blueprint": "immune / mechanics_mapping.vertex_overlay_types",
     "cpm": {"propagated": False, "how": "recruitment via shared activations port only; no adapter config"},
     "munk": {"propagated": False, "how": "recruitment via shared activations port only; no adapter config"},
     "vertex": {"propagated": True, "how": "immune_types (incl. latent pools) + overlay_types -> "
                                           "backend_params; needed for sheet representation"}},
]

# ---------------------------------------------------------------------------
# Layer B — mechanics_mapping knobs, per backend.
#   read:         the blueprint path the adapter reads (relative to mechanics_mapping)
#   default:      the value used when the blueprint does not set it (None => the
#                 adapter passes nothing and the BACKEND applies its own internal default)
#   default_src:  where that default comes from
#   raise_up:     a parameter worth surfacing/standardising into the spec (see notes)
# The knob NAMES here are what tests/test_spec_propagation.py verifies against the
# adapter source (mm.get("...") calls and to_vertex._VERTEX_KNOBS).
# ---------------------------------------------------------------------------
KNOBS: dict[str, list[dict[str, Any]]] = {
    # to_cpm.py — leanest adapter: two tunables.
    "cpm": [
        {"knob": "mcs_per_update", "read": "mechanics_mapping.mcs_per_update", "default": 2,
         "default_src": "inline literal", "raise_up": True,
         "notes": "Monte-Carlo sweeps per step; inline magic number, no spec home."},
        {"knob": "seed", "read": "(run seed)", "default": "mechanics_seed(blueprint)",
         "default_src": "_shared.mechanics_seed", "raise_up": False,
         "notes": "Metropolis RNG seed -> backend_params.potts.seed."},
    ],
    # to_munk.py — all defaults are INLINE magic numbers, read flat (no .munk sub-key).
    "munk": [
        {"knob": "substeps", "read": "mechanics_mapping.substeps", "default": 10,
         "default_src": "inline literal", "raise_up": True, "notes": "physics substeps/step."},
        {"knob": "damping_per_second", "read": "mechanics_mapping.damping_per_second", "default": 0.85,
         "default_src": "inline literal", "raise_up": True, "notes": "momentum persistence."},
        {"knob": "jitter_per_second", "read": "mechanics_mapping.jitter_per_second", "default": 50.0,
         "default_src": "inline literal", "raise_up": True, "notes": "active-Brownian wobble; seeded."},
        {"knob": "friction", "read": "mechanics_mapping.friction", "default": 0.8,
         "default_src": "inline literal", "raise_up": True},
        {"knob": "elasticity", "read": "mechanics_mapping.elasticity", "default": 0.0,
         "default_src": "inline literal", "raise_up": True},
        {"knob": "contact_eps", "read": "mechanics_mapping.contact_eps", "default": 0.75,
         "default_src": "inline literal", "raise_up": True},
        {"knob": "adhesion_range", "read": "mechanics_mapping.adhesion_range", "default": 3.0,
         "default_src": "inline literal", "raise_up": True, "notes": "turns the adhesion matrix into forces."},
        {"knob": "adhesion_velocity_scale", "read": "mechanics_mapping.adhesion_velocity_scale",
         "default": 0.02, "default_src": "inline literal", "raise_up": True},
        {"knob": "max_speed", "read": "mechanics_mapping.max_speed", "default": 2.0,
         "default_src": "inline literal", "raise_up": True, "notes": "stability speed clamp."},
        {"knob": "chemotaxis_gain", "read": "mechanics_mapping.chemotaxis_gain", "default": 0.08,
         "default_src": "inline literal", "raise_up": True, "notes": "chemotaxis unit conversion."},
        {"knob": "mechanics_seed", "read": "(run seed)", "default": "mechanics_seed(blueprint)",
         "default_src": "_shared.mechanics_seed", "raise_up": False},
    ],
    # to_vertex.py — ~22 knobs via _VERTEX_KNOBS, read mechanics_mapping.vertex.<k>
    # then flat fallback; defaults are centralized + calibrated against the CPM.
    # A knob with default None is only forwarded when the blueprint sets it (the
    # tyssue backend otherwise applies its own internal default).
    "vertex": [
        {"knob": "migration_scale", "default": 3.54, "default_src": "CALIBRATED_DEFAULTS"},
        {"knob": "chemotaxis_saturation", "default": 105.0, "default_src": "CALIBRATED_DEFAULTS"},
        {"knob": "line_tension", "default": None, "default_src": "backend internal (0.0 if adhesion present)"},
        {"knob": "area_elasticity", "default": None, "default_src": "backend internal"},
        {"knob": "viscosity", "default": None, "default_src": "backend internal"},
        {"knob": "max_displacement", "default": None, "default_src": "backend internal"},
        {"knob": "threshold_length", "default": None, "default_src": "backend internal"},
        {"knob": "auto_reconnect", "default": None, "default_src": "backend internal"},
        {"knob": "tension_noise", "default": 5.0, "default_src": "CALIBRATED_DEFAULTS"},
        {"knob": "tension_noise_tau", "default": None, "default_src": "backend internal"},
        {"knob": "motility", "default": 56.1, "default_src": "CALIBRATED_DEFAULTS"},
        {"knob": "sheet_motility", "default": 26.6, "default_src": "CALIBRATED_DEFAULTS"},
        {"knob": "motility_persistence", "default": 10.0, "default_src": "CALIBRATED_DEFAULTS"},
        {"knob": "sheet_motility_persistence", "default": None, "default_src": "backend internal"},
        {"knob": "substeps", "default": None, "default_src": "backend internal"},
        {"knob": "perimeter_elasticity", "default": None, "default_src": "backend internal"},
        {"knob": "shape_index", "default": None, "default_src": "backend internal"},
        {"knob": "p_4", "default": 1.0, "default_src": "REPRESENTATION_DEFAULTS"},
        {"knob": "p_5p", "default": None, "default_src": "backend internal"},
        {"knob": "seed", "default": None, "default_src": "overwritten by mechanics_seed(blueprint)"},
        {"knob": "immune_area_scale", "default": 0.5, "default_src": "REPRESENTATION_DEFAULTS"},
        {"knob": "immune_perimeter_elasticity", "default": 20.0, "default_src": "REPRESENTATION_DEFAULTS"},
    ],
}

# Knob-namespace behaviour per adapter (a headline asymmetry worth fixing).
NAMESPACE = {
    "cpm": "flat: mechanics_mapping.<knob>",
    "munk": "flat: mechanics_mapping.<knob> (no mechanics_mapping.munk sub-block)",
    "vertex": "nested: mechanics_mapping.vertex.<knob> -> flat mechanics_mapping.<knob> fallback",
}


def _coverage() -> dict[str, Any]:
    """Headline counts the plugin shows at the top of the matrix."""
    return {
        "spec_sections_total": 11,
        "shared_mechanism_sections": len(SHARED_SECTIONS),
        "uniform_mechanics_config": len(UNIFORM_CONFIG),
        "mechanics_knobs": {b: len(KNOBS[b]) for b in BACKENDS},
        "raise_up_candidates": {
            b: sum(1 for k in KNOBS[b] if k.get("raise_up")) for b in BACKENDS
        },
    }


def build_matrix() -> dict[str, Any]:
    """The full propagation document the plugin renders and the generator serializes."""
    return {
        "schema_version": 1,
        "backends": list(BACKENDS),
        "backend_labels": BACKEND_LABELS,
        "namespace": NAMESPACE,
        "shared_sections": SHARED_SECTIONS,
        "uniform_config": UNIFORM_CONFIG,
        "structural": STRUCTURAL,
        "knobs": KNOBS,
        "coverage": _coverage(),
    }
