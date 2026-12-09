"""Slab engine compile path (``mechanics_mapping.engine: slab``).

Lowers a blueprint written for a layered slab domain -- the faithful form of the
Sego et al. 2022 influenza model -- onto a runnable composite. Same architecture as
the classic path: ONE backend-neutral blueprint, a shared mechanism wired identically
for every backend, and exactly one backend-specific mechanics node:

    shared:   field       SlabFieldProcess        (fields, secretion/uptake, totals)
              rules       VectorRulesProcess      (resistance + ordered fate rules)
              immune_ode  HybridImmuneODEProcess  (systemic ODE + recruitment)
              cell_counts CellCountStep           (types -> H/I/DH/M/K/E)
              halt        HaltStep                (stopping criteria)
    backend:  mechanics   SLAB_MECHANICS_BUILDERS[backend]   (cpm -> CPMSlabBackend)

Blueprint keys read here (beyond the classic ones):
  domain.extent_um [nx, ny, nz] (lattice sites; grid_resolution_um 1),
  domain.boundary_axes [bx, by, bz]
  initial_state {kind: blocks, block: {type, origin, shape, spacing, size}, layer,
                 infected_seed: {type, fraction, seed, rounding: floor|round}}
  fields[*]: D, decay | decay_expr (+decay_cap), initial, reaction, secrete_inside,
             uptake_inside, global_secretion, uptake_by_type, chemotaxis
             [{type, strength, saturating}]
  rules[*]:  vexpr rate_expr (+ skip_if)
  immune:    {model: hybrid_ode, types: {KEY: {var, cell_type, local_ratio, inflow,
             outflow, nearby?, ratio_var?, target_field}}, placement: {layer,
             sample_frac, seed_side}}
  systemic_ode: {model_ref, coupling: {v0_ode, field_vars, resist, count_map}}
  mechanics_mapping: {engine: slab, slab: {frozen_types, neighbor_order, temperature,
             chemotaxis_buckets, mcs_per_update}, halt: [{name, when, after_mcs}],
             rules_seed, mechanics_seed, const}
"""
from __future__ import annotations

import math

import numpy as np

from viva_multicell_blueprint.mechanism.hybrid_immune import initial_ode_state

FIELD_ADDR = "local:SlabFieldProcess"
RULES_ADDR = "local:VectorRulesProcess"
IMMUNE_ADDR = "local:HybridImmuneODEProcess"
COUNTS_ADDR = "local:CellCountStep"
HALT_ADDR = "local:HaltStep"
CPM_SLAB_ADDR = "local:CPMSlabBackend"


def is_slab(blueprint) -> bool:
    return (blueprint.mechanics_mapping or {}).get("engine") == "slab"


def slab_dims(blueprint) -> list[int]:
    dom = blueprint.domain or {}
    res = float(dom.get("grid_resolution_um", 1.0))
    ext = list(dom["extent_um"])
    if len(ext) != 3:
        raise ValueError("slab engine: domain.extent_um must be [nx, ny, nz]")
    return [int(math.ceil(float(e) / res)) for e in ext]


def slab_boundary(blueprint) -> list[str]:
    dom = blueprint.domain or {}
    b = dom.get("boundary_axes")
    if b:
        return [str(v) for v in b]
    return [str(dom.get("boundary", "noflux"))] * 3


def slab_cells(blueprint) -> tuple[list[dict], int]:
    """Epithelial tiling (source ``CellsInitializerSteppable``): a grid of square
    tiles of side ``spacing`` in layer ``layer``; then ``infected_seed`` retypes
    ``floor(fraction * N)`` (``rounding: floor``, the source's ``int(...)``) distinct
    random cells. Returns (cells, num_epithelial)."""
    init = blueprint.initial_state or {}
    if init.get("kind") != "blocks" or not isinstance(init.get("block"), dict):
        raise ValueError("slab engine: initial_state must be kind: blocks with a block")
    b = init["block"]
    nx, ny = (int(v) for v in b["shape"])
    ox, oy = (float(v) for v in b.get("origin", [0, 0]))
    sp = int(b["spacing"])
    half = sp // 2
    z = int(init.get("layer", 0))
    cells = []
    for j in range(ny):
        for i in range(nx):
            cx, cy = ox + i * sp, oy + j * sp
            x0, y0 = int(round(cx)) - half, int(round(cy)) - half
            cells.append({"id": f"e{j * nx + i}", "type": b["type"], "centroid": [cx, cy, float(z)],
                          "size": float(b.get("size", sp * sp)),
                          "block": [x0, y0, z, x0 + sp, y0 + sp, z + 1]})
    n = len(cells)
    seed = init.get("infected_seed")
    if seed and float(seed.get("fraction", 0)) > 0:
        frac = float(seed["fraction"])
        k = int(math.floor(frac * n)) if seed.get("rounding", "floor") == "floor" else int(round(frac * n))
        rng = np.random.default_rng(int(seed.get("seed", 0)))
        for idx in rng.choice(n, size=min(k, n), replace=False):
            cells[int(idx)]["type"] = seed["type"]
    return cells, n


def _const(blueprint, dims, n_epi) -> dict:
    mm = blueprint.mechanics_mapping or {}
    so = blueprint.systemic_ode or {}
    cp = so.get("coupling") or {}
    nx, ny, nz = dims
    v0_ode = float(cp.get("v0_ode", 0.0))
    v0 = v0_ode / 2.5e5
    const = {"nx": float(nx), "ny": float(ny), "nz": float(nz), "n_epi": float(n_epi),
             "tot_ec_ode": 2.5e5, "v0_ode": v0_ode,
             # source FieldInitializerSteppable: v0_sites = v0 * num_epithelial / (x*y)
             "v0_sites": v0 * n_epi / (nx * ny),
             # source ChemokineSecretionSteppable: loc_to_global = s_v / s_l
             "loc_to_global": (n_epi / 2.5e5) / (1.0 / 2.5e5 / float(cp.get("cell_volume", 25.0)))}
    for src in (mm.get("const"), mm.get("rules_const")):
        if isinstance(src, dict):
            const.update({k: float(v) for k, v in src.items()})
    return const


def _field_specs(blueprint) -> list[dict]:
    out = []
    for f in blueprint.fields or []:
        spec = {"name": f["name"], "d": float(f.get("D", 0.0)), "decay": float(f.get("decay", 0.0)),
                "dynamics": dict(f.get("dynamics") or {})}
        for k in ("decay_expr", "decay_cap", "initial", "reaction", "global_secretion"):
            if f.get(k) is not None:
                spec[k] = f[k]
        for k in ("secrete_inside", "uptake_inside", "uptake_by_type"):
            if f.get(k):
                spec[k] = [dict(e) for e in f[k]]
        out.append(spec)
    return out


def _chemotaxis(blueprint) -> list[dict]:
    out = []
    for f in blueprint.fields or []:
        for c in f.get("chemotaxis") or []:
            out.append({"field": f["name"], "type": c["type"],
                        "lambda": float(c.get("strength", c.get("lambda", 0.0))),
                        "saturating": bool(c.get("saturating", False))})
    return out


def cpm_slab_node(blueprint, cells, dims) -> dict:
    mm = blueprint.mechanics_mapping or {}
    sl = dict(mm.get("slab") or {})
    imm = blueprint.immune if isinstance(blueprint.immune, dict) else {}
    placement = dict(imm.get("placement") or {})
    target = {t["cell_type"]: t["target_field"] for t in (imm.get("types") or {}).values()
              if t.get("target_field")}
    bp = {
        "dims": dims,
        "boundary": slab_boundary(blueprint),
        "neighbor_order": int(sl.get("neighbor_order", 3)),
        "temperature": float(sl.get("temperature", 10.0)),
        "seed": int(mm.get("mechanics_seed", mm.get("rules_seed", 0))),
        "mcs_per_update": int(sl.get("mcs_per_update", 1)),
        "frozen_types": list(sl.get("frozen_types") or []),
        "chemotaxis": _chemotaxis(blueprint),
        "chemotaxis_buckets": int(sl.get("chemotaxis_buckets", 100)),
        "spawn": {"layer": int(placement.get("layer", 1)),
                  "sample_frac": float(placement.get("sample_frac", 0.01)),
                  "seed_side": int(placement.get("seed_side", 2)),
                  "target_field": target},
        "emit_maps": True,
    }
    return {
        "_type": "process",
        "address": CPM_SLAB_ADDR,
        "config": {
            "initial_state": cells,
            "cell_types": [dict(ct) for ct in (blueprint.cell_types or [])],
            "adhesion": [dict(a) for a in (blueprint.adhesion or [])],
            "domain": dict(blueprint.domain or {}),
            "backend_params": bp,
        },
        "inputs": {"fates": ["fates"], "field_grid": ["field_grid"], "spawns": ["spawns"],
                   "removals": ["removals"], "divisions": ["divisions"], "deaths": ["deaths"],
                   "activations": ["activations"], "target_size": ["target_size"],
                   "motility": ["motility"], "adhesion": ["adhesion"]},
        "outputs": {"types": ["types"], "positions": ["positions"], "sizes": ["sizes"],
                    "alive": ["alive"], "label_grid": ["label_grid"], "cell_table": ["cell_table"],
                    "spawn_failed": ["spawn_failed"], "lineage": ["lineage"],
                    "footprints": ["footprints"], "neighbors": ["neighbors"],
                    "shared_surface_by_type": ["shared_surface_by_type"]},
    }


SLAB_MECHANICS_BUILDERS = {"cpm": cpm_slab_node}


def compile_slab(blueprint, backend: str = "cpm") -> dict:
    if backend not in SLAB_MECHANICS_BUILDERS:
        raise NotImplementedError(
            f"slab engine: no {backend!r} mechanics node yet (have {sorted(SLAB_MECHANICS_BUILDERS)})")
    mm = blueprint.mechanics_mapping or {}
    dims = slab_dims(blueprint)
    cells, n_epi = slab_cells(blueprint)
    const = _const(blueprint, dims, n_epi)
    so = blueprint.systemic_ode or {}
    cp = so.get("coupling") or {}
    imm = blueprint.immune if isinstance(blueprint.immune, dict) else {}
    seed = int(mm.get("rules_seed", 0))
    s_to_mcs = float(cp.get("s_to_mcs", 60.0))
    cell_volume = float(cp.get("cell_volume", 25.0))
    v_ini = const["v0_ode"] / 2.5e5 * n_epi

    count_map = cp.get("count_map") or {"H": ["H"], "I": ["I"], "M": ["M"], "K": ["NK"], "E": ["CD8"]}
    init_types = {c["id"]: c["type"] for c in cells}
    ode0 = initial_ode_state(so.get("model_ref", "price2015"), n_epi, v_ini, s_to_mcs, cell_volume)
    counts0 = {k: float(sum(1 for t in init_types.values() if t in v)) for k, v in count_map.items()}

    state = {
        # shared stores (pre-seeded so the first tick sees the true t=0 tissue)
        "types": dict(init_types), "positions": {}, "sizes": {}, "alive": {c: True for c in init_types},
        "label_grid": {}, "cell_table": {}, "cell_means": {}, "cell_scalars": {},
        "field_grid": {}, "field_totals": {}, "ode_state": ode0,
        "env": {"eta": n_epi / 2.5e5, "n_epithelial": float(n_epi), "t_mcs": 0.0},
        "spawns": {}, "removals": [], "spawn_failed": {}, "fates": {}, "halt": {},
        "divisions": [], "deaths": [], "activations": {}, "target_size": {}, "motility": {},
        "adhesion": {}, "lineage": {}, "footprints": {}, "neighbors": {}, "shared_surface_by_type": {},
        "ode_in_DH": 0.0,
    }
    for k in ("H", "I", "M", "K", "E"):
        state[f"ode_in_{k}"] = counts0.get(k, 0.0)

    state["field"] = {
        "_type": "process", "address": FIELD_ADDR,
        "config": {"grid_shape": dims, "boundary": slab_boundary(blueprint),
                   "totals_divisor": float(dims[2]), "fields": _field_specs(blueprint),
                   "const": const},
        "inputs": {"label_grid": ["label_grid"], "cell_scalars": ["cell_scalars"],
                   "ode_state": ["ode_state"], "env": ["env"]},
        "outputs": {"field_grid": ["field_grid"], "field_totals": ["field_totals"],
                    "cell_means": ["cell_means"]},
    }
    state["rules"] = {
        "_type": "process", "address": RULES_ADDR,
        "config": {"rules": [dict(r, kind=r.get("kind", r.get("type"))) for r in blueprint.rules or []],
                   "const": const, "seed": seed},
        "inputs": {"cell_table": ["cell_table"], "cell_means": ["cell_means"],
                   "ode_state": ["ode_state"], "env": ["env"]},
        "outputs": {"fates": ["fates"], "cell_scalars": ["cell_scalars"]},
    }
    state["cell_counts"] = {
        "_type": "step", "address": COUNTS_ADDR,
        "config": {"count_map": {k: list(v) for k, v in count_map.items()},
                   "healthy_types": list(cp.get("healthy_types") or count_map.get("H", ["H"]))},
        "inputs": {"types": ["types"]},
        "outputs": {k: [f"ode_in_{k}"] for k in ("H", "I", "M", "K", "E", "DH")},
    }
    state["immune_ode"] = {
        "_type": "process", "address": IMMUNE_ADDR,
        "config": {"model_ref": so.get("model_ref", "price2015"), "num_epithelial": n_epi,
                   "v_ini": v_ini, "s_to_mcs": s_to_mcs, "cell_volume": cell_volume,
                   "seed": seed + 1,
                   "field_vars": dict(cp.get("field_vars") or {"V": "virus", "F": "ifn",
                                                              "C": "chemokine", "L": "il10"}),
                   "resist": dict(cp.get("resist") or {"types": ["I"], "scalar": "resist",
                                                       "b_ei": "b_ei", "g_ki": "g_ki"}),
                   "immune": {k: {kk: vv for kk, vv in v.items() if kk != "target_field"}
                              for k, v in (imm.get("types") or {}).items()},
                   "seed_initial": bool(imm.get("seed_initial", True))},
        "inputs": {"H": ["ode_in_H"], "I": ["ode_in_I"], "DH": ["ode_in_DH"],
                   "M": ["ode_in_M"], "K": ["ode_in_K"], "E": ["ode_in_E"],
                   "field_totals": ["field_totals"], "cell_table": ["cell_table"],
                   "cell_scalars": ["cell_scalars"], "spawn_failed": ["spawn_failed"]},
        "outputs": {"ode_state": ["ode_state"], "env": ["env"], "spawns": ["spawns"],
                    "removals": ["removals"]},
    }
    state["halt_check"] = {
        "_type": "step", "address": HALT_ADDR,
        "config": {"criteria": list(mm.get("halt") or [])},
        "inputs": {"H": ["ode_in_H"], "I": ["ode_in_I"], "field_totals": ["field_totals"],
                   "env": ["env"]},
        "outputs": {"halt": ["halt"]},
    }
    state["mechanics"] = SLAB_MECHANICS_BUILDERS[backend](blueprint, cells, dims)
    return {"state": state}
